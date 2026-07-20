"""引擎：站点适配器 + 异步 Fetcher + ordering + content_filter + continuity → Book。

架构:
- 抓取全部走 asyncio + aiohttp,I/O bound 场景比线程池更省资源
- 同步 CLI 通过 `asyncio.run(engine.scrape_book_async(...))` 调用
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
from dataclasses import replace
from typing import Callable, Optional

from .adapters import SiteAdapter, get_adapter
from .adapters.base import BookMeta, SearchRequest
from .crawler_config import CrawlerConfig
from .async_fetcher import AsyncFetcher, AsyncFetcherConfig
from .cache import BookCache
from .content_filter import FilterConfig, FilterVerdict, evaluate_chapters
from .continuity import ContinuityReport, check_continuity, format_report, is_all_ok
from .models import Book, Chapter, ChapterRef, SearchHit
from .ordering import (
    annotate_chapters,
    filter_by_sections,
    normalize_title,
    parse_chapter_number,
    sort_chapters,
)

logger = logging.getLogger(__name__)

ProgressCB = Callable[[int, int, str], None]

DEFAULT_INCLUDE_SECTIONS = ("prologue", "main", "extra", "epilogue")


async def search_all_async(
    adapters: list[SiteAdapter],
    fetcher: AsyncFetcher,
    keyword: str,
) -> list[SearchHit]:
    """并发搜索所有适配器，返回带 source 标签的扁平 SearchHit 列表。

    单个源失败不影响其他源；异常会记录到日志并被跳过。
    """
    async def _search(adapter: SiteAdapter) -> list[SearchHit]:
        try:
            engine = ScrapeEngine(adapter, fetcher=fetcher, own_fetcher=False)
            return await engine.search_async(keyword)
        except Exception as exc:  # noqa: BLE001
            logger.warning("search failed on %s: %s", adapter.name, exc)
            return []

    results = await asyncio.gather(*[_search(a) for a in adapters])
    hits: list[SearchHit] = []
    for group in results:
        hits.extend(group)
    return hits


# 来源优先级（数字越小越优先）
# 基于资源质量、更新活跃度、反爬轻重的综合排序
SOURCE_PRIORITY: dict[str, int] = {
    "biquge": 0,      # 官方站，质量高，更新快
    "soxs": 0,        # 内容规整，界面干净
    "ixdzs": 0,        # 数据结构化好
    "biqu22": 1,      # 量大，反爬低
    "xbiquge99": 1,   # 量大同类型
    "69shuba": 1,     # 部分书质量参差
    "uukanshu": 1,    # 书多但排版差异大
    "biqu5200": 2,    # 广告多，正文可能有插入
    "piaotian": 2,    # 老站GBK，更新慢
    # 以下源已失效（lncrawl 标记 Site is down），保留适配器但低优先级
}


def _source_priority(source: str) -> int:
    """返回来源优先级，未知源排最后。"""
    return SOURCE_PRIORITY.get(source, 99)


def group_candidates(
    hits: list[SearchHit],
    keyword: str,
    author: Optional[str] = None,
) -> list[tuple[str, SearchHit]]:
    """将多源搜索结果按匹配度分组，返回 (source, SearchHit) 列表。

    排序规则（优先返回最相关的候选）:
    1. 标题精确匹配 > 标题前缀匹配 > 标题包含关键词
    2. 同匹配等级下，作者匹配优先
    3. 同级下按来源品质优先（SOURCE_PRIORITY）
    """
    norm_kw = keyword.strip()
    scored: list[tuple[int, int, int, str, SearchHit]] = []
    for h in hits:
        title = h.title.strip()
        if title == norm_kw:
            tscore = 0
        elif title.startswith(norm_kw):
            tscore = 1
        elif norm_kw in title:
            tscore = 2
        else:
            tscore = 3
        ascore = 0
        if author and h.author.strip() and h.author.strip() == author.strip():
            ascore = 0
        elif not author:
            ascore = 0
        else:
            ascore = 1
        sprio = _source_priority(h.source or "")
        scored.append((tscore, ascore, sprio, h.source or "", h))

    scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    return [(src, h) for _, __, ___, src, h in scored]


async def find_book_candidates_async(
    keyword: str,
    author: Optional[str] = None,
    adapters: Optional[list[SiteAdapter]] = None,
) -> list[tuple[str, SearchHit]]:
    """跨所有源搜索一本书，返回按匹配度排序的候选列表。

    每个元素是 ``(source_name, SearchHit)``。
    调用方负责向用户展示候选并让用户选择。
    """
    from .adapters import get_all_adapters
    if adapters is None:
        adapters = get_all_adapters()
    if not adapters:
        return []

    # 复用同一个 fetcher 搜索所有源
    first = adapters[0]
    fetcher = AsyncFetcher(
        default_headers=first.headers or None,
        config=AsyncFetcherConfig(
            encoding_override=(
                first.default_encoding
                if first.default_encoding.lower() not in ("", "utf-8")
                else None
            ),
        ),
    )
    try:
        await fetcher.start()
        hits = await search_all_async(adapters, fetcher, keyword)
    finally:
        await fetcher.close()
    return group_candidates(hits, keyword, author=author)


class ScrapeResult:
    """一次抓取产物:书 + 过滤裁决 + 连续性报告 + 抓取失败的章节。"""

    def __init__(
        self,
        book: Book,
        filter_verdicts: list[FilterVerdict],
        continuity_reports: dict[str, ContinuityReport],
        dropped: list[FilterVerdict],
        failed_refs: list[ChapterRef] | None = None,
    ):
        self.book = book
        self.filter_verdicts = filter_verdicts
        self.continuity_reports = continuity_reports
        self.dropped = dropped
        self.failed_refs = failed_refs or []

    @property
    def continuity_ok(self) -> bool:
        return is_all_ok(self.continuity_reports)

    def continuity_summary(self, verbose: bool = False) -> str:
        return format_report(self.continuity_reports, verbose=verbose)


class ScrapeEngine:
    def __init__(
        self,
        adapter: SiteAdapter | str,
        fetcher: AsyncFetcher | None = None,
        max_chapter_pages: int = 20,
        cache: Optional[BookCache] = None,
        filter_config: FilterConfig | None = None,
        own_fetcher: bool = False,
        fetcher_config: Optional[AsyncFetcherConfig] = None,
    ):
        """own_fetcher=True 时,close() 会连带关掉传入的 fetcher(用于 CLI 场景)。
        fetcher_config 用于内部自动创建 fetcher 时的配置；None 则用 adapter.build_fetcher_config()。
        """
        if isinstance(adapter, str):
            adapter = get_adapter(adapter)
        self.adapter = adapter
        self._external_fetcher = fetcher is not None and not own_fetcher
        self._fetcher = fetcher
        self._fetcher_config = fetcher_config
        self.max_chapter_pages = max_chapter_pages
        self.cache = cache
        self.filter_config = filter_config or FilterConfig()

    # ---------- fetcher lifecycle ----------
    async def _ensure_fetcher(self) -> AsyncFetcher:
        if self._fetcher is None:
            cfg = self._fetcher_config or self.adapter.build_fetcher_config()
            self._fetcher = AsyncFetcher(
                default_headers=self.adapter.headers or None,
                config=cfg,
            )
            await self._fetcher.start()
        elif getattr(self._fetcher, "_session", None) is None:
            await self._fetcher.start()
        return self._fetcher

    async def close(self) -> None:
        if self._fetcher and not self._external_fetcher:
            await self._fetcher.close()

    # ---------- 搜索 ----------
    async def search_async(self, keyword: str) -> list[SearchHit]:
        fetcher = await self._ensure_fetcher()
        req: SearchRequest = self.adapter.build_search_request(keyword)
        if req.method.upper() == "GET":
            html = await fetcher.get(req.url, params=req.params or {})
        else:
            html = await fetcher.post(req.url, data=req.data or {})
        return self.adapter.parse_search_results(html)

    async def find_book_id_async(
        self,
        keyword: str,
        prefer_exact: bool = True,
        author: Optional[str] = None,
    ) -> Optional[SearchHit]:
        hits = await self.search_async(keyword)
        if not hits:
            return None
        norm_kw = keyword.strip()
        if prefer_exact:
            exact = [h for h in hits if h.title.strip() == norm_kw]
            if author:
                exact = [h for h in exact if h.author.strip() == author.strip()]
            if exact:
                return exact[0]
        prefix = [h for h in hits if h.title.startswith(norm_kw)]
        if author:
            prefix = [h for h in prefix if h.author.strip() == author.strip()] or prefix
        return prefix[0] if prefix else hits[0]

    # ---------- 目录 ----------
    async def fetch_book_meta_async(self, book_id: str) -> BookMeta:
        fetcher = await self._ensure_fetcher()
        url = self.adapter.build_book_url(book_id)
        html = await fetcher.get(url)
        meta = self.adapter.parse_book_page(html, url)
        # 目录分页可以并发抓,一般也就 3-5 页
        if meta.extra_toc_urls:
            tasks = [fetcher.get(u) for u in meta.extra_toc_urls]
            more_htmls = await asyncio.gather(*tasks)
            for extra_url, more_html in zip(meta.extra_toc_urls, more_htmls):
                more = self.adapter.parse_extra_toc_page(more_html, extra_url)
                base = len(meta.chapters)
                for i, ref in enumerate(more):
                    meta.chapters.append(replace(ref, index=base + i))
        return meta

    # ---------- 单章 ----------
    async def _fetch_chapter_via_network(self, ref: ChapterRef) -> Chapter:
        fetcher = await self._ensure_fetcher()
        paragraphs: list[str] = []
        url: Optional[str] = ref.url
        seen: set[str] = set()
        pages = 0
        while url and pages < self.max_chapter_pages:
            if url in seen:
                logger.warning("Chapter %s pagination loop at %s", ref.title, url)
                break
            seen.add(url)
            html = await fetcher.get(url)
            page = self.adapter.parse_chapter_page(html, url)
            paragraphs.extend(page.paragraphs)
            url = page.next_page_url
            pages += 1
        # 正文清洗：去空行、广告残留、重复标题
        paragraphs = self.adapter.clean_content(paragraphs, html=html)
        return Chapter(
            index=ref.index,
            title=ref.title,
            url=ref.url,
            paragraphs=paragraphs,
        )

    async def fetch_chapter_async(self, ref: ChapterRef, use_cache: bool = True) -> Chapter:
        if use_cache and self.cache and self.cache.has_chapter(ref):
            cached = self.cache.load_chapter(ref)
            if cached and cached.paragraphs:
                return cached
        ch = await self._fetch_chapter_via_network(ref)
        if self.cache and ch.paragraphs:
            self.cache.save_chapter_verified(ref, ch)
        return ch

    # ---------- 组合 ----------
    async def scrape_book_async(
        self,
        book_id: str,
        chapter_limit: Optional[int] = None,
        with_cover: bool = True,
        include_sections: tuple[str, ...] = DEFAULT_INCLUDE_SECTIONS,
        normalize_titles: bool = True,
        content_filter_enabled: bool = True,
        progress: Optional[ProgressCB] = None,
        use_cache: bool = True,
    ) -> ScrapeResult:
        meta = await self.fetch_book_meta_async(book_id)

        # 1. section 分类 + 排序 + 白名单
        annotated = annotate_chapters(meta.chapters)
        sort_mode = getattr(self.adapter, "chapter_sort_mode", "chapter_number")
        ordered = sort_chapters(annotated, mode=sort_mode)
        # 抓取阶段:即使内容过滤开启,announcement 也一律不抓(它们的标题就没有硬结构,
        # 大概率不是正文)。硬结构 + 疑似 → 抓下来交给 content_filter 二次判断。
        refs_to_fetch = filter_by_sections(ordered, include=include_sections)
        refs_to_fetch = [replace(r, index=i) for i, r in enumerate(refs_to_fetch)]
        if chapter_limit is not None and chapter_limit > 0:
            refs_to_fetch = refs_to_fetch[:chapter_limit]

        # 2. 并发抓所有候选章节
        total = len(refs_to_fetch)
        chapters: list[Optional[Chapter]] = [None] * total
        counter = {"done": 0}
        counter_lock = asyncio.Lock()

        async def _one(i: int, ref: ChapterRef):
            try:
                ch = await self.fetch_chapter_async(ref, use_cache=use_cache)
                ch.index = i
                chapters[i] = ch
            except Exception as e:
                logger.error("Failed to fetch chapter %s (%s): %s", ref.title, ref.url, e)
            async with counter_lock:
                counter["done"] += 1
                d = counter["done"]
            if progress:
                progress(d, total, ref.title)

        await asyncio.gather(*(_one(i, r) for i, r in enumerate(refs_to_fetch)))
        collected: list[Chapter] = [c for c in chapters if c is not None]
        failed_refs = [refs_to_fetch[i] for i, c in enumerate(chapters) if c is None]

        # 2.5 内容完整性校验：对缓存章节比对哈希
        changed_refs: list[ChapterRef] = []
        if use_cache and self.cache:
            idx_to_ref = {r.index: r for r in refs_to_fetch}
            for ch in collected:
                ref = idx_to_ref.get(ch.index)
                if ref is None:
                    continue
                ok, reason = self.cache.verify_chapter(ref, ch)
                if not ok and reason != "missing":
                    changed_refs.append(ref)
            if changed_refs:
                logger.warning(
                    "Content hash mismatch for %d chapters: %s",
                    len(changed_refs),
                    ", ".join(r.title for r in changed_refs[:10]),
                )

        # 3. 内容级过滤
        dropped: list[FilterVerdict] = []
        verdicts: list[FilterVerdict] = []
        if content_filter_enabled:
            verdicts = evaluate_chapters(collected, self.filter_config)
            # 建立 index → verdict 映射
            drop_indexes = {v.index for v in verdicts if v.is_announcement}
            kept_chapters = [c for c in collected if c.index not in drop_indexes]
            kept_refs = [r for r in refs_to_fetch if r.index not in drop_indexes]
            dropped = [v for v in verdicts if v.is_announcement]
        else:
            kept_chapters = collected
            kept_refs = refs_to_fetch

        # 4. 重排 index + 标题规范化
        # 用 index 匹配而非 zip(kept_refs, kept_chapters):
        # 两列表长度可能不一致(抓取失败导致 chapters 缺少某 index),
        # zip 会按位置对齐导致错配
        ch_by_idx = {c.index: c for c in kept_chapters}
        pairs: list[tuple[ChapterRef, Chapter]] = []
        for ref in kept_refs:
            ch = ch_by_idx.get(ref.index)
            if ch is None:
                continue  # 该章抓取失败,跳过
            new_ref = replace(ref, index=len(pairs))
            ch.index = len(pairs)
            if normalize_titles:
                num = parse_chapter_number(ref.title)
                ch.title = normalize_title(ref.title, ref.section or "main", num)
            pairs.append((new_ref, ch))

        # 5. 连续性检查
        continuity_reports = check_continuity([p[0] for p in pairs])

        # 6. 封面
        cover_bytes = None
        cover_mime = "image/jpeg"
        if with_cover:
            cached_cover = self.cache.load_cover() if (self.cache and use_cache) else None
            if cached_cover:
                cover_bytes, cover_mime = cached_cover
            elif meta.cover_url:
                try:
                    fetcher = await self._ensure_fetcher()
                    cover_bytes = await fetcher.get_bytes(meta.cover_url)
                    guessed = mimetypes.guess_type(meta.cover_url)[0]
                    if guessed:
                        cover_mime = guessed
                    if self.cache:
                        self.cache.save_cover(cover_bytes, cover_mime)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Failed to fetch cover %s: %s", meta.cover_url, e)

        # 7. 缓存 meta
        if self.cache:
            self.cache.save_meta({
                "site": self.adapter.name,
                "book_id": meta.book_id or book_id,
                "title": meta.title,
                "author": meta.author,
                "description": meta.description,
                "cover_url": meta.cover_url,
                "source_url": meta.source_url,
                "total_chapters_in_toc": len(meta.chapters),
                "chapters_after_filter": len(pairs),
                "include_sections": list(include_sections),
                "content_filter_enabled": content_filter_enabled,
                "dropped_by_content_filter": len(dropped),
                # 保存过滤后的章节引用，供 standalone check 重建连续性
                "chapters_after_filter_refs": [
                    {
                        "index": ref.index,
                        "title": ref.title,
                        "url": ref.url,
                        "source_id": ref.source_id,
                        "section": ref.section,
                    }
                    for ref, _ in pairs
                ],
            })

        book = Book(
            site=self.adapter.name,
            book_id=meta.book_id or book_id,
            title=meta.title,
            author=meta.author,
            description=meta.description,
            cover_url=meta.cover_url,
            cover_bytes=cover_bytes,
            cover_mime=cover_mime,
            source_url=meta.source_url,
            chapters=[c for _, c in pairs],
        )
        return ScrapeResult(
            book=book,
            filter_verdicts=verdicts,
            continuity_reports=continuity_reports,
            dropped=dropped,
            failed_refs=failed_refs,
        )

    # ---------- 同步包装 ----------
    def scrape_book(self, *args, **kwargs) -> ScrapeResult:
        """给同步 caller 用的便捷包装。"""
        return asyncio.run(self._scrape_and_close(*args, **kwargs))

    async def _scrape_and_close(self, *args, **kwargs) -> ScrapeResult:
        try:
            return await self.scrape_book_async(*args, **kwargs)
        finally:
            await self.close()


__all__ = ["ScrapeEngine", "ScrapeResult", "DEFAULT_INCLUDE_SECTIONS"]
