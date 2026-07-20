"""22biqu.com (笔趣阁) 适配器。

站点分析（2026-07 快照）：

- 搜索：POST https://www.22biqu.com/ss/  form field: searchkey=<UTF-8 关键词>
  结果页里每个 hit 在 ``ul.txt-list-row5 > li``：
    span.s2 > a[href=/biqu{ID}/] → 书 id + 书名
    span.s3 > a → 最新章节
    span.s4 → 作者
- 书页：GET /biqu{ID}/
    <meta property="og:novel:...">      标题/作者/描述/封面
    "《书名》正文" 之后 <ul class="section-list fix"> 下的 <li><a> 就是章节列表
    页面右上有 <select id="indexselect">，如果书太长会分成 /biqu{ID}/、/biqu{ID}/2/ …
- 章节页：GET /biqu{ID}/{chapterId}.html
    正文：<div class="content" id="content">，<p> 段落
    分页：<a id="next_url" href="_2.html">，最后一页的 next_url 会指向下一章
          （去掉 _N 后缀即可判断章内 vs 跨章）
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter

# /biqu100/ 或 /biqu100/2/ 都算书页；/biqu100/10849559.html 是章节
_RE_BOOK_PATH = re.compile(r"^/biqu(\d+)/?(?:\d+/?)?$")
_RE_CHAPTER_PATH = re.compile(r"^/biqu(\d+)/(\d+)(?:_(\d+))?\.html$")


class Biqu22Adapter(SiteAdapter):
    name = "biqu22"
    base_url = "https://www.22biqu.com"
    default_encoding = "utf-8"
    # 22biqu 的 chapId 是数据库自增，和章节顺序基本一致；
    # 标题作者偶尔有笔误，故以 chapId（source_id）为主排序依据。
    chapter_sort_mode = "source_id"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    crawler_config = CrawlerConfig(
        concurrency=16,
        inter_request_delay=0.0,
        requests_per_second=None,
        max_retries=3,
        backoff=0.4,
        backoff_cap=5.0,
        rotate_user_agent=False,
        connector_ttl_dns_cache=10.0,
        notes="22biqu 对爬虫较宽容，可高并发、低延迟；如遇 429 可临时降为 8 并发并加 0.2s delay",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="POST",
            url=urljoin(self.base_url, "/ss/"),
            data={"searchkey": keyword},
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        soup = BeautifulSoup(html, "lxml")
        hits: list[SearchHit] = []
        # 结果条目在 ul.txt-list-row5 > li 中
        list_root = soup.select_one("ul.txt-list-row5") or soup
        for li in list_root.select("li"):
            title_a = li.select_one("span.s2 a")
            if not title_a:
                continue
            href = title_a.get("href", "").strip()
            m = re.match(r"^/(biqu\d+)/?$", href)
            if not m:
                continue
            book_id = m.group(1)
            title = title_a.get_text(strip=True)

            author_span = li.select_one("span.s4")
            author = author_span.get_text(strip=True) if author_span else ""

            latest_a = li.select_one("span.s3 a")
            latest = latest_a.get_text(strip=True) if latest_a else ""

            hits.append(
                SearchHit(
                    book_id=book_id,
                    title=title,
                    author=author,
                    url=urljoin(self.base_url, href),
                    latest_chapter=latest,
                    source=self.name,
                )
            )
        return hits

    # ---------- 书页 ----------
    def build_book_url(self, book_id: str) -> str:
        book_id = book_id.strip().lower()
        if not book_id.startswith("biqu"):
            # 允许纯数字，自动补 biqu 前缀
            if book_id.isdigit():
                book_id = f"biqu{book_id}"
            else:
                raise ValueError(f"Unsupported book_id: {book_id!r}")
        return urljoin(self.base_url, f"/{book_id}/")

    def _extract_meta(self, soup: BeautifulSoup) -> dict:
        meta: dict[str, str] = {}
        for tag in soup.find_all("meta"):
            prop = tag.get("property") or tag.get("name")
            if not prop:
                continue
            content = tag.get("content") or ""
            if prop.startswith("og:novel:"):
                meta[prop[len("og:novel:"):]] = content
            elif prop == "og:description":
                meta["og_description"] = content
            elif prop == "og:image":
                meta["og_image"] = content
            elif prop == "description":
                meta.setdefault("description_meta", content)
        return meta

    def _extract_chapters_from_section(self, soup: BeautifulSoup, book_id: str) -> list[ChapterRef]:
        """从书页/目录分页里抽章节列表（走"正文"区块）。"""
        # 找 "《XXX》正文" 那个 h2，紧邻的 section-list 才是完整正文列表；
        # 首页的 "最新章节" section-list 只是重复的最新几章，跳过。
        section_ul: Optional[Tag] = None
        for h2 in soup.select("h2.layout-tit"):
            text = h2.get_text(" ", strip=True)
            if "正文" in text:
                # 兄弟节点里找 ul.section-list
                sibling = h2.find_next(
                    lambda t: isinstance(t, Tag)
                    and t.name == "ul"
                    and "section-list" in (t.get("class") or [])
                )
                if sibling:
                    section_ul = sibling
                    break

        # 兜底：只有一个 section-list（目录分页的 /biqu{ID}/2/ 就没有 "正文" 标题）
        if section_ul is None:
            uls = soup.select("ul.section-list")
            if len(uls) == 1:
                section_ul = uls[0]
            elif len(uls) >= 2:
                # 多个时假设第二个是完整目录（首个是"最新章节"）
                section_ul = uls[-1]

        chapters: list[ChapterRef] = []
        if section_ul is None:
            return chapters

        for i, a in enumerate(section_ul.select("li > a[href]")):
            href = a.get("href", "").strip()
            m = _RE_CHAPTER_PATH.match(href)
            if not m or m.group(1) != book_id[len("biqu"):]:
                continue
            title = a.get_text(strip=True)
            if not title:
                continue
            # 22biqu 会在标题前加序号 "196."，剥掉更干净
            title = re.sub(r"^\s*\d+\s*[\.、]\s*", "", title)
            try:
                source_id = int(m.group(2))
            except (TypeError, ValueError):
                source_id = None
            chapters.append(
                ChapterRef(
                    index=len(chapters),
                    title=title,
                    url=urljoin(self.base_url, href),
                    source_id=source_id,
                )
            )
        return chapters

    def _extract_extra_toc_urls(self, soup: BeautifulSoup, current_url: str) -> list[str]:
        """如果书太长有分页目录，把剩余分页 URL 都收集出来。"""
        select = soup.select_one("select#indexselect")
        if not select:
            return []
        current_path = urlparse(current_url).path
        urls: list[str] = []
        for opt in select.select("option"):
            val = (opt.get("value") or "").strip()
            if not val or val == current_path:
                continue
            urls.append(urljoin(self.base_url, val))
        return urls

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "lxml")
        meta = self._extract_meta(soup)

        # book_id
        m = re.search(r"/biqu(\d+)/", current_url)
        book_id = f"biqu{m.group(1)}" if m else ""
        if not book_id:
            og_url = meta.get("url") or meta.get("read_url") or ""
            m2 = re.search(r"/biqu(\d+)/", og_url)
            if m2:
                book_id = f"biqu{m2.group(1)}"

        title = meta.get("book_name") or (
            (soup.select_one("h1") or soup.new_tag("h1")).get_text(strip=True)
        )
        author = meta.get("author", "")
        # 简介：优先 og:description（完整内容），其次 div.detail-box，再其次 <meta name=description>
        description = meta.get("og_description", "")
        if not description:
            detail = soup.select_one("div.detail-box")
            if detail:
                description = detail.get_text(" ", strip=True)
        if not description:
            description = meta.get("description_meta", "")

        # 封面：优先 og:image，其次页面上第一个 img.22biqu.com 图片
        cover_url = meta.get("og_image", "")
        if not cover_url:
            img = soup.find(
                "img",
                src=re.compile(r"^https?://img\.22biqu\.com/"),
            )
            if img:
                cover_url = img["src"]

        chapters = self._extract_chapters_from_section(soup, book_id) if book_id else []
        extra = self._extract_extra_toc_urls(soup, current_url)

        return BookMeta(
            book_id=book_id,
            title=title,
            author=author,
            description=description.strip(),
            cover_url=cover_url,
            source_url=current_url,
            chapters=chapters,
            extra_toc_urls=extra,
        )

    def parse_extra_toc_page(self, html: str, current_url: str) -> list[ChapterRef]:
        soup = BeautifulSoup(html, "lxml")
        m = re.search(r"/biqu(\d+)/", current_url)
        book_id = f"biqu{m.group(1)}" if m else ""
        if not book_id:
            return []
        return self._extract_chapters_from_section(soup, book_id)

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "lxml")
        content = soup.select_one("div#content")
        paragraphs: list[str] = []
        if content:
            for p in content.find_all("p"):
                txt = p.get_text("\n", strip=True)
                if txt:
                    paragraphs.append(txt)
            if not paragraphs:
                # 兜底：某些页面用 <br> 分行
                raw = content.get_text("\n", strip=True)
                for line in raw.splitlines():
                    line = line.strip()
                    if line:
                        paragraphs.append(line)

        next_page = None
        next_a = soup.select_one("a#next_url")
        if next_a:
            href = next_a.get("href", "").strip()
            if href:
                full = urljoin(current_url, href)
                # 判定"章内分页"：URL 形如 /biqu{ID}/{chapId}_{N}.html
                # 判定"下一章"：URL 形如 /biqu{ID}/{otherChapId}.html
                # 只有前者算章内下一页
                m_cur = _RE_CHAPTER_PATH.match(urlparse(current_url).path)
                m_next = _RE_CHAPTER_PATH.match(urlparse(full).path)
                if m_cur and m_next:
                    same_chapter = (
                        m_cur.group(1) == m_next.group(1)
                        and m_cur.group(2) == m_next.group(2)
                        and m_next.group(3) is not None
                    )
                    if same_chapter:
                        next_page = full

        # 去掉章节页正文里的"广告尾巴"——一些站点会在第一段塞一句章节名
        # 22biqu 第一段确实是章节标题，我们把它去掉避免和 EPUB h1 重复
        if paragraphs:
            first = paragraphs[0]
            if re.match(r"^\s*(?:番外)?第.{1,30}?[章回节]", first):
                paragraphs = paragraphs[1:]
            elif re.match(r"^\s*\d+\s*[\.、]?\s*第.{1,30}?[章回节]", first):
                paragraphs = paragraphs[1:]

        return ChapterPageResult(paragraphs=paragraphs, next_page_url=next_page)


__all__ = ["Biqu22Adapter"]
