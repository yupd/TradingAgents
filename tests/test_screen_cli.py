import pytest
from typer.testing import CliRunner

from cli.main import app
from cli.run import MarketDataUnavailable, run_screen
from screen import fetch
from screen.fetch import Constituent, IndustryMeta, IndustrySeries, StockQuote

runner = CliRunner()


def _series(code, name, slope):
    dates = [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(61)]
    closes = [100.0 + slope * i for i in range(61)]
    return IndustrySeries(code=code, name=name, dates=dates, closes=closes,
                          volumes=[1.0] * 61, as_of=dates[-1], source="申万宏源")


def _short_series(code, name):
    full = _series(code, name, 1.0)
    return IndustrySeries(code=code, name=name, dates=full.dates[:-1],
                          closes=full.closes[:-1], volumes=full.volumes[:-1],
                          as_of=full.dates[-2], source=full.source)


def _metas():
    return [IndustryMeta("801010", "农林牧渔"), IndustryMeta("801030", "基础化工"),
            IndustryMeta("801040", "钢铁")]


def _histories(codes, timeout=8, executor=None):
    return {"801010": _series("801010", "农林牧渔", 1.0),
            "801030": _series("801030", "基础化工", 0.5),
            "801040": _series("801040", "钢铁", -0.5)}


def _spot():
    return {
        "000001": StockQuote("000001", "甲", change_pct=2.0, ret_60=10.0,
                             volume_ratio=1.5, turnover=3.0, pe=20.0, pb=2.0, market_cap=5e9),
        "000002": StockQuote("000002", "乙", change_pct=1.0, ret_60=20.0,
                             volume_ratio=1.2, turnover=2.0, pe=15.0, pb=1.5, market_cap=4e9),
        "000003": StockQuote("000003", "丙", change_pct=0.5, ret_60=5.0,
                             volume_ratio=1.0, turnover=1.0, pe=10.0, pb=1.0, market_cap=3e9),
    }


def _constituents(codes, timeout=8, executor=None):
    return {"801010": [Constituent("000001", "甲", weight=1.2),
                       Constituent("000002", "乙", weight=1.0),
                       Constituent("000003", "丙", weight=0.8)]}


def test_run_screen_writes_report(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch, "fetch_industry_meta", _metas)
    monkeypatch.setattr(fetch, "fetch_histories", _histories)
    monkeypatch.setattr(fetch, "fetch_constituent_quotes", lambda codes: _spot())
    monkeypatch.setattr(fetch, "fetch_constituent_map", _constituents)
    path = run_screen(top=2, confirm=1, stocks=3)
    assert path.resolve() == (tmp_path / "reports" / "screen" / "2026-03-05-rotation.md").resolve()
    text = path.read_text(encoding="utf-8")
    assert "农林牧渔" in text
    assert "000001" in text


def test_run_screen_uses_meta_name_when_history_keeps_code(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch, "fetch_industry_meta", _metas)

    def histories_named_by_code(codes, timeout=8, executor=None):
        return {"801010": _series("801010", "801010", 1.0),
                "801030": _series("801030", "801030", 0.5),
                "801040": _series("801040", "801040", -0.5)}

    monkeypatch.setattr(fetch, "fetch_histories", histories_named_by_code)
    path = run_screen(top=1, confirm=0, stocks=1)
    assert "农林牧渔（801010）" in path.read_text(encoding="utf-8")


def test_run_screen_raises_when_all_history_fails(monkeypatch):
    monkeypatch.setattr(fetch, "fetch_industry_meta", _metas)
    monkeypatch.setattr(fetch, "fetch_histories", lambda codes, timeout=8, executor=None: {})
    with pytest.raises(MarketDataUnavailable):
        run_screen()


def test_run_screen_raises_when_no_industry_has_enough_history(monkeypatch):
    monkeypatch.setattr(fetch, "fetch_industry_meta", _metas)
    monkeypatch.setattr(fetch, "fetch_histories", lambda codes, timeout=8, executor=None: {
        "801010": _short_series("801010", "农林牧渔"),
        "801030": _short_series("801030", "基础化工"),
        "801040": _short_series("801040", "钢铁"),
    })
    with pytest.raises(MarketDataUnavailable):
        run_screen()


def test_cli_rejects_missing_rotation_flag():
    result = runner.invoke(app, ["screen"])
    assert result.exit_code == 2


def test_cli_rejects_invalid_top():
    result = runner.invoke(app, ["screen", "--rotation", "--top", "0"])
    assert result.exit_code == 2


def test_cli_rejects_confirm_above_top():
    result = runner.invoke(app, ["screen", "--rotation", "--top", "2", "--confirm", "3"])
    assert result.exit_code == 2


def test_cli_rejects_zero_stocks():
    result = runner.invoke(app, ["screen", "--rotation", "--stocks", "0"])
    assert result.exit_code == 2


def test_cli_returns_one_when_all_history_fails(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch, "fetch_industry_meta", _metas)
    monkeypatch.setattr(fetch, "fetch_histories", lambda codes, timeout=8: {})
    result = runner.invoke(app, ["screen", "--rotation"])
    assert result.exit_code == 1


def test_cli_writes_report(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch, "fetch_industry_meta", _metas)
    monkeypatch.setattr(fetch, "fetch_histories", _histories)
    monkeypatch.setattr(fetch, "fetch_constituent_quotes", lambda codes: _spot())
    monkeypatch.setattr(fetch, "fetch_constituent_map", _constituents)
    result = runner.invoke(app, ["screen", "--rotation", "--top", "2", "--confirm", "1", "--stocks", "1"])
    assert result.exit_code == 0
    assert (tmp_path / "reports" / "screen" / "2026-03-05-rotation.md").exists()
