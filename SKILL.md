---
name: ebook-scraper
description: "Search, scrape, and generate EPUB/TXT from Chinese web novel sites. Async engine with resumable cache, content filter, continuity check, and pluggable site adapters. Z-Library supplement for web novels."
version: 2.0.0
metadata:
  openclaw:
    emoji: 📖
    requires:
      pip:
        - requests
        - aiohttp
        - beautifulsoup4
        - lxml
        - ebooklib
        - chardet
        - tqdm
      config:
        - ~/.openclaw/workspace/.config/ebook-scraper/config.json
---

# ebook-scraper

Chinese web-novel scraper: `SiteAdapter` + async engine + EPUB/TXT writer.

Positioned as **supplement to Z-Library** — catches web novels not available there.

## Source Status

| 源 | 站点 | VPS直连 | 说明 |
|-----|------|---------|------|
| **biqu22** | www.22biqu.com | ✅ | 量大，反爬低，16并发 |
| **xbiquge99** | m.xbiquge99.cc | ✅ | 顶点手机版，速度快 |
| biqu5200 | www.biqu5200.net | 🔶 需代理 | 搜索接口可能已变化 |
| biquge | www.biquge.com.cn | 🔶 需代理 | 官方站，质量高 |
| ixdzs | ixdzs8.tw | 🔶 需代理 | 证书已过期 |
| 69shuba | 69shuba.cx | 🔶 需代理 | Cloudflare |
| piaotian | www.piaotian.com | 🔶 需代理 | WAF拦截，GBK编码 |

> 有代理后在 `config.json` 加 `"proxy_url": "..."` 即可启用全部源。
> `soxs` 和 `uukanshu` 已移除（站点已死，lncrawl 确认）。

## Code & data location

```
code : ~/.openclaw/workspace/skills/ebook-scraper/   # SKILL.md + scripts/ + tests/
data : ~/.openclaw/workspace/ebook_scraper/           # .cache/ + output/
config: ~/.openclaw/workspace/.config/ebook-scraper/  # config.json
```

```bash
cd ~/.openclaw/workspace/ebook_scraper
export PYTHONPATH=~/.openclaw/workspace/skills/ebook-scraper/scripts
python3 -m ebook_scraper <command>
```

## Config

`~/.openclaw/workspace/.config/ebook-scraper/config.json`:

```json
{
  "output_dir": "output",
  "cache_dir": ".cache",
  "default_site": null,
  "format": "epub",
  "workers": 8,
  "timeout": 25,
  "retries": 5,
  "proxy_url": ""
}
```

## CLI

Subcommands: `search`, `fetch`, `update`, `list-sources`, `cache-info`, `cache-clear`, `check`, `verify`.

```bash
# 搜索
python3 -m ebook_scraper search "书名"

# 抓取 EPUB（默认多源，自动选源）
python3 -m ebook_scraper fetch --title "书名" --author "作者"

# 指定格式、指定源
python3 -m ebook_scraper fetch --title "书名" --source biqu22 --format txt

# 增量更新（只抓新章）
python3 -m ebook_scraper update --source biqu22 --book-id biqu100

# 列出源
python3 -m ebook_scraper list-sources
```

### Key flags

- `--format epub|txt` — 输出格式
- `--workers` — 并发（默认8）
- `--fresh` — 忽略缓存重抓
- `--include-announcements` — 让通告章通过结构过滤
- `--no-content-filter` — 关闭内容级过滤
- `--strict-continuity` — 连续性检查失败时退出码非零
- `--delay / --timeout / --retries` — 覆盖适配器默认值

## Anti-Scrape Stack

| 层 | 技术 | 说明 |
|----|------|------|
| 请求 | UA轮换 | 每源3种UA，循环切换 |
| 请求 | 请求头随机化 | Accept/Language 每次随机 |
| 请求 | 延迟抖动 | 间隔±30%随机化 |
| 检测 | Cloudflare识别 | 自动检测反爬页面并重试 |
| 检测 | 错误页检测 | 检测403/404/WAF页面并重试 |
| 限速 | 令牌桶 | 按源精确控制2~16 req/s |
| 限速 | 指数退避 | 429/5xx自动退避+jitter |
| 连接 | 禁用Keepalive | 严格站点每次新建连接 |
| 连接 | 代理 | 全局/每源代理 |
| 输出 | 正文清洗 | 按源剔除广告CSS选择器 |

## Architecture

```
scripts/ebook_scraper/
  models.py           # 数据模型
  ordering.py         # 章节分类/排序/标题规范化
  content_filter.py   # 内容统计通告识别
  continuity.py       # 章节连续性检查
  content_hash.py     # SHA256 内容哈希
  cache.py            # 本地 JSON 缓存
  async_fetcher.py    # aiohttp 异步 HTTP + 反爬
  engine.py           # 编排引擎
  epub_writer.py      # EPUB 生成
  txt_writer.py       # TXT 生成
  config_manager.py   # 配置管理
  crawler_config.py   # 爬虫行为配置
  cli.py              # 命令行入口
  adapters/
    base.py           # SiteAdapter 接口
    biqu22.py         # www.22biqu.com ✅ 活
    xbiquge99.py      # m.xbiquge99.cc ✅ 活
    biqu5200.py       # www.biqu5200.net
    biquge.py         # www.biquge.com.cn
    ixdzs.py          # ixdzs8.tw
    sixnineshu.py     # 69shuba.cx
    piaotian.py       # www.piaotian.com
scripts/tests/        # 130 测试用例
```

## Dev

```bash
cd ~/.openclaw/workspace/skills/ebook-scraper/scripts
python3 -m unittest discover tests -v
pip install -r scripts/requirements.txt
```
