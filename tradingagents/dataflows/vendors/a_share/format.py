"""Typed A-share values rendered as the strings the agent tools return."""

from __future__ import annotations

from .patterns import (
    BIAS_THRESHOLD, PATTERN_DIRECTIONS, PATTERN_NAMES, PatternBias, PatternHit)
from .types import AStockSymbol, DailyBar, Snapshot


def _table(rows: list[list[object]], header: list[str]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def format_bars(symbol: AStockSymbol, bars: list[DailyBar], title: str = "日线") -> str:
    source = bars[-1].source if bars else "unknown"
    through = bars[-1].date if bars else "unknown"
    rows = [[b.date, f"{b.open:.2f}", f"{b.high:.2f}", f"{b.low:.2f}",
             f"{b.close:.2f}", f"{b.volume:.0f}"] for b in bars]
    return (f"# {symbol.display} {title}\n\n"
            + _table(rows, ["Date", "Open", "High", "Low", "Close", "Volume"])
            + f"\n\nSource: {source} | As of: {through} | 单位：元、手")


def format_patterns(symbol: AStockSymbol, hits: tuple[PatternHit, ...],
                    source: str, as_of: str, window: int,
                    skipped: tuple[str, ...] = ()) -> str:
    if hits:
        rows = [[hit.date, hit.pattern, hit.direction, hit.rule, hit.detail]
                for hit in hits]
        body = _table(rows, ["日期", "形态", "方向", "规则", "依据"])
    else:
        body = f"未检测到匹配形态（窗口 {window} 根）"
    text = (f"# {symbol.display} K线形态\n\n{body}\n\n"
            f"Source: {source} | As of: {as_of} | 窗口：{window} 根")
    if skipped:
        names = "、".join(PATTERN_NAMES[rule] for rule in skipped)
        text += f"\n历史不足，已跳过：{names}"
    return text


def _rule_breakdown(bias: PatternBias, direction: str) -> str:
    names = [f"{PATTERN_NAMES[rule]}×{count}" for rule, count in bias.by_rule
             if PATTERN_DIRECTIONS[rule] == direction]
    return f"（{'、'.join(names)}）" if names else ""


def format_pattern_report(symbol: AStockSymbol, hits: tuple[PatternHit, ...],
                          bias: PatternBias, source: str, as_of: str,
                          window: int, skipped: tuple[str, ...] = ()) -> str:
    if hits:
        rows = [[hit.date, hit.pattern, hit.direction, hit.rule, hit.detail]
                for hit in hits]
        body = _table(rows, ["日期", "形态", "方向", "规则", "依据"])
    else:
        body = f"未检测到匹配形态（窗口 {window} 根）"
    conclusion = bias.verdict if hits else "未检测到形态，无法给出倾向"
    summary = "\n".join([
        "## 形态倾向",
        f"- 看涨 {bias.bullish}{_rule_breakdown(bias, '看涨')}",
        f"- 看跌 {bias.bearish}{_rule_breakdown(bias, '看跌')}",
        f"- 中性 {bias.neutral}{_rule_breakdown(bias, '中性')}",
        f"- 净看涨：{bias.net:+d}；阈值 ±{BIAS_THRESHOLD} → {conclusion}",
        "- 仅描述已识别形态，不构成价格预测。",
    ])
    text = (f"# {symbol.display} K线形态\n\n{body}\n\n{summary}\n\n"
            f"Source: {source} | As of: {as_of} | 窗口：{window} 根")
    if skipped:
        names = "、".join(PATTERN_NAMES[rule] for rule in skipped)
        text += f"\n历史不足，已跳过：{names}"
    return text


def format_snapshot(symbol: AStockSymbol, snap: Snapshot) -> str:
    rows = [
        ["名称", snap.name],
        ["最新价", f"{snap.price:.2f}"],
        ["昨收", f"{snap.prev_close:.2f}"],
        ["涨跌幅", f"{snap.change_pct:.2f}%"],
        ["成交量（手）", f"{snap.volume:.0f}"],
        ["换手率", "—" if snap.turnover_rate is None else f"{snap.turnover_rate:.2f}%"],
        ["市盈率(TTM)", "—" if snap.pe_ttm is None else f"{snap.pe_ttm:.2f}"],
        ["市净率", "—" if snap.pb is None else f"{snap.pb:.2f}"],
    ]
    return (f"# {symbol.display} 快照\n\n" + _table(rows, ["项", "值"])
            + f"\n\nSource: {snap.source} | As of: {snap.as_of}")
