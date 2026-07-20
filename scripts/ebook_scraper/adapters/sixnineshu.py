"""69shuba.cx (69书吧) 适配器。

站点分析（2026-07 快照）：

- 搜索：POST /modules/article/search.php，GBK 编码，form: searchkey=<GBK>&searchtype=all
  结果：div.newbox ul li 中的 h3 a（标题）
- 书页：/book/{id}/
  标题：div.booknav2 h1 a
  作者：div.booknav2 p a
  封面：div.bookimg2 img
  目录页：/book/{id}/（注意去掉 .html 后缀）
  目录列表：div#catalog li，每个 li 有 data-num 属性
- 章节页：/book/{id}/{chapId}.html
  正文：div.txtnav，去掉 h1 和 div.txtinfo、div#txtright
  GBK 编码
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter


class SixnineshuAdapter(SiteAdapter):
    name = "69shuba"
    base_url = "https://69shuba.cx"
    default_encoding = "gbk"
    chapter_sort_mode = "source_id"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://69shuba.cx/",
    }
    crawler_config = CrawlerConfig(
        concurrency=4,
        inter_request_delay=0.3,
        requests_per_second=3,
        bad_css=["script", "ins", "div#txtright", "div.txtinfo"],
        max_retries=3,
        backoff=0.8,
        backoff_cap=8.0,
        encoding_override="gbk",
        notes="69书吧 GBK 编码，反爬中等，4 并发 + 0.3s 延迟",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="POST",
            url=urljoin(self.base_url, "/modules/article/search.php"),
            data={"searchkey": keyword, "searchtype": "all"},
            encoding="gbk",
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        soup = BeautifulSoup(html, "html.parser")
        hits: list[SearchHit] = []
        for li in soup.select("div.newbox ul li"):
            h3_a = li.select_one("h3 a:not([imgbox])")
            if not h3_a:
                continue
            href = (h3_a.get("href") or "").strip()
            title = h3_a.get_text(strip=True)
            if not title or not href:
                continue

            # 作者
            author = ""
            latest = ""
            info_ps = li.select("div.zxzj p")
            for p in info_ps:
                txt = p.get_text(strip=True)
                if "作者" in txt:
                    author = txt.replace("作者", "").replace("：", "").strip()
                if "最近" in txt:
                    latest = txt.replace("最近章节", "").strip()

            hits.append(SearchHit(
                book_id=href,
                title=title, author=author,
                url=urljoin(self.base_url, href),
                latest_chapter=latest,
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

    def _book_id_from_url(self, url: str) -> str:
        m = re.search(r"/book/(\d+)", url)
        return m.group(1) if m else ""

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "html.parser")

        # 标题
        title = ""
        title_a = soup.select_one("div.booknav2 h1 a")
        if title_a:
            title = title_a.get_text(strip=True)

        # 作者
        author = ""
        author_a = soup.select_one("div.booknav2 p a")
        if author_a:
            author = author_a.get_text(strip=True)

        # 封面
        cover_url = ""
        img = soup.select_one("div.bookimg2 img")
        if img:
            src = (img.get("src") or "").strip()
            if src:
                cover_url = urljoin(self.base_url, src)

        # 描述
        description = ""

        book_id = self._book_id_from_url(current_url)
        chapters: list[ChapterRef] = []

        # 69shuba 的章节列表在独立目录页：/book/{id}/（去掉 .html）
        # 搜索结果的 book_id 可能包含 .html，需要转换
        toc_url = current_url
        if toc_url.endswith(".html"):
            toc_url = toc_url[:-5] + "/"
        elif not toc_url.endswith("/"):
            toc_url += "/"

        # 目录页会在 parse_book_page 后由引擎解析 extra_toc_urls
        # 这里返回 extra_toc_urls 指向真正的目录页
        return BookMeta(
            book_id=book_id,
            title=title, author=author,
            description=description, cover_url=cover_url,
            source_url=current_url, chapters=chapters,
            extra_toc_urls=[toc_url] if toc_url else [],
        )

    def parse_extra_toc_page(self, html: str, current_url: str) -> list[ChapterRef]:
        """解析 69shuba 的目录页。"""
        soup = BeautifulSoup(html, "html.parser")
        chapters: list[ChapterRef] = []
        for item in soup.select("div#catalog li"):
            a = item.select_one("a")
            if not a:
                continue
            href = (a.get("href") or "").strip()
            title = a.get_text(strip=True)
            if not href or not title:
                continue
            full_url = urljoin(current_url, href)
            # 尝试从 data-num 获取章节 id
            data_num = item.get("data-num")
            source_id = None
            if data_num:
                try:
                    source_id = int(data_num)
                except (ValueError, TypeError):
                    pass
            if source_id is None:
                m = re.search(r"/(\d+)(?:\.html)?$", href)
                if m:
                    try:
                        source_id = int(m.group(1))
                    except (ValueError, TypeError):
                        pass
            chapters.append(ChapterRef(
                index=len(chapters), title=title,
                url=full_url, source_id=source_id,
            ))
        # 69shuba 列表是倒序（最新在前），反转为正序
        chapters.reverse()
        return chapters

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "html.parser")
        content = soup.select_one("div.txtnav")
        paragraphs: list[str] = []
        if content:
            # 去掉标题、元信息、右侧广告
            for selector in ("h1", "div.txtinfo", "div#txtright", "script", "ins"):
                for el in content.select(selector):
                    el.decompose()
            raw = content.get_text("\n", strip=True)
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    paragraphs.append(line)
        return ChapterPageResult(paragraphs=paragraphs, next_page_url=None)


__all__ = ["SixnineshuAdapter"]
