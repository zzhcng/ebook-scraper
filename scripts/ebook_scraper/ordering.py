"""章节顺序解析、段落分类、标题规范化（纯逻辑，可独立单元测试）。

分类思路（v2）：
- 只用**结构性正则**判定 main：标题必须以 "第X章/回/节/话/卷" 开头，且这个 token
  后面不能紧跟另一个结构词（如 "完/末/结" —— 用来排除 "第一卷完结" 这种）。
- 显式段落词：番外/楔子/彩蛋 单独分类到 extra/prologue/epilogue，允许覆盖结构词。
- 其他一律判为 announcement，不做关键词猜测。
- 真正的"内容级过滤"交给 content_filter.py，基于抓下来的正文统计特征。

排序 key（优先级从高到低）：
1. section 优先级：prologue < main < extra < epilogue < announcement
2. 标题里的章节号（阿拉伯 or 中文数字）
3. `ChapterRef.source_id`（URL 里的整数 id）
4. 目录原始 index
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Iterable, Optional

from .models import ChapterRef

# ---------- 中文数字 ----------

_CN_DIGIT = {
    "零": 0, "〇": 0, "○": 0,
    "一": 1, "壹": 1,
    "二": 2, "贰": 2, "两": 2,
    "三": 3, "叁": 3,
    "四": 4, "肆": 4,
    "五": 5, "伍": 5,
    "六": 6, "陆": 6,
    "七": 7, "柒": 7,
    "八": 8, "捌": 8,
    "九": 9, "玖": 9,
}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000, "拾": 10, "佰": 100, "仟": 1000}
_CN_BIG_UNIT = {"万": 10000, "亿": 100000000, "萬": 10000, "億": 100000000}


def _cn_to_int(text: str) -> Optional[int]:
    if not text:
        return None
    s = text.strip()
    if not s:
        return None
    if s.isdigit():
        try:
            return int(s)
        except ValueError:
            return None
    total = 0
    section = 0
    current = 0
    for ch in s:
        if ch in _CN_DIGIT:
            current = _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            unit = _CN_UNIT[ch]
            if current == 0:
                current = 1
            section += current * unit
            current = 0
        elif ch in _CN_BIG_UNIT:
            unit = _CN_BIG_UNIT[ch]
            section += current
            if section == 0:
                section = 1
            total += section * unit
            section = 0
            current = 0
        else:
            return None
    result = total + section + current
    return result if result > 0 or s in {"零", "〇", "○"} else None


# ---------- 章节标题解析 ----------

_CN_NUM_CHARS = "0-9〇零一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億○"

# 严格硬结构：必须以 "第X[章回节话卷]" 开头（前面可以有少量空白），
# 且结构词后面不能紧跟另一个"仍在通告结构词域"的字符（完/末/结/终 之类）。
# 例：
#   "第221章 迟到的通知"       ✅ 章后是空格
#   "第100章"                   ✅ 章后是结尾
#   "第100章:黎明"              ✅ 章后是标点
#   "第一百章重返旧大陆"        ✅ 章后是普通汉字
#   "第一卷完结，明天休息一天"  ❌ 卷后紧跟"完"
#   "第一卷末感言"              ❌ 卷后紧跟"末"
_RE_STRICT_MAIN_HEAD = re.compile(
    rf"^\s*第\s*[{_CN_NUM_CHARS}]+\s*[章回节话卷](?![章回节话卷完末结终])"
)

# 用于解析章节号（比 head 宽松：正文里出现的 "第X章" 也能提取）
_RE_CH_MARK = re.compile(rf"第\s*([{_CN_NUM_CHARS}]+)\s*[章回节话卷]")
_RE_PREFIX_NUM = re.compile(r"^\s*(\d+)\s*[\.、]\s*")
_RE_ARABIC = re.compile(r"\b(\d{1,7})\b")


SECTION_PRIORITY = {
    "prologue": -10,
    "main": 0,
    "extra": 100,
    "epilogue": 200,
    "announcement": 300,
}

_EXTRA_KEYWORDS = ("番外", "外传", "外篇")
_PROLOGUE_KEYWORDS = ("楔子", "序章", "序言", "引子", "前言", "开篇")
_EPILOGUE_KEYWORDS = ("彩蛋", "后记", "尾声", "大结局说明")


def _contains_any(text: str, keywords: tuple[str, ...]) -> bool:
    return any(k in text for k in keywords)


def has_strict_main_head(title: str) -> bool:
    """标题是否以严格的 '第X[章回节话卷] + 断词' 开头。"""
    return bool(_RE_STRICT_MAIN_HEAD.search(title or ""))


def classify_section(title: str) -> str:
    """根据标题猜章节段落类型（v2：结构优先，不用通告关键词）。"""
    t = title or ""
    # 显式段落词优先（允许覆盖 main）
    if _contains_any(t, _EXTRA_KEYWORDS):
        return "extra"
    if _contains_any(t, _PROLOGUE_KEYWORDS):
        return "prologue"
    if _contains_any(t, _EPILOGUE_KEYWORDS):
        return "epilogue"
    # 严格硬结构 → main
    if has_strict_main_head(t):
        return "main"
    # 其余一律 announcement，等 content_filter 阶段再基于内容判断
    return "announcement"


def parse_chapter_number(title: str) -> Optional[int]:
    if not title:
        return None
    t = title.strip()
    m = _RE_CH_MARK.search(t)
    if m:
        token = m.group(1)
        if token.isdigit():
            return int(token)
        n = _cn_to_int(token)
        if n is not None:
            return n
    prefix_match = _RE_PREFIX_NUM.match(t)
    if prefix_match:
        stripped = t[prefix_match.end():]
        m2 = _RE_ARABIC.search(stripped)
        if m2:
            return int(m2.group(1))
        return int(prefix_match.group(1))
    m3 = _RE_ARABIC.search(t)
    if m3:
        return int(m3.group(1))
    return None


_RE_STRIP_CH_MARK = re.compile(rf"第\s*[{_CN_NUM_CHARS}]+\s*[章回节话卷]\s*[:：]?")


def normalize_title(title: str, section: str, number: Optional[int]) -> str:
    original = (title or "").strip()
    if section != "main" or number is None:
        return original
    rest = _RE_STRIP_CH_MARK.sub("", original).strip()
    rest = re.sub(r"^[\-—\.\s、,，:：]+", "", rest).strip()
    if rest:
        return f"第 {number} 章 {rest}"
    return f"第 {number} 章"


def annotate_chapters(refs: Iterable[ChapterRef]) -> list[ChapterRef]:
    out: list[ChapterRef] = []
    for r in refs:
        section = classify_section(r.title)
        out.append(replace(r, section=section))
    return out


def sort_chapters(
    refs: Iterable[ChapterRef],
    mode: str = "source_id",
) -> list[ChapterRef]:
    annotated = list(annotate_chapters(refs))

    def key(ref: ChapterRef):
        prio = SECTION_PRIORITY.get(ref.section or "main", 0)
        if mode == "source_id":
            # 以 chapId（source_id）为主排序依据；元组保证与 chapter_number 模式可比
            num_key = (ref.source_id if ref.source_id is not None else 10**12, 0)
        else:
            # 以标题里的章节号为主排序依据（默认）
            num = parse_chapter_number(ref.title)
            num = num if num is not None else 10**9
            sid = ref.source_id if ref.source_id is not None else 10**12
            num_key = (num, sid)
        return (prio, num_key, ref.index)

    ordered = sorted(annotated, key=key)
    result: list[ChapterRef] = []
    for new_idx, ref in enumerate(ordered):
        result.append(replace(ref, index=new_idx))
    return result


def filter_by_sections(
    refs: Iterable[ChapterRef],
    include: tuple[str, ...] = ("prologue", "main", "extra", "epilogue"),
) -> list[ChapterRef]:
    return [r for r in refs if (r.section or "main") in include]


__all__ = [
    "SECTION_PRIORITY",
    "has_strict_main_head",
    "classify_section",
    "parse_chapter_number",
    "normalize_title",
    "annotate_chapters",
    "sort_chapters",
    "filter_by_sections",
]
