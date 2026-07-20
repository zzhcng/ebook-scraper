"""content_filter 单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.content_filter import (
    FilterConfig,
    compute_features,
    evaluate_chapters,
    title_hard_announcement,
)
from ebook_scraper.models import Chapter


def _ch(idx: int, title: str, paragraphs: list[str]) -> Chapter:
    return Chapter(index=idx, title=title, url=f"/x/{idx}.html", paragraphs=paragraphs)


# 构造一个"正常正文"生成器,足够长、有对话
def _make_normal_body(seed_char: str = "他", n_paragraphs: int = 40) -> list[str]:
    paras = []
    for i in range(n_paragraphs):
        if i % 3 == 0:
            paras.append(f"\u201c{seed_char}怎么可能会做出这种事情!\u201d 少年瞪大了眼睛。")
        else:
            paras.append(
                seed_char * 40 + "转身走进了洞穴,眼前的景象让他一时之间说不出话来,"
                                + "洞壁上刻满了古老的符号,散发着淡淡的荧光。"
            )
    return paras


class TestComputeFeatures(unittest.TestCase):
    def test_normal_body_metrics(self):
        ch = _ch(0, "第1章 XX", _make_normal_body())
        f = compute_features(ch)
        self.assertGreater(f.char_count, 1000)
        self.assertGreater(f.paragraph_count, 30)
        self.assertGreater(f.dialogue_chars, 5)

    def test_announcement_metrics(self):
        ch = _ch(0, "完本感言", [
            "各位读者,本书到今天正式完结了。",
            "感谢大家一路的陪伴,谢谢大家的月票、推荐票和订阅。",
            "作者会开一本新书,请大家继续支持。",
            "评论区见,再次感谢!",
        ])
        f = compute_features(ch)
        # 大量 metatext 关键词
        self.assertGreaterEqual(f.metatext_hits, 4)
        self.assertGreaterEqual(f.unique_metatext_terms, 4)
        # 字数少
        self.assertLess(f.char_count, 200)


class TestEvaluateChapters(unittest.TestCase):
    def test_normal_body_not_flagged(self):
        chapters = [_ch(i, f"第{i+1}章", _make_normal_body()) for i in range(5)]
        verdicts = evaluate_chapters(chapters)
        for v in verdicts:
            self.assertFalse(v.is_announcement, f"正文被误判为通告: {v}")

    def test_short_announcement_flagged(self):
        # 一堆正文里塞两章短通告
        chapters = [_ch(i, f"第{i+1}章", _make_normal_body()) for i in range(5)]
        chapters.append(_ch(5, "完本感言", [
            "各位读者,本书到今天正式完结了。",
            "感谢大家一路的陪伴,谢谢大家的月票、推荐票和订阅。",
            "作者会开一本新书,请大家继续支持。",
        ]))
        chapters.append(_ch(6, "手术后的第六天", [
            "更新说明:今天请假一天,请大家见谅。",
            "抱歉,本章暂时无法更新。",
        ]))
        verdicts = evaluate_chapters(chapters)
        flagged = [v for v in verdicts if v.is_announcement]
        titles_flagged = {v.title for v in flagged}
        self.assertIn("完本感言", titles_flagged)
        self.assertIn("手术后的第六天", titles_flagged)
        # 前 5 章正文不应被标记
        for v in verdicts[:5]:
            self.assertFalse(v.is_announcement)

    def test_extremely_short_chapter_flagged(self):
        chapters = [_ch(i, f"第{i+1}章", _make_normal_body()) for i in range(5)]
        chapters.append(_ch(5, "第6章 空", ["测试。"]))
        verdicts = evaluate_chapters(chapters)
        v = verdicts[-1]
        self.assertTrue(v.is_announcement)
        self.assertTrue(any("极短" in r or "过短" in r for r in v.reasons))

    def test_body_with_metatext_word_not_flagged(self):
        """
        正文里偶尔出现 metatext 词(如'感谢')不该被误伤。
        """
        paras = _make_normal_body() + [
            "\u201c谢谢你的救命之恩。\u201d 少年真诚地说。",
            "少年感谢了对方,然后转身离开。",
        ]
        ch = _ch(0, "第100章 相遇", paras)
        surrounding = [_ch(i+1, f"第{i+2}章", _make_normal_body()) for i in range(4)]
        verdicts = evaluate_chapters([ch] + surrounding)
        self.assertFalse(verdicts[0].is_announcement)

    def test_short_but_dialogue_heavy_not_flagged(self):
        """
        剧情高潮章可能字数偏少但对话密集,不该被误判。
        """
        paras = []
        for i in range(15):
            paras.append(f"\u201c第{i}句对话。\u201d")
            paras.append(f"\u201c第{i}句回复。\u201d")
        ch = _ch(0, "第X章 决战", paras)
        surrounding = [_ch(i+1, f"第{i+2}章", _make_normal_body()) for i in range(4)]
        verdicts = evaluate_chapters([ch] + surrounding)
        # 应该没被误判成通告(有大量对话)
        # 注:即使有可能因过短被打分,只要 metatext 分为 0 就总分不达标
        self.assertFalse(
            verdicts[0].is_announcement,
            f"对话密集章被误判: {verdicts[0]}",
        )

    def test_reasons_are_populated_for_announcements(self):
        chapters = [_ch(i, f"第{i+1}章", _make_normal_body()) for i in range(3)]
        chapters.append(_ch(3, "感言", [
            "感谢大家的支持,谢谢各位读者一路陪伴。",
            "本书终于完结,作者开新书了,请大家继续订阅、推荐、月票。",
        ]))
        verdicts = evaluate_chapters(chapters)
        target = [v for v in verdicts if v.title == "感言"][0]
        self.assertTrue(target.is_announcement)
        self.assertTrue(len(target.reasons) > 0)

    def test_title_hard_announcement_helper(self):
        # 强硬命中：新书推荐 / 完本感言类完整短语
        self.assertTrue(title_hard_announcement("新书《异度乐园》发啦！"))
        self.assertTrue(title_hard_announcement("新书《天道方程式》已发,求投喂！"))
        self.assertTrue(title_hard_announcement("完本感言"))
        self.assertTrue(title_hard_announcement("上架感言"))
        self.assertTrue(title_hard_announcement("作品相关"))
        # 不应命中：正文中包含相似字眼但不是硬模式
        self.assertFalse(title_hard_announcement("第123章 新书商的阴谋"))
        self.assertFalse(title_hard_announcement("第88章 完本厉害了"))
        self.assertFalse(title_hard_announcement("第1章 作品对比"))

    def test_title_hard_pattern_beats_dirty_body(self):
        """回归:站点给新书推荐页填了别的书的正文,但标题的硬模式仍应命中。"""
        chapters = [_ch(i, f"第{i+1}章", _make_normal_body()) for i in range(5)]
        chapters.append(_ch(5, "新书《天道方程式》已发,求投喂！",
                            _make_normal_body()))
        chapters.append(_ch(6, "新书《异度乐园》发啦！", _make_normal_body()))
        chapters.append(_ch(7, "完本感言", _make_normal_body()))
        verdicts = evaluate_chapters(chapters)
        flagged = {v.title for v in verdicts if v.is_announcement}
        self.assertIn("新书《天道方程式》已发,求投喂！", flagged)
        self.assertIn("新书《异度乐园》发啦！", flagged)
        self.assertIn("完本感言", flagged)
        for v in verdicts[:5]:
            self.assertFalse(v.is_announcement)


if __name__ == "__main__":
    unittest.main()