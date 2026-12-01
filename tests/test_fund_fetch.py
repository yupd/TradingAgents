import pandas as pd
import pytest

from fund.fetch import fetch_fund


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
