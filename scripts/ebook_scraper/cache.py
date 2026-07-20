"""本地文件缓存，用于断点续传。

布局：

    <cache_root>/<site>/<book_id>/
      meta.json                    ← 元数据 + 目录列表 + 已过滤后的章节引用
      chapters/<source_id>.json    ← 每章的正文（{title,url,paragraphs}）
      cover.<ext>                  ← 封面二进制

设计原则：
- 每写一章只写单个文件；崩溃只会丢当前正在写的那章
- 用章节 URL 里的 source_id 命名 → 幂等,不受目录顺序变化影响
- 不做锁,依赖单进程写(多线程写时,不同章节写不同文件,天然安全)
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from .models import Chapter, ChapterRef

logger = logging.getLogger(__name__)


class BookCache:
    """一本书的缓存目录。"""

    def __init__(self, root: str | Path, site: str, book_id: str):
        self.root = Path(root)
        self.site = site
        self.book_id = book_id
        self.dir = self.root / site / book_id
        self.chapters_dir = self.dir / "chapters"
        self.meta_path = self.dir / "meta.json"
        self.chapters_dir.mkdir(parents=True, exist_ok=True)

    # ---------- meta ----------
    def save_meta(self, payload: dict) -> None:
        _atomic_write_text(self.meta_path, json.dumps(payload, ensure_ascii=False, indent=2))

    def load_meta(self) -> Optional[dict]:
        if not self.meta_path.exists():
            return None
        try:
            return json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to read meta cache: %s", e)
            return None

    def load_refs(self) -> list[ChapterRef]:
        """从 meta.json 重建已过滤/排序后的 ChapterRef 列表。

        回退链：meta.json 里的 refs 列表 → chapters/ 目录扫描。
        """
        meta = self.load_meta()
        if meta:
            refs = refs_from_meta(meta)
            if refs:
                return refs
        # 回退：从 chapters/ 目录文件重建
        return self._refs_from_chapter_files()

    def _refs_from_chapter_files(self) -> list[ChapterRef]:
        refs: list[ChapterRef] = []
        for path in sorted(self.chapters_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                refs.append(ChapterRef(
                    index=len(refs),
                    title=data.get("title", path.stem),
                    url=data.get("url", ""),
                    source_id=data.get("source_id"),
                    section="main",
                ))
            except (json.JSONDecodeError, OSError) as e:
                logger.warning("Skip malformed chapter cache %s: %s", path, e)
        return refs

    # ---------- chapters ----------
    def chapter_path(self, ref: ChapterRef) -> Path:
        # 优先 source_id；没有就用一个基于 url 的稳定哈希
        if ref.source_id is not None:
            name = f"{ref.source_id}"
        else:
            import hashlib
            name = "u_" + hashlib.md5(ref.url.encode("utf-8")).hexdigest()[:12]
        return self.chapters_dir / f"{name}.json"

    def has_chapter(self, ref: ChapterRef) -> bool:
        p = self.chapter_path(ref)
        if not p.exists():
            return False
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return False
        return bool(data.get("paragraphs"))

    def load_chapter(self, ref: ChapterRef) -> Optional[Chapter]:
        p = self.chapter_path(ref)
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to read cached chapter %s: %s", p, e)
            return None
        return Chapter(
            index=ref.index,
            title=data.get("title", ref.title),
            url=data.get("url", ref.url),
            paragraphs=list(data.get("paragraphs", [])),
        )

    def save_chapter(self, ref: ChapterRef, chapter: Chapter) -> None:
        p = self.chapter_path(ref)
        payload = {
            "source_id": ref.source_id,
            "title": chapter.title,
            "url": chapter.url,
            "paragraphs": chapter.paragraphs,
        }
        _atomic_write_text(p, json.dumps(payload, ensure_ascii=False))

    def save_chapter_verified(self, ref: ChapterRef, chapter: Chapter) -> None:
        """写入章节并附带内容哈希，用于后续完整性校验。"""
        from .content_hash import compute_chapter_stats
        p = self.chapter_path(ref)
        content_hash, para_count, char_count = compute_chapter_stats(chapter.title, chapter.paragraphs)
        payload = {
            "source_id": ref.source_id,
            "title": chapter.title,
            "url": chapter.url,
            "paragraphs": chapter.paragraphs,
            "content_hash": content_hash,
            "paragraph_count": para_count,
            "character_count": char_count,
        }
        _atomic_write_text(p, json.dumps(payload, ensure_ascii=False))

    def verify_chapter(self, ref: ChapterRef, chapter: Chapter) -> tuple[bool, str]:
        from .content_hash import compute_chapter_hash
        p = self.chapter_path(ref)
        if not p.exists():
            return False, "missing"
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            return False, f"read_error: {e}"
        cached_hash = data.get("content_hash")
        if not cached_hash:
            return True, "no_hash"
        current_hash = compute_chapter_hash(chapter.title, chapter.paragraphs)
        if cached_hash != current_hash:
            return False, f"content_changed (cached={cached_hash[:12]}..., current={current_hash[:12]}...)"
        return True, "ok"

    # ---------- cover ----------
    def cover_path(self, mime: str = "image/jpeg") -> Path:
        ext = mimetypes.guess_extension(mime) or ".jpg"
        if ext == ".jpe":
            ext = ".jpg"
        return self.dir / f"cover{ext}"

    def save_cover(self, data: bytes, mime: str = "image/jpeg") -> Path:
        path = self.cover_path(mime)
        path.write_bytes(data)
        # 记一个"当前有效封面"的软标
        (self.dir / "cover_mime.txt").write_text(mime, encoding="utf-8")
        return path

    def load_cover(self) -> Optional[tuple[bytes, str]]:
        mime_file = self.dir / "cover_mime.txt"
        if not mime_file.exists():
            return None
        mime = mime_file.read_text(encoding="utf-8").strip() or "image/jpeg"
        path = self.cover_path(mime)
        if not path.exists():
            return None
        return path.read_bytes(), mime

    # ---------- housekeeping ----------
    def clear(self) -> None:
        """删掉整个书缓存。谨慎使用。"""
        import shutil
        if self.dir.exists():
            shutil.rmtree(self.dir)
        self.chapters_dir.mkdir(parents=True, exist_ok=True)

    def cached_chapter_count(self) -> int:
        return sum(1 for _ in self.chapters_dir.glob("*.json"))


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def refs_from_meta(meta: dict) -> list[ChapterRef]:
    """从 meta dict 重建 ChapterRef 列表。

    兼容字段名：chapters_after_filter_refs / chapter_refs / chapters。
    """
    raw = (
        meta.get("chapters_after_filter_refs")
        or meta.get("chapter_refs")
        or meta.get("chapters")
        or []
    )
    refs: list[ChapterRef] = []
    for item in raw:
        try:
            refs.append(ChapterRef(
                index=item["index"],
                title=item["title"],
                url=item["url"],
                source_id=item.get("source_id"),
                section=item.get("section", "main"),
            ))
        except (KeyError, TypeError) as e:
            logger.warning("Skip malformed cache ref: %s (%s)", item, e)
    return refs


def refs_from_cache(cache_dir: str | Path, site: str, book_id: str) -> list[ChapterRef]:
    """直接读取 BookCache.meta.json 并返回重建的 ChapterRef 列表。"""
    cache = BookCache(cache_dir, site=site, book_id=book_id)
    meta = cache.load_meta()
    if not meta:
        return []
    return refs_from_meta(meta)


__all__ = ["BookCache", "refs_from_meta", "refs_from_cache"]
