"""异步 HTTP 层：aiohttp 封装 + 重试 + 编码修正 + 并发闸门 + 令牌桶限速 + 代理。

设计要点:
- 一个 AsyncFetcher 实例内部只维护一个 aiohttp.ClientSession(复用 keepalive)
- 用 asyncio.Semaphore 控制并发上限（默认 8）
- 每个请求本身在遇到 429/5xx 会指数退避重试
- 令牌桶限速（requests_per_second），优先级高于 inter_request_delay
- 编码修正:笔趣阁类站点常见 gbk/gb2312,主 HTML 用 chardet 兜底
- 支持代理 URL（socks/http/https）
- 支持 `async with` 自动清理 session
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Optional

import aiohttp
try:
    import chardet  # type: ignore
except Exception:
    chardet = None  # type: ignore

logger = logging.getLogger(__name__)


class AntiBotDetected(Exception):
    """请求被反爬机制拦截。"""
    def __init__(self, url: str):
        self.url = url
        super().__init__(f"Anti-bot page detected: {url}")


class EmptyContentError(Exception):
    """返回空内容或错误页。"""
    def __init__(self, url: str):
        self.url = url
        super().__init__(f"Empty or error page: {url}")


@dataclass
class AsyncFetcherConfig:
    request_timeout: float = 25.0
    max_retries: int = 5
    backoff: float = 0.6              # 首次退避秒数
    backoff_cap: float = 8.0
    inter_request_delay: float = 0.0  # 每两次请求间的最小间隔(全局)
    inter_request_jitter: float = 0.3  # 延迟抖动比例（0.3=±30%，使请求间隔不规则）
    requests_per_second: Optional[float] = None  # 令牌桶限速（优先级高于 inter_request_delay）
    burst_size: int = 5                # 令牌桶容量（允许瞬间突发）
    concurrency: int = 8
    encoding_override: Optional[str] = None
    # 连接层：用于反规避
    connector_limit_multiplier: int = 2
    connector_ttl_dns_cache: float = 10.0  # DNS cache TTL（秒）
    proxy_url: Optional[str] = None         # 代理 URL
    rotate_user_agent: bool = False         # 是否轮换 UA
    user_agent_pool: list[str] = field(default_factory=lambda: [])  # UA 池
    disable_keepalive: bool = False       # 禁用 keepalive（减少连接指纹）
    randomize_tls: bool = False           # 是否随机化 TLS 指纹（需要 aiohttp-socks 等）


class AsyncFetcher:
    def __init__(
        self,
        default_headers: dict | None = None,
        config: AsyncFetcherConfig | None = None,
    ):
        self.config = config or AsyncFetcherConfig()
        self._headers = default_headers or {}
        self._session: aiohttp.ClientSession | None = None
        self._sem = asyncio.Semaphore(self.config.concurrency)
        # inter_request_delay 保护锁
        self._delay_lock = asyncio.Lock()
        self._last_call = 0.0
        # 令牌桶状态
        self._token_lock = asyncio.Lock()
        self._tokens: float = 0.0
        self._last_token_refill = 0.0

    # ----------- lifecycle -----------

    async def __aenter__(self) -> "AsyncFetcher":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def start(self) -> None:
        if self._session is None:
            timeout = aiohttp.ClientTimeout(total=self.config.request_timeout)
            connector_kw = {
                "limit": self.config.concurrency * getattr(self.config, "connector_limit_multiplier", 2),
                "ttl_dns_cache": getattr(self.config, "connector_ttl_dns_cache", 10.0),
                "enable_cleanup_closed": True,
            }
            if self.config.disable_keepalive:
                connector_kw["force_close"] = True
                connector_kw["limit"] = 1
            connector = aiohttp.TCPConnector(**connector_kw)
            session_kw = {
                "headers": self._headers,
                "timeout": timeout,
                "connector": connector,
                "trust_env": True,
            }
            # 代理
            proxy_url = self.config.proxy_url or self._get_global_proxy()
            if proxy_url:
                session_kw["proxy"] = proxy_url
            self._session = aiohttp.ClientSession(**session_kw)
            # 初始化令牌桶时间
            self._last_token_refill = time.monotonic()
            # UA 轮换索引
            self._ua_index = 0

    @staticmethod
    def _get_global_proxy() -> Optional[str]:
        """从环境变量读取全局代理。"""
        return (
            _env("HTTPS_PROXY") or _env("https_proxy")
            or _env("HTTP_PROXY") or _env("http_proxy")
            or None
        )

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            raise RuntimeError("AsyncFetcher not started; use `async with` or `await start()`.")
        return self._session

    # ----------- throttling -----------

    async def _throttle(self) -> None:
        """限速：令牌桶优先 > inter_request_delay 兜底。

        延迟加了随机抖动（jitter），使请求间隔不规则，避免被模式识别封禁。
        """
        rps = self.config.requests_per_second
        if rps and rps > 0:
            await self._token_bucket(rps)
            return
        if self.config.inter_request_delay <= 0:
            return
        jitter = 1.0 + (random.random() * 2 - 1) * self.config.inter_request_jitter
        async with self._delay_lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            wait = self.config.inter_request_delay * jitter - (now - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
                now = loop.time()
            self._last_call = now

    async def _token_bucket(self, rps: float) -> None:
        """令牌桶算法：稳定速率限流，允许突发到 burst_size。"""
        async with self._token_lock:
            now = time.monotonic()
            elapsed = now - self._last_token_refill
            self._last_token_refill = now
            # 补充令牌
            self._tokens = min(
                self._tokens + elapsed * rps,
                float(self.config.burst_size),
            )
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return
            # 令牌不够，等下一个
            wait = (1.0 - self._tokens) / rps
            self._tokens = 0.0
        await asyncio.sleep(wait)

    # ----------- encoding -----------

    def _decode(self, raw: bytes, resp_charset: str | None) -> str:
        if self.config.encoding_override:
            return raw.decode(self.config.encoding_override, errors="replace")
        cs = (resp_charset or "").lower()
        if cs and cs not in ("iso-8859-1", "us-ascii"):
            try:
                return raw.decode(cs, errors="replace")
            except LookupError:
                pass
        if chardet is not None:
            detected = chardet.detect(raw) or {}
            enc = (detected.get("encoding") or "utf-8").lower()
            try:
                return raw.decode(enc, errors="replace")
            except LookupError:
                pass
        return raw.decode("utf-8", errors="replace")

    # ----------- core request -----------

    async def _randomize_headers(self, kw: dict) -> dict:
        """随机化请求头，减少浏览器指纹识别。"""
        headers = dict(kw.pop("headers", {}) or {})
        # UA 轮换
        if self.config.rotate_user_agent and self.config.user_agent_pool:
            pool = self.config.user_agent_pool
            ua = pool[self._ua_index % len(pool)]
            self._ua_index += 1
            headers.setdefault("User-Agent", ua)
        # 每次请求随机化 Accept（模仿不同浏览器）
        if "Accept" not in headers:
            headers["Accept"] = random.choice([
                "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            ])
        # 随机化 Accept-Language
        if "Accept-Language" not in headers:
            headers["Accept-Language"] = random.choice([
                "zh-CN,zh;q=0.9,en;q=0.8",
                "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7",
                "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
                "zh-CN,zh;q=0.8,en-US;q=0.5,en;q=0.3",
            ])
        kw["headers"] = headers
        return kw

    @staticmethod
    def _is_anti_bot_page(html: str) -> bool:
        """检测页面是否为反爬/验证页面。"""
        low = html.lower()[:2000] if html else ""
        signals = [
            "just a moment",
            "cf-browser-verification",
            "challenge-platform",
            "__cf_chl_f_tk",
            "cf_chl_opt",
            "请启用javascript",
            "需要启用 javascript",
            "验证码",
            "正在加载验证",
            "安全检查",
            "人机验证",
        ]
        return any(s in low for s in signals)

    @staticmethod
    def _is_error_page(html: str) -> bool:
        """检测页面是否为错误页（基于 title 标签内容）。"""
        low = html.lower()[:1000] if html else ""
        signals = [
            "<title>403 forbidden</title>",
            "<title>404 not found</title>",
            "<title>503 service unavailable</title>",
            "<title>access denied</title>",
            "<title>访问被拒绝</title>",
            "<title>页面不存在</title>",
            "<title>网站防火墙</title>",
            "<title>waf</title>",
        ]
        return any(s in low for s in signals)

    async def _do(self, method: str, url: str, **kw) -> aiohttp.ClientResponse:
        session = self._ensure_session()
        kw = await self._randomize_headers(kw)
        return await session.request(method, url, **kw)

    async def _fetch_raw(self, method: str, url: str, **kw) -> tuple[bytes, str | None]:
        last_exc: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                await self._throttle()
                async with self._sem:
                    resp = await self._do(method, url, **kw)
                    async with resp:
                        if resp.status in (429, 500, 502, 503, 504):
                            raise aiohttp.ClientResponseError(
                                resp.request_info, resp.history,
                                status=resp.status, message=resp.reason or "",
                                headers=resp.headers,
                            )
                        resp.raise_for_status()
                        data = await resp.read()
                        cs = resp.charset
                        # 检测反爬页面
                        if data:
                            decoded = self._decode(data, cs)
                            if self._is_anti_bot_page(decoded):
                                raise AntiBotDetected(url)
                            if self._is_error_page(decoded):
                                raise EmptyContentError(url)
                        return data, cs
            except (aiohttp.ClientError, asyncio.TimeoutError, AntiBotDetected, EmptyContentError) as e:
                last_exc = e
                if attempt >= self.config.max_retries:
                    break
                backoff = min(
                    self.config.backoff * (2 ** attempt),
                    self.config.backoff_cap,
                )
                backoff *= 0.5 + random.random()
                if isinstance(e, AntiBotDetected):
                    logger.warning(
                        "🚫 反爬页面 %s, retry %d in %.2fs", url, attempt + 1, backoff,
                    )
                else:
                    logger.warning(
                        "fetch %s %s failed (%s), retry %d in %.2fs",
                        method, url, e, attempt + 1, backoff,
                    )
                await asyncio.sleep(backoff)
        assert last_exc is not None
        raise last_exc

    async def get(self, url: str, *, params: dict | None = None) -> str:
        raw, cs = await self._fetch_raw("GET", url, params=params)
        return self._decode(raw, cs)

    async def post(self, url: str, *, data: dict | None = None) -> str:
        raw, cs = await self._fetch_raw("POST", url, data=data)
        return self._decode(raw, cs)

    async def get_bytes(self, url: str) -> bytes:
        raw, _ = await self._fetch_raw("GET", url)
        return raw


def _env(key: str) -> Optional[str]:
    import os
    return os.environ.get(key)


__all__ = ["AsyncFetcher", "AsyncFetcherConfig"]
