"""Deterministic fund metrics computed from NAV and holdings; no I/O."""

from __future__ import annotations

import math
from dataclasses import dataclass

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
