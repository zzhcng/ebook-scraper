"""生成纯文本 TXT 文件输出。"""

from __future__ import annotations

import logging
from pathlib import Path

from .models import Book

logger = logging.getLogger(__name__)


def write_txt(book: Book, output_path: str | Path) -> Path:
    """生成 TXT 到指定路径，返回 Path。"""
    if not book.chapters:
        raise ValueError("Book has no chapters, cannot generate TXT")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = []

    # 标题和作者信息
    lines.append(book.title)
    if book.author:
        lines.append(f"作者：{book.author}")
    if book.description:
        # 简介只取第一段
        desc = book.description.strip().split("\n")[0][:200]
        if desc:
            lines.append(f"简介：{desc}")
    lines.append("=" * 60)
    lines.append("")

    # 章节
    for i, ch in enumerate(book.chapters, 1):
        lines.append(ch.title)
        lines.append("-" * 40)
        for para in ch.paragraphs:
            if para.strip():
                lines.append(para.strip())
        lines.append("")
        lines.append("")

    content = "\n".join(lines)
    output_path.write_text(content, encoding="utf-8")
    logger.info("TXT written to %s (%d bytes)", output_path, len(content))
    return output_path


def default_txt_path(book: Book, out_dir: str | Path = "output") -> Path:
    """生成默认 TXT 文件名。"""
    from .epub_writer import _safe_filename
    out_dir = Path(out_dir)
    stem = _safe_filename(f"{book.title}-{book.author}" if book.author else book.title)
    return out_dir / f"{stem}.txt"
