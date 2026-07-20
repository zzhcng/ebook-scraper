"""Xbiquge99Adapter 单元测试（用真实 HTML 快照 fixture）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.adapters.xbiquge99 import Xbiquge99Adapter

FIX = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


BOOK_ID = "1767147279"
BASE = "https://m.xbiquge99.cc"


class TestXbiqugeSearch(unittest.TestCase):
    def setUp(self):
        self.a = Xbiquge99Adapter()

    def test_build_search_request(self):
        req = self.a.build_search_request("修真十万年")
        self.assertEqual(req.method, "GET")
        self.assertEqual(req.url, f"{BASE}/s")
        self.assertEqual(req.params, {"q": "修真十万年"})

    def test_build_search_request_empty_raises(self):
        with self.assertRaises(ValueError):
            self.a.build_search_request("   ")

    def test_parse_search_results(self):
        html = read_fixture("xbiquge99_search_xzsw.html")
        hits = self.a.parse_search_results(html)
        self.assertGreaterEqual(len(hits), 1)
        hit = next(h for h in hits if h.book_id == BOOK_ID)
        self.assertEqual(hit.title, "修真十万年")
        self.assertEqual(hit.author, "风莫宇")
        self.assertEqual(hit.url, f"{BASE}/book/{BOOK_ID}/")
        self.assertEqual(hit.source, "xbiquge99")
        self.assertIn("这里我包场了", hit.latest_chapter)


class TestXbiqugeBookPage(unittest.TestCase):
    def setUp(self):
        self.a = Xbiquge99Adapter()

    def test_build_book_url(self):
        self.assertEqual(
            self.a.build_book_url(BOOK_ID),
            f"{BASE}/book/{BOOK_ID}/",
        )
        with self.assertRaises(ValueError):
            self.a.build_book_url("biqu100")

    def test_parse_book_page_metadata(self):
        html = read_fixture("xbiquge99_book_1767147279.html")
        meta = self.a.parse_book_page(html, f"{BASE}/book/{BOOK_ID}/")
        self.assertEqual(meta.book_id, BOOK_ID)
        self.assertEqual(meta.title, "修真十万年")
        self.assertEqual(meta.author, "风莫宇")
        self.assertIn("练气期", meta.description)
        self.assertIn("叶尘", meta.description)
        self.assertTrue(meta.cover_url.startswith("http"))
        # 主页不含完整目录，chapters 应为空
        self.assertEqual(meta.chapters, [])
        # 应有一个指向 all.html 的 extra_toc_url
        self.assertIn(f"{BASE}/book/{BOOK_ID}/all.html", meta.extra_toc_urls)

    def test_parse_extra_toc_page_all_chapters(self):
        html = read_fixture("xbiquge99_book_1767147279_all.html")
        chapters = self.a.parse_extra_toc_page(html, f"{BASE}/book/{BOOK_ID}/all.html")
        # 122 章
        self.assertEqual(len(chapters), 122)
        titles = [c.title for c in chapters]
        # 剥掉了 "1、" 前缀
        self.assertEqual(titles[0], "第一章 吾为何名")
        self.assertEqual(titles[1], "第二章 百年于我，弹指一挥间")
        self.assertEqual(titles[-1], "第一百二十二章 这里我包场了")
        # source_id 是章节页 URL 里的数字
        first = chapters[0]
        self.assertEqual(first.source_id, 982103268)
        self.assertEqual(
            first.url,
            f"{BASE}/book/{BOOK_ID}/982103268.html",
        )

    def test_parse_extra_toc_page_fixes_missing_di_prefix(self):
        # 目录里存在漏字："27、二十七章 这货..." / "64、六十四章 上门..."
        # adapter 需把"第"补回，否则 classify_section 会归为 announcement 被过滤
        html = read_fixture("xbiquge99_book_1767147279_all.html")
        chapters = self.a.parse_extra_toc_page(html, f"{BASE}/book/{BOOK_ID}/all.html")
        titles = [c.title for c in chapters]
        self.assertIn("第二十七章 这货还能躲过子弹", titles)
        self.assertIn("第六十四章 上门寻仇被反杀", titles)


class TestXbiqugeChapterPage(unittest.TestCase):
    def setUp(self):
        self.a = Xbiquge99Adapter()

    def test_chapter_first_page_has_next_page(self):
        html = read_fixture("xbiquge99_ch_982103268_p1.html")
        res = self.a.parse_chapter_page(
            html, f"{BASE}/book/{BOOK_ID}/982103268.html"
        )
        # 章内分页：next_page_url 指向 _2.html
        self.assertEqual(
            res.next_page_url,
            f"{BASE}/book/{BOOK_ID}/982103268_2.html",
        )
        self.assertGreater(len(res.paragraphs), 5)
        joined = "\n".join(res.paragraphs)
        # 第一段的章节标题不应保留
        self.assertFalse(joined.startswith("第一章"))
        # 关键剧情词
        self.assertIn("叶尘", joined)
        # "本章未完" 提示不应保留
        self.assertNotIn("本章未完", joined)

    def test_chapter_last_page_no_next(self):
        html = read_fixture("xbiquge99_ch_982103268_p2.html")
        res = self.a.parse_chapter_page(
            html, f"{BASE}/book/{BOOK_ID}/982103268_2.html"
        )
        # 最后一页 pb_next 指向下一章 (982103245.html)，应识别为 None
        self.assertIsNone(res.next_page_url)
        self.assertGreater(len(res.paragraphs), 3)
        joined = "\n".join(res.paragraphs)
        # "本章完" 提示不应保留
        self.assertNotIn("本章完", joined)


if __name__ == "__main__":
    unittest.main()
