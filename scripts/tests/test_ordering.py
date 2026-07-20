"""ordering 纯逻辑单元测试(v2 —— 结构优先,不用通告关键词)。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.models import ChapterRef
from ebook_scraper.ordering import (
    annotate_chapters,
    classify_section,
    filter_by_sections,
    has_strict_main_head,
    normalize_title,
    parse_chapter_number,
    sort_chapters,
)


class TestParseChapterNumber(unittest.TestCase):
    def test_parse_arabic_chapter(self):
        self.assertEqual(parse_chapter_number("第1章 八百年后"), 1)
        self.assertEqual(parse_chapter_number("第196章 灵岳镇"), 196)
        self.assertEqual(parse_chapter_number("1.第1章 八百年后"), 1)
        self.assertEqual(parse_chapter_number("196.第196章 灵岳镇"), 196)
        self.assertEqual(parse_chapter_number("第1838章 大结局"), 1838)

    def test_parse_chinese_chapter(self):
        self.assertEqual(parse_chapter_number("第一章 起源"), 1)
        self.assertEqual(parse_chapter_number("第十章 十国天心罩"), 10)
        self.assertEqual(parse_chapter_number("第十五章"), 15)
        self.assertEqual(parse_chapter_number("第二十章"), 20)
        self.assertEqual(parse_chapter_number("第一百二十三章"), 123)
        self.assertEqual(parse_chapter_number("第一千零五章 XX"), 1005)
        self.assertEqual(parse_chapter_number("第一万零一百章"), 10100)
        self.assertEqual(parse_chapter_number("第三百九十九章 文字的力量"), 399)

    def test_parse_mixed_and_edge_cases(self):
        self.assertEqual(parse_chapter_number("番外第十八章 诸神集结"), 18)
        self.assertIsNone(parse_chapter_number("新书《元始法则》发布了！"))
        self.assertIsNone(parse_chapter_number(""))
        self.assertIsNone(parse_chapter_number(None))
        self.assertEqual(parse_chapter_number("42."), 42)


class TestStrictMainHead(unittest.TestCase):
    """收紧后的硬结构判定。"""

    def test_positive_cases(self):
        for t in [
            "第1章 乐园游戏",
            "第100章",
            "第100章:黎明",
            "第100章：黎明",
            "第一百二十三章 XX",
            "  第 12 章 空格开头",
            "第221章 迟到的通知",     # 通告字眼在正文标题里
            "第88章 关于奇迹之药的一切",
            "第一百章重返旧大陆",     # 中文数字后直接接汉字
        ]:
            self.assertTrue(has_strict_main_head(t), f"应命中: {t}")

    def test_negative_cases(self):
        for t in [
            "第一卷完结，明天休息一天",     # 卷后紧跟"完"
            "第二卷完结感言",              # 卷后紧跟"完"
            "第一卷末感言",                # 卷后紧跟"末"
            "上架感言",
            "完本感言",
            "手术后的第六天",              # "第X天" 不是章回节话卷
            "推荐一本书",
            "1.第1章 X",                   # "第1章" 不在标题最前面
            "关于本书的说明",
            "新书发布",
        ]:
            self.assertFalse(has_strict_main_head(t), f"不应命中: {t}")


class TestClassifySection(unittest.TestCase):
    def test_main(self):
        self.assertEqual(classify_section("第1章 八百年后"), "main")
        self.assertEqual(classify_section("第三百九十九章 文字的力量"), "main")
        # 关键回归:结构性 main,不看关键词
        self.assertEqual(classify_section("第221章 迟到的通知"), "main")
        self.assertEqual(classify_section("第88章 关于奇迹之药的一切"), "main")
        self.assertEqual(classify_section("第100章 请假的日子"), "main")  # 关键词不再误伤

    def test_prologue(self):
        self.assertEqual(classify_section("楔子"), "prologue")
        self.assertEqual(classify_section("序章 起源"), "prologue")
        self.assertEqual(classify_section("引子"), "prologue")

    def test_extra(self):
        self.assertEqual(classify_section("番外第十八章 诸神集结"), "extra")
        self.assertEqual(classify_section("外传：小人物"), "extra")

    def test_epilogue(self):
        self.assertEqual(classify_section("彩蛋章 左丘红婷"), "epilogue")
        self.assertEqual(classify_section("尾声"), "epilogue")

    def test_announcement_no_ch_mark(self):
        # 没有硬结构 → 全部先判为 announcement,交给 content_filter 阶段
        self.assertEqual(classify_section("完本感言"), "announcement")
        self.assertEqual(classify_section("手术后的第六天"), "announcement")
        self.assertEqual(classify_section("请假一天"), "announcement")
        self.assertEqual(classify_section("上架感言"), "announcement")
        self.assertEqual(classify_section("新书《元始法则》发布了！"), "announcement")
        self.assertEqual(classify_section("感谢诸位的月票"), "announcement")
        self.assertEqual(classify_section("推荐一本书"), "announcement")

    def test_announcement_cross_cases(self):
        # "第X卷完结" 结构不算 main（卷后紧跟"完"）→ 落到 announcement
        self.assertEqual(classify_section("第一卷完结，明天休息一天"), "announcement")
        self.assertEqual(classify_section("第二卷完结感言"), "announcement")


class TestNormalizeTitle(unittest.TestCase):
    def test_main_rewrites_to_uniform_format(self):
        self.assertEqual(
            normalize_title("第1章 乐园游戏", "main", 1),
            "第 1 章 乐园游戏",
        )
        self.assertEqual(
            normalize_title("第三百九十九章 文字的力量", "main", 399),
            "第 399 章 文字的力量",
        )
        self.assertEqual(
            normalize_title("第一章：起源", "main", 1),
            "第 1 章 起源",
        )

    def test_main_without_body_title(self):
        self.assertEqual(normalize_title("第14章", "main", 14), "第 14 章")

    def test_non_main_keeps_original(self):
        self.assertEqual(
            normalize_title("楔子 缘起", "prologue", None),
            "楔子 缘起",
        )
        self.assertEqual(
            normalize_title("番外第一章 引言", "extra", 1),
            "番外第一章 引言",
        )
        self.assertEqual(
            normalize_title("完本感言", "announcement", None),
            "完本感言",
        )


class TestSortChapters(unittest.TestCase):
    def _mk(self, title, idx, source_id=None):
        return ChapterRef(index=idx, title=title, url=f"/x/{idx}.html", source_id=source_id)

    def test_main_kept_in_order_when_titles_ordered(self):
        refs = [self._mk("第1章 甲", 0), self._mk("第2章 乙", 1), self._mk("第3章 丙", 2)]
        out = sort_chapters(refs, mode="chapter_number")
        self.assertEqual([r.title for r in out], ["第1章 甲", "第2章 乙", "第3章 丙"])

    def test_reorders_shuffled_main_chapters(self):
        refs = [
            self._mk("第10章 十", 0),
            self._mk("第1章 一", 1),
            self._mk("第2章 二", 2),
            self._mk("第一百章 百", 3),
        ]
        out = sort_chapters(refs, mode="chapter_number")
        self.assertEqual([r.title for r in out], ["第1章 一", "第2章 二", "第10章 十", "第一百章 百"])

    def test_section_ordering(self):
        refs = [
            self._mk("完本感言", 0),
            self._mk("番外第十八章 诸神集结", 1),
            self._mk("彩蛋章 左丘红婷", 2),
            self._mk("番外第一章 引言", 3),
            self._mk("第1章 八百年后", 4),
            self._mk("第2章 开启神武印记", 5),
            self._mk("楔子 缘起", 6),
        ]
        out = sort_chapters(refs, mode="chapter_number")
        sections = [r.section for r in out]
        self.assertEqual(
            sections,
            ["prologue", "main", "main", "extra", "extra", "epilogue", "announcement"],
        )

    def test_sort_uses_source_id_as_fallback(self):
        refs = [
            self._mk("手术后的第六天", 0, source_id=999),
            self._mk("请假通知", 1, source_id=100),
            self._mk("第1章 XX", 2, source_id=50),
        ]
        out = sort_chapters(refs, mode="chapter_number")
        self.assertEqual(
            [r.title for r in out],
            ["第1章 XX", "请假通知", "手术后的第六天"],
        )

    def test_main_ordering_ties_broken_by_source_id(self):
        refs = [
            self._mk("第12章 A", 0, source_id=2000),
            self._mk("第12章 B", 1, source_id=1000),
        ]
        out = sort_chapters(refs, mode="chapter_number")
        self.assertEqual([r.title for r in out], ["第12章 B", "第12章 A"])

    def test_index_is_rewritten_to_final_order(self):
        refs = [self._mk("第3章", 5), self._mk("第1章", 9)]
        out = sort_chapters(refs, mode="chapter_number")
        self.assertEqual([r.index for r in out], [0, 1])

    def test_source_id_mode_ignores_mistaken_title_number(self):
        # 模拟 22biqu 的 chapId 排序场景：标题号有误，但 chapId 正确
        refs = [
            self._mk("第150章", 0, source_id=150),
            self._mk("第200章", 1, source_id=200),
            self._mk("第165章", 2, source_id=165),  # 标题号=165，chapId=165
            self._mk("第166章", 3, source_id=166),
        ]
        # source_id 模式：按 chapId 排序 → 150, 165, 166, 200
        out_sid = sort_chapters(refs, mode="source_id")
        self.assertEqual([r.source_id for r in out_sid], [150, 165, 166, 200])
        # chapter_number 模式：按标题号排序 → 150, 165, 166, 200（恰好相同）
        out_cn = sort_chapters(refs, mode="chapter_number")
        self.assertEqual([r.source_id for r in out_cn], [150, 165, 166, 200])
        # 关键场景：标题号与 chapId 错位
        refs2 = [
            self._mk("第1章", 0, source_id=300),   # 标题说第1章，实际 chapId=300
            self._mk("第100章", 1, source_id=100),  # 标题说第100章，实际 chapId=100
        ]
        out_sid2 = sort_chapters(refs2, mode="source_id")
        out_cn2 = sort_chapters(refs2, mode="chapter_number")
        # source_id 模式：按 chapId 排序 → 100, 300
        self.assertEqual([r.source_id for r in out_sid2], [100, 300])
        # chapter_number 模式：按标题号排序 → 1, 100
        self.assertEqual([r.source_id for r in out_cn2], [300, 100])  # 标题号 1 < 100，但 chapId 300 > 100


class TestFilterBySections(unittest.TestCase):
    def _mk(self, title):
        return ChapterRef(index=0, title=title, url="/x", section=classify_section(title))

    def test_default_filter_removes_announcements(self):
        refs = [
            self._mk("楔子 缘起"),
            self._mk("第1章 甲"),
            self._mk("第一卷完结，明天休息一天"),
            self._mk("手术后的第六天"),
            self._mk("完本感言"),
            self._mk("番外第一章"),
        ]
        kept = filter_by_sections(refs)
        titles = [r.title for r in kept]
        self.assertIn("楔子 缘起", titles)
        self.assertIn("第1章 甲", titles)
        self.assertIn("番外第一章", titles)
        self.assertNotIn("完本感言", titles)
        self.assertNotIn("手术后的第六天", titles)
        self.assertNotIn("第一卷完结，明天休息一天", titles)

    def test_include_everything(self):
        refs = [self._mk("完本感言"), self._mk("第1章 A")]
        kept = filter_by_sections(refs, include=("prologue", "main", "extra", "epilogue", "announcement"))
        self.assertEqual(len(kept), 2)


class TestAnnotate(unittest.TestCase):
    def test_annotate_sets_section(self):
        r = ChapterRef(index=0, title="第1章 甲", url="/x")
        out = annotate_chapters([r])
        self.assertEqual(out[0].section, "main")

        r2 = ChapterRef(index=1, title="完本感言", url="/y")
        out2 = annotate_chapters([r2])
        self.assertEqual(out2[0].section, "announcement")


if __name__ == "__main__":
    unittest.main()
