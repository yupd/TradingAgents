import pytest

from fund.fetch import (
    AssetAllocation,
    Fees,
    FeeTier,
    FundBasic,
    FundFacts,
    Holding,
    IndustryAllocation,
    NavPoint,
    PerformanceRow,
    ProfitProbability,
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
def test_interpretation_section_renders_after_conclusion():
    from fund.summarize import FundInterpretation

    text = render_fund(
        _facts(),
        _metrics(),
        interpretation=FundInterpretation("- 产品要点", "- 持有期要点"),
    )

    assert text.index("## 结论") < text.index("## 解读") < text.index("## 基本画像")
    assert "### 产品解读" in text
    assert "### 持有期与成本" in text
    assert "- 产品要点" in text
    assert "- 持有期要点" in text


@pytest.mark.unit
def test_interpretation_failed_text_still_renders():
    from fund.summarize import FundInterpretation

    text = render_fund(
        _facts(),
        _metrics(),
        interpretation=FundInterpretation("解读生成失败", "解读生成失败"),
    )

    assert text.count("解读生成失败") == 2


def _history_facts():
    facts = _facts()
    facts.holdings_history = [
        Holding("甲", "A", 5.0, "2026年3季度股票投资明细"),
        Holding("乙", "B", 2.0, "2026年3季度股票投资明细"),
        Holding("丙", "C", 1.0, "2026年3季度股票投资明细"),
        Holding("戊", "E", 1.0, "2026年3季度股票投资明细"),
        Holding("甲", "A", 5.0, "2026年4季度股票投资明细"),
        Holding("乙", "B", 3.0, "2026年4季度股票投资明细"),
        Holding("丁", "D", 4.0, "2026年4季度股票投资明细"),
        Holding("戊", "E", 0.5, "2026年4季度股票投资明细"),
    ]
    return facts


@pytest.mark.unit
def test_holdings_change_section_lists_categories():
    from fund.rules import derive_fund

    facts = _history_facts()

    text = render_fund(facts, _metrics(), derived=derive_fund(facts))
    section = text.split("## 季度调仓")[1].split("## 费用与交易")[0]

    assert "新进" in section
    assert "退出" in section
    assert "加仓" in section
    assert "减仓" in section
    assert "丁" in section and "丙" in section


@pytest.mark.unit
def test_holdings_change_section_reports_single_quarter():
    from fund.rules import derive_fund

    facts = _facts()
    facts.holdings_history = [
        Holding("甲", "A", 5.0, "2026年4季度股票投资明细")
    ]

    text = render_fund(facts, _metrics(), derived=derive_fund(facts))

    assert "## 季度调仓" in text
    assert "无法对比" in text


@pytest.mark.unit
def test_industry_and_asset_section_renders_data():
    from fund.rules import derive_fund

    facts = _facts()
    facts.industry_allocation = [
        IndustryAllocation("信息技术", 66.5, "2026-09-30", "东方财富（akshare）")
    ]
    facts.asset_allocation = AssetAllocation(
        stock=74.07, cash=11.58, other=16.5, as_of="2026-09-30",
        source="雪球（akshare）",
    )

    text = render_fund(facts, _metrics(), derived=derive_fund(facts))
    section = text.split("## 行业与资产配置")[1].split("## 费用与交易")[0]

    assert "信息技术" in section
    assert "66.50%" in section
    assert "行业集中" in section
    assert "股票" in section
    assert "74.07%" in section
    assert "现金" in section


@pytest.mark.unit
def test_industry_and_asset_section_marks_unavailable():
    from fund.rules import derive_fund

    facts = _facts()

    text = render_fund(facts, _metrics(), derived=derive_fund(facts))
    section = text.split("## 行业与资产配置")[1].split("## 费用与交易")[0]

    assert section.count("数据不可用") == 2


@pytest.mark.unit
def test_header_and_footer_disclose_sources_lags_and_disclaimer():
    facts = _facts()
    facts.sources = ["雪球（akshare）", "东方财富（akshare）"]

    text = render_fund(facts, _metrics())

    assert "数据截止：2026-11-27" in text
    assert "雪球（akshare）" in text
    assert "东方财富（akshare）" in text
    assert "季报披露" in text
    assert "存在滞后" in text
    assert "不构成投资建议" in text


@pytest.mark.unit
def test_profit_probability_section_renders_rows():
    facts = _facts()
    facts.profit_probability = [
        ProfitProbability("满1年", 74.0, 17.38),
        ProfitProbability("满2年", 73.0, 32.84),
    ]

    text = render_fund(facts, _metrics())
    section = text.split("## 持有期盈利概率")[1].split("## 数据缺口")[0]

    assert "满1年" in section
    assert "74.00%" in section
    assert "+17.38%" in section


@pytest.mark.unit
def test_profit_probability_section_marks_unavailable():
    text = render_fund(_facts(), _metrics())
    section = text.split("## 持有期盈利概率")[1].split("## 数据缺口")[0]

    assert "数据不可用" in section


@pytest.mark.unit
def test_gaps_render_as_bullets_or_none():
    assert "无" in render_fund(_facts(), _metrics()).split("## 数据缺口")[1]

    text = render_fund(_facts(gaps=["nav: down"]), _metrics())

    assert "- nav: down" in text
