"""测试 `verify` CLI 命令。"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.cache import BookCache
from ebook_scraper.cli import build_parser


def _mk_cache_with_hash(tmp: Path, site: str, book_id: str, chapters: list[dict]) -> BookCache:
    """创建带 content_hash 的缓存。"""
    cache = BookCache(tmp, site=site, book_id=book_id)
    refs = []
    for i, ch in enumerate(chapters):
        ref = type('R', (), {
            'index': i,
            'title': ch['title'],
            'url': ch['url'],
            'source_id': ch.get('source_id'),
            'section': 'main',
        })()
        cache.save_chapter_verified(ref, type('C', (), {
            'title': ch['title'],
            'url': ch['url'],
            'paragraphs': ch.get('paragraphs', ['text']),
        })())
        refs.append(ref)
    cache.save_meta({
        "site": site,
        "book_id": book_id,
        "title": "Test Book",
        "chapters_after_filter_refs": [
            {"index": i, "title": ch['title'], "url": ch['url'],
             "source_id": ch.get('source_id'), "section": "main"}
            for i, ch in enumerate(chapters)
        ],
    })
    return cache


class TestVerifyCommand(unittest.TestCase):
    def test_verify_ok_with_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "biqu100"
            cache_dir.mkdir(parents=True)
            _mk_cache_with_hash(cache_dir.parent.parent, "biqu22", "biqu100", [
                {"title": "第1章", "url": "u1", "source_id": 1, "paragraphs": ["hello"]},
                {"title": "第2章", "url": "u2", "source_id": 2, "paragraphs": ["world"]},
            ])

            parser = build_parser()
            args = parser.parse_args(["verify", "--dir", str(cache_dir)])
            rc = args.func(args)
            self.assertEqual(rc, 0)

    def test_verify_no_hash_old_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "biqu100"
            cache_dir.mkdir(parents=True)
            cache = BookCache(cache_dir.parent.parent, site="biqu22", book_id="biqu100")
            # 写入没有 content_hash 的旧缓存
            cache.save_chapter(type('R', (), {'index': 0, 'title': '第1章', 'url': 'u1', 'source_id': 1, 'section': 'main'})(),
                               type('C', (), {'title': '第1章', 'url': 'u1', 'paragraphs': ['hello']})())
            cache.save_meta({"site": "biqu22", "book_id": "biqu100", "title": "Old"})

            parser = build_parser()
            args = parser.parse_args(["verify", "--dir", str(cache_dir)])
            rc = args.func(args)
            # no_hash 视为通过
            self.assertEqual(rc, 0)

    def test_verify_changed_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "biqu100"
            cache_dir.mkdir(parents=True)
            cache = BookCache(cache_dir.parent.parent, site="biqu22", book_id="biqu100")
            # 先写入带哈希的缓存
            ref = type('R', (), {'index': 0, 'title': '第1章', 'url': 'u1', 'source_id': 1, 'section': 'main'})()
            ch = type('C', (), {'title': '第1章', 'url': 'u1', 'paragraphs': ['hello']})()
            cache.save_chapter_verified(ref, ch)
            # 然后修改内容但不改哈希
            path = cache.chapter_path(ref)
            data = json.loads(path.read_text())
            data['paragraphs'] = ['changed!']
            path.write_text(json.dumps(data))

            parser = build_parser()
            args = parser.parse_args(["verify", "--dir", str(cache_dir)])
            rc = args.func(args)
            self.assertEqual(rc, 3)

    def test_verify_empty_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / ".cache" / "biqu22" / "empty"
            cache_dir.mkdir(parents=True)
            BookCache(cache_dir.parent.parent, site="biqu22", book_id="empty").save_meta({})

            parser = build_parser()
            args = parser.parse_args(["verify", "--dir", str(cache_dir)])
            rc = args.func(args)
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
