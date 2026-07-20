"""ebook_scraper — 通用电子书爬虫（站点适配器 + 引擎 + EPUB 输出）。"""

from .models import Book, Chapter, ChapterRef, SearchHit  # noqa: F401

__all__ = ["Book", "Chapter", "ChapterRef", "SearchHit"]
__version__ = "0.1.0"
