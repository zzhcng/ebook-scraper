"""biqu5200.net (笔趣阁镜像) 适配器。

站点分析（2026-07 快照）：

- 搜索：GET https://www.biqu5200.net/search.html?keyword=<编码>
  结果页：ul > li: span.s2 > a[href=/book/{id}/] 书名, span.s4 作者
- 书页：GET /book/{id}/
    <meta property="og:novel:..."> 元信息
    <div id="list"> 下的 <dd><a href="/book/{id}/{chapterId}.html">章节</a></dd>
    分页：/book/{id}/index_{N}.html
- 章节页：GET /book/{id}/{chapterId}.html
    正文：<div id="content"><p>段落</p>...</div>
    分页：很少分页，若有则 <a id="next_url" href="...">
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter

_RE_CHAPTER_PATH = re.compile(r"^/book/(\d+)/(\d+)(?:_(\d+))?\.html$")


class Biqu5200Adapter(SiteAdapter):
    name = "biqu5200"
    base_url = "https://www.biqu5200.net"
    default_encoding = "utf-8"
    chapter_sort_mode = "source_id"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    crawler_config = CrawlerConfig(
        concurrency=8,
        inter_request_delay=0.2,
        requests_per_second=None,
        bad_css=[],
        max_retries=3,
        backoff=0.5,
        backoff_cap=5.0,
        notes="biqu5200 速度一般，8 并发 + 0.2s 延迟稳妥",
    )

    # ---------- 搜索 ----------
    def _encode_keyword(self, keyword: str) -> str:
        """biqu5200 搜索要求 UTF-8 URL 编码。"""
        from urllib.parse import quote
        return quote(keyword, safe="")

    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="GET",
            url=urljoin(self.base_url, "/search.html"),
            params={"keyword": keyword},
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        soup = BeautifulSoup(html, "lxml")
        hits: list[SearchHit] = []
        for li in soup.select("ul li"):
            title_a = li.select_one("span.s2 a")
            if not title_a:
                continue
            href = (title_a.get("href") or "").strip()
            m = re.search(r"/book/(\d+)/?$", href)
            if not m:
                continue
            book_id = m.group(1)
            title = title_a.get_text(strip=True)
            author = (li.select_one("span.s4") or Tag).get_text(strip=True)
            latest = (li.select_one("span.s3 a") or Tag).get_text(strip=True)
            hits.append(SearchHit(
                book_id=book_id, title=title, author=author,
                url=urljoin(self.base_url, href),
                latest_chapter=latest, source=self.name,
            ))
        return hits

    # ---------- 书页 ----------
    def build_book_url(self, book_id: str) -> str:
        return urljoin(self.base_url, f"/book/{book_id}/")

    def _extract_meta(self, soup: BeautifulSoup) -> dict:
        meta: dict[str, str] = {}
        for tag in soup.find_all("meta"):
            prop = tag.get("property") or tag.get("name")
            if not prop:
                continue
            content = (tag.get("content") or "").strip()
            if prop.startswith("og:novel:"):
                meta[prop[len("og:novel:"):]] = content
            elif prop == "og:image":
                meta["og_image"] = content
        return meta

    def _extract_chapters(self, soup: BeautifulSoup, book_id: str) -> list[ChapterRef]:
        chapters: list[ChapterRef] = []
        list_div = soup.select_one("div#list")
        if not list_div:
            return chapters
        for a in list_div.select("dd a[href]"):
            href = (a.get("href") or "").strip()
            m = _RE_CHAPTER_PATH.match(href)
            if not m or m.group(1) != book_id:
                continue
            title = a.get_text(strip=True)
            if not title:
                continue
            title = re.sub(r"^\s*\d+\s*[\.、]\s*", "", title)
            try:
                source_id = int(m.group(2))
            except (TypeError, ValueError):
                source_id = None
            chapters.append(ChapterRef(
                index=len(chapters), title=title,
                url=urljoin(self.base_url, href), source_id=source_id,
            ))
        return chapters

    def _extract_extra_toc_urls(self, soup: BeautifulSoup, current_url: str) -> list[str]:
        urls: list[str] = []
        pagination = soup.select_one("div#pagelink")
        if not pagination:
            return urls
        for a in pagination.select("a[href]"):
            href = (a.get("href") or "").strip()
            if href and href != urlparse(current_url).path:
                urls.append(urljoin(self.base_url, href))
        return urls

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "lxml")
        meta = self._extract_meta(soup)
        m = re.search(r"/book/(\d+)/", current_url)
        book_id = m.group(1) if m else ""
        title = meta.get("book_name") or ""
        author = meta.get("author", "")
        description = meta.get("og_description", "")
        cover_url = meta.get("og_image", "")
        chapters = self._extract_chapters(soup, book_id) if book_id else []
        extra = self._extract_extra_toc_urls(soup, current_url)
        return BookMeta(
            book_id=book_id, title=title, author=author,
            description=description.strip(), cover_url=cover_url,
            source_url=current_url, chapters=chapters, extra_toc_urls=extra,
        )

    def parse_extra_toc_page(self, html: str, current_url: str) -> list[ChapterRef]:
        m = re.search(r"/book/(\d+)/", current_url)
        book_id = m.group(1) if m else ""
        if not book_id:
            return []
        return self._extract_chapters(BeautifulSoup(html, "lxml"), book_id)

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
        if paragraphs:
            first = paragraphs[0]
            if re.match(r"^\s*第.{1,30}?[章回节]", first):
                paragraphs = paragraphs[1:]
        return ChapterPageResult(paragraphs=paragraphs, next_page_url=None)


__all__ = ["Biqu5200Adapter"]
