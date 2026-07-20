"""用 EbookLib 生成 EPUB。"""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

from ebooklib import epub

from .models import Book

logger = logging.getLogger(__name__)


def _safe_filename(text: str, fallback: str = "book") -> str:
    text = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", text).strip()
    return text or fallback


def _book_uid(book: Book) -> str:
    seed = f"{book.site}:{book.book_id}:{book.title}:{book.author}"
    return "urn:uuid:" + hashlib.md5(seed.encode("utf-8")).hexdigest()


def write_epub(book: Book, output_path: str | Path) -> Path:
    """生成 EPUB 到指定路径，返回 Path。"""
    if not book.chapters:
        raise ValueError("Book has no chapters, cannot generate EPUB")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    epub_book = epub.EpubBook()
    epub_book.set_identifier(_book_uid(book))
    epub_book.set_title(book.title)
    epub_book.set_language("zh")
    if book.author:
        epub_book.add_author(book.author)
    if book.description:
        epub_book.add_metadata("DC", "description", book.description)
    if book.source_url:
        epub_book.add_metadata(
            None, "meta", "", {"name": "source-url", "content": book.source_url}
        )

    # 封面
    if book.cover_bytes:
        ext = ".jpg"
        if book.cover_mime == "image/png":
            ext = ".png"
        elif book.cover_mime == "image/webp":
            ext = ".webp"
        try:
            epub_book.set_cover("cover" + ext, book.cover_bytes)
        except Exception as e:  # noqa: BLE001
            logger.warning("set_cover failed: %s", e)

    # 章节
    items = []
    for i, ch in enumerate(book.chapters, start=1):
        file_name = f"chap_{i:05d}.xhtml"
        c = epub.EpubHtml(title=ch.title, file_name=file_name, lang="zh")
        # ebooklib 会自己包 <html><body>；我们只给正文片段
        c.content = ch.html_body
        epub_book.add_item(c)
        items.append(c)

    # TOC + spine
    epub_book.toc = tuple(items)
    epub_book.add_item(epub.EpubNcx())
    epub_book.add_item(epub.EpubNav())

    spine: list = ["nav"]
    spine.extend(items)
    epub_book.spine = spine

    # 简单样式
    style = (
        "body { font-family: serif; line-height: 1.6; }\n"
        "h1 { text-align: center; margin: 1em 0; }\n"
        "p { text-indent: 2em; margin: 0.5em 0; }\n"
    )
    css = epub.EpubItem(
        uid="style_default",
        file_name="style/style.css",
        media_type="text/css",
        content=style,
    )
    epub_book.add_item(css)
    for it in items:
        it.add_item(css)

    epub.write_epub(str(output_path), epub_book, {})
    return output_path


def _escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def default_output_path(book: Book, out_dir: str | Path = "output") -> Path:
    out_dir = Path(out_dir)
    stem = _safe_filename(f"{book.title}-{book.author}" if book.author else book.title)
    return out_dir / f"{stem}.epub"


__all__ = ["write_epub", "default_output_path"]
