"""piaotian.com (飘天小说) 适配器。

站点分析（2026-07 快照）：

- 搜索：POST /modules/article/search.php，GBK 编码，form: searchtype=articlename&searchkey=<GBK>
  单结果直接跳转到 /bookinfo/{cid}/{id}.html
  多结果在 div#content table tr 里
- 书页：/html/{cid}/{id}/ （从 /bookinfo 跳转过去）
  标题在 div.title，作者在 div.list（去掉 a 标签）
  目录在 div.centent ul li a
  封面：/files/article/image/{cid}/{id}/{id}s.jpg
- 章节页：/html/{cid}/{id}/{chapId}.html（或 /{chapId}.html）
  正文：div#content，GBK 编码
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter


class PiaotianAdapter(SiteAdapter):
    name = "piaotian"
    base_url = "https://www.piaotian.com"
    default_encoding = "gbk"
    chapter_sort_mode = "source_id"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.piaotian.com/",
    }
    crawler_config = CrawlerConfig(
        concurrency=4,
        inter_request_delay=0.5,
        requests_per_second=2,
        bad_css=["script", "ins", "div.ad", "div#adtxt"],
        max_retries=3,
        backoff=1.0,
        backoff_cap=8.0,
        encoding_override="gbk",
        notes="飘天 GBK 编码，反爬中等，低并发 + 延迟稳妥",
    )

    # ---------- 搜索 ----------
    def _encode_keyword(self, keyword: str) -> bytes:
        return keyword.encode("gbk", errors="replace")

    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="POST",
            url=urljoin(self.base_url, "/modules/article/search.php"),
            data={
                "searchtype": "articlename",
                "searchkey": keyword,
            },
            encoding="gbk",
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        """解析搜索页 HTML。
        飘天搜索结果可能直接跳转到书页（单结果），或展示列表（多结果）。
        这里只处理多结果列表；单结果由引擎自己解析书页。
        """
        soup = BeautifulSoup(html, "lxml")
        hits: list[SearchHit] = []
        # 列表模式：div#content table tr
        rows = soup.select("div#content table tr")
        if len(rows) <= 1:
            return hits  # 单结果或空
        for row in rows[1:]:
            a = row.select_one("td a")
            if not a:
                continue
            href = (a.get("href") or "").strip()
            title = a.get_text(strip=True)
            tds = row.select("td")
            author = tds[2].get_text(strip=True) if len(tds) > 2 else ""
            hits.append(SearchHit(
                book_id=href,
                title=title, author=author,
                url=urljoin(self.base_url, href),
                source=self.name,
            ))
        return hits

    # ---------- 书页 ----------
    def build_book_url(self, book_id: str) -> str:
        """book_id 可以是 /bookinfo/{cid}/{id}.html 或 /html/{cid}/{id}/"""
        if book_id.startswith("http"):
            return book_id
        if book_id.startswith("/"):
            return urljoin(self.base_url, book_id)
        # 假设纯数字 book_id，构造完整路径
        return urljoin(self.base_url, f"/bookinfo/{book_id}/")

    def _bookinfo_to_chapter_url(self, book_url: str) -> str:
        """将 bookinfo URL 转为章节列表 URL。"""
        return book_url.replace("/bookinfo/", "/html/").replace(".html", "/")

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "lxml")

        # 标题
        title_tag = soup.select_one("div.title")
        title = ""
        if title_tag:
            title = title_tag.get_text(strip=True).replace("最新章节", "").strip()

        # 作者
        author = ""
        list_div = soup.select_one("div.list")
        if list_div:
            a = list_div.select_one("a")
            if a:
                a.decompose()
            author = list_div.get_text(strip=True).replace("作者：", "").strip()

        # 描述
        description = ""
        desc_tag = soup.select_one("div.intro")
        if desc_tag:
            description = desc_tag.get_text(" ", strip=True)

        # cover
        cover_url = ""
        ids_match = re.search(r"/html/(\d+)/(\d+)/", current_url)
        if ids_match:
            cid, bid = ids_match.group(1), ids_match.group(2)
            cover_url = f"{self.base_url}/files/article/image/{cid}/{bid}/{bid}s.jpg"

        # 章节列表
        chapters: list[ChapterRef] = []
        for a in soup.select("div.centent ul li a"):
            href = (a.get("href") or "").strip()
            chap_title = a.get_text(strip=True)
            if not chap_title or not href:
                continue
            # 提取章节 id
            m = re.search(r"/(\d+)(?:\.html)?$", href)
            source_id = int(m.group(1)) if m else None
            chapters.append(ChapterRef(
                index=len(chapters), title=chap_title,
                url=urljoin(current_url, href), source_id=source_id,
            ))

        return BookMeta(
            book_id=current_url,
            title=title, author=author,
            description=description, cover_url=cover_url,
            source_url=current_url, chapters=chapters,
        )

    def parse_extra_toc_page(self, html: str, current_url: str) -> list[ChapterRef]:
        """飘天章节分页（如有）。"""
        return []  # 飘天的章节都在一页

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "lxml")
        content = soup.select_one("div#content")
        paragraphs: list[str] = []
        if content:
            for el in list(content.children):
                if isinstance(el, Tag):
                    if el.name in ("h1", "script", "div", "table"):
                        continue
                    txt = el.get_text("\n", strip=True)
                else:
                    txt = str(el).strip()
                if txt:
                    paragraphs.append(txt)
        # 飘天正文按 <br> 分割，有可能被合并在一个段落里
        # 如果没有提取到段落，尝试按换行拆分
        if not paragraphs and content:
            raw = content.get_text("\n", strip=True)
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    paragraphs.append(line)
        return ChapterPageResult(paragraphs=paragraphs, next_page_url=None)


__all__ = ["PiaotianAdapter"]
