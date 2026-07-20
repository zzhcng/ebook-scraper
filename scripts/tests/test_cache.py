"""BookCache 单元测试。"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.cache import BookCache
from ebook_scraper.models import Chapter, ChapterRef


class TestBookCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = BookCache(self.tmp.name, site="biqu22", book_id="biqu67953")

    def _mk(self, sid, title="第1章 甲"):
        return ChapterRef(
            index=0, title=title, url=f"https://www.22biqu.com/biqu67953/{sid}.html",
            source_id=sid,
        )

    def test_meta_roundtrip(self):
        payload = {"title": "异度乐园", "author": "二目", "chapters": 456}
        self.cache.save_meta(payload)
        loaded = self.cache.load_meta()
        self.assertEqual(loaded, payload)

    def test_load_meta_missing(self):
        self.assertIsNone(self.cache.load_meta())

    def test_chapter_roundtrip(self):
        ref = self._mk(10849559, "第1章 乐园游戏")
        self.assertFalse(self.cache.has_chapter(ref))
        self.assertIsNone(self.cache.load_chapter(ref))
        ch = Chapter(index=0, title="第 1 章 乐园游戏", url=ref.url,
                     paragraphs=["p1", "p2"])
        self.cache.save_chapter(ref, ch)
        self.assertTrue(self.cache.has_chapter(ref))
        loaded = self.cache.load_chapter(ref)
        self.assertEqual(loaded.paragraphs, ["p1", "p2"])
        self.assertEqual(loaded.title, "第 1 章 乐园游戏")

    def test_chapter_without_source_id(self):
        ref = ChapterRef(index=0, title="X", url="https://x/abc.html", source_id=None)
        ch = Chapter(index=0, title="X", url=ref.url, paragraphs=["a"])
        self.cache.save_chapter(ref, ch)
        self.assertTrue(self.cache.has_chapter(ref))
        # 同 URL 的另一个 ref 应命中同一缓存
        ref2 = ChapterRef(index=99, title="Y", url="https://x/abc.html", source_id=None)
        self.assertTrue(self.cache.has_chapter(ref2))

    def test_cover_roundtrip(self):
        self.cache.save_cover(b"fake-jpg-bytes", mime="image/jpeg")
        loaded = self.cache.load_cover()
        self.assertIsNotNone(loaded)
        data, mime = loaded
        self.assertEqual(data, b"fake-jpg-bytes")
        self.assertEqual(mime, "image/jpeg")

    def test_cached_count(self):
        for sid in [1, 2, 3]:
            ref = self._mk(sid)
            ch = Chapter(index=0, title="t", url=ref.url, paragraphs=["p"])
            self.cache.save_chapter(ref, ch)
        self.assertEqual(self.cache.cached_chapter_count(), 3)

    def test_clear(self):
        ref = self._mk(1)
        ch = Chapter(index=0, title="t", url=ref.url, paragraphs=["p"])
        self.cache.save_chapter(ref, ch)
        self.cache.save_meta({"a": 1})
        self.cache.clear()
        self.assertEqual(self.cache.cached_chapter_count(), 0)
        self.assertIsNone(self.cache.load_meta())


if __name__ == "__main__":
    unittest.main()
