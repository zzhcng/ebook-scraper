"""AsyncFetcher 冒烟测试:用 aiohttp 内置测试 server,不出网。"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from aiohttp import web

from ebook_scraper.async_fetcher import AsyncFetcher, AsyncFetcherConfig


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


async def _handler_hello(request):
    return web.Response(text="hi utf-8 中文", content_type="text/html", charset="utf-8")


async def _handler_gbk(request):
    body = "标题 中文".encode("gbk")
    return web.Response(body=body, content_type="text/html", charset="gbk")


class _State:
    fail_count = 0
    fails_before_success = 2


async def _handler_flaky(request):
    if _State.fail_count < _State.fails_before_success:
        _State.fail_count += 1
        return web.Response(status=503)
    return web.Response(text="ok", content_type="text/plain")


def _build_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/hi", _handler_hello)
    app.router.add_get("/gbk", _handler_gbk)
    app.router.add_get("/flaky", _handler_flaky)
    return app


class TestAsyncFetcher(unittest.TestCase):
    def setUp(self):
        # 每个用例独立 event loop + server,避免残留
        self.loop = asyncio.new_event_loop()
        self.runner = web.AppRunner(_build_app())
        self.loop.run_until_complete(self.runner.setup())
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        self.loop.run_until_complete(self.site.start())
        # 端口
        server = self.site._server  # noqa: SLF001
        self.port = server.sockets[0].getsockname()[1]

    def tearDown(self):
        self.loop.run_until_complete(self.runner.cleanup())
        self.loop.close()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def test_basic_get(self):
        async def run_it():
            async with AsyncFetcher() as f:
                return await f.get(self._url("/hi"))
        text = self.loop.run_until_complete(run_it())
        self.assertIn("中文", text)

    def test_gbk_decoding(self):
        async def run_it():
            async with AsyncFetcher() as f:
                return await f.get(self._url("/gbk"))
        text = self.loop.run_until_complete(run_it())
        self.assertIn("中文", text)

    def test_retry_on_5xx(self):
        _State.fail_count = 0
        _State.fails_before_success = 2
        cfg = AsyncFetcherConfig(max_retries=5, backoff=0.05, backoff_cap=0.1)

        async def run_it():
            async with AsyncFetcher(config=cfg) as f:
                return await f.get(self._url("/flaky"))

        text = self.loop.run_until_complete(run_it())
        self.assertEqual(text, "ok")
        self.assertEqual(_State.fail_count, 2)  # 前两次真的失败了

    def test_concurrent(self):
        cfg = AsyncFetcherConfig(concurrency=4, backoff=0.01)

        async def run_it():
            async with AsyncFetcher(config=cfg) as f:
                results = await asyncio.gather(*(f.get(self._url("/hi")) for _ in range(20)))
                return results

        results = self.loop.run_until_complete(run_it())
        self.assertEqual(len(results), 20)
        self.assertTrue(all("中文" in r for r in results))


if __name__ == "__main__":
    unittest.main()
