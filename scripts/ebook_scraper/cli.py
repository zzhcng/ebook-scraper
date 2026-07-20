"""命令行入口(v2.0:异步 + 内容过滤 + 连续性检查 + 多源 + 增量更新)。"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import replace
from pathlib import Path
from typing import Optional

from .adapters import get_adapter, get_all_adapters, list_adapters
from .models import SearchHit
from .async_fetcher import AsyncFetcher, AsyncFetcherConfig
from .cache import BookCache
from .config_manager import load_config
from .engine import DEFAULT_INCLUDE_SECTIONS, ScrapeEngine
from .epub_writer import default_output_path, write_epub
from .txt_writer import write_txt, default_txt_path


def _resolve_adapter(args: argparse.Namespace) -> str:
    """返回站点名：优先 args.site，其次配置文件 default_site。"""
    if args.site:
        return args.site
    cfg = load_config()
    if cfg.default_site:
        return cfg.default_site
    return ""


def _merge_cli_with_config(args: argparse.Namespace) -> argparse.Namespace:
    """用配置文件中的默认值填充未指定的 CLI 参数。"""
    cfg = load_config()
    if args.workers is None:
        args.workers = cfg.workers
    if args.timeout is None:
        args.timeout = cfg.timeout
    if args.retries is None:
        args.retries = cfg.retries
    if not args.site and cfg.default_site:
        args.site = cfg.default_site
    if not args.format:
        args.format = cfg.format
    if not args.cache_dir:
        args.cache_dir = cfg.cache_dir
    return args


def _mk_fetcher(args: argparse.Namespace, adapter=None) -> AsyncFetcher:
    """创建适配器专属的 AsyncFetcher。"""
    if adapter is None:
        adapter = get_adapter(args.site)
    cfg = adapter.build_fetcher_config()
    if args.timeout is not None:
        cfg = replace(cfg, request_timeout=args.timeout)
    if args.retries is not None:
        cfg = replace(cfg, max_retries=args.retries)
    if args.delay is not None:
        cfg = replace(cfg, inter_request_delay=args.delay)
    if args.workers is not None:
        cfg = replace(cfg, concurrency=args.workers)
    # 全局代理覆盖（如果有）
    if not cfg.proxy_url:
        from .config_manager import load_config
        cfg_global = load_config()
        if cfg_global.proxy_url:
            cfg = replace(cfg, proxy_url=cfg_global.proxy_url)
    return AsyncFetcher(
        default_headers=adapter.headers or None,
        config=cfg,
    )


def _mk_engine(args, book_id: str | None = None, adapter=None) -> ScrapeEngine:
    if adapter is None:
        adapter = get_adapter(args.site)
    fetcher = _mk_fetcher(args, adapter=adapter)
    cache = None
    site_for_cache = adapter.name
    if book_id and not getattr(args, "no_cache", False):
        cache_dir = getattr(args, "cache_dir", ".cache")
        cache = BookCache(cache_dir, site=site_for_cache, book_id=book_id)
        if getattr(args, "fresh", False):
            cache.clear()
    return ScrapeEngine(adapter, fetcher=fetcher, cache=cache, own_fetcher=True)


async def _resolve_book_id(engine: ScrapeEngine, args) -> str | None:
    if args.book_id:
        return args.book_id
    if not args.title:
        print("必须指定 --book-id 或 --title", file=sys.stderr)
        return None
    hit = await engine.find_book_id_async(args.title, author=args.author)
    if not hit:
        print(f"未搜索到 {args.title!r}", file=sys.stderr)
        return None
    print(f"→ 匹配到: {hit.title} / {hit.author} ({hit.book_id})", file=sys.stderr)
    return hit.book_id


async def _resolve_book_id_multi(args) -> tuple[str | None, Optional[str]]:
    """多源模式：搜索所有适配器，返回 (book_id, source_name)。"""
    if args.book_id:
        src = args.site or list_adapters()[0]
        return args.book_id, src

    if not args.title:
        print("必须指定 --book-id 或 --title", file=sys.stderr)
        return None, None

    from .engine import find_book_candidates_async

    adapters = [get_adapter(args.site)] if args.site else get_all_adapters()
    candidates = await find_book_candidates_async(
        args.title, author=args.author, adapters=adapters,
    )

    if not candidates:
        print(f"未搜索到 {args.title!r}", file=sys.stderr)
        return None, None

    if len(candidates) == 1:
        src, hit = candidates[0]
        print(f"→ [{src}] 匹配到: {hit.title} / {hit.author} ({hit.book_id})", file=sys.stderr)
        return hit.book_id, src

    # 多源候选
    print(f"\n搜索到 {len(candidates)} 个候选源，请选择:", file=sys.stderr)
    for idx, (src, hit) in enumerate(candidates, 1):
        latest = f"  最新章节: {hit.latest_chapter}" if hit.latest_chapter else ""
        print(f"  {idx}. [{src}] {hit.title} / {hit.author} ({hit.book_id}){latest}",
              file=sys.stderr)
    if getattr(args, "source", None):
        chosen_src = args.source
        hit = next((h for s, h in candidates if s == chosen_src), None)
        if hit is None:
            print(f"未知 source: {chosen_src}", file=sys.stderr)
            return None, None
        print(f"→ 已选择 [{chosen_src}]", file=sys.stderr)
        return hit.book_id, chosen_src
    else:
        try:
            choice = input("输入编号 [1]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消", file=sys.stderr)
            return None, None
        if not choice:
            choice = "1"
        try:
            idx = int(choice) - 1
            if idx < 0 or idx >= len(candidates):
                raise ValueError()
            chosen_src, hit = candidates[idx]
        except (ValueError, IndexError):
            print("无效选择", file=sys.stderr)
            return None, None
        print(f"→ 已选择 [{chosen_src}]", file=sys.stderr)
        return hit.book_id, chosen_src


async def _output_book(result, args, engine) -> None:
    """生成输出文件（EPUB 或 TXT）。"""
    out_flag = getattr(args, "output", None)
    fmt = getattr(args, "format", "epub") or "epub"

    if out_flag:
        out_path = Path(out_flag)
    elif fmt == "txt":
        out_path = default_txt_path(result.book)
    else:
        out_path = default_output_path(result.book)

    if fmt == "txt":
        write_txt(result.book, out_path)
    else:
        write_epub(result.book, out_path)
    print(str(out_path))


# ---------- 搜索 ----------
async def _cmd_search_async(args) -> int:
    if args.site:
        fetcher = _mk_fetcher(args)
        engine = ScrapeEngine(get_adapter(args.site), fetcher=fetcher, own_fetcher=True)
        try:
            hits = await engine.search_async(args.keyword)
        finally:
            await engine.close()
    else:
        from .engine import search_all_async
        adapters = get_all_adapters()
        if not adapters:
            print("(no adapters registered)", file=sys.stderr)
            return 1
        fetcher = _mk_fetcher(args, adapter=adapters[0])
        try:
            hits = await search_all_async(adapters, fetcher, args.keyword)
        finally:
            await fetcher.close()

    if not hits:
        print("(no results)")
        return 1

    by_src: dict[str, list[SearchHit]] = {}
    for h in hits:
        by_src.setdefault(h.source or "(unknown)", []).append(h)

    first = True
    for src, group in by_src.items():
        if not first:
            print()
        print(f"[{src}]")
        for i, h in enumerate(group, 1):
            print(f"  {i:>3}. [{h.book_id}] {h.title}  — {h.author}")
            if h.latest_chapter:
                print(f"       最新章节: {h.latest_chapter}")
        first = False
    return 0


def cmd_search(args) -> int:
    return asyncio.run(_cmd_search_async(args))


# ---------- 抓取 ----------
async def _cmd_fetch_async(args) -> int:
    args = _merge_cli_with_config(args)

    if args.site:
        probe_engine = ScrapeEngine(
            get_adapter(args.site), fetcher=_mk_fetcher(args), own_fetcher=True,
        )
        try:
            book_id = await _resolve_book_id(probe_engine, args)
        finally:
            await probe_engine.close()
        if not book_id:
            return 2
        adapter_name = args.site
    else:
        book_id, adapter_name = await _resolve_book_id_multi(args)
        if not book_id or not adapter_name:
            return 2

    engine = _mk_engine(args, book_id=book_id, adapter=get_adapter(adapter_name))

    if engine.cache and engine.cache.cached_chapter_count() > 0 and not args.fresh:
        print(
            f"→ 检测到缓存 {engine.cache.dir} "
            f"（已有 {engine.cache.cached_chapter_count()} 章）,将从缓存继续",
            file=sys.stderr,
        )

    include_sections = tuple(DEFAULT_INCLUDE_SECTIONS)
    if args.include_announcements:
        include_sections = include_sections + ("announcement",)

    # 带 tqdm 进度条
    try:
        from tqdm import tqdm
        pbar = tqdm(total=100, unit="章", desc="抓取进度", file=sys.stderr)

        def progress(i: int, total: int, title: str):
            pbar.total = total
            pbar.n = i
            pbar.set_postfix_str(title[-30:] if len(title) > 30 else title)
            pbar.refresh()

        result = await engine.scrape_book_async(
            book_id,
            chapter_limit=args.limit,
            with_cover=not args.no_cover,
            include_sections=include_sections,
            normalize_titles=not args.original_titles,
            content_filter_enabled=not args.no_content_filter,
            progress=progress,
            use_cache=not args.no_cache,
        )
        pbar.close()
    except ImportError:
        # 无 tqdm 时降级使用文本进度
        def progress(i: int, total: int, title: str):
            print(f"  [{i:>5}/{total}] {title}", file=sys.stderr)

        result = await engine.scrape_book_async(
            book_id,
            chapter_limit=args.limit,
            with_cover=not args.no_cover,
            include_sections=include_sections,
            normalize_titles=not args.original_titles,
            content_filter_enabled=not args.no_content_filter,
            progress=progress,
            use_cache=not args.no_cache,
        )
    finally:
        await engine.close()

    # 报告
    if result.failed_refs:
        print(f"\n⚠️  {len(result.failed_refs)} 章抓取失败:", file=sys.stderr)
        for ref in result.failed_refs[:10]:
            print(f"    - {ref.title} ({ref.url})", file=sys.stderr)
        if len(result.failed_refs) > 10:
            print(f"    ... 共 {len(result.failed_refs)} 章", file=sys.stderr)

    if result.dropped:
        print(f"\n📋 内容过滤裁决:剔除 {len(result.dropped)} 章(疑似通告/水章):",
              file=sys.stderr)
        for v in result.dropped:
            reasons = "; ".join(v.reasons)
            print(f"    - [{v.score:.1f}] {v.title}  ({reasons})", file=sys.stderr)
    elif not args.no_content_filter:
        print("\n📋 内容过滤:未发现疑似通告章", file=sys.stderr)

    print("\n🔎 章节连续性:", file=sys.stderr)
    print(result.continuity_summary(verbose=args.verbose > 0), file=sys.stderr)

    if args.strict_continuity and not result.continuity_ok:
        print("\n❌ 连续性检查未通过(--strict-continuity)", file=sys.stderr)
        return 3

    await _output_book(result, args, engine)
    return 0


def cmd_fetch(args) -> int:
    return asyncio.run(_cmd_fetch_async(args))


# ---------- 增量更新 ----------
async def _cmd_update_async(args) -> int:
    """增量更新：只抓新章节，重新生成输出文件。"""
    from .continuity import check_continuity, format_report, is_all_ok

    args = _merge_cli_with_config(args)

    if args.site:
        probe_engine = ScrapeEngine(
            get_adapter(args.site), fetcher=_mk_fetcher(args), own_fetcher=True,
        )
        try:
            book_id = await _resolve_book_id(probe_engine, args)
        finally:
            await probe_engine.close()
        if not book_id:
            return 2
        adapter_name = args.site
    else:
        book_id, adapter_name = await _resolve_book_id_multi(args)
        if not book_id or not adapter_name:
            return 2

    adapter = get_adapter(adapter_name)
    cache = BookCache(
        getattr(args, "cache_dir", ".cache"),
        site=adapter.name, book_id=book_id,
    )
    if not cache.dir.exists():
        print("⚠️  没有缓存，请先用 fetch 初次抓取", file=sys.stderr)
        return 2

    old_refs = cache.load_refs()
    old_count = len(old_refs)
    print(f"📚 已有 {old_count} 章缓存", file=sys.stderr)

    # 重新抓取目录（新的章节列表）
    engine = ScrapeEngine(adapter, fetcher=_mk_fetcher(args, adapter=adapter), cache=cache, own_fetcher=True)
    try:
        meta = await engine.fetch_book_meta_async(book_id)
    finally:
        await engine.close()

    new_count = len(meta.chapters)
    added = new_count - old_count
    if added <= 0:
        print("✅ 没有新章节", file=sys.stderr)
        return 0

    print(f"🆕 发现 {added} 章新增", file=sys.stderr)

    # 只抓新章
    from .ordering import annotate_chapters, sort_chapters, filter_by_sections
    annotated = annotate_chapters(meta.chapters)
    ordered = sort_chapters(annotated, mode=adapter.chapter_sort_mode)
    new_refs = filter_by_sections(ordered, include=DEFAULT_INCLUDE_SECTIONS)

    # 跳过已缓存的章节
    from .models import ChapterRef
    refs_to_fetch: list[ChapterRef] = []
    old_set = {(r.source_id, r.url) for r in old_refs}
    for r in new_refs:
        key = (r.source_id, r.url)
        if key not in old_set:
            refs_to_fetch.append(r)

    if not refs_to_fetch:
        print("✅ 新章节已在缓存中（无需抓取）", file=sys.stderr)
        return 0

    engine2 = ScrapeEngine(
        adapter, fetcher=_mk_fetcher(args, adapter=adapter),
        cache=cache, own_fetcher=True,
    )
    total = len(refs_to_fetch)
    chapters: list = []

    try:
        from tqdm import tqdm
        for ref in tqdm(refs_to_fetch, desc="更新进度", unit="章", file=sys.stderr):
            ch = await engine2.fetch_chapter_async(ref, use_cache=True)
            chapters.append(ch)
    except ImportError:
        for i, ref in enumerate(refs_to_fetch, 1):
            print(f"  [{i:>5}/{total}] {ref.title}", file=sys.stderr)
            ch = await engine2.fetch_chapter_async(ref, use_cache=True)
            chapters.append(ch)
    finally:
        await engine2.close()

    print(f"✅ 更新完成，新增 {len(chapters)} 章", file=sys.stderr)

    # 合并所有章节并重新输出
    all_chapters = []
    for ref in old_refs:
        cached = cache.load_chapter(ref)
        if cached:
            all_chapters.append(cached)
    for ch_new in chapters:
        all_chapters.append(ch_new)

    # 重新排序
    all_chapters.sort(key=lambda c: c.index)

    # 重新生成输出
    from .engine import ScrapeResult
    from .models import Book

    combined_book = Book(
        site=adapter.name, book_id=book_id,
        title=meta.title, author=meta.author,
        description=meta.description, cover_url=meta.cover_url,
        source_url=meta.source_url, chapters=all_chapters,
    )
    # 尝试加载已缓存的封面
    cached_cover = cache.load_cover()
    if cached_cover:
        combined_book.cover_bytes, combined_book.cover_mime = cached_cover

    # 创建简单结果对象
    result = ScrapeResult.__new__(ScrapeResult)
    result.book = combined_book
    result.dropped = []
    result.continuity_reports = {}
    result.failed_refs = []

    await _output_book(result, args, engine2)
    return 0


def cmd_update(args) -> int:
    return asyncio.run(_cmd_update_async(args))


# ---------- 列表站点 ----------
def cmd_list_sources(args) -> int:
    adapters = list_adapters()
    print(f"可用源 ({len(adapters)}):")
    for name in adapters:
        adapter = get_adapter(name)
        base = adapter.base_url
        notes = getattr(adapter.crawler_config, "notes", "") or ""
        short_note = f" — {notes}" if notes else ""
        print(f"  {name:15s} {base}{short_note}")
    return 0


# ---------- cache / check / verify ----------
def cmd_cache_info(args) -> int:
    async def go():
        engine = ScrapeEngine(
            get_adapter(args.site), fetcher=_mk_fetcher(args), own_fetcher=True,
        )
        try:
            return await _resolve_book_id(engine, args)
        finally:
            await engine.close()
    book_id = asyncio.run(go())
    if not book_id:
        return 2
    cache = BookCache(args.cache_dir, site=args.site, book_id=book_id)
    print(f"cache dir: {cache.dir}")
    print(f"chapters cached: {cache.cached_chapter_count()}")
    meta = cache.load_meta()
    if meta:
        for k in ("title", "author", "total_chapters_in_toc", "chapters_after_filter",
                  "dropped_by_content_filter"):
            if k in meta:
                print(f"  {k}: {meta[k]}")
    return 0


def cmd_cache_clear(args) -> int:
    async def go():
        engine = ScrapeEngine(
            get_adapter(args.site), fetcher=_mk_fetcher(args), own_fetcher=True,
        )
        try:
            return await _resolve_book_id(engine, args)
        finally:
            await engine.close()
    book_id = asyncio.run(go())
    if not book_id:
        return 2
    cache = BookCache(args.cache_dir, site=args.site, book_id=book_id)
    cache.clear()
    print(f"cleared {cache.dir}")
    return 0


async def _cmd_check_async(args) -> int:
    from .cache import refs_from_cache
    from .continuity import check_continuity, format_report, is_all_ok

    if args.dir:
        cache_dir = Path(args.dir)
        if not cache_dir.is_dir():
            print(f"目录不存在: {cache_dir}", file=sys.stderr)
            return 2
        parts = cache_dir.parts
        site = parts[-2] if len(parts) >= 2 else args.site
        book_id = parts[-1]
        refs = refs_from_cache(cache_dir.parent.parent, site=site, book_id=book_id)
    else:
        if args.book_id:
            book_id = args.book_id
            site = args.site
        elif args.title:
            engine = ScrapeEngine(
                get_adapter(args.site), fetcher=_mk_fetcher(args), own_fetcher=True,
            )
            try:
                book_id = await _resolve_book_id(engine, args)
            finally:
                await engine.close()
            site = args.site
            if not book_id:
                return 2
        else:
            print("必须指定 --book-id、--title 或 --dir", file=sys.stderr)
            return 2

        cache = BookCache(args.cache_dir, site=site, book_id=book_id)
        refs = cache.load_refs()

    if not refs:
        print("(无章节数据：缓存为空或 meta.json 缺少章节引用)", file=sys.stderr)
        return 2

    reports = check_continuity(refs)
    ok = is_all_ok(reports)

    if args.dir:
        print(f"cache dir : {args.dir}")
    else:
        cache = BookCache(args.cache_dir, site=site, book_id=book_id)
        meta = cache.load_meta() or {}
        print(f"title    : {meta.get('title', '(unknown)')}")
        print(f"author   : {meta.get('author', '(unknown)')}")
        print(f"site     : {site} / {book_id}")
        print(f"chapters : {len(refs)} (after filter)")
    print()
    print(format_report(reports, verbose=args.verbose > 0))

    if ok:
        print("\n✅ 连续性检查通过")
        return 0
    else:
        print("\n❌ 连续性检查未通过")
        return 3


def cmd_check(args) -> int:
    return asyncio.run(_cmd_check_async(args))


async def _cmd_verify_async(args) -> int:
    from .cache import BookCache

    if args.dir:
        cache_dir = Path(args.dir)
        if not cache_dir.is_dir():
            print(f"目录不存在: {cache_dir}", file=sys.stderr)
            return 2
        parts = cache_dir.parts
        site = parts[-2] if len(parts) >= 2 else args.site
        book_id = parts[-1]
        cache = BookCache(cache_dir.parent.parent, site=site, book_id=book_id)
    else:
        if args.book_id:
            book_id = args.book_id
            site = args.site
        elif args.title:
            engine = ScrapeEngine(
                get_adapter(args.site), fetcher=_mk_fetcher(args), own_fetcher=True,
            )
            try:
                book_id = await _resolve_book_id(engine, args)
            finally:
                await engine.close()
            site = args.site
            if not book_id:
                return 2
        else:
            print("必须指定 --book-id、--title 或 --dir", file=sys.stderr)
            return 2
        cache = BookCache(args.cache_dir, site=site, book_id=book_id)

    refs = cache.load_refs()
    if not refs:
        print("(无章节数据)", file=sys.stderr)
        return 2

    meta = cache.load_meta() or {}
    print(f"title    : {meta.get('title', '(unknown)')}")
    print(f"author   : {meta.get('author', '(unknown)')}")
    print(f"site     : {cache.site} / {cache.book_id}")
    print(f"chapters : {len(refs)} (after filter)")
    print()

    ok_count = 0
    changed: list = []
    empty: list = []
    missing: list = []
    no_hash: list = []

    for ref in refs:
        ch = cache.load_chapter(ref)
        if ch is None:
            missing.append((ref.source_id or 0, ref.title))
            continue
        if not ch.paragraphs:
            empty.append((ref.source_id or 0, ref.title))
            continue
        ok, reason = cache.verify_chapter(ref, ch)
        if reason == "no_hash":
            no_hash.append((ref.source_id or 0, ref.title))
        elif ok:
            ok_count += 1
        else:
            changed.append((ref.source_id or 0, ref.title, reason))

    total = len(refs)
    print(f"✅ 验证通过: {ok_count}/{total}")
    if no_hash:
        preview = ", ".join(t for _, t in no_hash[:5])
        more = f" (+{len(no_hash)-5})" if len(no_hash) > 5 else ""
        print(f"⚠️  无哈希(旧缓存): {len(no_hash)} [{preview}{more}]")
    if changed:
        preview = ", ".join(t for _, t, _ in changed[:5])
        more = f" (+{len(changed)-5})" if len(changed) > 5 else ""
        print(f"❌ 内容已变化: {len(changed)} [{preview}{more}]")
    if empty:
        preview = ", ".join(t for _, t in empty[:5])
        more = f" (+{len(empty)-5})" if len(empty) > 5 else ""
        print(f"⚠️  正文为空: {len(empty)} [{preview}{more}]")
    if missing:
        preview = ", ".join(t for _, t in missing[:5])
        more = f" (+{len(missing)-5})" if len(missing) > 5 else ""
        print(f"❌ 缓存缺失: {len(missing)} [{preview}{more}]")

    all_ok = not changed and not empty and not missing
    if all_ok:
        print("\n✅ 内容完整性检查通过")
        return 0
    else:
        print("\n❌ 内容完整性检查未通过")
        return 3


def cmd_verify(args) -> int:
    return asyncio.run(_cmd_verify_async(args))


# ---------- parser ----------
def _add_common_net_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--timeout", type=float, default=None, help="请求超时秒数（默认取站点配置）")
    p.add_argument("--retries", type=int, default=None, help="每个请求的最大重试次数（默认取站点配置）")
    p.add_argument("--delay", type=float, default=None, help="两次请求间的最小间隔(全局,秒)（默认取站点配置）")
    p.add_argument("--workers", type=int, default=None, help="并发抓取上限（默认取站点配置）")


def _add_book_selector(p: argparse.ArgumentParser) -> None:
    p.add_argument("--book-id", help="站点内部 book id")
    p.add_argument("--title", help="按书名自动搜索并取匹配度最高的一本")
    p.add_argument("--author", help="配合 --title 时精确匹配作者")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser("ebook_scraper", description="抓取网络小说并生成 EPUB/TXT")
    p.add_argument("--site", default="", choices=list_adapters() if list_adapters() else None,
                   help="指定源（默认多源搜索）")
    p.add_argument("-v", "--verbose", action="count", default=0)

    sub = p.add_subparsers(dest="cmd", required=True)

    # search
    ps = sub.add_parser("search", help="按关键词搜索小说")
    ps.add_argument("keyword")
    _add_common_net_args(ps)
    ps.set_defaults(func=cmd_search)

    # fetch
    pf = sub.add_parser("fetch", help="抓取一本小说并生成 EPUB/TXT")
    _add_book_selector(pf)
    _add_common_net_args(pf)
    pf.add_argument("--source", help="多源抓取时指定源（跳过交互选择）")
    pf.add_argument("--limit", type=int, default=None, help="只抓前 N 章")
    pf.add_argument("--no-cover", action="store_true")
    pf.add_argument("-o", "--output", help="输出文件路径")
    pf.add_argument("--format", choices=["epub", "txt"], default=None,
                    help="输出格式（默认 epub）")
    pf.add_argument("--cache-dir", default=None, help="缓存目录（默认 .cache）")
    pf.add_argument("--no-cache", action="store_true", help="禁用缓存")
    pf.add_argument("--fresh", action="store_true", help="忽略并清空现有缓存重抓")
    pf.add_argument("--include-announcements", action="store_true",
                    help="不按 section 过滤 announcement")
    pf.add_argument("--original-titles", action="store_true",
                    help="保留网站原始章节标题")
    pf.add_argument("--no-content-filter", action="store_true",
                    help="关闭基于正文的内容级过滤")
    pf.add_argument("--strict-continuity", action="store_true",
                    help="连续性检查未通过时以非零退出码退出")
    pf.set_defaults(func=cmd_fetch)

    # update
    pu = sub.add_parser("update", help="增量更新：只抓新增章节")
    _add_book_selector(pu)
    _add_common_net_args(pu)
    pu.add_argument("--source", help="指定源（默认多源搜索）")
    pu.add_argument("-o", "--output", help="输出文件路径")
    pu.add_argument("--format", choices=["epub", "txt"], default=None,
                    help="输出格式（默认 epub）")
    pu.add_argument("--cache-dir", default=None, help="缓存目录（默认 .cache）")
    pu.add_argument("--no-cache", action="store_true", help="禁用缓存")
    pu.set_defaults(func=cmd_update)

    # list-sources
    pl = sub.add_parser("list-sources", help="列出所有可用抓取源")
    pl.set_defaults(func=cmd_list_sources)

    # cache
    pc = sub.add_parser("cache-info", help="查看缓存状态")
    _add_book_selector(pc)
    _add_common_net_args(pc)
    pc.add_argument("--cache-dir", default=".cache")
    pc.set_defaults(func=cmd_cache_info)

    pcc = sub.add_parser("cache-clear", help="清空缓存")
    _add_book_selector(pcc)
    _add_common_net_args(pcc)
    pcc.add_argument("--cache-dir", default=".cache")
    pcc.set_defaults(func=cmd_cache_clear)

    pch = sub.add_parser("check", help="检查章节连续性")
    _add_book_selector(pch)
    pch.add_argument("--cache-dir", default=".cache")
    pch.add_argument("--dir", help="直接指定缓存目录")
    pch.set_defaults(func=cmd_check)

    pv = sub.add_parser("verify", help="验证章节内容完整性")
    _add_book_selector(pv)
    pv.add_argument("--cache-dir", default=".cache")
    pv.add_argument("--dir", help="直接指定缓存目录")
    pv.set_defaults(func=cmd_verify)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    level = logging.WARNING - args.verbose * 10
    logging.basicConfig(
        level=max(level, logging.DEBUG),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
