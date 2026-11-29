from screen.render import render_screen
from screen.rules import (
    ConfirmedStock,
    IndustryConfirmation,
    IndustryMetric,
    Ranking,
    ScreenReport,
)


def _metric(code, name, score, ret_20):
    return IndustryMetric(code=code, name=name, ret_5=0.02, ret_20=ret_20, ret_60=0.10,
                          ma20=1.0, ma60=0.9, trend_ok=True, vol_ratio=1.2, rs_20=0.01,
                          score=score, as_of="2026-11-27", source="申万宏源")


def _report(gaps=None):
    ranking = Ranking(
        ranked=[_metric("801010", "农林牧渔", 0.90, 0.05),
                _metric("801030", "基础化工", 0.70, 0.03),
                _metric("801040", "钢铁", 0.10, -0.04)],
        top=[_metric("801010", "农林牧渔", 0.90, 0.05),
             _metric("801030", "基础化工", 0.70, 0.03)],
        bottom=[_metric("801040", "钢铁", 0.10, -0.04)],
        dropped=0,
    )
    stock = ConfirmedStock(code="000001", name="甲", change_pct=2.0, ret_60=10.0,
                           volume_ratio=1.5, turnover=3.0, pe=20.0, pb=2.0,
                           market_cap=5e9, weight=1.2, score=0.9)
    confirmation = IndustryConfirmation(code="801010", name="农林牧渔", up_ratio=0.6,
                                        strong_ratio=0.8, stocks=[stock], ranked=True, sample=1)
    return ScreenReport(trade_date="2026-11-27", generated_at="2026-11-29 10:00",
                        industry_count=31, ranking=ranking, confirmations=[confirmation],
                        gaps=list(gaps or []), sources=["申万宏源", "东方财富"])


def test_header_states_scope_sources_and_as_of():
    text = render_screen(_report())
    assert "2026-11-27" in text
    assert "31" in text
    assert "申万宏源" in text
    assert "东方财富" in text
    assert "第三方" in text


def test_ranking_shows_top_and_bottom_sections():
    text = render_screen(_report())
    assert "行业动量排名" in text
    assert "前 2 名" in text
    assert "农林牧渔" in text
    assert "后 5 名" in text
    assert "钢铁" in text


def test_confirmation_shows_breadth_and_stock_fields():
    text = render_screen(_report())
    assert "60.0%" in text
    assert "80.0%" in text
    assert "000001" in text
    assert "50.00" in text
    assert "最新权重" in text


def test_confirmation_marks_insufficient_sample_and_lists_raw_data():
    report = _report()
    report.confirmations[0].ranked = False
    text = render_screen(report)
    assert "样本不足" in text
    assert "000001" in text


def test_gaps_and_disclaimer_are_present():
    text = render_screen(_report(gaps=["industry 801099 历史不可用"]))
    assert "数据缺口" in text
    assert "801099" in text
    assert "不构成投资建议" in text


def test_empty_gaps_says_none():
    text = render_screen(_report())
    assert "数据缺口" in text
    assert "无" in text


def test_no_confirmations_states_why():
    report = _report()
    report.confirmations = []
    text = render_screen(report)
    assert "成分股批量行情不可用" in text
