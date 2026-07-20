# ebook_scraper — 电子书爬虫制作程序

按 站点适配器 (site adapter) + 通用异步引擎 (engine) + EPUB 生成器 (writer) 的方式组织。
方便未来加新的电子书网站,也方便单元测试。

已内置一个适配器:**`biqu22`** (`www.22biqu.com`,笔趣阁镜像)。

## 核心能力

- 🔍 **搜索**站点定位 `book_id`(按书名 + 可选作者)
- 🕸️ 抓取**完整目录**(自动跟随多页目录 `/biqu{ID}/2/`, `/3/` …)
- 📜 抓取每章**完整正文**(自动跟随章内分页 `_2.html`, `_3.html` …)
- ⚡ **异步并发**(asyncio + aiohttp,默认 8 并发,10~40 倍于串行)
- 💾 **本地缓存 + 断点续传**:每章抓完立刻落盘,中断后重跑只补差量
- 🎯 **两级章节过滤**:
  - **结构级(标题):** `^第[数字][章回节话卷]` 严格前缀,不看关键词,避免关键词误伤(如 "第221章 迟到的通知" 不再被错过滤)
  - **内容级(正文):** 抓完再基于**字数偏离**、**作者视角高频词密度**、**对话比例** 三维统计打分,超阈值才剔除
- 🔎 **章节连续性检查**:按 section 汇报缺号 / 重复号 / 无章节号 / source_id 回退,可选 `--strict-continuity` 让检查失败退出码非零
- 🔢 **多级排序 fallback**:section → 章节号(阿拉伯/中文) → source_id → 目录 index
- 🖋 **标题统一**成 `第 N 章 XXX` 格式(`--original-titles` 关闭)
- 🖼️ 抓取**封面**
- 📚 用 EbookLib 生成标准 **EPUB**(含目录、导航、封面、元数据)
- 🔌 **站点结构与爬虫逻辑完全分离**:新站点只需实现 `SiteAdapter` 接口

## 目录结构

```
ebook_scraper/
├── ebook_scraper/
│   ├── models.py              # SearchHit / ChapterRef / Chapter / Book
│   ├── ordering.py            # 章节分类/排序/过滤/标题规范化(纯逻辑)
│   ├── content_filter.py      # 基于正文统计特征识别通告(纯逻辑)
│   ├── continuity.py          # 章节连续性检查(纯逻辑)
│   ├── cache.py               # 本地 JSON 缓存(断点续传)
│   ├── async_fetcher.py       # aiohttp 封装 + 重试 + 编码 + 并发闸门
│   ├── fetcher.py             # 兼容用的同步 fetcher(某些工具场景保留)
│   ├── engine.py              # 编排:搜索 → 目录 → 并发抓章节 → 过滤 → 连续性 → Book
│   ├── epub_writer.py         # EbookLib 生成 EPUB
│   ├── cli.py                 # 命令行入口
│   └── adapters/
│       ├── base.py            # SiteAdapter 抽象接口
│       └── biqu22.py          # 22biqu.com 适配器
├── tests/
│   ├── test_ordering.py           # 23 用例:章节号、分类、排序、标题规范化
│   ├── test_content_filter.py     # 8 用例:字数/关键词密度/对话比例判定
│   ├── test_continuity.py         # 13 用例:章节号连续性、重复、无号、source_id 回退
│   ├── test_async_fetcher.py      # 4 用例:异步 GET / GBK / 重试 / 并发(用 aiohttp 内置测试 server)
│   ├── test_cache.py              # 7 用例:BookCache 增删改查
│   ├── test_biqu22_adapter.py     # 11 用例:真实 HTML fixture 解析
│   ├── test_engine_pairing.py     # 7 用例:index 匹配、缺章/过滤场景下的 ref↔chapter 配对
│   └── fixtures/                  # 站点 HTML 快照
├── requirements.txt
└── README.md
```

## 安装

```bash
pip install -r requirements.txt
```

依赖:`requests`, `aiohttp`, `chardet`, `beautifulsoup4`, `lxml`, `ebooklib`。

## 用法

### 搜索

```bash
python -m ebook_scraper search "异度乐园"
```

### 抓取(默认 8 并发 + 缓存 + 内容过滤 + 连续性检查)

```bash
python -m ebook_scraper fetch \
    --title "异度乐园" \
    --author "二目" \
    -o output/异度乐园.epub
```

首次全新抓取 `www.22biqu.com` 上 453 章正文 + 3 章通告:**~20 秒**(16 并发)。
再跑一次全缓存命中:**<5 秒**。

抓完自动打印:

```
📋 内容过滤裁决:剔除 3 章(疑似通告/水章):
    - [6.8] 第一卷完结，明天休息一天  (过短 (85 字...); 作者视角高频词命中 4 次...; ...)
    - [4.0] 手术后的第六天  (作者视角高频词命中 10 次 / 8 种 / 密度 4.69‰)
    - [6.3] 完本感言  (过短 (261 字...); ...)

🔎 章节连续性:
✅ [main] total=453 numbered=453 range=1..453
```

### CLI 主要参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--workers` | `8` | 异步并发上限 |
| `--cache-dir` | `.cache` | 本地缓存根目录 |
| `--fresh` | 关 | 忽略并清空现有缓存重抓 |
| `--no-cache` | 关 | 完全不使用缓存 |
| `--include-announcements` | 关 | section 级过滤放行 announcement,让它们过内容过滤器 |
| `--original-titles` | 关 | 保留网站原始标题(不改写成 `第 N 章 XXX`) |
| `--no-content-filter` | 关 | 关闭内容级过滤(只用 section 结构性判断) |
| `--strict-continuity` | 关 | 连续性检查未通过时以非零退出码退出 |
| `--delay` | `0.0` | 全局最小请求间隔(秒),多个 coroutine 共享 |
| `--timeout` | `25` | 请求超时秒数 |
| `--retries` | `5` | 每个请求最大重试次数(指数退避 + jitter) |
| `--limit` | 无 | 只抓前 N 章(调试用) |

## 过滤策略详解

**目标**:剔除通告章,不误伤正文,不基于关键词(容易翻车)。

### 阶段 1:标题级(结构性)

`ordering.classify_section()` 只做四件事:
- 显式段落词命中(番外/楔子/彩蛋)→ `extra`/`prologue`/`epilogue`
- 严格硬结构 `^第[数字/中文数字][章回节话卷]`,且后面不紧跟"完/末/结/终"→ `main`
- 其他 → `announcement`

**关键**:硬结构后不允许紧跟 `完/末/结/终` —— 这样 "第一卷完结,明天休息一天" 不算 main,
"第221章 迟到的通知" 却算 main(通告字眼在正文标题里,不代表整章是通告)。

### 阶段 2:内容级(统计特征)

`content_filter.evaluate_chapters()` 对每章打分(0..N),超阈值判为通告:

| 特征 | 阈值 | 触发得分 |
|---|---|---|
| 字数过短 | 低于 `max(全书 main 字数中位数 × 0.15, 400 字)` | 1.0 + 偏离幅度 |
| 章节极短 | `< 150 字` | 额外 +2.0 |
| 作者视角高频词命中 | `≥ 3 次` | 1.0 + 密度加权 + 多样性加权 |
| 高密度作者视角(密度≥4‰ + 无对话 + 关键词≥5种) | 触发 | 额外 +1.5 |
| 少对话(<2%)+ 少段落(<10) | 同时触发 | +1.0 |
| **总分 ≥ 3.0** | 判为通告 | — |

"作者视角高频词" 包含:
- 直呼读者(各位读者/大家/兄弟们)
- 元指涉(本书/这章/上一章)
- 更新与推荐(更新/断更/请假/加更/月票/推荐票/订阅)
- 情感表达(感谢/抱歉/多谢/感言)
- 结构性通告(新书/完结/签约)

**关键设计**:
- 正文里偶尔出现一两个 metatext 词(如"感谢")不会误杀(因为需要多次命中 + 高密度)
- 剧情高潮章字数偏少不会被误杀(因为不满足 metatext 条件)
- 长通告章(如"手术后的第六天" 2131 字)也能被识别(密度和多样性触发)

### 阶段 3:连续性检查

`continuity.check_continuity()` 按 section 分组,对每组:
- 解析每章的章节号
- 检查是否连续(min..max 有无 gap)
- 检查是否有重复章节号
- 检查是否有无章节号的章(可能是遗漏的通告)
- 检查 source_id 是否单调递增(不严格,反常的下跳提示可能拉错顺序)

## 加一个新站点

实现 `SiteAdapter` 的 5 个方法即可:

```python
class MySiteAdapter(SiteAdapter):
    name = "mysite"
    base_url = "https://example.com"
    headers = {"User-Agent": "..."}

    def build_search_request(self, keyword): ...        # → SearchRequest
    def parse_search_results(self, html): ...           # → list[SearchHit]
    def build_book_url(self, book_id): ...              # → str
    def parse_book_page(self, html, current_url): ...   # → BookMeta
    def parse_chapter_page(self, html, current_url):    # → ChapterPageResult
        ...
```

然后在 `adapters/__init__.py` 里注册。爬虫逻辑、并发、缓存、过滤、连续性检查全部与站点解耦。

## 测试

```bash
python -m unittest discover tests -v
```

**当前状态:78 用例全绿。**

## Definition of Done 自检(本轮迭代)

- [x] 所有 plan todo 都是 completed
- [x] 采纳用户反馈:抛弃基于标题关键词的通告黑名单,换成"结构性预筛 + 内容级统计特征"
- [x] 全套异步化(asyncio + aiohttp),CLI 通过 `asyncio.run(...)` 触发
- [x] 端到端跑通《异度乐园》:
   - 首次全新抓取 456 章:**~21 秒**(16 并发)
   - 缓存命中重跑:**<5 秒**
   - 内容过滤 100% 精准剔除 3 章通告(第一卷完结、手术后的第六天、完本感言)
   - main 段连续性检查 ✅:453 章严格递增,1..453 无缺失
   - `--strict-continuity` 通过,退出码 0
- [x] 边界回归覆盖:
   - "第221章 迟到的通知" 不再被误过滤(结构化 regex + 内容过滤器双重通过)
   - "第88章 关于奇迹之药的一切" 不再被误过滤
   - 剧情高潮短章(字数偏少但对话密集)不被误判(单元测试 `test_short_but_dialogue_heavy_not_flagged`)
   - 正文里偶尔出现"感谢"等词不被误判(单元测试 `test_body_with_metatext_word_not_flagged`)
- [x] 静态检查:`python3 -m py_compile` 全通过
- [x] 单元测试:78 用例全绿(23 ordering + 8 content_filter + 13 continuity + 4 async_fetcher + 7 cache + 11 adapter + 7 engine_pairing + 5 continuity)
