from pathlib import Path

import pytest
from typer.testing import CliRunner

import cli.main as m
from cli.run import FundDataUnavailable, run_fund
from fund.fetch import FundBasic, FundFacts, NavPoint
from fund.rules import FundMetrics


def _facts():
    return FundFacts(
        code="005698",
        basic=FundBasic(code="005698", name="测试基金"),
        nav=[NavPoint("2026-11-27", 1.1, None)],
    )


@pytest.mark.unit
def test_run_fund_writes_markdown_and_json(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("fund.fetch.fetch_fund", lambda code, year=None: _facts())
    monkeypatch.setattr(
        "fund.rules.compute_metrics", lambda *args, **kwargs: FundMetrics(1.1, "2026-11-27")
    )
    monkeypatch.setattr("fund.render.render_fund", lambda *args, **kwargs: "# 报告\n")

    path = run_fund("005698", as_json=True)

    assert path == Path("reports/fund/005698.md")
    assert path.read_text(encoding="utf-8") == "# 报告\n"
    assert path.with_suffix(".json").exists()


@pytest.mark.unit
def test_run_fund_rejects_bad_code():
    with pytest.raises(ValueError):
        run_fund("5698")


@pytest.mark.unit
def test_run_fund_raises_when_no_data(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "fund.fetch.fetch_fund", lambda code, year=None: FundFacts(code=code)
    )

    with pytest.raises(FundDataUnavailable):
        run_fund("005698")
    assert not (tmp_path / "reports" / "fund").exists()


@pytest.mark.unit
def test_run_fund_rejects_json_markdown_path(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("fund.fetch.fetch_fund", lambda code, year=None: _facts())
    monkeypatch.setattr("fund.render.render_fund", lambda *args, **kwargs: "# 报告\n")

    with pytest.raises(ValueError):
        run_fund("005698", output="report.json", as_json=True)


@pytest.mark.unit
def test_fund_command_prints_path(monkeypatch):
    monkeypatch.setattr(
        m,
        "run_fund",
        lambda code, output=None, as_json=False: Path("reports/fund/005698.md"),
    )

    result = CliRunner().invoke(m.app, ["fund", "005698"])

    assert result.exit_code == 0
    assert "reports/fund/005698.md" in result.output


@pytest.mark.unit
def test_fund_help_shows_options():
    result = CliRunner().invoke(m.app, ["fund", "--help"])

    assert result.exit_code == 0
    assert "--json" in result.output
    assert "--out" in result.output


@pytest.mark.unit
def test_fund_bad_code_exits_2(monkeypatch):
    def refuse(code, output=None, as_json=False):
        raise ValueError("基金代码必须是 6 位数字")

    monkeypatch.setattr(m, "run_fund", refuse)

    result = CliRunner().invoke(m.app, ["fund", "5698"])

    assert result.exit_code == 2


@pytest.mark.unit
def test_fund_data_unavailable_exits_1(monkeypatch):
    def refuse(code, output=None, as_json=False):
        raise FundDataUnavailable("没有可用的基金数据，未生成报告")

    monkeypatch.setattr(m, "run_fund", refuse)

    result = CliRunner().invoke(m.app, ["fund", "005698"])

    assert result.exit_code == 1
