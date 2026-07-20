"""engine 内部配对逻辑 —— 验证 index 匹配而非位置匹配。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.models import Chapter, ChapterRef
from ebook_scraper.ordering import normalize_title, parse_chapter_number


def pair_chapters_and_refs(
    refs: list[ChapterRef],
    chapters: list[Chapter],
    normalize_titles: bool = True,
) -> list[tuple[ChapterRef, Chapter]]:
    """用 index 匹配 ref 和 chapter（而非 zip 位置配对联）。"""
    ch_by_idx = {c.index: c for c in chapters}
    pairs: list[tuple[ChapterRef, Chapter]] = []
    for ref in refs:
        ch = ch_by_idx.get(ref.index)
        if ch is None:
            continue
        ref_out = ChapterRef(index=len(pairs), title=ref.title, url=ref.url,
                             source_id=ref.source_id, section=ref.section)
        ch_out = Chapter(index=len(pairs), title=ch.title, url=ch.url,
                         paragraphs=list(ch.paragraphs))
        if normalize_titles:
            num = parse_chapter_number(ref.title)
            ch_out.title = normalize_title(ref.title, ref.section or "main", num)
        pairs.append((ref_out, ch_out))
    return pairs


def _r(idx: int, title: str) -> ChapterRef:
    return ChapterRef(index=idx, title=title, url=f"/x/{idx}.html", source_id=idx)


def _c(idx: int, title: str) -> Chapter:
    return Chapter(index=idx, title=title, url=f"/x/{idx}.html",
                   paragraphs=[f"para {idx} a", f"para {idx} b"])


class TestPairChaptersAndRefs(unittest.TestCase):
    def test_normal_case_same_length(self):
        refs = [_r(0, "第1章 A"), _r(1, "第2章 B"), _r(2, "第3章 C")]
        chs = [_c(0, "第1章 A"), _c(1, "第2章 B"), _c(2, "第3章 C")]
        pairs = pair_chapters_and_refs(refs, chs)
        self.assertEqual(len(pairs), 3)
        for i, (ref, ch) in enumerate(pairs):
            self.assertEqual(ref.index, i)
            self.assertEqual(ch.index, i)

    def test_chapter_failed_to_fetch_missing_index(self):
        """模拟第 2 章(index=1)抓取失败,chapters 缺少 index=1 的条目。"""
        refs = [_r(0, "第1章 A"), _r(1, "第2章 B"), _r(2, "第3章 C")]
        # chapters 只有 index=0 和 index=2(第2章失败)
        chs = [_c(0, "第1章 A"), _c(2, "第3章 C")]
        pairs = pair_chapters_and_refs(refs, chs)
        self.assertEqual(len(pairs), 2)
        # pair 0: ref index=0 + ch index=0 ✅
        self.assertEqual(pairs[0][0].index, 0)
        self.assertEqual(pairs[0][1].index, 0)
        self.assertIn("第1章", pairs[0][0].title)
        # pair 1: ref index=2 + ch index=2 ✅(不是 ref index=1)
        self.assertEqual(pairs[1][0].index, 1)
        self.assertEqual(pairs[1][1].index, 1)
        self.assertIn("第3章", pairs[1][0].title)
        # 确认不会错误地把 ref[1] (第2章) 和 ch[1] (第3章 C) 配对

    def test_content_filter_drops_some(self):
        """模拟内容过滤剔除 index=1 的章节。"""
        refs = [_r(0, "第1章 A"), _r(1, "手术后的第六天"), _r(2, "第2章 B")]
        chs = [_c(0, "第1章 A"), _c(1, "手术后的第六天"), _c(2, "第2章 B")]
        # 模拟过滤后:去掉 index=1
        drop_indexes = {1}
        kept_refs = [r for r in refs if r.index not in drop_indexes]
        kept_chs = [c for c in chs if c.index not in drop_indexes]
        pairs = pair_chapters_and_refs(kept_refs, kept_chs)
        self.assertEqual(len(pairs), 2)
        # pair 0: ref index=0 + ch index=0 ✅
        self.assertEqual(pairs[0][0].index, 0)
        self.assertEqual(pairs[0][1].index, 0)
        self.assertIn("第1章", pairs[0][0].title)
        # pair 1: ref index=2 + ch index=2 ✅
        self.assertEqual(pairs[1][0].index, 1)
        self.assertEqual(pairs[1][1].index, 1)
        self.assertIn("第2章", pairs[1][0].title)

    def test_both_failure_and_filter_combined(self):
        """复杂场景:index=1 抓取失败,index=2 被过滤剔除。"""
        refs = [_r(0, "第1章"), _r(1, "第2章"), _r(2, "手术后的第六天")]
        # index=1 抓取失败 → chapters 中没有它
        # index=0 和 index=2 抓取成功
        chs = [_c(0, "第1章"), _c(2, "手术后的第六天")]
        # 内容过滤:剔除 index=2
        drop_indexes = {2}
        kept_refs = [r for r in refs if r.index not in drop_indexes]
        kept_chs = [c for c in chs if c.index not in drop_indexes]
        pairs = pair_chapters_and_refs(kept_refs, kept_chs)
        # kept_refs: [index=0 第1章, index=1 第2章]
        # kept_chs: [index=0 第1章]
        # zip 对齐 → 会把 ref index=0 和 ch index=0 正确配对,
        # 然后 ref index=1 和 ch index=1 (不存在,zip 截断)
        # 但如果 chapters 只有 index=0,zip(kept_refs, kept_chs) = [(ref0,ch0)]
        # index 匹配也是 [(ref0,ch0)] —— 但由于 zip 截断了 ref index=1,不会产生错误配对
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0][0].index, 0)
        self.assertIn("第1章", pairs[0][0].title)

    def test_index_matching_not_positional(self):
        """核心回归:排序后 index 不是连续的 0,1,2 时不会按位置错配。"""
        # 排序后: index=5 某章 + index=8 某章,中间 index=6,7 失败
        refs = [_r(5, "第5章 A"), _r(8, "第8章 B")]
        chs = [_c(5, "第5章 A"), _c(8, "第8章 B")]
        pairs = pair_chapters_and_refs(refs, chs)
        self.assertEqual(len(pairs), 2)
        self.assertIn("第5章", pairs[0][0].title)
        self.assertIn("第8章", pairs[1][0].title)
        # 确认章节内容正确匹配
        self.assertIn("para 5 a", pairs[0][1].paragraphs[0])
        self.assertIn("para 8 b", pairs[1][1].paragraphs[1])

    def test_title_normalization_applied(self):
        refs = [_r(0, "第42章 决战")]
        chs = [_c(0, "第42章 决战")]
        pairs = pair_chapters_and_refs(refs, chs)
        self.assertEqual(pairs[0][1].title, "第 42 章 决战")

    def test_title_normalization_skipped_when_disabled(self):
        refs = [_r(0, "第42章 决战")]
        chs = [_c(0, "第42章 决战")]
        pairs = pair_chapters_and_refs(refs, chs, normalize_titles=False)
        self.assertEqual(pairs[0][1].title, "第42章 决战")


if __name__ == "__main__":
    unittest.main()
