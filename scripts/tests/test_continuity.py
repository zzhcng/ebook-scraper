"""continuity 单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.continuity import (
    _compact,
    check_continuity,
    check_section,
    format_report,
    is_all_ok,
)
from ebook_scraper.models import ChapterRef
from ebook_scraper.ordering import annotate_chapters, sort_chapters


def _mk(title: str, idx: int = 0, source_id: int | None = None, section: str = "main"):
    return ChapterRef(
        index=idx, title=title, url=f"/x/{idx}.html",
        source_id=source_id, section=section,
    )


class TestCompact(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(_compact([]), "")

    def test_single(self):
        self.assertEqual(_compact([5]), "5")

    def test_range(self):
        self.assertEqual(_compact([1, 2, 3, 4, 5]), "1-5")

    def test_multi_ranges(self):
        self.assertEqual(_compact([1, 2, 3, 7, 8, 10]), "1-3,7-8,10")

    def test_dedup_and_sort(self):
        self.assertEqual(_compact([3, 1, 2, 3, 5]), "1-3,5")


class TestCheckSection(unittest.TestCase):
    def test_perfect_continuous(self):
        refs = [_mk(f"第{i}章 X", idx=i-1, source_id=i*10) for i in range(1, 11)]
        r = check_section(refs, "main")
        self.assertEqual(r.total, 10)
        self.assertEqual(r.min_number, 1)
        self.assertEqual(r.max_number, 10)
        self.assertEqual(r.missing_numbers, [])
        self.assertEqual(r.duplicate_numbers, [])
        self.assertTrue(r.ok)

    def test_missing_numbers(self):
        refs = [_mk(f"第{i}章 X", idx=n, source_id=i*10)
                for n, i in enumerate([1, 2, 3, 5, 6, 8, 10])]
        r = check_section(refs, "main")
        self.assertEqual(r.missing_numbers, [4, 7, 9])
        self.assertFalse(r.ok)

    def test_duplicates(self):
        refs = [
            _mk("第1章 A", idx=0, source_id=10),
            _mk("第2章 B", idx=1, source_id=20),
            _mk("第2章 B'", idx=2, source_id=25),
            _mk("第3章 C", idx=3, source_id=30),
        ]
        r = check_section(refs, "main")
        self.assertEqual(r.duplicate_numbers, [2])
        self.assertEqual(r.duplicate_titles[0][0], 2)
        self.assertFalse(r.ok)

    def test_unnumbered(self):
        refs = [
            _mk("第1章 A", idx=0),
            _mk("手术后的第六天", idx=1),
            _mk("第2章 B", idx=2),
        ]
        r = check_section(refs, "main")
        self.assertEqual(r.with_number, 2)
        self.assertEqual(r.without_number, 1)
        self.assertIn("手术后的第六天", r.unnumbered_titles)
        self.assertFalse(r.ok)

    def test_source_id_regression(self):
        refs = [
            _mk("第1章", idx=0, source_id=100),
            _mk("第2章", idx=1, source_id=200),
            _mk("第3章", idx=2, source_id=150),  # 回退
            _mk("第4章", idx=3, source_id=300),
        ]
        r = check_section(refs, "main")
        self.assertEqual(len(r.source_id_regressions), 1)
        prev_title, prev_sid, curr_title, curr_sid = r.source_id_regressions[0]
        self.assertEqual(prev_sid, 200)
        self.assertEqual(curr_sid, 150)
        self.assertFalse(r.ok)

    def test_source_id_monotonic_descending_is_ok(self):
        # 部分站点（如 xbiquge99）早写晚发，后发布章节 id 反而更小。
        # 全程单调下降应视为正常，不报 source_id_regressions。
        refs = [
            _mk("第1章", idx=0, source_id=1000),
            _mk("第2章", idx=1, source_id=900),
            _mk("第3章", idx=2, source_id=800),
            _mk("第4章", idx=3, source_id=700),
        ]
        r = check_section(refs, "main")
        self.assertEqual(len(r.source_id_regressions), 0)
        self.assertTrue(r.ok)

    def test_multi_section(self):
        refs = [
            _mk("楔子 缘起", idx=0, source_id=1, section="prologue"),
            _mk("第1章 甲", idx=1, source_id=10, section="main"),
            _mk("第2章 乙", idx=2, source_id=20, section="main"),
            _mk("第4章 丁", idx=3, source_id=40, section="main"),
            _mk("番外第一章 X", idx=4, source_id=50, section="extra"),
        ]
        reports = check_continuity(refs)
        self.assertIn("prologue", reports)
        self.assertIn("main", reports)
        self.assertIn("extra", reports)
        # main 缺 3 号
        self.assertEqual(reports["main"].missing_numbers, [3])
        self.assertFalse(is_all_ok(reports))
        # 输出格式化不崩
        text = format_report(reports, verbose=True)
        self.assertIn("main", text)

    def test_all_ok(self):
        refs = [
            _mk("第1章 A", idx=0, source_id=10),
            _mk("第2章 B", idx=1, source_id=20),
            _mk("第3章 C", idx=2, source_id=30),
        ]
        reports = check_continuity(refs)
        self.assertTrue(is_all_ok(reports))

    def test_uses_normalized_titles_too(self):
        # 规范化过的标题(如"第 1 章 XX")也应该能解析出章节号
        refs = [
            _mk("第 1 章 A", idx=0, source_id=10),
            _mk("第 2 章 B", idx=1, source_id=20),
            _mk("第 3 章 C", idx=2, source_id=30),
        ]
        reports = check_continuity(refs)
        self.assertTrue(is_all_ok(reports))

    def test_outliers_only_when_anomaly(self):
        # 位置偏差检测：标题号偏离位置序号 >100 的标记为离群
        # 第 1,2,1499,1889 章 → 第 3 章实际是 1499(偏离 +1496)，第 4 章是 1889(偏离 +1885)
        refs = [
            _mk("第1章", idx=0, source_id=10),
            _mk("第2章", idx=1, source_id=20),
            _mk("第1499章", idx=2, source_id=30),  # 偏离 +1496 >100
            _mk("第1889章", idx=3, source_id=40),  # 偏离 +1885 >100
        ]
        reports = check_continuity(refs)
        self.assertIn(1499, reports["main"].outlier_numbers)
        self.assertIn(1889, reports["main"].outlier_numbers)
        # title_mismatches 也应记录（ informational ）
        self.assertEqual(len(reports["main"].title_mismatches), 2)

    def test_no_false_outliers_for_normal_large_book(self):
        # 正常大编号书 1..1497，标题号与位置完全一致
        refs = [_mk(f"第{i}章", idx=i - 1, source_id=i) for i in range(1, 1498)]
        reports = check_continuity(refs)
        self.assertTrue(is_all_ok(reports))
        self.assertEqual(reports["main"].outlier_numbers, [])
        self.assertEqual(reports["main"].title_mismatches, [])


if __name__ == "__main__":
    unittest.main()
