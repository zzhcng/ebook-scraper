"""站点适配器抽象接口。

一个 adapter 只做两件事：
1. 告诉引擎去哪儿抓（URL 拼接、搜索表单参数）；
2. 把返回的 HTML 解析成 SearchHit / BookMeta / ChapterRef / 章节段落。

不做任何 IO，纯 HTML → 数据。引擎（engine.py）负责实际的 fetch + 组装。
这样才好单元测试、也才好在不改引擎的情况下换站点。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from ..async_fetcher import AsyncFetcherConfig
from ..crawler_config import CrawlerConfig
from ..models import ChapterRef, SearchHit


@dataclass
class SearchRequest:
    """引擎需要发起搜索时的请求描述。"""

    method: str            # "GET" / "POST"
    url: str
    params: dict = None    # GET query 参数
    data: dict = None      # POST form 数据
    encoding: str = "utf-8"


@dataclass
class BookMeta:
    """书籍主页解析出的元信息 + 章节列表。"""

    book_id: str
    title: str
    author: str = ""
    description: str = ""
    cover_url: str = ""
    source_url: str = ""
    chapters: list[ChapterRef] = None
    # 若书籍章节列表分成多个页面，这里给出剩余的目录页 URL（不含当前这页）
    extra_toc_urls: list[str] = None

    def __post_init__(self):
        if self.chapters is None:
            self.chapters = []
        if self.extra_toc_urls is None:
            self.extra_toc_urls = []


@dataclass
class ChapterPageResult:
    """一次章节页解析结果。"""

    paragraphs: list[str]          # 本页的段落
    next_page_url: Optional[str]   # 若本章还有下一页，返回其 URL；否则 None


class SiteAdapter(ABC):
    """所有站点适配器要实现的接口。"""

    #: 适配器名字，唯一
    name: str = "abstract"
    #: 站点根 URL，例如 "https://www.22biqu.com"
    base_url: str = ""
    #: HTTP 请求需要的默认 header
    headers: dict = None
    #: HTTP 响应的默认编码
    default_encoding: str = "utf-8"

    #: 爬虫行为配置：可被子类覆盖为更严格/更宽松的策略
    crawler_config: Optional[CrawlerConfig] = None

    #: 章节排序策略："chapter_number"（默认，按标题里的章节号）或 "source_id"（按 URL 里的 chapId，适合 chapId 更可靠的站点）
    chapter_sort_mode: str = "source_id"

    # ---- 搜索 ----
    @abstractmethod
    def build_search_request(self, keyword: str) -> SearchRequest:
        """返回一个 SearchRequest 让引擎去发起搜索。"""

    @abstractmethod
    def parse_search_results(self, html: str) -> list[SearchHit]:
        """解析搜索页 HTML → SearchHit 列表。"""

    # ---- 书页 ----
    @abstractmethod
    def build_book_url(self, book_id: str) -> str:
        """由 book_id 拼出书籍主页/目录首页 URL。"""

    @abstractmethod
    def parse_book_page(self, html: str, current_url: str) -> BookMeta:
        """解析书页 HTML → BookMeta。"""

    def parse_extra_toc_page(self, html: str, current_url: str) -> list[ChapterRef]:
        """解析目录分页 HTML → 章节列表。

        默认实现和 parse_book_page 复用同一段抽章节的逻辑；如果站点的目录首页和目录分页
        DOM 不一样，子类可以覆盖。
        """
        return self.parse_book_page(html, current_url).chapters

    # ---- 章节页 ----
    @abstractmethod
    def parse_chapter_page(self, html: str, current_url: str) -> ChapterPageResult:
        """解析章节页 HTML → 段落 + 下一页 URL（若章节被分页）。"""

    def clean_content(self, paragraphs: list[str], html: str | None = None) -> list[str]:
        """清洗正文段落：去掉空行、重复标题等。

        子类可覆盖以添加额外的清洗逻辑（如广告行过滤）。
        """
        cleaned: list[str] = []
        seen_titles: set[str] = set()
        for p in paragraphs:
            p = p.strip()
            if not p:
                continue
            # 去掉纯标点或极短行（广告残留）
            if len(p) < 5 and all(c in "。，！？、；：…—·""''【】《》（）~!@#$%^&*()_+-=,./<>?;':\"[]{}\\| `" for c in p):
                continue
            # 去重重复标题行
            if p in seen_titles:
                continue
            seen_titles.add(p)
            cleaned.append(p)
        return cleaned


    def build_fetcher_config(self) -> AsyncFetcherConfig:
        """将 adapter 的 crawler_config 转换为 AsyncFetcherConfig。

        子类可覆盖以添加更复杂的映射逻辑。
        """
        cc = getattr(self, "crawler_config", None) or CrawlerConfig()
        return AsyncFetcherConfig(
            request_timeout=cc.request_timeout,
            max_retries=cc.max_retries,
            backoff=cc.backoff,
            backoff_cap=cc.backoff_cap,
            inter_request_delay=cc.inter_request_delay,
            inter_request_jitter=cc.inter_request_jitter,
            concurrency=cc.concurrency,
            requests_per_second=cc.requests_per_second,
            burst_size=cc.burst_size,
            proxy_url=cc.proxy_url,
            rotate_user_agent=cc.rotate_user_agent,
            user_agent_pool=cc.user_agent_pool,
            disable_keepalive=cc.disable_keepalive,
            encoding_override=(
                cc.encoding_override
                if cc.encoding_override
                else (
                    self.default_encoding
                    if self.default_encoding.lower() not in ("", "utf-8")
                    else None
                )
            ),
        )


__all__ = [
    "SearchRequest",
    "BookMeta",
    "ChapterPageResult",
    "SiteAdapter",
]
