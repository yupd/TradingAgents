"""Fetch one fund's public data; every source degrades to a recorded gap."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date

logger = logging.getLogger(__name__)

SOURCE_XQ = "雪球（akshare）"
SOURCE_EM = "东方财富（akshare）"

QUARTER_RE = re.compile(r"(\d{4})年(\d)季度")


@dataclass
class FundBasic:
    code: str
    name: str | None = None
    full_name: str | None = None
    fund_type: str | None = None
    inception: str | None = None
    manager: str | None = None
    company: str | None = None
    custodian: str | None = None
    scale: str | None = None
    benchmark: str | None = None
    source: str = SOURCE_XQ
    as_of: str | None = None


@dataclass
class NavPoint:
    date: str
    nav: float
    change_pct: float | None = None


@dataclass
class Holding:
    name: str
    code: str
    weight: float
    quarter: str


@dataclass
class FeeTier:
    kind: str
    condition: str
    rate: float | None = None
    fixed: float | None = None


@dataclass
class Fees:
    subscription: list[FeeTier] = field(default_factory=list)
    redemption: list[FeeTier] = field(default_factory=list)
    management: float | None = None
    custody: float | None = None
    source: str = SOURCE_XQ


@dataclass
class PerformanceRow:
    category: str
    period: str
    return_pct: float | None = None
    max_drawdown: float | None = None
    rank: str | None = None


@dataclass
class RiskRow:
    period: str
    volatility: float | None = None
    sharpe: float | None = None
    max_drawdown: float | None = None


@dataclass
class FundFacts:
    code: str
    basic: FundBasic | None = None
    nav: list[NavPoint] = field(default_factory=list)
    holdings: list[Holding] = field(default_factory=list)
    fees: Fees | None = None
    performance: list[PerformanceRow] = field(default_factory=list)
    risk: list[RiskRow] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    as_of: str | None = None


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number  # akshare uses NaN for missing


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "<na>", "nat"}:
        return None
    return text


def _fetch_basic(code: str) -> FundBasic:
    import akshare as ak

    frame = ak.fund_individual_basic_info_xq(symbol=code)
    if frame is None or frame.empty:
        raise ValueError("无可用基本信息")
    values = dict(zip(frame["item"], frame["value"]))
    return FundBasic(
        code=code,
        name=_text(values.get("基金名称")),
        full_name=_text(values.get("基金全称")),
        fund_type=_text(values.get("基金类型")),
        inception=_text(values.get("成立时间")),
        manager=_text(values.get("基金经理")),
        company=_text(values.get("基金公司")),
        custodian=_text(values.get("托管银行")),
        scale=_text(values.get("最新规模")),
        benchmark=_text(values.get("业绩比较基准")),
    )


def _fetch_nav(code: str) -> list[NavPoint]:
    import akshare as ak

    frame = ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势")
    if frame is None or frame.empty:
        raise ValueError("无可用净值")
    points = []
    for _, row in frame.iterrows():
        day = _text(row.get("净值日期"))
        nav = _num(row.get("单位净值"))
        if day and nav is not None and nav > 0:
            points.append(
                NavPoint(
                    date=day[:10],
                    nav=nav,
                    change_pct=_num(row.get("日增长率")),
                )
            )
    if not points:
        raise ValueError("无可用净值")
    points.sort(key=lambda point: point.date)
    return points


def _fetch_holdings(code: str, year: int) -> list[Holding]:
    import akshare as ak

    frame = ak.fund_portfolio_hold_em(symbol=code, date=str(year))
    if frame is None or frame.empty:
        raise ValueError("无可用持仓")
    rows = []
    for _, row in frame.iterrows():
        match = QUARTER_RE.search(str(row.get("季度", "")))
        if match:
            rows.append(((int(match.group(1)), int(match.group(2))), row))
    if not rows:
        raise ValueError("无可用持仓")
    latest = max(key for key, _ in rows)
    holdings = []
    for key, row in rows:
        if key != latest:
            continue
        name = _text(row.get("股票名称"))
        holding_code = _text(row.get("股票代码"))
        weight = _num(row.get("占净值比例"))
        if name and holding_code and weight is not None:
            holdings.append(
                Holding(
                    name=name,
                    code=holding_code,
                    weight=weight,
                    quarter=str(row.get("季度")),
                )
            )
    if not holdings:
        raise ValueError("无可用持仓")
    holdings.sort(key=lambda holding: holding.weight, reverse=True)
    return holdings[:10]


def _fee_tier(kind: str, condition: str, fee: float | None) -> FeeTier:
    fixed = fee if fee is not None and fee >= 100 and "万" in condition else None
    return FeeTier(kind, condition, None if fixed is not None else fee, fixed)


def _fetch_fees(code: str) -> Fees:
    import akshare as ak

    frame = ak.fund_individual_detail_info_xq(symbol=code)
    if frame is None or frame.empty:
        raise ValueError("无可用费率")
    subscription, redemption = [], []
    management = custody = None
    for _, row in frame.iterrows():
        kind = _text(row.get("费用类型"))
        condition = _text(row.get("条件或名称")) or ""
        fee = _num(row.get("费用"))
        if kind == "买入规则":
            subscription.append(_fee_tier("买入", condition, fee))
        elif kind == "卖出规则":
            redemption.append(_fee_tier("卖出", condition, fee))
        elif kind == "其他费用":
            if "管理费" in condition:
                management = fee
            elif "托管费" in condition:
                custody = fee
    if not subscription and not redemption and management is None and custody is None:
        raise ValueError("无可用费率")
    return Fees(subscription, redemption, management, custody, SOURCE_XQ)


def _fetch_performance(code: str) -> list[PerformanceRow]:
    import akshare as ak

    frame = ak.fund_individual_achievement_xq(symbol=code)
    if frame is None or frame.empty:
        raise ValueError("无可用业绩")
    rows = []
    for _, row in frame.iterrows():
        drawdown = _num(row.get("本产品最大回撒"))
        if drawdown is None:
            drawdown = _num(row.get("本产品最大回撤"))
        rows.append(
            PerformanceRow(
                category=_text(row.get("业绩类型")) or "",
                period=_text(row.get("周期")) or "",
                return_pct=_num(row.get("本产品区间收益")),
                max_drawdown=drawdown,
                rank=_text(row.get("周期收益同类排名")),
            )
        )
    return rows


def _fetch_risk(code: str) -> list[RiskRow]:
    import akshare as ak

    frame = ak.fund_individual_analysis_xq(symbol=code)
    if frame is None or frame.empty:
        raise ValueError("无可用风险数据")
    return [
        RiskRow(
            period=_text(row.get("周期")) or "",
            volatility=_num(row.get("年化波动率")),
            sharpe=_num(row.get("年化夏普比率")),
            max_drawdown=_num(row.get("最大回撤")),
        )
        for _, row in frame.iterrows()
    ]


def fetch_fund(code: str, year: int | None = None) -> FundFacts:
    """All public blocks for one fund; a failed source becomes a gap, not an exception."""
    if not re.fullmatch(r"\d{6}", code or ""):
        raise ValueError("基金代码必须是 6 位数字")
    year = year or date.today().year
    gaps = []
    sources = []

    def attempt(name, fetch):
        try:
            return fetch()
        except Exception as exc:
            logger.warning("基金取数失败：%s", name, exc_info=True)
            gaps.append(f"{name}: {type(exc).__name__}: {exc}")
            return None

    basic = attempt("basic", lambda: _fetch_basic(code))
    nav = attempt("nav", lambda: _fetch_nav(code)) or []
    holdings = attempt("holdings", lambda: _fetch_holdings(code, year)) or []
    fees = attempt("fees", lambda: _fetch_fees(code))
    performance = attempt("performance", lambda: _fetch_performance(code)) or []
    risk = attempt("risk", lambda: _fetch_risk(code)) or []

    if basic is not None:
        sources.append(SOURCE_XQ)
    if nav:
        sources.append(SOURCE_EM)
    if fees is not None:
        sources.append(SOURCE_XQ)
    if performance:
        sources.append(SOURCE_XQ)
    if risk:
        sources.append(SOURCE_XQ)

    return FundFacts(
        code=code,
        basic=basic,
        nav=nav,
        holdings=holdings,
        fees=fees,
        performance=performance,
        risk=risk,
        gaps=gaps,
        sources=list(dict.fromkeys(sources)),
        as_of=nav[-1].date if nav else None,
    )
