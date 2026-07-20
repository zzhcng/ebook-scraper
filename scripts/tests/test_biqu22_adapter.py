"""Biqu22Adapter 单元测试（用真实 HTML 快照 fixture）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.adapters.biqu22 import Biqu22Adapter

FIX = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class TestBiquSearch(unittest.TestCase):
    def setUp(self):
        self.a = Biqu22Adapter()

    def test_build_search_request(self):
        req = self.a.build_search_request("万古神帝")
        self.assertEqual(req.method, "POST")
        self.assertEqual(req.url, "https://www.22biqu.com/ss/")
        self.assertEqual(req.data, {"searchkey": "万古神帝"})

    def test_build_search_request_empty_raises(self):
        with self.assertRaises(ValueError):
            self.a.build_search_request("")

    def test_parse_search_results(self):
        html = read_fixture("biqu22_search_wgsd.html")
        hits = self.a.parse_search_results(html)
        self.assertGreater(len(hits), 5)
        # 精确校验其中一条
        wgsd = next(h for h in hits if h.book_id == "biqu100")
        self.assertEqual(wgsd.title, "万古神帝")
        self.assertEqual(wgsd.author, "飞天鱼")
        self.assertEqual(wgsd.url, "https://www.22biqu.com/biqu100/")
        self.assertEqual(wgsd.source, "biqu22")
        # 所有 hit 都有 book_id 和 title 和 source
        for h in hits:
            self.assertTrue(h.book_id.startswith("biqu"))
            self.assertTrue(h.title)
            self.assertTrue(h.url.endswith("/"))
            self.assertTrue(h.source)


class TestBiquBookPage(unittest.TestCase):
    def setUp(self):
        self.a = Biqu22Adapter()

    def test_build_book_url_from_id(self):
        self.assertEqual(
            self.a.build_book_url("biqu100"),
            "https://www.22biqu.com/biqu100/",
        )
        # 纯数字也应自动加前缀
        self.assertEqual(
            self.a.build_book_url("100"),
            "https://www.22biqu.com/biqu100/",
        )

    def test_parse_book_page_metadata(self):
        html = read_fixture("biqu22_book_biqu100.html")
        meta = self.a.parse_book_page(html, "https://www.22biqu.com/biqu100/")
        self.assertEqual(meta.book_id, "biqu100")
        self.assertEqual(meta.title, "万古神帝")
        self.assertEqual(meta.author, "飞天鱼")
        self.assertIn("八百年前", meta.description)
        self.assertTrue(meta.cover_url.startswith("http"))
        self.assertIn("22biqu.com", meta.cover_url)

    def test_parse_book_page_chapters_main_flow(self):
        html = read_fixture("biqu22_book_biqu100.html")
        meta = self.a.parse_book_page(html, "https://www.22biqu.com/biqu100/")
        titles = [c.title for c in meta.chapters]
        # 第一章 & 第二章存在，且顺序正确（adapter 会剥掉 "1." "2." 之类的目录序号前缀）
        self.assertIn("第1章 八百年后", titles)
        self.assertIn("第2章 开启神武印记", titles)
        self.assertLess(titles.index("第1章 八百年后"), titles.index("第2章 开启神武印记"))
        # 章节 URL 全站相对/绝对都补全成绝对 URL
        for c in meta.chapters[:5]:
            self.assertTrue(c.url.startswith("https://www.22biqu.com/biqu100/"))
            self.assertTrue(c.url.endswith(".html"))

    def test_parse_book_page_chapters_have_source_id(self):
        # source_id 是 URL 里的数字，用作鲁棒排序的兜底 key
        html = read_fixture("biqu22_book_biqu100.html")
        meta = self.a.parse_book_page(html, "https://www.22biqu.com/biqu100/")
        first = next(c for c in meta.chapters if c.title == "第1章 八百年后")
        second = next(c for c in meta.chapters if c.title == "第2章 开启神武印记")
        self.assertEqual(first.source_id, 10849559)
        self.assertEqual(second.source_id, 10849570)
        self.assertGreater(second.source_id, first.source_id)

    def test_parse_book_page_short_book_no_extra_toc(self):
        # 中短篇的简单断言：extra_toc_urls 只包含当前已在本页之外的分页
        html = read_fixture("biqu22_book_biqu100.html")
        meta = self.a.parse_book_page(html, "https://www.22biqu.com/biqu100/")
        # 当前页 /biqu100/ 不应出现在 extra 里
        self.assertNotIn("https://www.22biqu.com/biqu100/", meta.extra_toc_urls)
        # 万古神帝实际多达 4226 章，应有分页
        self.assertGreater(len(meta.extra_toc_urls), 0)
        for u in meta.extra_toc_urls[:5]:
            self.assertRegex(u, r"^https://www\.22biqu\.com/biqu100/\d+/$")

    def test_parse_extra_toc_page_chapters(self):
        # 万相之王 /biqu1046/2/ ：第201-400章
        html = read_fixture("biqu22_book_biqu1046_p2.html")
        chapters = self.a.parse_extra_toc_page(html, "https://www.22biqu.com/biqu1046/2/")
        titles = [c.title for c in chapters]
        # 应包含 201-400 段的一些章节
        self.assertTrue(any("第201章" in t or "第398章" in t or "第400章" in t for t in titles))


class TestBiquChapterPage(unittest.TestCase):
    def setUp(self):
        self.a = Biqu22Adapter()

    def test_chapter_first_page_has_next_page(self):
        html = read_fixture("biqu22_ch_10849559_p1.html")
        res = self.a.parse_chapter_page(
            html, "https://www.22biqu.com/biqu100/10849559.html"
        )
        # 章内分页：next_page_url 指向 _2.html
        self.assertEqual(
            res.next_page_url,
            "https://www.22biqu.com/biqu100/10849559_2.html",
        )
        self.assertGreater(len(res.paragraphs), 3)
        joined = "\n".join(res.paragraphs)
        # 第一段的章节标题应该被剥掉
        self.assertFalse(joined.startswith("第1章"))
        self.assertIn("池瑶", joined)

    def test_chapter_last_page_no_next(self):
        # 章节页最后一页的 next_url 会指向下一章 → 我们必须识别成 None
        html = read_fixture("biqu22_ch_10849559_p2.html")
        res = self.a.parse_chapter_page(
            html, "https://www.22biqu.com/biqu100/10849559_2.html"
        )
        self.assertIsNone(res.next_page_url, "最后一页不应有章内 next_page_url")
        self.assertGreater(len(res.paragraphs), 3)


if __name__ == "__main__":
    unittest.main()
