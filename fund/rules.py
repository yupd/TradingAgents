"""Deterministic fund metrics computed from NAV and holdings; no I/O."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from fund.fetch import Holding, NavPoint, RiskRow


@dataclass
class FundMetrics:
    latest_nav: float | None = None
    latest_date: str | None = None
    ret_ytd: float | None = None
    ret_since: float | None = None
    max_drawdown: float | None = None
    current_drawdown: float | None = None
    ma20: float | None = None
    ma60: float | None = None
    ma20_gap: float | None = None
    ma60_gap: float | None = None
    vol_1y: float | None = None
    sharpe_1y: float | None = None
    top10_weight: float | None = None
    holding_count: int | None = None
    risk_label: str | None = None


def _value_on_or_before(points: list[NavPoint], target: str) -> NavPoint | None:
    eligible = [point for point in points if point.date <= target]
    return eligible[-1] if eligible else None


def _mean_last(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return sum(values[-window:]) / window


def top10_weight(holdings: list[Holding]) -> float | None:
    if not holdings:
        return None
    ranked = sorted(holdings, key=lambda holding: holding.weight, reverse=True)
    return sum(holding.weight for holding in ranked[:10])


def _drawdowns(points: list[NavPoint]) -> tuple[float | None, float | None]:
    if not points:
        return None, None
    peak = points[0].nav
    max_drawdown = 0.0
    for point in points:
        peak = max(peak, point.nav)
        max_drawdown = min(max_drawdown, point.nav / peak - 1)
    current = points[-1].nav / peak - 1
    return max_drawdown * 100, current * 100


def _fallback_risk(points: list[NavPoint]) -> tuple[float | None, float | None]:
    tail = points[-252:]
    returns = [
        tail[index].nav / tail[index - 1].nav - 1
        for index in range(1, len(tail))
    ]
    if len(returns) < 2:
        return None, None
    mean = sum(returns) / len(returns)
    variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    std = math.sqrt(variance)
    if std == 0:
        return 0.0, None
    return std * math.sqrt(252) * 100, mean / std * math.sqrt(252)


def _risk_label(volatility: float | None) -> str:
    if volatility is None:
        return "波动未知"
    if volatility >= 35:
        return "高波动"
    if volatility >= 25:
        return "中高波动"
    if volatility >= 15:
        return "中等波动"
    return "低波动"


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


_QUARTER = re.compile(r"(\d{4})年(\d)季度")


def _quarter_key(quarter: str) -> tuple[int, int] | None:
    match = _QUARTER.search(quarter or "")
    return None if match is None else (int(match.group(1)), int(match.group(2)))


@dataclass
class HoldingChange:
    name: str
    code: str
    weight: float | None = None
    previous_weight: float | None = None
    delta: float | None = None


@dataclass
class HoldingsChange:
    available: bool = False
    current_quarter: str | None = None
    previous_quarter: str | None = None
    reason: str | None = None
    new: list[HoldingChange] = field(default_factory=list)
    exited: list[HoldingChange] = field(default_factory=list)
    increased: list[HoldingChange] = field(default_factory=list)
    decreased: list[HoldingChange] = field(default_factory=list)


def _merge_holdings(rows: list[Holding]) -> dict[str, tuple[str, float]]:
    merged: dict[str, tuple[str, float]] = {}
    for row in rows:
        name, weight = merged.get(row.code, (row.name, 0.0))
        merged[row.code] = (name, weight + row.weight)
    return merged


def compute_holdings_change(
    history: list[Holding], limit: int = 5
) -> HoldingsChange:
    by_quarter: dict[tuple[int, int], list[Holding]] = {}
    labels: dict[tuple[int, int], str] = {}
    for holding in history:
        key = _quarter_key(holding.quarter)
        if key is None:
            continue
        by_quarter.setdefault(key, []).append(holding)
        labels[key] = holding.quarter
    if not by_quarter:
        return HoldingsChange(reason="数据不可用")
    if len(by_quarter) < 2:
        return HoldingsChange(reason="缺少上一季度数据，无法对比")

    keys = sorted(by_quarter)
    previous_key, current_key = keys[-2], keys[-1]
    previous = _merge_holdings(by_quarter[previous_key])
    current = _merge_holdings(by_quarter[current_key])

    new = [
        HoldingChange(name, code, weight=weight)
        for code, (name, weight) in current.items()
        if code not in previous
    ]
    exited = [
        HoldingChange(name, code, previous_weight=weight)
        for code, (name, weight) in previous.items()
        if code not in current
    ]
    increased, decreased = [], []
    for code in current.keys() & previous.keys():
        name, weight = current[code]
        _, previous_weight = previous[code]
        delta = weight - previous_weight
        if delta > 0:
            increased.append(
                HoldingChange(name, code, weight, previous_weight, delta)
            )
        elif delta < 0:
            decreased.append(
                HoldingChange(name, code, weight, previous_weight, delta)
            )

    new.sort(key=lambda row: row.weight or 0, reverse=True)
    exited.sort(key=lambda row: row.previous_weight or 0, reverse=True)
    increased.sort(key=lambda row: row.delta or 0, reverse=True)
    decreased.sort(key=lambda row: row.delta or 0)
    return HoldingsChange(
        available=True,
        current_quarter=labels[current_key],
        previous_quarter=labels[previous_key],
        new=new[:limit],
        exited=exited[:limit],
        increased=increased[:limit],
        decreased=decreased[:limit],
    )


@dataclass
class IndustryConcentration:
    industry: str | None = None
    weight: float | None = None
    label: str = "不可用"


def compute_industry_concentration(
    allocation,
) -> IndustryConcentration:
    if not allocation:
        return IndustryConcentration()
    top = max(allocation, key=lambda row: row.weight)
    if top.weight >= 50:
        label = "行业集中"
    elif top.weight >= 30:
        label = "较集中"
    else:
        label = "分散"
    return IndustryConcentration(top.industry, top.weight, label)


@dataclass
class PeerPercentile:
    period: str
    rank: int
    total: int
    top_pct: float


_RANK = re.compile(r"(\d+)\s*/\s*(\d+)")


def peer_percentile(performance, period: str = "近1年") -> PeerPercentile | None:
    row = next((item for item in performance if item.period == period), None)
    if row is None or not row.rank:
        return None
    match = _RANK.search(row.rank)
    if match is None:
        return None
    rank, total = int(match.group(1)), int(match.group(2))
    if rank <= 0 or total <= 0:
        return None
    return PeerPercentile(period, rank, total, rank / total * 100)


@dataclass
class FundDerived:
    holdings_change: HoldingsChange
    industry_concentration: IndustryConcentration
    peer: PeerPercentile | None = None


def derive_fund(facts) -> FundDerived:
    return FundDerived(
        holdings_change=compute_holdings_change(facts.holdings_history),
        industry_concentration=compute_industry_concentration(
            facts.industry_allocation
        ),
        peer=peer_percentile(facts.performance),
    )


def compute_metrics(
    nav: list[NavPoint],
    holdings: list[Holding],
    risk: list[RiskRow] | None = None,
) -> FundMetrics:
    points = sorted(
        [point for point in nav if point.nav > 0], key=lambda point: point.date
    )
    latest_nav = latest_date = ret_ytd = ret_since = None
    max_drawdown = current_drawdown = None
    ma20 = ma60 = ma20_gap = ma60_gap = None

    if points:
        latest = points[-1]
        latest_nav, latest_date = latest.nav, latest.date
        ret_since = (latest.nav / points[0].nav - 1) * 100
        ytd_target = f"{int(latest.date[:4]) - 1}-12-31"
        base = _value_on_or_before(points, ytd_target)
        if base is not None:
            ret_ytd = (latest.nav / base.nav - 1) * 100
        max_drawdown, current_drawdown = _drawdowns(points)
        closes = [point.nav for point in points]
        ma20 = _mean_last(closes, 20)
        ma60 = _mean_last(closes, 60)
        if ma20 is not None:
            ma20_gap = (latest.nav / ma20 - 1) * 100
        if ma60 is not None:
            ma60_gap = (latest.nav / ma60 - 1) * 100

    risk_row = next(
        (row for row in (risk or []) if row.period == "近1年"), None
    )
    if risk_row is not None and risk_row.volatility is not None:
        volatility = risk_row.volatility
        sharpe = risk_row.sharpe
    else:
        volatility, sharpe = _fallback_risk(points)

    weight = top10_weight(holdings)
    return FundMetrics(
        latest_nav=latest_nav,
        latest_date=latest_date,
        ret_ytd=_round(ret_ytd),
        ret_since=_round(ret_since),
        max_drawdown=_round(max_drawdown),
        current_drawdown=_round(current_drawdown),
        ma20=_round(ma20, 4),
        ma60=_round(ma60, 4),
        ma20_gap=_round(ma20_gap),
        ma60_gap=_round(ma60_gap),
        vol_1y=_round(volatility),
        sharpe_1y=_round(sharpe),
        top10_weight=_round(weight),
        holding_count=len(holdings) if holdings else None,
        risk_label=_risk_label(volatility),
    )
