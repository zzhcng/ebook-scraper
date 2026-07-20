"""CrawlerConfig 与 adapter 集成测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from ebook_scraper.adapters.base import SiteAdapter
from ebook_scraper.adapters.biqu22 import Biqu22Adapter
from ebook_scraper.crawler_config import CrawlerConfig
from ebook_scraper.async_fetcher import AsyncFetcherConfig


class DummyAdapter(SiteAdapter):
    name = "dummy"

    def build_search_request(self, keyword: str):
        raise NotImplementedError

    def parse_search_results(self, html: str):
        raise NotImplementedError

    def build_book_url(self, book_id: str):
        raise NotImplementedError

    def parse_book_page(self, html: str, current_url: str):
        raise NotImplementedError

    def parse_chapter_page(self, html: str, current_url: str):
        raise NotImplementedError


class TestCrawlerConfigDefaults(unittest.TestCase):
    def test_default_values(self):
        cc = CrawlerConfig()
        self.assertEqual(cc.concurrency, 8)
        self.assertEqual(cc.inter_request_delay, 0.0)
        self.assertEqual(cc.max_retries, 5)
        self.assertEqual(cc.backoff, 0.6)
        self.assertEqual(cc.backoff_cap, 8.0)
        self.assertFalse(cc.rotate_user_agent)
        self.assertEqual(cc.connector_limit_multiplier, 2)
        self.assertEqual(cc.connector_ttl_dns_cache, 10.0)

    def test_custom_values(self):
        cc = CrawlerConfig(concurrency=16, max_retries=2, backoff=0.3)
        self.assertEqual(cc.concurrency, 16)
        self.assertEqual(cc.max_retries, 2)
        self.assertEqual(cc.backoff, 0.3)


class TestBiqu22CrawlerConfig(unittest.TestCase):
    def setUp(self):
        self.a = Biqu22Adapter()

    def test_has_crawler_config(self):
        self.assertIsInstance(self.a.crawler_config, CrawlerConfig)

    def test_biqu22_lenient_settings(self):
        cc = self.a.crawler_config
        self.assertEqual(cc.concurrency, 16)
        self.assertEqual(cc.inter_request_delay, 0.0)
        self.assertEqual(cc.max_retries, 3)
        self.assertEqual(cc.backoff, 0.4)
        self.assertLess(cc.backoff, 0.6)  # 更激进
        self.assertFalse(cc.rotate_user_agent)
        self.assertIn("22biqu", cc.notes)

    def test_build_fetcher_config_maps_correctly(self):
        cfg = self.a.build_fetcher_config()
        self.assertIsInstance(cfg, AsyncFetcherConfig)
        self.assertEqual(cfg.concurrency, 16)
        self.assertEqual(cfg.max_retries, 3)
        self.assertEqual(cfg.backoff, 0.4)
        self.assertEqual(cfg.backoff_cap, 5.0)
        self.assertEqual(cfg.inter_request_delay, 0.0)


class TestBaseAdapterCrawlerConfig(unittest.TestCase):
    def test_default_no_config(self):
        a = DummyAdapter()
        self.assertIsNone(a.crawler_config)
        cfg = a.build_fetcher_config()
        self.assertIsInstance(cfg, AsyncFetcherConfig)
        self.assertEqual(cfg.concurrency, 8)  # 默认值


if __name__ == "__main__":
    unittest.main()
