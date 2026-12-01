import pytest

from fund.fetch import (
    Holding,
    IndustryAllocation,
    NavPoint,
    PerformanceRow,
    RiskRow,
)
from fund.rules import (
    compute_holdings_change,
    compute_industry_concentration,
    compute_metrics,
)


def _nav(pairs):
    return [NavPoint(date=day, nav=value, change_pct=None) for day, value in pairs]


@pytest.mark.unit
def test_ytd_and_since_inception():
    nav = _nav(
        [("2020-01-01", 50.0), ("2025-12-31", 100.0), ("2026-06-30", 120.0)]
    )

    metrics = compute_metrics(nav, [])

    assert metrics.latest_nav == 120.0
    assert metrics.ret_ytd == 20.0
    assert metrics.ret_since == 140.0


@pytest.mark.unit
def test_max_drawdown_and_current_drawdown():
    nav = _nav(
        [
            ("2026-01-01", 100.0),
            ("2026-02-01", 120.0),
            ("2026-03-01", 90.0),
            ("2026-04-01", 110.0),
        ]
    )

    metrics = compute_metrics(nav, [])

    assert metrics.max_drawdown == -25.0
    assert round(metrics.current_drawdown, 2) == -8.33


@pytest.mark.unit
def test_ma20_ma60_and_short_history():
    nav = _nav([(f"2026-01-{i:02d}", float(i)) for i in range(1, 31)])

    metrics = compute_metrics(nav, [])

    assert metrics.ma20 == 20.5
    assert metrics.ma60 is None
    assert metrics.ma60_gap is None


@pytest.mark.unit
def test_top10_weight_and_count():
    holdings = [
        Holding(name=str(i), code=str(i), weight=1.0, quarter="Q") for i in range(12)
    ]

    metrics = compute_metrics([], holdings)

    assert metrics.top10_weight == 10.0
    assert metrics.holding_count == 12


@pytest.mark.unit
def test_risk_label_thresholds():
    for volatility, label in (
        (40, "高波动"),
        (30, "中高波动"),
        (20, "中等波动"),
        (10, "低波动"),
    ):
        metrics = compute_metrics(
            [], [], [RiskRow("近1年", volatility, 0.1, -10.0)]
        )
        assert metrics.risk_label == label


@pytest.mark.unit
def test_volatility_falls_back_to_nav():
    nav = _nav([(f"2026-01-{i:02d}", 100.0 + (i % 3)) for i in range(1, 31)])

    metrics = compute_metrics(nav, [])

    assert metrics.vol_1y is not None
    assert metrics.vol_1y > 0


def _history():
    q3 = "2026年3季度股票投资明细"
    q4 = "2026年4季度股票投资明细"
    previous = [
        Holding("甲", "A", 2.0, q3),
        Holding("乙", "B", 3.0, q3),
        Holding("丙", "C", 1.0, q3),
        Holding("丁", "D", 1.0, q3),
    ]
    current = [
        Holding("甲", "A", 2.0, q4),
        Holding("乙", "B", 4.0, q4),
        Holding("丙", "C", 0.5, q4),
        Holding("戊", "E", 5.0, q4),
    ]
    return previous + current


@pytest.mark.unit
def test_holdings_change_classifies_four_kinds():
    change = compute_holdings_change(_history())

    assert change.available
    assert change.previous_quarter == "2026年3季度股票投资明细"
    assert change.current_quarter == "2026年4季度股票投资明细"
    assert [row.code for row in change.new] == ["E"]
    assert [row.code for row in change.exited] == ["D"]
    assert [row.code for row in change.increased] == ["B"]
    assert [row.code for row in change.decreased] == ["C"]
    assert change.increased[0].delta == 1.0
    assert change.decreased[0].delta == -0.5
    assert all(row.code != "A" for row in
               change.new + change.exited + change.increased + change.decreased)


@pytest.mark.unit
def test_holdings_change_empty_history_is_unavailable():
    change = compute_holdings_change([])

    assert not change.available
    assert change.reason == "数据不可用"


@pytest.mark.unit
def test_holdings_change_single_quarter_is_unavailable():
    change = compute_holdings_change(
        [Holding("甲", "A", 1.0, "2026年4季度股票投资明细")]
    )

    assert not change.available
    assert "无法对比" in change.reason


@pytest.mark.unit
def test_holdings_change_merges_duplicate_rows_and_ignores_equal_weight():
    history = [
        Holding("甲", "A", 3.0, "2026年3季度股票投资明细"),
        Holding("甲", "A", 2.5, "2026年4季度股票投资明细"),
        Holding("甲", "A", 0.5, "2026年4季度股票投资明细"),
    ]

    change = compute_holdings_change(history)

    assert change.available
    assert all(
        row.code != "A"
        for row in change.new + change.exited + change.increased + change.decreased
    )


@pytest.mark.unit
def test_holdings_change_caps_each_category():
    previous = [Holding("旧", "OLD", 1.0, "2026年3季度股票投资明细")]
    current = [
        Holding(f"新{i}", f"N{i}", float(i), "2026年4季度股票投资明细")
        for i in range(1, 7)
    ] + [Holding("旧", "OLD", 1.0, "2026年4季度股票投资明细")]

    change = compute_holdings_change(previous + current)

    assert len(change.new) == 5
    assert [row.code for row in change.new] == ["N6", "N5", "N4", "N3", "N2"]


@pytest.mark.unit
def test_industry_concentration_picks_largest_and_labels():
    concentration = compute_industry_concentration(
        [
            IndustryAllocation("信息技术", 66.5),
            IndustryAllocation("工业", 4.75),
        ]
    )

    assert concentration.industry == "信息技术"
    assert concentration.weight == 66.5
    assert concentration.label == "行业集中"


@pytest.mark.unit
def test_industry_concentration_thresholds():
    for weight, label in ((50.0, "行业集中"), (30.0, "较集中"), (29.9, "分散")):
        concentration = compute_industry_concentration(
            [IndustryAllocation("X", weight)]
        )
        assert concentration.label == label


@pytest.mark.unit
def test_industry_concentration_empty_is_unavailable():
    concentration = compute_industry_concentration([])

    assert concentration.industry is None
    assert concentration.label == "不可用"


@pytest.mark.unit
def test_peer_percentile_parses_rank():
    from fund.rules import peer_percentile

    peer = peer_percentile(
        [PerformanceRow("阶段业绩", "近1年", -19.6, 62.1, "131/171")]
    )

    assert peer.period == "近1年"
    assert peer.rank == 131
    assert peer.total == 171
    assert round(peer.top_pct, 1) == 76.6


@pytest.mark.unit
def test_peer_percentile_invalid_or_missing_is_none():
    from fund.rules import peer_percentile

    assert peer_percentile([]) is None
    assert peer_percentile(
        [PerformanceRow("阶段业绩", "近1年", 1.0, None, "暂无")]
    ) is None
    assert peer_percentile(
        [PerformanceRow("阶段业绩", "近1年", 1.0, None, "131/0")]
    ) is None


@pytest.mark.unit
def test_derive_fund_bundles_shared_structure():
    from fund.fetch import FundFacts
    from fund.rules import derive_fund

    derived = derive_fund(
        FundFacts(
            code="005698",
            holdings_history=_history(),
            industry_allocation=[IndustryAllocation("信息技术", 66.5)],
            performance=[
                PerformanceRow("阶段业绩", "近1年", -19.6, 62.1, "131/171")
            ],
        )
    )

    assert derived.holdings_change.available
    assert derived.industry_concentration.label == "行业集中"
    assert derived.peer.rank == 131
