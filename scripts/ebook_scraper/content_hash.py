"""章节内容哈希：纯逻辑，用于内容变化检测和写入完整性校验。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Optional


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class ContentHashRecord:
    """单章节的内容哈希记录。"""

    source_id: Optional[int]
    title: str
    url: str
    content_hash: str = ""
    paragraph_count: int = 0
    character_count: int = 0
    cached_hash: str = ""  # 上一次缓存的内容哈希（用于变化检测）

    @property
    def changed(self) -> bool:
        if not self.cached_hash or not self.content_hash:
            return False
        return self.cached_hash != self.content_hash

    @property
    def empty(self) -> bool:
        return self.paragraph_count == 0 or self.character_count == 0


@dataclass
class VerificationReport:
    """整本书的内容验证报告。"""

    total_chapters: int = 0
    verified_ok: int = 0
    changed: list[ContentHashRecord] = field(default_factory=list)
    empty: list[ContentHashRecord] = field(default_factory=list)
    missing_cache: list[ContentHashRecord] = field(default_factory=list)
    write_errors: list[tuple[int, str, str]] = field(default_factory=list)  # (source_id, title, error)

    @property
    def ok(self) -> bool:
        return not self.changed and not self.empty and not self.missing_cache and not self.write_errors

    def summary(self) -> str:
        parts = [f"total={self.total_chapters}"]
        if self.verified_ok:
            parts.append(f"ok={self.verified_ok}")
        if self.changed:
            titles = [r.title for r in self.changed[:5]]
            more = f",+{len(self.changed)-5}" if len(self.changed) > 5 else ""
            parts.append(f"changed={len(self.changed)} [{','.join(titles)}{more}]")
        if self.empty:
            titles = [r.title for r in self.empty[:5]]
            more = f",+{len(self.empty)-5}" if len(self.empty) > 5 else ""
            parts.append(f"empty={len(self.empty)} [{','.join(titles)}{more}]")
        if self.missing_cache:
            parts.append(f"missing_cache={len(self.missing_cache)}")
        if self.write_errors:
            parts.append(f"write_errors={len(self.write_errors)}")
        return " ".join(parts)


def compute_chapter_hash(title: str, paragraphs: list[str]) -> str:
    """计算章节内容的 SHA256 哈希。"""
    normalized = "\n".join(paragraphs)
    return _sha256_hex(f"{title}\n{normalized}")


def compute_chapter_stats(title: str, paragraphs: list[str]) -> tuple[str, int, int]:
    """返回 (hash, paragraph_count, character_count)。"""
    normalized = "\n".join(paragraphs)
    text = f"{title}\n{normalized}"
    return _sha256_hex(text), len(paragraphs), len(normalized)


__all__ = [
    "ContentHashRecord",
    "VerificationReport",
    "compute_chapter_hash",
    "compute_chapter_stats",
]
