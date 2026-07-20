"""Site adapters registry.

Available adapters:
  - biqu22:       www.22biqu.com          ✅ 活，实测通过
  - xbiquge99:    m.xbiquge99.cc          ✅ 活，实测通过
  - biqu5200:     www.biqu5200.net         🔶 待确认（VPS被封）
  - biquge:       www.biquge.com.cn         🔶 待确认（VPS被封）
  - ixdzs:        ixdzs8.tw                🔶 待确认（证书过期）
  - piaotian:     www.piaotian.com          🔶 待确认（VPS被封）
  - 69shuba:      69shuba.cx               🔶 待确认（VPS被封）

已移除失效源（lncrawl 标 dead）：
  - soxs:        www.soxs.cc               ❌ Site is down
  - uukanshu:    www.uukanshu.net           ❌ Site is down
"""

from .base import BookMeta, ChapterPageResult, SearchRequest, SiteAdapter
from .biqu22 import Biqu22Adapter
from .xbiquge99 import Xbiquge99Adapter
from .biqu5200 import Biqu5200Adapter
from .biquge import BiqugeAdapter
from .piaotian import PiaotianAdapter
from .sixnineshu import SixnineshuAdapter
from .ixdzs import IxdzsAdapter

# 简易注册表：cli/engine 里按名字取
_REGISTRY: dict[str, type[SiteAdapter]] = {
    Biqu22Adapter.name: Biqu22Adapter,
    Xbiquge99Adapter.name: Xbiquge99Adapter,
    Biqu5200Adapter.name: Biqu5200Adapter,
    BiqugeAdapter.name: BiqugeAdapter,
    PiaotianAdapter.name: PiaotianAdapter,
    SixnineshuAdapter.name: SixnineshuAdapter,
    IxdzsAdapter.name: IxdzsAdapter,
}


def get_adapter(name: str) -> SiteAdapter:
    if name not in _REGISTRY:
        raise KeyError(f"Unknown site adapter: {name!r}. Available: {sorted(_REGISTRY)}")
    return _REGISTRY[name]()


def get_all_adapters() -> list[SiteAdapter]:
    """返回所有已注册适配器的新实例列表（用于多源搜索）。"""
    return [cls() for cls in _REGISTRY.values()]


def list_adapters() -> list[str]:
    return sorted(_REGISTRY.keys())


__all__ = [
    "BookMeta",
    "ChapterPageResult",
    "SearchRequest",
    "SiteAdapter",
    "Biqu22Adapter",
    "Xbiquge99Adapter",
    "Biqu5200Adapter",
    "BiqugeAdapter",
    "PiaotianAdapter",
    "SixnineshuAdapter",
    "IxdzsAdapter",
    "get_adapter",
    "get_all_adapters",
    "list_adapters",
]
