"""数据模型。全部是纯数据类，方便测试。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SearchHit:
    """搜索结果里的一本书。"""

    book_id: str          # 站点内部 id，例如 "biqu100"
    title: str
    author: str = ""
    url: str = ""         # 书籍详情/目录页 URL
    latest_chapter: str = ""
    source: str = ""      # 来源适配器名字，例如 "biqu22"


@dataclass
class ChapterRef:
    """目录项——章节还没抓正文之前的引用。"""

    index: int            # 在目录里的原始顺序（0 起）
    title: str
    url: str
    source_id: Optional[int] = None  # 站点章节内部 id（URL 里那个数字），用于鲁棒排序
    section: str = "main"            # 由 ordering.classify_section 填：main/prologue/extra/epilogue/announcement
    order_key: Optional[float] = None  # 由 ordering 模块填入的排序 key，可选


@dataclass
class Chapter:
    """已抓好正文的章节。"""

    index: int
    title: str
    url: str
    paragraphs: list[str] = field(default_factory=list)

    @property
    def html_body(self) -> str:
        """把段落列表拼成 EPUB 用的 HTML 片段。"""
        parts = ["<h1>{}</h1>".format(_html_escape(self.title))]
        for p in self.paragraphs:
            text = p.strip()
            if not text:
                continue
            parts.append("<p>{}</p>".format(_html_escape(text)))
        return "\n".join(parts)


@dataclass
class Book:
    """整本书的元信息 + 章节。"""

    site: str                     # 适配器名字，例如 "biqu22"
    book_id: str
    title: str
    author: str = ""
    description: str = ""
    cover_url: str = ""
    cover_bytes: Optional[bytes] = None
    cover_mime: str = "image/jpeg"
    source_url: str = ""
    chapters: list[Chapter] = field(default_factory=list)


def _html_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
