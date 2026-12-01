import json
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


class _FakeClient:
    def __init__(self, llm):
        self._llm = llm

    def get_llm(self):
        return self._llm


class _FakeLLM:
    def __init__(self):
        self.calls = 0

    def invoke(self, prompt):
        self.calls += 1
        return "### 产品解读\n- 产品要点\n### 持有期与成本\n- 持有期要点"


def _patch_model(monkeypatch):
    llm = _FakeLLM()
    monkeypatch.setattr(
        "tradingagents.llm_clients.create_tier_client",
        lambda config, tier: _FakeClient(llm),
    )
    return llm


def _patch_fund(monkeypatch):
    monkeypatch.setattr("fund.fetch.fetch_fund", lambda code, year=None: _facts())
    monkeypatch.setattr(
        "fund.rules.compute_metrics",
        lambda *args, **kwargs: FundMetrics(1.1, "2026-11-27"),
    )


@pytest.mark.unit
def test_run_fund_writes_markdown_and_json(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("fund.fetch.fetch_fund", lambda code, year=None: _facts())
    monkeypatch.setattr(
        "fund.rules.compute_metrics", lambda *args, **kwargs: FundMetrics(1.1, "2026-11-27")
    )
    monkeypatch.setattr("fund.render.render_fund", lambda *args, **kwargs: "# 报告\n")
    _patch_model(monkeypatch)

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


@pytest.mark.unit
def test_run_fund_passes_interpretation_to_render(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _patch_fund(monkeypatch)
    llm = _patch_model(monkeypatch)
    captured = {}

    def render(facts, metrics, derived=None, interpretation=None):
        captured["interpretation"] = interpretation
        return "# 报告\n"

    monkeypatch.setattr("fund.render.render_fund", render)

    run_fund("005698")

    assert captured["interpretation"].product == "- 产品要点"
    assert captured["interpretation"].holding == "- 持有期要点"
    assert llm.calls == 1


@pytest.mark.unit
def test_run_fund_degrades_when_model_unavailable(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _patch_fund(monkeypatch)
    captured = {}

    def boom(config, tier):
        raise RuntimeError("no model")

    monkeypatch.setattr("tradingagents.llm_clients.create_tier_client", boom)

    def render(facts, metrics, derived=None, interpretation=None):
        captured["interpretation"] = interpretation
        return "# 报告\n"

    monkeypatch.setattr("fund.render.render_fund", render)

    run_fund("005698")

    assert captured["interpretation"].product == "解读生成失败"
    assert captured["interpretation"].holding == "解读生成失败"


@pytest.mark.unit
def test_run_fund_json_includes_derived_and_interpretation(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _patch_fund(monkeypatch)
    _patch_model(monkeypatch)
    monkeypatch.setattr("fund.render.render_fund", lambda *args, **kwargs: "# 报告\n")

    run_fund("005698", as_json=True)

    data = json.loads(Path("reports/fund/005698.json").read_text(encoding="utf-8"))
    assert set(data) == {"facts", "metrics", "derived", "interpretation"}
    assert data["facts"]["code"] == "005698"
    assert "holdings_change" in data["derived"]
    assert data["interpretation"]["product"] == "- 产品要点"
