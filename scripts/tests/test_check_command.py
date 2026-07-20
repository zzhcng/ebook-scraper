"""测试 `check` CLI 命令与 `BookCache.load_refs()` / `refs_from_cache()`。"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.cache import BookCache, refs_from_meta, refs_from_cache
from ebook_scraper.cli import build_parser


def _mk_cache(tmp: Path, site: str, book_id: str, refs: list[dict]) -> BookCache:
    cache = BookCache(tmp, site=site, book_id=book_id)
    cache.save_meta({
        "site": site,
        "book_id": book_id,
        "title": "Example Book",
        "author": "Author Name",
        "chapters_after_filter_refs": refs,
    })
    return cache


class TestLoadRefs(unittest.TestCase):
    def test_load_refs_from_meta_preferred_field(self):
        meta = {
            "chapters_after_filter_refs": [
                {"index": 0, "title": "第1章 开头", "url": "u1", "source_id": 1, "section": "main"},
                {"index": 1, "title": "第2章 发展", "url": "u2", "source_id": 2, "section": "main"},
            ],
            "chapter_refs": [{"index": 9, "title": "IGNORED", "url": "u9", "source_id": 9}],
        }
        refs = refs_from_meta(meta)
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs[0].title, "第1章 开头")
        self.assertEqual(refs[0].source_id, 1)

    def test_load_refs_fallback_fields(self):
        meta = {
            "chapter_refs": [{"index": 0, "title": "A", "url": "u"}],
            "chapters": [{"index": 1, "title": "B", "url": "v"}],
        }
        refs = refs_from_meta(meta)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].title, "A")

    def test_load_refs_empty(self):
        self.assertEqual(refs_from_meta({}), [])
        self.assertEqual(refs_from_meta({"chapters": []}), [])

    def test_bookcache_load_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = _mk_cache(Path(tmp), "biqu22", "biqu100", [
                {"index": 0, "title": "第1章", "url": "u1", "source_id": 10, "section": "main"},
                {"index": 1, "title": "第2章", "url": "u2", "source_id": 20, "section": "main"},
            ])
            refs = cache.load_refs()
            self.assertEqual(len(refs), 2)
            self.assertEqual(refs[0].source_id, 10)

    def test_refs_from_cache_convenience(self):
        with tempfile.TemporaryDirectory() as tmp:
            _mk_cache(Path(tmp), "biqu22", "biqu100", [
                {"index": 0, "title": "第1章", "url": "u1", "source_id": 1},
            ])
            refs = refs_from_cache(Path(tmp), site="biqu22", book_id="biqu100")
            self.assertEqual(len(refs), 1)
            self.assertEqual(refs[0].title, "第1章")

    def test_refs_from_cache_missing_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            refs = refs_from_cache(Path(tmp), site="biqu22", book_id="missing")
            self.assertEqual(refs, [])


class TestCheckCommand(unittest.TestCase):
    def test_dir_mode_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "biqu100"
            cache_dir.mkdir(parents=True)
            _mk_cache(cache_dir.parent.parent, "biqu22", "biqu100", [
                {"index": i, "title": f"第{i+1}章", "url": f"u{i}", "source_id": i+1, "section": "main"}
                for i in range(5)
            ])

            parser = build_parser()
            args = parser.parse_args(["-v", "check", "--dir", str(cache_dir)])
            rc = args.func(args)
            self.assertEqual(rc, 0)

    def test_dir_mode_missing_dir(self):
        parser = build_parser()
        args = parser.parse_args(["check", "--dir", "/nonexistent/path"])
        rc = args.func(args)
        self.assertEqual(rc, 2)

    def test_dir_mode_not_a_dir(self):
        parser = build_parser()
        args = parser.parse_args(["check", "--dir", "/etc/hostname"])
        rc = args.func(args)
        self.assertEqual(rc, 2)

    def test_dir_mode_empty_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "empty"
            cache_dir.mkdir(parents=True)
            _mk_cache(cache_dir.parent.parent, "biqu22", "empty", [])

            parser = build_parser()
            args = parser.parse_args(["check", "--dir", str(cache_dir)])
            rc = args.func(args)
            self.assertEqual(rc, 2)

    def test_dir_mode_not_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "biqu100"
            cache_dir.mkdir(parents=True)
            _mk_cache(cache_dir.parent.parent, "biqu22", "biqu100", [
                {"index": i, "title": t, "url": f"u{i}", "source_id": sid, "section": "main"}
                for i, (t, sid) in enumerate([
                    ("第1章", 1), ("第2章", 2), ("第4章", 4), ("第5章", 5),
                ])
            ])

            parser = build_parser()
            args = parser.parse_args(["-v", "check", "--dir", str(cache_dir)])
            rc = args.func(args)
            self.assertEqual(rc, 3)


if __name__ == "__main__":
    unittest.main()
