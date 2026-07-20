"""biquge.com.cn (笔趣阁官方) 适配器。

站点分析（2026-07 快照）：

- 搜索：POST https://www.biquge.com.cn/search.php  form: keyword=<关键词>
  结果页：ul > li: span.s2 > a[href=/book/{id}/] 书名, span.s4 作者
- 书页：GET /book/{id}/
    <meta property="og:novel:..."> 元信息
    <div id="list"> 下 <dd><a href="/book/{id}/{chapterId}.html">章节</a></dd>
    分页：/book/{id}/_2/、/_3/
- 章节页：GET /book/{id}/{chapterId}.html
    正文：<div id="content"><p>段落</p>...</div>
    注意章节 URL 可能包含字母：/book/{id}/123abc.html
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter

# /book/12345/ 或 /book/12345/index.html
# 章节 URL 可能含字母：/book/12345/abc123.html 或 /book/12345/123.html
_RE_BOOK_PATH = re.compile(r"^/book/(\d+)/")
_RE_CHAPTER_HREF = re.compile(r"^/book/(\d+)/([^/]+)\.html$")


class BiqugeAdapter(SiteAdapter):
    name = "biquge"
    base_url = "https://www.biquge.com.cn"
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
        max_retries=3,
        backoff=0.5,
        backoff_cap=5.0,
        notes="biquge.com.cn 速度稳定，8 并发 + 0.2s 延迟",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="POST",
            url=urljoin(self.base_url, "/search.php"),
            data={"keyword": keyword},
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
            m = _RE_CHAPTER_HREF.match(href)
            if not m or m.group(1) != book_id:
                continue
            title = a.get_text(strip=True)
            if not title:
                continue
            title = re.sub(r"^\s*\d+\s*[\.、]\s*", "", title)
            # URL 中的章节标识（可能是纯数字或混合字符）
            chap_id_str = m.group(2)
            source_id = self._parse_source_id(chap_id_str)
            chapters.append(ChapterRef(
                index=len(chapters), title=title,
                url=urljoin(self.base_url, href), source_id=source_id,
            ))
        return chapters

    def _parse_source_id(self, chap_id_str: str) -> Optional[int]:
        """biquge 的章节 URL 可能是纯数字或带字母混合。纯数字才用做排序 key。"""
        try:
            return int(chap_id_str)
        except ValueError:
            return None

    def _extract_extra_toc_urls(self, soup: BeautifulSoup, current_url: str) -> list[str]:
        """检测目录分页：/book/{id}/_2/、/_3/ 等。"""
        # 检测页码选择器
        select = soup.select_one("select[name=\"pageselect\"]")
        if not select:
            return []
        current_path = urlparse(current_url).path
        urls: list[str] = []
        for opt in select.select("option"):
            val = (opt.get("value") or "").strip()
            if val and val != current_path:
                urls.append(urljoin(self.base_url, val))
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


__all__ = ["BiqugeAdapter"]
