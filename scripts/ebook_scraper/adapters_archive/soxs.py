"""soxs.cc (搜小说) 适配器。

站点分析（2026-07 快照）：

- 书页：/{book_id}/
  标题：.xiaoshuo h1
  作者：.xiaoshuo h6
  封面：.book_cover img
  目录：.novel_list dd a（href 是 /book/{book_id}/{chapId}.html）
- 章节页：/book/{book_id}/{chapId}.html
  标题：.read_title h1
  正文：.content
- 搜索：soxs 没有独立的搜索端点，可以从书页 URL 规则推断；
  适配器仅支持已知 book_id 的抓取。
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter


class SoxsAdapter(SiteAdapter):
    name = "soxs"
    base_url = "https://www.soxs.cc"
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
        concurrency=6,
        inter_request_delay=0.2,
        requests_per_second=5,
        bad_css=[],
        max_retries=3,
        backoff=0.5,
        backoff_cap=5.0,
        notes="soxs.cc 结构简单，6 并发 + 0.2s 延迟",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        """soxs 没有搜索页面；目前不支持搜索。"""
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        # soxs 实际上有个 /search 但响应不可靠，先用 POST 尝试
        return SearchRequest(
            method="GET",
            url=urljoin(self.base_url, "/search.html"),
            params={"keyword": keyword},
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        """soxs 搜索页解析。"""
        soup = BeautifulSoup(html, "lxml")
        hits: list[SearchHit] = []
        for a in soup.select("a"):
            href = (a.get("href") or "").strip()
            # 搜索结果链接通常是 /book/{id}/
            m = re.match(r"^/book/(\d+)/?$", href)
            if not m:
                continue
            title = a.get_text(strip=True)
            if not title:
                continue
            hits.append(SearchHit(
                book_id=m.group(1),
                title=title,
                url=urljoin(self.base_url, href),
                source=self.name,
            ))
        return hits

    # ---------- 书页 ----------
    def build_book_url(self, book_id: str) -> str:
        if book_id.startswith("http"):
            return book_id
        book_id = book_id.strip().lstrip("/")
        # 支持 /book/{id}/ 和纯 {id} 两种格式
        if book_id.startswith("book/"):
            return urljoin(self.base_url, "/" + book_id + "/")
        return urljoin(self.base_url, f"/book/{book_id}/")

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "lxml")

        # 标题
        title = ""
        h1 = soup.select_one(".xiaoshuo h1")
        if h1:
            title = h1.get_text(strip=True)

        # 作者
        author = ""
        h6 = soup.select_one(".xiaoshuo h6")
        if h6:
            author = h6.get_text(strip=True)

        # 封面
        cover_url = ""
        img = soup.select_one(".book_cover img")
        if img:
            src = (img.get("src") or "").strip()
            if src:
                cover_url = urljoin(self.base_url, src)

        # 描述
        description = ""

        # 提取 book_id
        m = re.search(r"/book/(\d+)", current_url)
        book_id = m.group(1) if m else ""

        # 目录
        chapters: list[ChapterRef] = []
        for a in soup.select(".novel_list dd a"):
            href = (a.get("href") or "").strip()
            chap_title = a.get_text(strip=True)
            if not href or not chap_title:
                continue
            m2 = re.search(r"/(\d+)(?:\.html)?$", href)
            source_id = int(m2.group(1)) if m2 else None
            chapters.append(ChapterRef(
                index=len(chapters), title=chap_title,
                url=urljoin(current_url, href), source_id=source_id,
            ))

        return BookMeta(
            book_id=book_id, title=title, author=author,
            description=description, cover_url=cover_url,
            source_url=current_url, chapters=chapters,
        )

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "lxml")
        content = soup.select_one(".content")
        paragraphs: list[str] = []
        if content:
            raw = content.get_text("\n", strip=True)
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    paragraphs.append(line)
        return ChapterPageResult(paragraphs=paragraphs, next_page_url=None)


__all__ = ["SoxsAdapter"]
