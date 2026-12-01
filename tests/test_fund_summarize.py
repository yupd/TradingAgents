import pytest

from fund.fetch import (
    AssetAllocation,
    FeeTier,
    Fees,
    FundBasic,
    FundFacts,
    Holding,
    IndustryAllocation,
    NavPoint,
    PerformanceRow,
    ProfitProbability,
)
from fund.rules import FundMetrics, derive_fund
from fund.summarize import facts_block


def _facts():
    return FundFacts(
        code="005698",
        basic=FundBasic(
            code="005698",
            name="测试基金",
            fund_type="QDII-混合",
            inception="2018-04-17",
            manager="张三",
            company="测试公司",
            scale="53.85亿",
            benchmark="测试基准",
        ),
        nav=[NavPoint("2026-11-27", 1.1, None)],
        holdings=[Holding("甲", "A", 5.0, "2026年4季度股票投资明细")],
        holdings_history=[
            Holding("甲", "A", 5.0, "2026年3季度股票投资明细"),
            Holding("乙", "B", 2.0, "2026年3季度股票投资明细"),
            Holding("丙", "C", 1.0, "2026年3季度股票投资明细"),
            Holding("戊", "E", 1.0, "2026年3季度股票投资明细"),
            Holding("甲", "A", 5.0, "2026年4季度股票投资明细"),
            Holding("乙", "B", 3.0, "2026年4季度股票投资明细"),
            Holding("丁", "D", 4.0, "2026年4季度股票投资明细"),
            Holding("戊", "E", 0.5, "2026年4季度股票投资明细"),
        ],
        industry_allocation=[
            IndustryAllocation("信息技术", 66.5, "2026-09-30", "东方财富（akshare）"),
            IndustryAllocation("工业", 4.75, "2026-09-30", "东方财富（akshare）"),
        ],
        asset_allocation=AssetAllocation(
            stock=74.07, cash=11.58, other=16.5, as_of="2026-09-30", source="雪球（akshare）"
        ),
        profit_probability=[
            ProfitProbability("满1年", 74.0, 17.38, "雪球（akshare）"),
        ],
        fees=Fees(
            [FeeTier("买入", "0-50万", 1.5, None)],
            [FeeTier("卖出", "30-365天", 0.5, None)],
            1.2,
            0.2,
            "雪球（akshare）",
        ),
        performance=[
            PerformanceRow("阶段业绩", "近1年", -19.6, 62.1, "131/171")
        ],
        gaps=["news: 不可用"],
        as_of="2026-11-27",
    )


def _metrics():
    return FundMetrics(
        1.1, "2026-11-27", -19.0, 10.0, -62.1, -59.1, 1.2, 2.0, -8.3, -45.0,
        40.0, -0.4, 22.7, 1, "高波动",
    )


@pytest.mark.unit
def test_facts_block_contains_allowed_numbers_and_labels():
    facts = _facts()
    block = facts_block(facts, _metrics(), derive_fund(facts))

    for expected in (
        "测试基金",
        "1.1000",
        "-62.10%",
        "高波动",
        "131/171",
        "76.6",
        "信息技术",
        "66.50%",
        "行业集中",
        "74.07%",
        "满1年",
        "74.00%",
        "新进",
        "退出",
        "加仓",
        "减仓",
        "1.20%",
    ):
        assert expected in block

    assert "news: 不可用" in block


class _FakeLLM:
    def __init__(self, text):
        self.text = text
        self.calls = []

    def invoke(self, prompt):
        self.calls.append(prompt)
        return self.text


@pytest.mark.unit
def test_summarize_fund_parses_two_sections_with_one_call():
    from fund.summarize import summarize_fund

    llm = _FakeLLM(
        "### 产品解读\n- 这是一只主题基金\n### 持有期与成本\n- 持有满一年胜率较高"
    )
    facts = _facts()

    interpretation = summarize_fund(
        facts, _metrics(), derive_fund(facts), llm
    )

    assert interpretation.product == "- 这是一只主题基金"
    assert interpretation.holding == "- 持有满一年胜率较高"
    assert len(llm.calls) == 1
    assert "### 产品解读" in llm.calls[0]
    assert "### 持有期与成本" in llm.calls[0]


@pytest.mark.unit
def test_validate_numbers_drops_sentences_with_unknown_numbers():
    from fund.summarize import validate_numbers

    result = validate_numbers(
        "- 夏普为 -0.40。\n- 夏普为 9.99。", "风险标签：高波动\n近1年夏普：-0.40"
    )

    assert "- 夏普为 -0.40。" in result.text
    assert "9.99" not in result.text
    assert result.dropped == 1


@pytest.mark.unit
def test_validate_numbers_keeps_sentences_without_numbers():
    from fund.summarize import validate_numbers

    result = validate_numbers("- 数据缺失，暂不评价。", "")

    assert result.text == "- 数据缺失，暂不评价。"
    assert result.dropped == 0


@pytest.mark.unit
def test_validate_numbers_tolerates_formatting_and_drawdown_sign():
    from fund.summarize import validate_numbers

    result = validate_numbers(
        "- 最新净值 1.10。\n- 最大回撤 62.10%。",
        "最新净值：1.1000\n最大回撤：-62.10%",
    )

    assert result.dropped == 0
    assert "1.10" in result.text
    assert "62.10%" in result.text


@pytest.mark.unit
def test_validate_numbers_drops_chinese_numerals():
    from fund.summarize import validate_numbers

    result = validate_numbers("- 行业集中度超过八成。", "最大行业：信息技术 66.50%")

    assert result.text == ""
    assert result.dropped == 1


@pytest.mark.unit
def test_filter_advice_drops_recommendations_but_keeps_position_terms():
    from fund.summarize import filter_advice

    text = "- 建议买入该基金。\n- 本季加仓半导体，减仓消费。\n- 目标价 1.5 元。"

    filtered = filter_advice(text)

    assert "建议买入" not in filtered
    assert "目标价" not in filtered
    assert "加仓半导体" in filtered


@pytest.mark.unit
def test_filter_advice_drops_broader_recommendations_and_predictions():
    from fund.summarize import filter_advice

    text = (
        "- 建议加仓该基金。\n"
        "- 可以买入。\n"
        "- 未来收益有望翻倍。\n"
        "- 同类排名靠前。\n"
        "- 本季加仓半导体。"
    )

    filtered = filter_advice(text)

    for dropped in ("建议加仓", "可以买入", "有望翻倍", "排名靠前"):
        assert dropped not in filtered
    assert "本季加仓半导体" in filtered


@pytest.mark.unit
def test_filter_risk_claims_drops_conflicting_risk_label():
    from fund.summarize import filter_risk_claims

    text = "- 该基金属于低波动产品。\n- 风险标签为高波动。"

    filtered = filter_risk_claims(text, "高波动")

    assert "低波动" not in filtered
    assert "高波动" in filtered


@pytest.mark.unit
def test_safe_summarize_degrades_on_model_failure():
    from fund.summarize import safe_summarize

    class Boom:
        def invoke(self, prompt):
            raise RuntimeError("down")

    facts = _facts()
    interpretation = safe_summarize(
        facts, _metrics(), derive_fund(facts), Boom()
    )

    assert interpretation.product == "解读生成失败"
    assert interpretation.holding == "解读生成失败"


@pytest.mark.unit
def test_safe_summarize_degrades_only_missing_section():
    from fund.summarize import safe_summarize

    facts = _facts()
    interpretation = safe_summarize(
        facts,
        _metrics(),
        derive_fund(facts),
        _FakeLLM("### 产品解读\n- 只有产品解读"),
    )

    assert interpretation.product == "- 只有产品解读"
    assert interpretation.holding == "解读生成失败"


@pytest.mark.unit
def test_safe_summarize_degrades_when_all_text_filtered():
    from fund.summarize import safe_summarize

    facts = _facts()
    interpretation = safe_summarize(
        facts,
        _metrics(),
        derive_fund(facts),
        _FakeLLM(
            "### 产品解读\n- 建议买入。\n### 持有期与成本\n- 目标价 9.99 元。"
        ),
    )

    assert interpretation.product == "解读生成失败"
    assert interpretation.holding == "解读生成失败"
