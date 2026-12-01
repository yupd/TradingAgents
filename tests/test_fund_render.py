import pytest

from fund.fetch import (
    Fees,
    FeeTier,
    FundBasic,
    FundFacts,
    Holding,
    NavPoint,
    PerformanceRow,
)
from fund.render import render_fund
from fund.rules import FundMetrics


def _facts(gaps=None):
    return FundFacts(
        code="005698",
        basic=FundBasic(code="005698", name="测试基金", manager="张三", scale="10亿"),
        nav=[NavPoint("2026-11-27", 1.1, None)],
        holdings=[Holding("甲", "A", 5.0, "2026年3季度股票投资明细")],
        fees=Fees(
            [FeeTier("买入", "0-50万", 1.5, None)],
            [FeeTier("卖出", "30-365天", 0.5, None)],
            1.2,
            0.2,
            "雪球",
        ),
        performance=[PerformanceRow("阶段业绩", "近1年", -19.6, 62.1, "114/147")],
        risk=[],
        gaps=gaps or [],
        as_of="2026-11-27",
    )


def _metrics():
    return FundMetrics(
        1.1,
        "2026-11-27",
        -19.0,
        10.0,
        -62.1,
        -59.1,
        1.2,
        2.0,
        -8.3,
        -45.0,
        40.0,
        -0.4,
        22.7,
        10,
        "高波动",
    )


@pytest.mark.unit
def test_report_has_seven_sections():
    text = render_fund(_facts(), _metrics())

    for heading in (
        "结论",
        "基本画像",
        "业绩",
        "风险",
        "持仓",
        "费用与交易",
        "数据缺口",
    ):
        assert f"## {heading}" in text


@pytest.mark.unit
def test_conclusion_contains_key_metrics():
    text = render_fund(_facts(), _metrics())

    assert "测试基金" in text
    assert "1.10" in text
    assert "1.1000" in text
    assert "-62.10%" in text
    assert "高波动" in text
    assert "22.70%" in text


@pytest.mark.unit
def test_fixed_fee_renders_yuan_not_percent():
    facts = _facts()
    facts.fees.subscription = [FeeTier("买入", "500万以上", None, 1000.0)]

    text = render_fund(facts, _metrics())

    assert "1000 元" in text
    assert "1000.00%" not in text


@pytest.mark.unit
def test_performance_max_drawdown_renders_negative():
    text = render_fund(_facts(), _metrics())
    section = text.split("## 业绩")[1].split("## 风险")[0]

    assert "-62.10%" in section
    assert "+62.10%" not in section


@pytest.mark.unit
def test_short_history_renders_unavailable_without_error():
    metrics = FundMetrics(
        1.1, "2026-11-27", ma60=None, ma60_gap=None, vol_1y=None
    )

    text = render_fund(_facts(), metrics)

    assert "## 风险" in text
    assert "不可用" in text


@pytest.mark.unit
def test_gaps_render_as_bullets_or_none():
    assert "无" in render_fund(_facts(), _metrics()).split("## 数据缺口")[1]

    text = render_fund(_facts(gaps=["nav: down"]), _metrics())

    assert "- nav: down" in text
