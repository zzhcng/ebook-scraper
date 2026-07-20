"""多源搜索逻辑纯函数测试（不依赖网络）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.engine import group_candidates
from ebook_scraper.models import SearchHit


class TestGroupCandidates(unittest.TestCase):
    def test_exact_match_ranks_first(self):
        hits = [
            SearchHit("b1", "Python 教程", author="A", source="s1"),
            SearchHit("b2", "Python 教程详解", author="B", source="s2"),
        ]
        ranked = group_candidates(hits, "Python 教程")
        self.assertEqual(ranked[0][1].book_id, "b1")

    def test_prefix_match_ranks_above_substring(self):
        hits = [
            SearchHit("b1", "Python 教程", author="A", source="s1"),
            SearchHit("b2", "学 Python 教程", author="B", source="s2"),
        ]
        ranked = group_candidates(hits, "Python 教程")
        self.assertEqual(ranked[0][1].book_id, "b1")

    def test_author_match_preferred_within_same_tier(self):
        hits = [
            SearchHit("b1", "Python 教程", author="B", source="s1"),
            SearchHit("b2", "Python 教程", author="A", source="s2"),
        ]
        ranked = group_candidates(hits, "Python 教程", author="A")
        self.assertEqual(ranked[0][1].book_id, "b2")

    def test_no_match_returns_sorted_by_source(self):
        hits = [
            SearchHit("b1", "Something", author="A", source="s2"),
            SearchHit("b2", "Else", author="B", source="s1"),
        ]
        ranked = group_candidates(hits, "ZZZ")
        self.assertEqual(len(ranked), 2)
        # 都是 tscore=3，按 source 字母序
        self.assertEqual(ranked[0][1].book_id, "b2")  # s1 < s2

    def test_empty_input_returns_empty(self):
        self.assertEqual(group_candidates([], "anything"), [])

    def test_multiple_sources_same_title(self):
        hits = [
            SearchHit("b1", "天道方程式", author="二目", source="biqu22"),
            SearchHit("b2", "天道方程式", author="二目", source="biqu33"),
        ]
        ranked = group_candidates(hits, "天道方程式", author="二目")
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0][1].source, "biqu22")
        self.assertEqual(ranked[1][1].source, "biqu33")

    def test_title_variants_not_exact(self):
        hits = [
            SearchHit("b1", "Python 教程", author="A", source="s1"),
            SearchHit("b2", "Python教程", author="B", source="s2"),
        ]
        ranked = group_candidates(hits, "Python 教程")
        # 精确匹配优先
        self.assertEqual(ranked[0][1].book_id, "b1")


if __name__ == "__main__":
    unittest.main()
