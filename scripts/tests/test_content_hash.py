"""测试 `content_hash` 纯逻辑模块。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.content_hash import (
    ContentHashRecord,
    VerificationReport,
    compute_chapter_hash,
    compute_chapter_stats,
)


class TestComputeChapterHash(unittest.TestCase):
    def test_same_content_same_hash(self):
        h1 = compute_chapter_hash("第1章", ["a", "b", "c"])
        h2 = compute_chapter_hash("第1章", ["a", "b", "c"])
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)  # SHA256 hex length

    def test_different_content_different_hash(self):
        h1 = compute_chapter_hash("第1章", ["hello"])
        h2 = compute_chapter_hash("第1章", ["world"])
        self.assertNotEqual(h1, h2)

    def test_different_title_different_hash(self):
        h1 = compute_chapter_hash("第1章", ["text"])
        h2 = compute_chapter_hash("第2章", ["text"])
        self.assertNotEqual(h1, h2)

    def test_empty_paragraphs(self):
        h = compute_chapter_hash("title", [])
        self.assertEqual(len(h), 64)
        # empty content should still produce a hash
        h2 = compute_chapter_hash("title", [])
        self.assertEqual(h, h2)


class TestComputeChapterStats(unittest.TestCase):
    def test_basic(self):
        h, para_count, char_count = compute_chapter_stats("t", ["a", "bc", ""])
        self.assertEqual(len(h), 64)
        self.assertEqual(para_count, 3)
        # char_count counts normalized paragraph text only (no title): "a\nbc\n" = 5 chars
        self.assertEqual(char_count, 5)

    def test_empty(self):
        h, para_count, char_count = compute_chapter_stats("t", [])
        self.assertEqual(para_count, 0)
        self.assertEqual(char_count, 0)  # empty paragraphs = empty normalized text


class TestContentHashRecord(unittest.TestCase):
    def test_changed_true(self):
        r = ContentHashRecord(source_id=1, title="t", url="u",
                               content_hash="abc", cached_hash="abc")
        self.assertFalse(r.changed)

    def test_changed_false(self):
        r = ContentHashRecord(source_id=1, title="t", url="u",
                               content_hash="abc", cached_hash="def")
        self.assertTrue(r.changed)

    def test_changed_no_hashes(self):
        r = ContentHashRecord(source_id=1, title="t", url="u")
        self.assertFalse(r.changed)

    def test_empty(self):
        r = ContentHashRecord(source_id=1, title="t", url="u",
                               paragraph_count=0)
        self.assertTrue(r.empty)
        r2 = ContentHashRecord(source_id=1, title="t", url="u",
                                paragraph_count=1, character_count=0)
        self.assertTrue(r2.empty)
        r3 = ContentHashRecord(source_id=1, title="t", url="u",
                                paragraph_count=1, character_count=10)
        self.assertFalse(r3.empty)


class TestVerificationReport(unittest.TestCase):
    def test_ok_when_clean(self):
        r = VerificationReport(total_chapters=10, verified_ok=10)
        self.assertTrue(r.ok)
        self.assertEqual(r.summary(), "total=10 ok=10")

    def test_not_ok_when_changed(self):
        r = VerificationReport(total_chapters=10, verified_ok=8,
                                changed=[ContentHashRecord(source_id=1, title="t1", url="u")])
        self.assertFalse(r.ok)

    def test_not_ok_when_empty(self):
        r = VerificationReport(total_chapters=10, verified_ok=9,
                                empty=[ContentHashRecord(source_id=2, title="t2", url="u")])
        self.assertFalse(r.ok)

    def test_summary_with_changed(self):
        r = VerificationReport(total_chapters=10, verified_ok=8,
                                changed=[ContentHashRecord(source_id=1, title="ch1", url="u"),
                                         ContentHashRecord(source_id=2, title="ch2", url="u")])
        s = r.summary()
        self.assertIn("changed=2", s)
        self.assertIn("ch1", s)
        self.assertIn("ch2", s)


if __name__ == "__main__":
    unittest.main()
