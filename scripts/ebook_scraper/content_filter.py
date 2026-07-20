"""基于内容特征识别通告章节。纯逻辑,可独立单元测试。

思路(v1):

对每个候选章节的 (title, paragraphs, char_count) 做多维打分:
- 字数偏离全书 main 字数中位数越远,分数越高
- 命中"作者对读者说话"高频词的数量/密度越高,分数越高
- 段落数少 & 缺少对话引号 → 加分
- 有阅读小说才会出现的结构性内容(如"XXX说、大量对话、场景描写")→ 减分

打分完成后,只有**总分超过阈值**才被判为通告(可 tune)。

单一特征不能一票否决,例如:
- 剧情高潮章可能只有一段独白(少段落 + 无对话) → 单看这条会误伤
- 通告章可能凑巧字数 2000+ → 单看字数也会漏
所以必须多维综合。

判据不基于章节号或标题,避免关键字过滤的老毛病。
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Iterable

from .models import Chapter


# 作者跳出剧情框对读者说话时的高频词。
# 用于统计"是否在作者视角"而非小说场景。
_METATEXT_KEYWORDS: tuple[str, ...] = (
    # 直呼读者
    "各位读者", "各位书友", "各位大佬", "各位兄弟", "各位朋友",
    "各位", "大家", "书友", "读者", "兄弟们", "朋友们", "亲们", "老铁",
    # 元指涉
    "本书", "这本书", "这章", "上一章", "下一章", "上章", "下章",
    "这本小说", "本作", "作者",
    # 更新/生活元
    "更新", "断更", "请假", "加更", "月票", "推荐票", "订阅", "收藏",
    "评论区", "书评区", "书评", "打赏", "章节",
    # 情感表达
    "抱歉", "对不起", "不好意思", "多谢", "感谢", "谢谢大家", "感言",
    # 结构性通告词(整段密集出现才有意义)
    "新书", "老书", "新作", "新章节", "下一本", "完本", "完结", "签约",
)

# 对话引号(半角/全角)
_QUOTE_CHARS = ('"', "'", "\u201c", "\u201d", "\u2018", "\u2019", "「", "」", "『", "』")

# 很窄、很强的"标题级广告模式":直接推新书 / 完本感言这类作者跳出叙事框的模式。
# 与最初被抛弃的"通告黑名单"不同,这些模式非常具体、不会命中正文章节标题。
_TITLE_HARD_ANN_PATTERNS = (
    re.compile(r"新书《[^》]+》"),         # 新书《XXX》
    re.compile(r"新作《[^》]+》"),         # 新作《XXX》
    re.compile(r"下一本《[^》]+》"),     # 下一本《XXX》
    re.compile(r"^完本感言$"),
    re.compile(r"^上架感言$"),
    re.compile(r"^上架公告$"),
    re.compile(r"^作品相关$"),
)


def title_hard_announcement(title: str) -> bool:
    """标题命中专门的广告模式,不看内容。只匹配极具代表性的强信号。

    例：
      新书《异度乐园》发啦！     → True
      新书《天道方程式》已发     → True
      完本感言                       → True
      第123章 发现新书             → False (不命中严格模式)
    """
    t = title or ""
    return any(p.search(t) for p in _TITLE_HARD_ANN_PATTERNS)



@dataclass
class ChapterFeatures:
    """一章的统计特征快照。"""
    index: int
    title: str
    char_count: int = 0
    paragraph_count: int = 0
    dialogue_chars: int = 0
    metatext_hits: int = 0
    unique_metatext_terms: int = 0
    metatext_density: float = 0.0     # 每千字命中次数

    @property
    def dialogue_ratio(self) -> float:
        return self.dialogue_chars / max(1, self.char_count)


@dataclass
class FilterVerdict:
    """针对某章的过滤裁决。"""
    index: int
    title: str
    is_announcement: bool
    score: float
    reasons: list[str] = field(default_factory=list)
    features: ChapterFeatures | None = None


@dataclass
class FilterConfig:
    """内容过滤器的可调参数(默认值来自异度乐园抓下来后的统计)。"""
    # 字数低于全书 main 中位数 × short_ratio → 触发"过短"信号
    short_ratio: float = 0.15
    # 或字数低于此绝对阈值也算过短(防止 median 本身很小)
    short_abs: int = 400
    # metatext_hits 阈值(达到就贡献分数)
    min_metatext_hits: int = 3
    # metatext_density 阈值(每千字次数)
    min_metatext_density: float = 3.0
    # 对话比例阈值,低于视为"少对话"
    low_dialogue_ratio: float = 0.02
    # 段落数阈值,少于视为"少段落"
    low_paragraph_count: int = 10
    # 总分达标才判为通告
    verdict_threshold: float = 3.0


def compute_features(chapter: Chapter) -> ChapterFeatures:
    """从 Chapter 抽取特征。纯计算。"""
    paras = [p.strip() for p in (chapter.paragraphs or []) if p and p.strip()]
    joined = "\n".join(paras)
    char_count = len(re.sub(r"\s+", "", joined))
    dialogue_chars = sum(joined.count(q) for q in _QUOTE_CHARS)
    metatext_hits = 0
    hit_terms: set[str] = set()
    for kw in _METATEXT_KEYWORDS:
        c = joined.count(kw)
        if c:
            metatext_hits += c
            hit_terms.add(kw)
    density = (metatext_hits / max(1, char_count)) * 1000.0
    return ChapterFeatures(
        index=chapter.index,
        title=chapter.title,
        char_count=char_count,
        paragraph_count=len(paras),
        dialogue_chars=dialogue_chars,
        metatext_hits=metatext_hits,
        unique_metatext_terms=len(hit_terms),
        metatext_density=density,
    )


def _median_or(values: list[int], fallback: int) -> int:
    if not values:
        return fallback
    return int(statistics.median(values))


def evaluate_chapters(
    chapters: Iterable[Chapter],
    config: FilterConfig | None = None,
) -> list[FilterVerdict]:
    """对每章打分并给出裁决。"""
    cfg = config or FilterConfig()
    chs = list(chapters)
    feats = [compute_features(c) for c in chs]

    # 用大盘做参考：只取"看起来是正文"的章的中位数(字数 > short_abs)
    baseline = [f.char_count for f in feats if f.char_count > cfg.short_abs]
    median_len = _median_or(baseline, cfg.short_abs)

    verdicts: list[FilterVerdict] = []
    for ch, feat in zip(chs, feats):
        score = 0.0
        reasons: list[str] = []

        # ---- 标题硬性广告模式：一票否决 ----
        if title_hard_announcement(ch.title):
            score += cfg.verdict_threshold + 2.0  # 确保达阈
            reasons.append("标题硬匹配广告模式(新书/感言/上架公告等)")

        # ---- 字数偏离 ----
        threshold_short = max(int(median_len * cfg.short_ratio), cfg.short_abs)
        if feat.char_count < threshold_short:
            severity = 1.0 + max(0.0, (threshold_short - feat.char_count) / max(1, threshold_short))
            score += severity
            reasons.append(
                f"过短 ({feat.char_count} 字, 阈值 {threshold_short}, 全书中位 {median_len})"
            )

        # ---- metatext 命中数 & 密度 ----
        if feat.metatext_hits >= cfg.min_metatext_hits:
            # 密度越高分数越高
            weight = 1.0
            if feat.metatext_density >= cfg.min_metatext_density:
                weight += 1.0
            if feat.unique_metatext_terms >= 4:
                weight += 0.5
            # “作者黄页回忆文”信号：密度 >4‰ + 没对话 → 额外 +1
            if (
                feat.metatext_density >= 4.0
                and feat.dialogue_ratio < cfg.low_dialogue_ratio
                and feat.unique_metatext_terms >= 5
            ):
                weight += 1.5
            score += weight
            reasons.append(
                f"作者视角高频词命中 {feat.metatext_hits} 次 / "
                f"{feat.unique_metatext_terms} 种 / "
                f"密度 {feat.metatext_density:.2f}‰"
            )

        # ---- 少对话 + 少段落 ----
        if feat.dialogue_ratio < cfg.low_dialogue_ratio and feat.paragraph_count < cfg.low_paragraph_count:
            score += 1.0
            reasons.append(
                f"少对话({feat.dialogue_ratio:.3%}) + 少段落({feat.paragraph_count})"
            )

        # ---- 极端短(<150 字)直接极高分,是通告没跑 ----
        if feat.char_count < 150:
            score += 2.0
            reasons.append(f"章节极短({feat.char_count} 字)")

        is_announcement = score >= cfg.verdict_threshold
        verdicts.append(
            FilterVerdict(
                index=ch.index,
                title=ch.title,
                is_announcement=is_announcement,
                score=round(score, 2),
                reasons=reasons,
                features=feat,
            )
        )
    return verdicts


__all__ = [
    "ChapterFeatures",
    "FilterVerdict",
    "FilterConfig",
    "compute_features",
    "evaluate_chapters",
    "title_hard_announcement",
]
