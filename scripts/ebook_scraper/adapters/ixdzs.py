"""ixdzs8.tw (爱下电子书) 适配器。

站点分析（2026-07 快照）：

- 搜索：GET /bsearch?q=<关键词>
  结果：main > div.panel > ul.u-list > li.burl 中 h3 a
- 书页：/book/{id}/
  元信息在 div.novel > div.n-text：
    h1 → 书名
    a.bauthor → 作者
    div.n-img > img → 封面
    p#intro → 简介
  目录页面不需要单独解析；章节 URL 按序号规律自动生成：
    /book/{id}/p{1..N}.html
  最后一章 URL 可以从 ul.u-chapter > li:first-child > a 推断总章数
- 章节页：/book/{id}/p{chapNum}.html
  标题：article.page-content h3
  正文：article.page-content section p
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter


class IxdzsAdapter(SiteAdapter):
    name = "ixdzs"
    base_url = "https://ixdzs8.tw"
    default_encoding = "utf-8"
    chapter_sort_mode = "chapter_number"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    crawler_config = CrawlerConfig(
        concurrency=8,
        inter_request_delay=0.1,
        requests_per_second=8,
        bad_css=["p.abg"],
        max_retries=3,
        backoff=0.5,
        backoff_cap=5.0,
        notes="ixdzs 结构规整，8 并发 + 0.1s 延迟",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="GET",
            url=urljoin(self.base_url, "/bsearch"),
            params={"q": keyword},
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        soup = BeautifulSoup(html, "lxml")
        hits: list[SearchHit] = []
        for li in soup.select("main > div.panel > ul.u-list > li.burl"):
            a = li.select_one("h3 a")
            if not a:
                continue
            href = (a.get("href") or "").strip()
            title = a.get_text(strip=True)
            if not href or not title:
                continue
            m = re.search(r"/book/(\d+)", href)
            book_id = m.group(1) if m else href
            hits.append(SearchHit(
                book_id=book_id, title=title,
                url=urljoin(self.base_url, href),
                source=self.name,
            ))
        return hits

    # ---------- 书页 ----------
    def build_book_url(self, book_id: str) -> str:
        if book_id.startswith("http"):
            return book_id
        book_id = book_id.strip().lstrip("/")
        if book_id.startswith("book/"):
            return urljoin(self.base_url, "/" + book_id + "/")
        return urljoin(self.base_url, f"/book/{book_id}/")

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "lxml")
        novel_div = soup.select_one("div.novel")

        # 标题 & 作者
        title = ""
        author = ""
        cover_url = ""
        description = ""

        if novel_div:
            meta_div = novel_div.select_one("div.n-text")
            if meta_div:
                h1 = meta_div.select_one("h1")
                if h1:
                    title = h1.get_text(strip=True)
                author_a = meta_div.select_one("a.bauthor")
                if author_a:
                    author = author_a.get_text(strip=True)

            img = novel_div.select_one("div.n-img > img")
            if img:
                src = (img.get("src") or "").strip()
                if src:
                    cover_url = urljoin(self.base_url, src)

        intro = soup.select_one("p#intro")
        if intro:
            description = intro.get_text(" ", strip=True)

        # 提取 book_id
        m = re.search(r"/book/(\d+)", current_url)
        book_id = m.group(1) if m else ""

        # ixdzs 的章节 URL 是按序号自动生成的：/book/{id}/p{chapNum}.html
        # 从书页第一个章节链接推断总章数
        first_li = soup.select_one("ul.u-chapter > li:first-child > a")
        total_chapters = 0
        if first_li:
            href = (first_li.get("href") or "").strip()
            m2 = re.search(r"/p(\d+)", href)
            if m2:
                total_chapters = int(m2.group(1))

        chapters: list[ChapterRef] = []
        if total_chapters > 0 and book_id:
            for n in range(1, total_chapters + 1):
                chap_url = f"{self.base_url}/book/{book_id}/p{n}.html"
                chapters.append(ChapterRef(
                    index=len(chapters),
                    title=f"第 {n} 章",
                    url=chap_url,
                    source_id=n,
                ))

        return BookMeta(
            book_id=book_id, title=title, author=author,
            description=description, cover_url=cover_url,
            source_url=current_url, chapters=chapters,
        )

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "lxml")
        article = soup.select_one("article.page-content")
        paragraphs: list[str] = []
        if article:
            for p in article.select("section p"):
                txt = p.get_text("\n", strip=True)
                if txt:
                    paragraphs.append(txt)
            # 如果 section p 没拿到，直接取 article 内文本
            if not paragraphs:
                raw = article.get_text("\n", strip=True)
                for line in raw.splitlines():
                    line = line.strip()
                    if line:
                        paragraphs.append(line)
        return ChapterPageResult(paragraphs=paragraphs, next_page_url=None)


__all__ = ["IxdzsAdapter"]
