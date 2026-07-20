"""配置管理器：加载/保存 config.json，提供默认值。

配置文件位置：~/.openclaw/workspace/.config/ebook-scraper/config.json
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


@dataclass
class EbookScraperConfig:
    """用户配置文件结构。首次运行自动创建默认配置。"""

    # 输出目录（相对于 data_dir 或绝对路径）
    output_dir: str = "output"
    # 缓存目录（相对于 data_dir 或绝对路径）
    cache_dir: str = ".cache"
    # 默认站点（null 表示多源搜索）
    default_site: Optional[str] = None
    # 默认输出格式：epub / txt
    format: str = "epub"
    # 并发工作数
    workers: int = 8
    # 请求超时（秒）
    timeout: float = 25.0
    # 最大重试次数
    retries: int = 5
    # 是否保留原标题
    original_titles: bool = False
    # 是否包含通告章节（默认过滤掉）
    include_announcements: bool = False
    # Kindle 推送邮箱（可选，配合 kindle-send 技能）
    kindle_email: str = ""
    # 全局代理（覆盖各源代理配置）
    proxy_url: str = ""


def get_config_dir() -> Path:
    """返回配置目录，自动创建。"""
    config_dir = Path.home() / ".openclaw" / "workspace" / ".config" / "ebook-scraper"
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def get_data_dir() -> Path:
    """返回数据目录，自动创建。"""
    data_dir = Path.home() / ".openclaw" / "workspace" / "ebook_scraper"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def load_config() -> EbookScraperConfig:
    """加载配置，文件不存在则创建默认配置。"""
    path = get_config_path()
    defaults = EbookScraperConfig()
    if not path.exists():
        save_config(defaults)
        return defaults
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        # 只合并存在的字段，保留默认值
        merged = asdict(defaults)
        merged.update({k: v for k, v in data.items() if k in merged})
        return EbookScraperConfig(**merged)
    except (json.JSONDecodeError, OSError) as e:
        logging.getLogger(__name__).warning(
            "Failed to read config %s: %s, using defaults", path, e
        )
        return defaults


def save_config(config: EbookScraperConfig) -> None:
    """保存配置到文件。"""
    path = get_config_path()
    path.write_text(
        json.dumps(asdict(config), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
