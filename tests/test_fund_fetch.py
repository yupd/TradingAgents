import pandas as pd
import pytest

from fund.fetch import FundFacts, fetch_fund


def _basic_frame():
    return pd.DataFrame(
        {
            "item": [
                "基金名称",
                "基金类型",
                "成立时间",
                "基金经理",
                "基金公司",
                "托管银行",
                "最新规模",
                "业绩比较基准",
            ],
            "value": [
                "测试基金",
                "QDII-混合",
                "2020-01-01",
                "张三",
                "测试公司",
                "测试银行",
                "10.00亿",
                "测试基准",
            ],
        }
    )


def _nav_frame():
    return pd.DataFrame(
        {
            "净值日期": ["2026-11-26", "2026-11-27"],
            "单位净值": [1.0, 1.1],
            "日增长率": [0.0, 10.0],
        }
    )


def _holdings_frame():
    return pd.DataFrame(
        {
            "序号": [1],
            "股票代码": ["NEW"],
            "股票名称": ["新"],
            "占净值比例": [2.5],
            "持股数": [1],
            "持仓市值": [1],
            "季度": ["2026年3季度股票投资明细"],
        }
    )


def _industry_frame():
    return pd.DataFrame(
        {
            "序号": [1, 2],
            "行业类别": ["信息技术", "工业"],
            "占净值比例": [66.52, 4.75],
            "市值": [6.4e9, 4.6e8],
            "截止时间": ["2026-09-30", "2026-09-30"],
        }
    )


def _profit_frame():
    return pd.DataFrame(
        {
            "持有时长": ["满6个月", "满1年", "满2年"],
            "盈利概率": [68, 74, 73],
            "平均收益": [8.07, 17.38, 32.84],
        }
    )


def _asset_frame():
    return pd.DataFrame(
        {
            "资产类型": ["股票", "现金", "其他"],
            "仓位占比": [74.07, 11.58, 16.5],
        }
    )


def _fees_frame():
    return pd.DataFrame(
        {
            "费用类型": ["买入规则", "卖出规则", "其他费用", "其他费用"],
            "条件或名称": [
                "0.0万<买入金额<50.0万",
                "30.0天<=持有期限<365.0天",
                "基金管理费",
                "基金托管费",
            ],
            "费用": [1.50, 0.50, 1.20, 0.20],
        }
    )


def _performance_frame():
    return pd.DataFrame(
        {
            "业绩类型": ["阶段业绩"],
            "周期": ["近1年"],
            "本产品区间收益": [-19.6],
            "本产品最大回撒": [62.1],
            "周期收益同类排名": ["114/147"],
        }
    )


def _risk_frame():
    return pd.DataFrame(
        {
            "周期": ["近1年"],
            "年化波动率": [47.3],
            "年化夏普比率": [-0.45],
            "最大回撤": [62.1],
        }
    )


def install(
    monkeypatch,
    nav=None,
    holdings_frame=None,
    fees_frame=None,
    all_fail=False,
):
    import akshare as ak

    if all_fail:

        def boom(*args, **kwargs):
            raise RuntimeError("down")

        for name in (
            "fund_individual_basic_info_xq",
            "fund_open_fund_info_em",
            "fund_portfolio_hold_em",
            "fund_individual_detail_info_xq",
            "fund_individual_achievement_xq",
            "fund_individual_analysis_xq",
            "fund_portfolio_industry_allocation_em",
            "fund_individual_detail_hold_xq",
            "fund_individual_profit_probability_xq",
        ):
            monkeypatch.setattr(ak, name, boom)
        return

    monkeypatch.setattr(
        ak, "fund_individual_basic_info_xq", lambda symbol: _basic_frame()
    )
    if isinstance(nav, Exception):

        def fail_nav(*args, **kwargs):
            raise nav

        monkeypatch.setattr(ak, "fund_open_fund_info_em", fail_nav)
    else:
        monkeypatch.setattr(
            ak, "fund_open_fund_info_em", lambda symbol, indicator: _nav_frame()
        )
    monkeypatch.setattr(
        ak,
        "fund_portfolio_hold_em",
        lambda symbol, date: (
            holdings_frame if holdings_frame is not None else _holdings_frame()
        ),
    )
    monkeypatch.setattr(
        ak,
        "fund_individual_detail_info_xq",
        lambda symbol: fees_frame if fees_frame is not None else _fees_frame(),
    )
    monkeypatch.setattr(
        ak,
        "fund_individual_achievement_xq",
        lambda symbol: _performance_frame(),
    )
    monkeypatch.setattr(
        ak, "fund_individual_analysis_xq", lambda symbol: _risk_frame()
    )
    monkeypatch.setattr(
        ak,
        "fund_portfolio_industry_allocation_em",
        lambda symbol, date: _industry_frame(),
    )
    monkeypatch.setattr(
        ak,
        "fund_individual_detail_hold_xq",
        lambda symbol, date: _asset_frame(),
    )
    monkeypatch.setattr(
        ak,
        "fund_individual_profit_probability_xq",
        lambda symbol: _profit_frame(),
    )


@pytest.mark.unit
def test_fetch_fund_parses_basic_nav_holdings_fees(monkeypatch):
    install(monkeypatch)

    facts = fetch_fund("005698", year=2026)

    assert facts.basic.name == "测试基金"
    assert facts.basic.manager == "张三"
    assert facts.nav[-1].nav == 1.1
    assert facts.nav[-1].date == "2026-11-27"
    assert facts.holdings[0].quarter == "2026年3季度股票投资明细"
    assert facts.holdings[0].weight == 2.5
    assert facts.fees.management == 1.2
    assert facts.fees.subscription[0].rate == 1.5
    assert facts.gaps == []


@pytest.mark.unit
def test_nav_failure_keeps_basic_and_records_gap(monkeypatch):
    install(monkeypatch, nav=RuntimeError("down"))

    facts = fetch_fund("005698", year=2026)

    assert facts.basic.name == "测试基金"
    assert facts.nav == []
    assert any(gap.startswith("nav:") for gap in facts.gaps)


@pytest.mark.unit
def test_all_sources_fail_returns_empty_facts(monkeypatch):
    install(monkeypatch, all_fail=True)

    facts = fetch_fund("005698", year=2026)

    assert facts.basic is None
    assert facts.nav == []
    assert len(facts.gaps) >= 6


@pytest.mark.unit
def test_holdings_pick_latest_quarter(monkeypatch):
    install(
        monkeypatch,
        holdings_frame=pd.DataFrame(
            [
                {
                    "股票名称": "旧",
                    "股票代码": "OLD",
                    "占净值比例": 9.0,
                    "季度": "2026年2季度股票投资明细",
                },
                {
                    "股票名称": "新",
                    "股票代码": "NEW",
                    "占净值比例": 2.5,
                    "季度": "2026年3季度股票投资明细",
                },
            ]
        ),
    )

    facts = fetch_fund("005698", year=2026)

    assert [holding.name for holding in facts.holdings] == ["新"]


@pytest.mark.unit
def test_holdings_history_keeps_all_quarters_and_previous_year(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    def frames(symbol, date):
        if date == "2026":
            return pd.DataFrame(
                [
                    {"股票代码": "A", "股票名称": "甲", "占净值比例": 1.0,
                     "季度": "2026年1季度股票投资明细"},
                    {"股票代码": "B", "股票名称": "乙", "占净值比例": 2.0,
                     "季度": "2026年2季度股票投资明细"},
                    {"股票代码": "C", "股票名称": "丙", "占净值比例": 3.0,
                     "季度": "2026年3季度股票投资明细"},
                    {"股票代码": "D", "股票名称": "丁", "占净值比例": 4.0,
                     "季度": "2026年4季度股票投资明细"},
                ]
            )
        return pd.DataFrame(
            [{"股票代码": "Z", "股票名称": "旧", "占净值比例": 9.0,
              "季度": "2025年4季度股票投资明细"}]
        )

    monkeypatch.setattr(ak, "fund_portfolio_hold_em", frames)

    facts = fetch_fund("005698", year=2026)

    quarters = sorted({holding.quarter for holding in facts.holdings_history})
    assert quarters == [
        "2025年4季度股票投资明细",
        "2026年1季度股票投资明细",
        "2026年2季度股票投资明细",
        "2026年3季度股票投资明细",
        "2026年4季度股票投资明细",
    ]
    assert facts.holdings[0].quarter == "2026年4季度股票投资明细"


@pytest.mark.unit
def test_industry_allocation_is_parsed(monkeypatch):
    install(monkeypatch)

    facts = fetch_fund("005698", year=2026)

    assert facts.industry_allocation[0].industry == "信息技术"
    assert facts.industry_allocation[0].weight == 66.52
    assert facts.industry_allocation[0].as_of == "2026-09-30"
    assert not any(gap.startswith("industry_allocation:") for gap in facts.gaps)


@pytest.mark.unit
def test_industry_allocation_failure_records_gap(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    def boom(symbol, date):
        raise RuntimeError("down")

    monkeypatch.setattr(ak, "fund_portfolio_industry_allocation_em", boom)

    facts = fetch_fund("005698", year=2026)

    assert facts.industry_allocation == []
    assert any(gap.startswith("industry_allocation:") for gap in facts.gaps)


@pytest.mark.unit
def test_asset_allocation_uses_latest_holdings_report_date(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    calls = []

    def asset(symbol, date):
        calls.append(date)
        return _asset_frame()

    monkeypatch.setattr(ak, "fund_individual_detail_hold_xq", asset)

    facts = fetch_fund("005698", year=2026)

    assert calls == ["20260930"]
    assert facts.asset_allocation.stock == 74.07
    assert facts.asset_allocation.cash == 11.58
    assert facts.asset_allocation.other == 16.5
    assert facts.asset_allocation.as_of == "2026-09-30"
    assert not any(gap.startswith("asset_allocation:") for gap in facts.gaps)


@pytest.mark.unit
def test_asset_allocation_missing_fields_are_none(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    monkeypatch.setattr(
        ak,
        "fund_individual_detail_hold_xq",
        lambda symbol, date: pd.DataFrame(
            {"资产类型": ["股票"], "仓位占比": [74.07]}
        ),
    )

    facts = fetch_fund("005698", year=2026)

    assert facts.asset_allocation.stock == 74.07
    assert facts.asset_allocation.cash is None
    assert facts.asset_allocation.other is None


@pytest.mark.unit
def test_asset_allocation_failure_records_gap(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    def boom(symbol, date):
        raise RuntimeError("down")

    monkeypatch.setattr(ak, "fund_individual_detail_hold_xq", boom)

    facts = fetch_fund("005698", year=2026)

    assert facts.asset_allocation is None
    assert any(gap.startswith("asset_allocation:") for gap in facts.gaps)


@pytest.mark.unit
def test_profit_probability_is_parsed(monkeypatch):
    install(monkeypatch)

    facts = fetch_fund("005698", year=2026)

    assert [row.holding_period for row in facts.profit_probability] == [
        "满6个月",
        "满1年",
        "满2年",
    ]
    assert facts.profit_probability[1].probability == 74.0
    assert facts.profit_probability[1].average_return == 17.38
    assert not any(gap.startswith("profit_probability:") for gap in facts.gaps)


@pytest.mark.unit
def test_profit_probability_failure_records_gap(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    def boom(symbol):
        raise RuntimeError("down")

    monkeypatch.setattr(ak, "fund_individual_profit_probability_xq", boom)

    facts = fetch_fund("005698", year=2026)

    assert facts.profit_probability == []
    assert any(gap.startswith("profit_probability:") for gap in facts.gaps)


@pytest.mark.unit
def test_sources_include_new_blocks_when_original_sources_fail(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    def boom(*args, **kwargs):
        raise RuntimeError("down")

    for name in (
        "fund_individual_basic_info_xq",
        "fund_open_fund_info_em",
        "fund_individual_detail_info_xq",
        "fund_individual_achievement_xq",
        "fund_individual_analysis_xq",
    ):
        monkeypatch.setattr(ak, name, boom)

    facts = fetch_fund("005698", year=2026)

    assert "东方财富（akshare）" in facts.sources
    assert "雪球（akshare）" in facts.sources


@pytest.mark.unit
def test_empty_industry_frame_records_gap(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    monkeypatch.setattr(
        ak, "fund_portfolio_industry_allocation_em",
        lambda symbol, date: pd.DataFrame(),
    )

    facts = fetch_fund("005698", year=2026)

    assert facts.industry_allocation == []
    assert any(gap.startswith("industry_allocation:") for gap in facts.gaps)


@pytest.mark.unit
def test_empty_asset_frame_records_gap(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    monkeypatch.setattr(
        ak, "fund_individual_detail_hold_xq",
        lambda symbol, date: pd.DataFrame(),
    )

    facts = fetch_fund("005698", year=2026)

    assert facts.asset_allocation is None
    assert any(gap.startswith("asset_allocation:") for gap in facts.gaps)


@pytest.mark.unit
def test_empty_profit_frame_records_gap(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    monkeypatch.setattr(
        ak, "fund_individual_profit_probability_xq",
        lambda symbol: pd.DataFrame(),
    )

    facts = fetch_fund("005698", year=2026)

    assert facts.profit_probability == []
    assert any(gap.startswith("profit_probability:") for gap in facts.gaps)


@pytest.mark.unit
def test_fetch_fund_request_budget_is_at_most_twelve(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    calls = []
    names = (
        "fund_individual_basic_info_xq",
        "fund_open_fund_info_em",
        "fund_portfolio_hold_em",
        "fund_individual_detail_info_xq",
        "fund_individual_achievement_xq",
        "fund_individual_analysis_xq",
        "fund_portfolio_industry_allocation_em",
        "fund_individual_detail_hold_xq",
        "fund_individual_profit_probability_xq",
    )
    for name in names:
        original = getattr(ak, name)

        def wrapper(*args, __orig=original, __name=name, **kwargs):
            calls.append(__name)
            return __orig(*args, **kwargs)

        monkeypatch.setattr(ak, name, wrapper)

    fetch_fund("005698", year=2026)

    assert len(calls) <= 12


@pytest.mark.unit
def test_previous_year_holdings_used_when_current_year_empty(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    previous = pd.DataFrame(
        [{"股票代码": "Z", "股票名称": "旧", "占净值比例": 9.0,
          "季度": "2025年4季度股票投资明细"}]
    )

    def frames(symbol, date):
        return pd.DataFrame() if date == "2026" else previous

    monkeypatch.setattr(ak, "fund_portfolio_hold_em", frames)

    facts = fetch_fund("005698", year=2026)

    assert facts.holdings[0].quarter == "2025年4季度股票投资明细"
    assert facts.holdings_history
    assert not any(gap.startswith("holdings:") for gap in facts.gaps)
    assert facts.asset_allocation is not None


@pytest.mark.unit
def test_empty_holdings_records_gap(monkeypatch):
    install(monkeypatch, holdings_frame=pd.DataFrame())

    facts = fetch_fund("005698", year=2026)

    assert facts.holdings == []
    assert any(gap.startswith("holdings:") for gap in facts.gaps)


@pytest.mark.unit
def test_pandas_na_text_becomes_none(monkeypatch):
    install(monkeypatch)
    import akshare as ak

    frame = _basic_frame()
    frame.loc[frame["item"] == "基金经理", "value"] = "<NA>"
    monkeypatch.setattr(ak, "fund_individual_basic_info_xq", lambda symbol: frame)

    facts = fetch_fund("005698", year=2026)

    assert facts.basic.manager is None


@pytest.mark.unit
def test_fixed_fee_is_not_a_percentage(monkeypatch):
    install(
        monkeypatch,
        fees_frame=pd.DataFrame(
            [
                {
                    "费用类型": "买入规则",
                    "条件或名称": "500.0万<=买入金额",
                    "费用": 1000.0,
                },
                {"费用类型": "其他费用", "条件或名称": "基金管理费", "费用": 1.2},
            ]
        ),
    )

    facts = fetch_fund("005698", year=2026)

    assert facts.fees.subscription[0].fixed == 1000.0
    assert facts.fees.subscription[0].rate is None


@pytest.mark.unit
def test_fund_facts_carries_extended_blocks():
    from fund.fetch import (
        AssetAllocation,
        Holding,
        IndustryAllocation,
        ProfitProbability,
    )

    facts = FundFacts(
        code="005698",
        holdings_history=[Holding("甲", "A", 1.0, "2026年3季度股票投资明细")],
        industry_allocation=[
            IndustryAllocation("信息技术", 66.5, "2026-09-30", "东方财富（akshare）")
        ],
        asset_allocation=AssetAllocation(
            stock=74.07, cash=11.58, other=16.5, as_of="2026-09-30", source="雪球（akshare）"
        ),
        profit_probability=[
            ProfitProbability("满1年", 74.0, 17.38, "雪球（akshare）")
        ],
    )

    assert facts.holdings_history[0].code == "A"
    assert facts.industry_allocation[0].industry == "信息技术"
    assert facts.asset_allocation.stock == 74.07
    assert facts.profit_probability[0].holding_period == "满1年"
