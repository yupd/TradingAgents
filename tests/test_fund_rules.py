import pytest

from fund.fetch import Holding, NavPoint, RiskRow
from fund.rules import compute_metrics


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
