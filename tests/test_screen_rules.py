from screen.fetch import Constituent, IndustrySeries, StockQuote
from screen.rules import (
    IndustryMetric,
    STOCK_WEIGHTS,
    WEIGHTS,
    compute_metric,
    industry_breadth,
    percentile,
    rank_constituents,
    rank_industries,
    resolve_trade_date,
)


def _linear_series(code="801010", name="农林牧渔", bars=61, start=100):
    dates = [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(bars)]
    closes = [float(start + i) for i in range(bars)]
    volumes = [1.0] * bars
    return IndustrySeries(code=code, name=name, dates=dates, closes=closes,
                          volumes=volumes, as_of=dates[-1], source="申万宏源")


def test_industry_weights_sum_to_one():
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def test_stock_weights_sum_to_one():
    assert abs(sum(STOCK_WEIGHTS.values()) - 1.0) < 1e-9


def test_resolve_trade_date_uses_latest_finished_day():
    early = _linear_series(bars=61)
    early.as_of = "2026-11-26"
    late = _linear_series(code="801030", name="基础化工", bars=61)
    late.as_of = "2026-11-27"
    assert resolve_trade_date([early, late]) == "2026-11-27"


def test_compute_metric_exact_values():
    metric = compute_metric(_linear_series(), trade_date="2026-12-31")
    assert metric.ret_5 is not None and abs(metric.ret_5 - (160 / 155 - 1)) < 1e-12
    assert metric.ret_20 is not None and abs(metric.ret_20 - (160 / 140 - 1)) < 1e-12
    assert metric.ret_60 is not None and abs(metric.ret_60 - (160 / 100 - 1)) < 1e-12
    assert metric.ma20 == 150.5
    assert metric.ma60 == 130.5
    assert metric.trend_ok is True
    assert metric.vol_ratio == 1.0
    assert metric.as_of == "2026-03-05"


def test_compute_metric_marks_short_history_unavailable():
    metric = compute_metric(_linear_series(bars=60), trade_date="2026-12-31")
    assert metric.ret_5 is None
    assert metric.ret_20 is None
    assert metric.ret_60 is None
    assert metric.vol_ratio is None


def test_compute_metric_ignores_bars_after_trade_date():
    series = _linear_series(bars=61)
    trade_date = series.dates[-2]
    metric = compute_metric(series, trade_date=trade_date)
    assert metric.as_of == trade_date


def test_percentile_ties_share_value():
    assert percentile([1.0, 2.0, 2.0, 3.0, None]) == [0.25, 0.75, 0.75, 1.0, None]


def _metric(name, ret_5, ret_20, ret_60, vol, trend):
    return IndustryMetric(code=name, name=name, ret_5=ret_5, ret_20=ret_20, ret_60=ret_60,
                          vol_ratio=vol, trend_ok=trend)


def test_rank_industries_orders_by_composite_score():
    metrics = [
        _metric("C", 0.0, 0.0, 0.0, 1.0, False),
        _metric("A", 10.0, 20.0, 30.0, 2.0, True),
        _metric("D", -5.0, -10.0, -20.0, 0.8, False),
        _metric("E", 8.0, 18.0, 25.0, 1.8, True),
        _metric("B", 5.0, 10.0, 20.0, 1.5, True),
    ]
    ranking = rank_industries(metrics)
    assert [m.name for m in ranking.ranked] == ["A", "E", "B", "C", "D"]
    assert ranking.ranked[0].score is not None and 0.0 <= ranking.ranked[0].score <= 1.0


def test_rank_industries_ties_break_by_name():
    metrics = [_metric("B", 1.0, 2.0, 3.0, 1.0, True),
               _metric("A", 1.0, 2.0, 3.0, 1.0, True)]
    ranking = rank_industries(metrics)
    assert [m.name for m in ranking.ranked] == ["A", "B"]


def test_rank_industries_fills_relative_strength():
    metrics = [_metric("A", 1.0, 4.0, 3.0, 1.0, True),
               _metric("B", 1.0, 0.0, 3.0, 1.0, True),
               _metric("C", 1.0, 2.0, 3.0, 1.0, True)]
    rank_industries(metrics)
    assert metrics[0].rs_20 == 2.0
    assert metrics[1].rs_20 == -2.0
    assert metrics[2].rs_20 == 0.0


def test_rank_industries_reports_dropped_metrics():
    metrics = [_metric("A", 1.0, 2.0, 3.0, 1.0, True),
               IndustryMetric(code="B", name="B")]
    ranking = rank_industries(metrics)
    assert ranking.dropped == 1
    assert [m.name for m in ranking.ranked] == ["A"]


def test_industry_breadth_filters_and_ratios():
    constituents = [Constituent("000001", "甲"), Constituent("000002", "ST某"),
                    Constituent("000003", "乙"), Constituent("000004", "丙")]
    spot = {
        "000001": StockQuote("000001", "甲", change_pct=2.0, ret_60=10.0),
        "000002": StockQuote("000002", "ST某", change_pct=5.0, ret_60=20.0),
        "000003": StockQuote("000003", "乙", change_pct=-1.0, ret_60=5.0),
        "000004": StockQuote("000004", "丙", change_pct=1.0, ret_60=None),
    }
    up_ratio, strong_ratio, stocks = industry_breadth(constituents, spot)
    assert [s.code for s in stocks] == ["000001", "000003"]
    assert up_ratio == 0.5
    assert strong_ratio == 1.0


def test_rank_constituents_orders_and_marks_small_samples():
    stocks = [
        StockQuote("000001", "甲", change_pct=1.0, ret_60=10.0),
        StockQuote("000002", "乙", change_pct=3.0, ret_60=30.0),
        StockQuote("000003", "丙", change_pct=2.0, ret_60=20.0),
    ]
    ordered, ranked = rank_constituents(stocks, top=3)
    assert ranked is True
    assert [s.code for s in ordered] == ["000002", "000003", "000001"]

    small, ranked_small = rank_constituents(stocks[:2], top=3)
    assert ranked_small is False
    assert [s.code for s in small] == ["000001", "000002"]
