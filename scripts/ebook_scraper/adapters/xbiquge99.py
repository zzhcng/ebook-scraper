"""xbiquge99.cc (顶点小说网 mobile 版) 适配器。

站点分析（2026-07 快照）：

- 搜索：GET https://m.xbiquge99.cc/s?q=<UTF-8 关键词>
  结果条目：
    <div class="bookbox">
      <div class="bookimg"><a href="/book/{id}/"><img src="…"/></a></div>
      <div class="bookinfo">
        <h4 class="bookname"><a href="/book/{id}/">{title}</a></h4>
        <div class="cat">分类：{cat}</div>
        <div class="author">作者：{author}</div>
        <div class="update"><span>最新章节：</span><a href="/book/{id}/xxx.html">{latest}</a></div>
      </div>
    </div>
- 书页：GET /book/{id}/
    <meta property="og:novel:author" ...>  <meta property="og:novel:book_name" ...>
    <meta property="og:image" ...>
    简介在 <dt>内容简介</dt><dd>...</dd> 里
    最近章节只列最新 10 条 — 完整目录在 /book/{id}/all.html
- 目录页：GET /book/{id}/all.html
    <dd><a href="/book/{id}/{chapterId}.html">{序号}、{title}</a></dd>
    形如 "1、第一章 吾为何名"
- 章节页：GET /book/{id}/{chapterId}.html
    正文：<div id="chaptercontent">…<br />段落<br />…</div>
    分页：<a href="…" id="pb_next">下一章</a>
      章内分页：href = /book/{id}/{chapterId}_{N}.html
      跨章（最后一页）：href = /book/{id}/{otherChapterId}.html
    最后一页尾部含 "（本章完）"，第一页尾部含 "（本章未完，请翻页）"
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit
from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter

# /book/1767147279/  (主页) 或 /book/1767147279/all.html (目录页)
_RE_BOOK_PATH = re.compile(r"^/book/(\d+)/(?:all\.html)?$")
# /book/1767147279/982103268.html  (章节第一页)
# /book/1767147279/982103268_2.html  (章内分页)
_RE_CHAPTER_PATH = re.compile(r"^/book/(\d+)/(\d+)(?:_(\d+))?\.html$")


class Xbiquge99Adapter(SiteAdapter):
    name = "xbiquge99"
    base_url = "https://m.xbiquge99.cc"
    default_encoding = "utf-8"
    # xbiquge99 上这本书的 chapterId 是"越晚发布 id 越小"，直接按 source_id 会反序；
    # 该站的标题章节号反而稳定，故用 chapter_number 排序
    chapter_sort_mode = "chapter_number"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 "
            "Mobile/15E148 Safari/604.1"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    crawler_config = CrawlerConfig(
        concurrency=8,
        inter_request_delay=0.1,
        requests_per_second=None,
        max_retries=3,
        backoff=0.5,
        backoff_cap=5.0,
        rotate_user_agent=True,
        connector_ttl_dns_cache=10.0,
        user_agent_pool=[
            'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1',
            'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1',
            'Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36',
        ],
        notes="xbiquge99 (顶点小说网 mobile) 反爬中等，8 并发 + 0.1s 延迟稳妥",
    )

    # ---------- 搜索 ----------
    def build_search_request(self, keyword: str) -> SearchRequest:
        keyword = (keyword or "").strip()
        if not keyword:
            raise ValueError("keyword is empty")
        return SearchRequest(
            method="GET",
            url=urljoin(self.base_url, "/s"),
            params={"q": keyword},
        )

    def parse_search_results(self, html: str) -> list[SearchHit]:
        soup = BeautifulSoup(html, "lxml")
        hits: list[SearchHit] = []
        for box in soup.select("div.bookbox"):
            name_a = box.select_one("h4.bookname a[href]")
            if not name_a:
                continue
            href = (name_a.get("href") or "").strip()
            m = re.match(r"^/book/(\d+)/?$", href)
            if not m:
                continue
            book_id = m.group(1)
            title = name_a.get_text(strip=True)

            author = ""
            author_div = box.select_one("div.author")
            if author_div:
                author = author_div.get_text(strip=True).replace("作者：", "").strip()

            latest = ""
            update_a = box.select_one("div.update a")
            if update_a:
                latest = update_a.get_text(strip=True)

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
        book_id = book_id.strip()
        if not book_id.isdigit():
            raise ValueError(f"Unsupported book_id: {book_id!r}")
        return urljoin(self.base_url, f"/book/{book_id}/")

    def _extract_meta(self, soup: BeautifulSoup) -> dict:
        meta: dict[str, str] = {}
        for tag in soup.find_all("meta"):
            prop = tag.get("property") or tag.get("name")
            if not prop:
                continue
            content = tag.get("content") or ""
            if prop.startswith("og:novel:"):
                meta[prop[len("og:novel:"):]] = content
            elif prop == "og:image":
                meta["og_image"] = content
            elif prop == "description":
                meta.setdefault("description_meta", content)
        return meta

    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        soup = BeautifulSoup(html, "lxml")
        meta = self._extract_meta(soup)

        m = re.search(r"/book/(\d+)/", current_url)
        book_id = m.group(1) if m else ""

        title = meta.get("book_name") or ""
        if not title:
            dt_name = soup.select_one("dt.name")
            if dt_name:
                title = dt_name.get_text(strip=True)

        author = meta.get("author", "")

        # 简介：<dt>内容简介</dt><dd>...</dd>
        description = ""
        for dt in soup.find_all("dt"):
            if "内容简介" in dt.get_text():
                dd = dt.find_next("dd")
                if dd:
                    description = dd.get_text("\n", strip=True)
                    break
        if not description:
            description = meta.get("description_meta", "")

        cover_url = meta.get("og_image", "")

        # 主页只列最新 10 条 — 完整目录在 /book/{id}/all.html
        extra: list[str] = []
        if book_id:
            extra.append(urljoin(self.base_url, f"/book/{book_id}/all.html"))

        return BookMeta(
            book_id=book_id,
            title=title,
            author=author,
            description=description.strip(),
            cover_url=cover_url,
            source_url=current_url,
            chapters=[],  # chapters 由 extra_toc_urls (all.html) 提供
            extra_toc_urls=extra,
        )

    def parse_extra_toc_page(self, html: str, current_url: str) -> list[ChapterRef]:
        soup = BeautifulSoup(html, "lxml")
        m = re.search(r"/book/(\d+)/", current_url)
        book_id = m.group(1) if m else ""
        if not book_id:
            return []

        chapters: list[ChapterRef] = []
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            mm = _RE_CHAPTER_PATH.match(href)
            if not mm or mm.group(1) != book_id:
                continue
            # 只收章节主页面（不带 _N 后缀）
            if mm.group(3):
                continue
            title = a.get_text(strip=True)
            if not title:
                continue
            # 剥掉目录里的 "1、" 序号前缀
            title = re.sub(r"^\s*\d+\s*[\.、]\s*", "", title)
            # 站点偶有漏字："二十七章 ..." 缺了"第"。目录已能看出编号，
            # 补回 "第" 避免后面 classify_section 把它归为通告。
            title = re.sub(
                r"^\s*([〇○一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟\d]+)\s*([章回节话卷])",
                r"第\1\2",
                title,
            )
            try:
                source_id = int(mm.group(2))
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

    # ---------- 章节页 ----------
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        soup = BeautifulSoup(html, "lxml")
        content = soup.select_one("div#chaptercontent")
        paragraphs: list[str] = []
        if content:
            # 过滤掉 readinline 提示行（书签之类）
            for el in content.select(".readinline"):
                el.decompose()
            raw = content.get_text("\n", strip=True)
            for line in raw.splitlines():
                line = line.strip()
                # 去掉章节末尾的 "（本章未完，请翻页）" / "（本章完）" 提示
                if not line:
                    continue
                if re.fullmatch(r"[（(]本章(?:未完[，,]?\s*请翻页|完)[）)]", line):
                    continue
                paragraphs.append(line)

        next_page: Optional[str] = None
        # id="pb_next" 是"下一章"链接；只有 URL 里含 _N 后缀才算章内分页
        next_a = soup.find("a", id="pb_next")
        if next_a:
            href = (next_a.get("href") or "").strip()
            if href and not href.startswith("javascript"):
                full = urljoin(current_url, href)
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

        # 去掉正文第一段可能出现的章节标题重复
        if paragraphs:
            first = paragraphs[0]
            if re.match(r"^\s*第.{1,30}?[章回节]", first):
                paragraphs = paragraphs[1:]

        return ChapterPageResult(paragraphs=paragraphs, next_page_url=next_page)


__all__ = ["Xbiquge99Adapter"]
