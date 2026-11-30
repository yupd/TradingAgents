"""The ``pattern`` command and its report file."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

import cli.main as m
import tradingagents.dataflows.vendors.a_share.quotes as q
from cli.run import MarketDataUnavailable, run_pattern

REPORT = "# 600519.SH K线形态\n\n未检测到匹配形态（窗口 60 根）\n"


def _stub_report(monkeypatch, text=REPORT):
    monkeypatch.setattr(
        q, "get_pattern_report",
        lambda symbol, curr_date, look_back_days=60: text)


def test_pattern_command_is_registered():
    result = CliRunner().invoke(m.app, ["--help"])
    assert result.exit_code == 0
    assert "pattern" in result.output


def test_pattern_command_forwards_options(monkeypatch, tmp_path):
    seen = {}

    def fake(code, trade_date=None, window=60):
        seen.update(code=code, trade_date=trade_date, window=window)
        return tmp_path / "report.md"

    monkeypatch.setattr(m, "run_pattern", fake)
    result = CliRunner().invoke(
        m.app, ["pattern", "600519", "--date", "2026-11-21", "--window", "30"])

    assert result.exit_code == 0
    assert seen == {"code": "600519", "trade_date": "2026-11-21", "window": 30}
    assert str(tmp_path / "report.md") in result.output


def test_pattern_rejects_unsupported_code(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(m.app, ["pattern", "AAPL"])

    assert result.exit_code == 2
    assert not (tmp_path / "reports").exists()


def test_pattern_data_unavailable_exits_1_without_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch, "DATA_UNAVAILABLE: down")
    result = CliRunner().invoke(m.app, ["pattern", "600519"])

    assert result.exit_code == 1
    assert not (tmp_path / "reports").exists()


def test_pattern_no_hits_still_writes_report(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch)
    result = CliRunner().invoke(m.app, ["pattern", "600519", "--date", "2026-11-21"])

    path = Path("reports/pattern/2026-11-21/600519.SH.md")
    assert result.exit_code == 0
    assert path.read_text(encoding="utf-8") == REPORT
    assert str(path) in result.output


def test_pattern_default_date_uses_today(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch)
    today = date.today().isoformat()
    result = CliRunner().invoke(m.app, ["pattern", "600519"])

    path = Path("reports/pattern") / today / "600519.SH.md"
    assert result.exit_code == 0
    assert path.read_text(encoding="utf-8") == REPORT


def test_run_pattern_writes_expected_path(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch)

    path = run_pattern("600519", trade_date="2026-11-21", window=30)

    assert path == Path("reports/pattern/2026-11-21/600519.SH.md")
    assert path.read_text(encoding="utf-8") == REPORT


def test_run_pattern_rejects_path_traversal(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch)

    with pytest.raises(ValueError):
        run_pattern("../x")
    assert not (tmp_path / "reports").exists()


def test_run_pattern_rejects_bad_date(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch)

    with pytest.raises(ValueError):
        run_pattern("600519", trade_date="../../etc")


def test_pattern_command_fetches_bars_once(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    calls = {"n": 0}
    bars = pd.DataFrame({"date": ["2026-11-20"], "open": [10.0], "high": [10.5],
                         "low": [9.5], "close": [10.01], "volume": [1000]})

    def counting(*args):
        calls["n"] += 1
        return bars

    monkeypatch.setattr(q, "_mootdx_bars", counting)
    result = CliRunner().invoke(m.app, ["pattern", "600519", "--date", "2026-11-21"])

    assert result.exit_code == 0
    assert calls["n"] == 1


def test_run_pattern_data_unavailable_raises(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _stub_report(monkeypatch, "DATA_UNAVAILABLE: down")

    with pytest.raises(MarketDataUnavailable):
        run_pattern("600519", trade_date="2026-11-21")
    assert not (tmp_path / "reports").exists()
