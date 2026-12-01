"""One Markdown report for one fund."""

from __future__ import annotations

from fund.fetch import FundFacts
from fund.rules import FundMetrics

_NA = "不可用"
_UNAVAILABLE = "数据不可用"

_HEADINGS = ("结论", "基本画像", "业绩", "风险", "持仓", "费用与交易", "数据缺口")


def _num(value: float | None, pattern: str = "{:.2f}") -> str:
    return _NA if value is None else pattern.format(value)


def _pct(value: float | None) -> str:
    return _num(value, "{:+.2f}%")


def _rate(value: float | None) -> str:
    return _num(value, "{:.2f}%")


def _table(header, rows) -> str:
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join(lines)


def _conclusion(facts: FundFacts, metrics: FundMetrics) -> str:
    name = facts.basic.name if facts.basic and facts.basic.name else facts.code
    return "\n".join(
        [
            f"基金：{name}（{facts.code}）",
            f"最新净值：{_num(metrics.latest_nav, '{:.4f}')}（{metrics.latest_date or _NA}）",
            f"今年以来：{_pct(metrics.ret_ytd)}｜成立以来：{_pct(metrics.ret_since)}",
            f"最大回撤：{_pct(metrics.max_drawdown)}｜当前回撤：{_pct(metrics.current_drawdown)}",
            f"近1年波动：{_rate(metrics.vol_1y)}｜近1年夏普：{_num(metrics.sharpe_1y)}"
            f"｜风险标签：{metrics.risk_label or '波动未知'}",
            f"前十大集中度：{_rate(metrics.top10_weight)}",
        ]
    )


def _basic(facts: FundFacts) -> str:
    basic = facts.basic
    if basic is None:
        return _UNAVAILABLE
    rows = [
        ("代码", basic.code),
        ("名称", basic.name or _NA),
        ("类型", basic.fund_type or _NA),
        ("成立", basic.inception or _NA),
        ("基金经理", basic.manager or _NA),
        ("基金公司", basic.company or _NA),
        ("规模", basic.scale or _NA),
        ("业绩基准", basic.benchmark or _NA),
    ]
    return _table(("项目", "内容"), rows)


def _performance(facts: FundFacts) -> str:
    if not facts.performance:
        return _UNAVAILABLE
    rows = [
        (
            row.category or _NA,
            row.period or _NA,
            _pct(row.return_pct),
            _pct(-abs(row.max_drawdown)) if row.max_drawdown is not None else _NA,
            row.rank or _NA,
        )
        for row in facts.performance
    ]
    return _table(("类型", "周期", "区间收益", "最大回撤", "同类排名"), rows)


def _risk(metrics: FundMetrics) -> str:
    rows = [
        ("最新净值", _num(metrics.latest_nav, "{:.4f}")),
        ("MA20", _num(metrics.ma20, "{:.4f}")),
        ("MA60", _num(metrics.ma60, "{:.4f}")),
        ("MA20 偏离", _pct(metrics.ma20_gap)),
        ("MA60 偏离", _pct(metrics.ma60_gap)),
        ("最大回撤", _pct(metrics.max_drawdown)),
        ("当前回撤", _pct(metrics.current_drawdown)),
        ("近1年波动", _rate(metrics.vol_1y)),
        ("近1年夏普", _num(metrics.sharpe_1y)),
    ]
    return _table(("指标", "数值"), rows)


def _holdings(facts: FundFacts, metrics: FundMetrics) -> str:
    if not facts.holdings:
        return _UNAVAILABLE
    rows = [(holding.name, holding.code, _rate(holding.weight)) for holding in facts.holdings]
    table = _table(("股票", "代码", "占净值"), rows)
    return "\n".join(
        [
            table,
            "",
            f"前十大合计：{_rate(metrics.top10_weight)}"
            f"｜持仓数：{metrics.holding_count if metrics.holding_count is not None else _NA}",
        ]
    )


def _fee_value(tier) -> str:
    if tier.fixed is not None:
        return f"{tier.fixed:.0f} 元"
    return _rate(tier.rate)


def _fees(facts: FundFacts) -> str:
    fees = facts.fees
    if fees is None:
        return _UNAVAILABLE
    lines = ["### 申购", ""]
    lines.append(
        _table(
            ("条件", "费率"),
            [(tier.condition or _NA, _fee_value(tier)) for tier in fees.subscription],
        )
        if fees.subscription
        else _UNAVAILABLE
    )
    lines += ["", "### 赎回", ""]
    lines.append(
        _table(
            ("条件", "费率"),
            [(tier.condition or _NA, _fee_value(tier)) for tier in fees.redemption],
        )
        if fees.redemption
        else _UNAVAILABLE
    )
    lines += [
        "",
        f"管理费：{_rate(fees.management)}｜托管费：{_rate(fees.custody)}",
        "",
        "申购限额、官方公告与新闻不在本报告覆盖范围内，需外部检索。",
    ]
    return "\n".join(lines)


def _gaps(facts: FundFacts) -> str:
    if not facts.gaps:
        return "无"
    return "\n".join(f"- {gap}" for gap in facts.gaps)


def render_fund(facts: FundFacts, metrics: FundMetrics) -> str:
    """The seven-section Markdown report; pure and I/O-free."""
    sections = {
        "结论": _conclusion(facts, metrics),
        "基本画像": _basic(facts),
        "业绩": _performance(facts),
        "风险": _risk(metrics),
        "持仓": _holdings(facts, metrics),
        "费用与交易": _fees(facts),
        "数据缺口": _gaps(facts),
    }
    lines = [f"# 基金分析 {facts.code}", f"数据截止：{facts.as_of or _NA}"]
    for heading in _HEADINGS:
        lines += ["", f"## {heading}", "", sections[heading]]
    return "\n".join(lines).rstrip() + "\n"
