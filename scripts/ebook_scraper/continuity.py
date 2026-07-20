"""章节连续性检测。纯逻辑,不做 IO。

检测:
- 每个 section(尤其是 main)内部章节号是否连续 → 缺号 / gap
- 是否有重复章节号
- 是否有无章节号的章(可能是通告漏检)
- source_id 是否单调递增(不严格,反常的下跳提示可能拉错顺序)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .models import ChapterRef
from .ordering import parse_chapter_number


@dataclass
class ContinuityReport:
    section: str
    total: int = 0
    with_number: int = 0
    without_number: int = 0
    min_number: int | None = None
    max_number: int | None = None
    missing_numbers: list[int] = field(default_factory=list)      # 期望但不存在
    duplicate_numbers: list[int] = field(default_factory=list)     # 出现 >1 次
    duplicate_titles: list[tuple[int, list[str]]] = field(default_factory=list)  # (n, titles)
    unnumbered_titles: list[str] = field(default_factory=list)
    source_id_regressions: list[tuple[str, int, str, int]] = field(default_factory=list)
    # (prev_title, prev_source_id, curr_title, curr_source_id)
    outlier_numbers: list[int] = field(default_factory=list)  # 相对中位数异常偏高/偏低的章节号
    title_mismatches: list[tuple[int, int, str]] = field(default_factory=list)
    # (position_1based, parsed_chapter_number, title) 标题号与排序位置不符

    @property
    def ok(self) -> bool:
        return (
            not self.missing_numbers
            and not self.duplicate_numbers
            and not self.unnumbered_titles
            and not self.source_id_regressions
            and not self.outlier_numbers
        )

    def summary(self) -> str:
        parts = [f"[{self.section}] total={self.total}"]
        if self.with_number:
            parts.append(f"numbered={self.with_number}")
        if self.without_number:
            parts.append(f"unnumbered={self.without_number}")
        if self.min_number is not None:
            parts.append(f"range={self.min_number}..{self.max_number}")
        if self.missing_numbers:
            parts.append(f"missing={_compact(self.missing_numbers)}")
        if self.duplicate_numbers:
            parts.append(f"dup={_compact(self.duplicate_numbers)}")
        if self.outlier_numbers:
            parts.append(f"outliers={_compact(self.outlier_numbers)}")
        if self.title_mismatches:
            parts.append(f"titleMismatches={len(self.title_mismatches)}")
        if self.unnumbered_titles:
            preview = self.unnumbered_titles[:5]
            more = "" if len(self.unnumbered_titles) <= 5 else f",+{len(self.unnumbered_titles)-5}"
            parts.append(f"noNumTitles=[{','.join(preview)}{more}]")
        if self.source_id_regressions:
            parts.append(f"sourceIdDrops={len(self.source_id_regressions)}")
        return " ".join(parts)


def _compact(nums: list[int]) -> str:
    """把 [1,2,3,7,8,10] 压成 '1-3,7-8,10'。"""
    if not nums:
        return ""
    nums = sorted(set(nums))
    ranges: list[str] = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = n
    ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ",".join(ranges)


def _median_int(nums: list[int]) -> int:
    import statistics
    return int(statistics.median(nums)) if nums else 0


def check_section(refs: list[ChapterRef], section: str) -> ContinuityReport:
    report = ContinuityReport(section=section, total=len(refs))

    numbers: list[tuple[int, str]] = []
    for r in refs:
        n = parse_chapter_number(r.title)
        if n is None:
            report.without_number += 1
            report.unnumbered_titles.append(r.title)
        else:
            numbers.append((n, r.title))

    report.with_number = len(numbers)

    if numbers:
        nums_only = [n for n, _ in numbers]
        report.min_number = min(nums_only)
        report.max_number = max(nums_only)

        # 重复
        seen: dict[int, list[str]] = {}
        for n, t in numbers:
            seen.setdefault(n, []).append(t)
        for n, ts in seen.items():
            if len(ts) > 1:
                report.duplicate_numbers.append(n)
                report.duplicate_titles.append((n, ts))
        report.duplicate_numbers.sort()

        # 标题号 vs 排序位置 偏差检测（source_id 排序场景）
        for i, (n, title) in enumerate(numbers):
            expected = i + 1
            if n != expected:
                report.title_mismatches.append((expected, n, title))
        report.title_mismatches.sort()

        # 离群章节号检测：用位置偏差代替中位数法，避免大编号书误报。
        # 对 source_id 排序的书，章节号应 ≈ 位置+1；偏离 >100 视为笔误。
        for i, (n, _) in enumerate(numbers):
            expected = i + 1
            if abs(n - expected) > 100:
                report.outlier_numbers.append(n)
        report.outlier_numbers = sorted(set(report.outlier_numbers))

        # 缺号：在 min..max 区间里未出现的号，但排除离群章节号引起的“虚假缺号”。
        present = set(nums_only)
        # 把离群的很高章号剥离，以“正常数据区"的 max 作为缺号上限
        cleaned = [n for n in nums_only if n not in report.outlier_numbers]
        upper = max(cleaned) if cleaned else report.max_number
        expected_range = range(report.min_number, upper + 1)
        report.missing_numbers = [i for i in expected_range if i not in present]

    # source_id 单调性监测（在同 section 内）：
    # 仅当同一 section 内 source_id 方向不一致（既有上升又有下降）时才报回退。
    # 部分站点（如 xbiquge99）早写晚发，后发布章节 id 反而更小，全程单调下降不应报错。
    sids: list[tuple[str, int]] = [(r.title, r.source_id) for r in refs if r.source_id is not None]
    if len(sids) >= 2:
        ascending = 0
        descending = 0
        for (prev_title, prev_sid), (cur_title, cur_sid) in zip(sids, sids[1:]):
            if cur_sid > prev_sid:
                ascending += 1
            elif cur_sid < prev_sid:
                descending += 1
        # 只有方向混乱时才归为“回退”；单调升/降都视为正常
        if ascending > 0 and descending > 0:
            # 把“少数方向”的 transition 当作异常报出
            minority_ascending = ascending <= descending
            for (prev_title, prev_sid), (cur_title, cur_sid) in zip(sids, sids[1:]):
                is_ascending_step = cur_sid > prev_sid
                is_descending_step = cur_sid < prev_sid
                if minority_ascending and is_ascending_step:
                    report.source_id_regressions.append(
                        (prev_title, prev_sid, cur_title, cur_sid)
                    )
                elif (not minority_ascending) and is_descending_step:
                    report.source_id_regressions.append(
                        (prev_title, prev_sid, cur_title, cur_sid)
                    )

    return report


def check_continuity(refs: Iterable[ChapterRef]) -> dict[str, ContinuityReport]:
    """对已排序的章节列表分 section 生成连续性报告。"""
    grouped: dict[str, list[ChapterRef]] = {}
    for r in refs:
        grouped.setdefault(r.section or "main", []).append(r)
    return {s: check_section(rs, s) for s, rs in grouped.items()}


def format_report(reports: dict[str, ContinuityReport], verbose: bool = False) -> str:
    lines: list[str] = []
    section_order = ["prologue", "main", "extra", "epilogue", "announcement"]
    for s in section_order:
        if s in reports:
            r = reports[s]
            marker = "✅" if r.ok else "⚠️"
            lines.append(f"{marker} {r.summary()}")
            if verbose and r.duplicate_titles:
                for n, titles in r.duplicate_titles[:5]:
                    lines.append(f"    dup #{n}: {titles}")
            if verbose and r.source_id_regressions:
                for pt, ps, ct, cs in r.source_id_regressions[:5]:
                    lines.append(f"    source_id drop: {pt} ({ps}) → {ct} ({cs})")
            if verbose and r.title_mismatches:
                for pos, num, title in r.title_mismatches[:5]:
                    lines.append(f"    title mismatch at #{pos}: title says #{num} ({title})")
    # 其他未知 section
    for s, r in reports.items():
        if s not in section_order:
            lines.append(f"⚠️ {r.summary()}")
    return "\n".join(lines) if lines else "(no chapters)"


def is_all_ok(reports: dict[str, ContinuityReport]) -> bool:
    return all(r.ok for r in reports.values())


__all__ = [
    "ContinuityReport",
    "check_section",
    "check_continuity",
    "format_report",
    "is_all_ok",
]
