"""uukanshu.net (UU看书) 适配器。

站点分析（2026-07 快照）：

- 搜索：GET /search.aspx?k=<GBK 关键词>
- 书页：/book/{id}/
  元信息在 dl.jieshao 内：
    dt.jieshao-img img → 封面
    dd.jieshao_content h1 > a → 书名
    dd.jieshao_content h2 > a → 作者
    dd.jieshao_content h3 → 简介
  目录：ul#chapterList，li 包含 a（从最新到最旧，需反转）
    li.volume → 分卷信息
- 章节页：/book/{id}/{chapId}.html
  正文：div#contentbox，GBK 编码
- 注意：www 站用 GBK，tw 站用 UTF-8
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter


class UukanshuAdapter(SiteAdapter):
    name = "uukanshu"
    base_url = "https://www.uukanshu.net"
    default_encoding = "gbk"
    chapter_sort_mode = "source_id"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.uukanshu.net/",
    }
    crawler_config = CrawlerConfig(
        concurrency=4,
        inter_request_delay=0.3,
        requests_per_second=3,
        bad_css=["script", "ins", "div.ad"],
        max_retries=3,
        backoff=0.8,
        backoff_cap=8.0,
        encoding_override="gbk",
        notes="UU看书 GBK 编码，目录量大，用 html.parser 代替 lxml 避免崩溃",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="GET",
            url=urljoin(self.base_url, "/search.aspx"),
            params={"k": keyword},
            encoding="gbk",
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        soup = BeautifulSoup(html, "html.parser")
        hits: list[SearchHit] = []
        # uukanshu 搜索结果比较简单，通常在列表里
        # 尝试匹配常见结果格式
        for a in soup.select("a[href*='/book/']"):
            href = (a.get("href") or "").strip()
            if not re.match(r"^/book/\d+/?$", href):
                continue
            title = a.get_text(strip=True)
            if not title or len(title) < 2:
                continue
            # 去重
            if any(h.book_id == href for h in hits):
                continue
            hits.append(SearchHit(
                book_id=href,
                title=title,
                url=urljoin(self.base_url, href),
                source=self.name,
            ))
        return hits

    # ---------- 书页 ----------
    def build_book_url(self, book_id: str) -> str:
        if book_id.startswith("http"):
            return book_id
        if book_id.startswith("/"):
            return urljoin(self.base_url, book_id)
        return urljoin(self.base_url, f"/book/{book_id}/")

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "html.parser")
        info = soup.select_one("dl.jieshao")
        meta = info.select_one("dd.jieshao_content") if info else None

        # 封面
        cover_url = ""
        if info:
            img = info.select_one("dt.jieshao-img img")
            if img:
                src = (img.get("src") or "").strip()
                if src:
                    cover_url = urljoin(self.base_url, src)

        # 标题
        title = ""
        author = ""
        description = ""
        if meta:
            h1 = meta.select_one("h1 > a")
            if h1:
                title = h1.get_text(strip=True)
            h2 = meta.select_one("h2 > a")
            if h2:
                author = h2.get_text(strip=True)
            h3 = meta.select_one("h3")
            if h3:
                desc_p = h3.select_one("p")
                if desc_p:
                    description = desc_p.get_text(" ", strip=True)
                else:
                    description = h3.get_text(" ", strip=True)

        # 提取 book_id
        m = re.search(r"/book/(\d+)", current_url)
        book_id = m.group(1) if m else ""

        # 章节列表（uukanshu 的目录在书页底部，ul#chapterList）
        chapters: list[ChapterRef] = []
        for item in soup.select("ul#chapterList li"):
            a = item.select_one("a")
            if not a:
                continue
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
        # uukanshu 目录最新在前，反转
        chapters.reverse()

        return BookMeta(
            book_id=book_id,
            title=title, author=author,
            description=description, cover_url=cover_url,
            source_url=current_url, chapters=chapters,
        )

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "html.parser")
        content = soup.select_one("div#contentbox")
        paragraphs: list[str] = []
        if content:
            raw = content.get_text("\n", strip=True)
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    paragraphs.append(line)
        return ChapterPageResult(paragraphs=paragraphs, next_page_url=None)


__all__ = ["UukanshuAdapter"]
