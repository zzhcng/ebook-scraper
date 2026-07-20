"""爬虫行为配置：每个站点适配器可附带 CrawlerConfig 控制并发/退避/反规避策略。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CrawlerConfig:
    """单个站点适配器的爬虫行为配置。

    优先级：外部 YAML/JSON > adapter 内置 > 全局默认。
    """

    # ---- 速度/并发 ----
    concurrency: int = 8                        # 并发上限（Semaphore）
    inter_request_delay: float = 0.0            # 两次请求间最小间隔（秒）
    inter_request_jitter: float = 0.3           # 延迟抖动比例（±30%，避免固定间隔模式）
    request_timeout: float = 25.0               # 单请求超时（秒）

    # ---- 精确限速（令牌桶） ----
    # 优先级高于 inter_request_delay
    requests_per_second: Optional[float] = None  # 每秒最大请求数（None = 不启用）
    # 令牌桶容量（允许瞬间突发多少请求）
    burst_size: int = 5

    # ---- 重试/退避 ----
    max_retries: int = 5                        # 单请求最大重试次数
    backoff: float = 0.6                        # 首次退避秒数
    backoff_cap: float = 8.0                    # 退避上限秒数

    # ---- 反规避 ----
    rotate_user_agent: bool = False             # 是否从 user_agent_pool 轮换 UA
    user_agent_pool: list[str] = field(default_factory=list)
    disable_keepalive: bool = False             # 禁用 keepalive（减少连接指纹）
    # 连接层：严格站点可降低 keepalive 复用，避免连接指纹
    connector_limit_multiplier: int = 2         # connector limit = concurrency * N
    connector_ttl_dns_cache: float = 10.0     # DNS cache TTL（秒）

    # ---- 正文清洗 ----
    # 章节正文里需要剔除的 CSS 选择器（广告、无关元素等）
    bad_css: list[str] = field(default_factory=list)

    # ---- 代理 ----
    proxy_url: Optional[str] = None             # 该源的代理 URL（覆盖全局配置）

    # ---- 编码 ----
    encoding_override: Optional[str] = None     # 优先解码编码

    # ---- 备注 ----
    notes: str = ""                             # 人工备注：站点反爬策略/注意事项


__all__ = ["CrawlerConfig"]
