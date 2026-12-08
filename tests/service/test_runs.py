import threading
import time
from pathlib import Path

import pytest

from service.runs import (
    RunConflict,
    RunError,
    RunFailure,
    RunManager,
    RunNotFound,
    RunStopped,
    execute_run,
    normalize,
)
from web.progress import ProgressTracker


def _wait(predicate, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_two_runs_execute_serially_and_show_queue_position():
    started = threading.Event()
    release = threading.Event()
    order = []

    def fake(run):
        order.append(run.kind)
        started.set()
        release.wait(2)
        return Path("/tmp/report")

    manager = RunManager(executor=fake)
    first = manager.submit("pattern", {"code": "600519"})
    assert _wait(lambda: first.status == "running")
    second = manager.submit("fund", {"code": "005698"})
    assert second.status == "queued"
    assert manager.view(second)["queue_position"] == 1

    release.set()
    assert _wait(lambda: first.status == "done" and second.status == "done")
    assert order == ["pattern", "fund"]


def test_failure_is_reported_without_stuck_running():
    def fake(_run):
        raise RuntimeError("数据源失败")

    manager = RunManager(executor=fake)
    run = manager.submit("market", {})
    assert _wait(lambda: run.status == "failed")
    assert run.error == "数据源失败"


def test_stop_queued_deep_run():
    release = threading.Event()

    def fake(_run):
        release.wait(2)
        return None

    manager = RunManager(executor=fake)
    first = manager.submit("deep", {"code": "600519"})
    assert _wait(lambda: first.status == "running")
    second = manager.submit("deep", {"code": "000001"})
    assert second.status == "queued"

    manager.stop(second.id)
    assert second.status == "stopped"
    assert manager.view(second)["queue_position"] is None

    release.set()
    assert _wait(lambda: first.status == "done")


def test_stop_rejects_non_deep_and_terminal_runs():
    release = threading.Event()

    def fake(_run):
        release.wait(2)
        return None

    manager = RunManager(executor=fake)
    market = manager.submit("market", {})
    assert _wait(lambda: market.status == "running")
    with pytest.raises(RunConflict):
        manager.stop(market.id)
    release.set()
    assert _wait(lambda: market.status == "done")
    with pytest.raises(RunConflict):
        manager.stop(market.id)


def test_view_excludes_tracker_report_body():
    release = threading.Event()
    started = threading.Event()

    def fake(run):
        tracker = ProgressTracker(ticker="600519", trade_date="2026-12-08")
        tracker.is_running = True
        tracker.mark_stage_done("market", "不能出现在快照里的正文")
        tracker.mark_stage_active("social")
        run.tracker = tracker
        started.set()
        release.wait(2)
        return None

    manager = RunManager(executor=fake)
    run = manager.submit("deep", {"code": "600519"})
    assert _wait(lambda: started.is_set())
    view = manager.view(run)
    assert view["stages"][0]["status"] == "done"
    assert view["stages"][1]["status"] == "active"
    assert "stage_reports" not in view
    assert "不能出现在快照里的正文" not in str(view)
    release.set()
    assert _wait(lambda: run.status == "done")


def test_unknown_run_raises():
    manager = RunManager(executor=lambda _run: None)
    with pytest.raises(RunNotFound):
        manager.get("missing")


def test_normalize_covers_validation():
    assert normalize("deep", {"code": "600519.SH", "date": "2026-12-08"}) == {
        "code": "600519",
        "date": "2026-12-08",
        "resume": False,
    }
    assert normalize("pattern", {"code": "SH600519"}) == {
        "code": "600519",
        "date": None,
        "window": 60,
    }
    assert normalize("fund", {"code": "005698"}) == {"code": "005698"}
    assert normalize("screen", {}) == {"top": 10, "confirm": 5, "stocks": 5}
    assert normalize("market", {}) == {"date": None}

    for kind, params in [
        ("deep", {"code": "茅台"}),
        ("deep", {"code": "600519", "date": "2026-13-01"}),
        ("deep", {"code": "600519", "date": "2999-01-01"}),
        ("pattern", {"code": "600519", "window": 5}),
        ("fund", {"code": "12345"}),
        ("screen", {"top": 0}),
        ("bogus", {}),
    ]:
        with pytest.raises(RunError):
            normalize(kind, params)


def test_report_serves_files_and_converts_markdown(tmp_path):
    report_dir = tmp_path / "deep"
    report_dir.mkdir()
    (report_dir / "complete_report.md").write_text("# md", encoding="utf-8")
    (report_dir / "complete_report.html").write_text("<html>deep</html>", encoding="utf-8")

    manager = RunManager(executor=lambda _run: report_dir)
    run = manager.submit("deep", {"code": "600519"})
    assert _wait(lambda: run.status == "done")
    assert manager.view(run)["report"]["formats"] == ["md", "html"]
    assert manager.report(run, "html")[0] == "<html>deep</html>"

    md_file = tmp_path / "market.md"
    md_file.write_text("# 大盘\n\n<script>x</script>", encoding="utf-8")
    manager2 = RunManager(executor=lambda _run: md_file)
    run2 = manager2.submit("market", {})
    assert _wait(lambda: run2.status == "done")
    body, media, _ = manager2.report(run2, "html")
    assert media.startswith("text/html")
    assert "&lt;script&gt;" in body
    with pytest.raises(RunNotFound):
        manager.report(run2, "pdf")


def test_execute_deep_success_and_failure(tmp_path, monkeypatch):
    from service import runs

    monkeypatch.setattr(
        "tradingagents.dataflows.vendors.a_share.calendar.previous_trade_date",
        lambda day: day,
    )
    report_dir = tmp_path / "deep"
    report_dir.mkdir()
    (report_dir / "complete_report.md").write_text("# md", encoding="utf-8")
    (report_dir / "complete_report.html").write_text("<html>deep</html>", encoding="utf-8")

    def fake_runner(code, day, config, tracker, fresh=False):
        # web.runner records complete_report.md, not the directory.
        tracker.saved_path = str(report_dir / "complete_report.md")
        tracker.mark_complete({}, "Buy")

        class Thread:
            def join(self):
                return None

        return Thread()

    monkeypatch.setattr("web.runner.run_analysis_in_thread", fake_runner)
    run = runs.Run(id="x", kind="deep", params={"code": "600519", "date": "2026-12-08",
                                                "resume": False}, title="深挖")
    assert execute_run(run) == report_dir

    def failing_runner(code, day, config, tracker, fresh=False):
        tracker.mark_error("模型失败")

        class Thread:
            def join(self):
                return None

        return Thread()

    monkeypatch.setattr("web.runner.run_analysis_in_thread", failing_runner)
    with pytest.raises(RunFailure):
        execute_run(run)

    def stopped_runner(code, day, config, tracker, fresh=False):
        tracker.is_running = True
        tracker.mark_stopped()

        class Thread:
            def join(self):
                return None

        return Thread()

    monkeypatch.setattr("web.runner.run_analysis_in_thread", stopped_runner)
    with pytest.raises(RunStopped):
        execute_run(run)


def test_execute_sync_dispatch(monkeypatch, tmp_path):
    from cli import run as cli_run

    calls = []

    def fake_pattern(code, trade_date=None, window=60):
        calls.append(("pattern", code, trade_date, window))
        return tmp_path / "pattern.md"

    monkeypatch.setattr(cli_run, "run_pattern", fake_pattern)
    from service.runs import Run

    run = Run(id="p", kind="pattern", params={"code": "600519", "date": "2026-12-08",
                                              "window": 30}, title="pattern")
    assert execute_run(run) == tmp_path / "pattern.md"
    assert calls == [("pattern", "600519", "2026-12-08", 30)]


def test_resume_seeds_completed_stages_and_uses_checkpoint(monkeypatch, tmp_path):
    from service import runs

    monkeypatch.setattr(
        "tradingagents.dataflows.vendors.a_share.calendar.previous_trade_date",
        lambda day: day,
    )
    monkeypatch.setattr(
        "web.history.get_incomplete_history",
        lambda: [{
            "ticker": "600519",
            "trade_date": "2026-12-08",
            "completed_stages": ["market", "social"],
        }],
    )
    captured = {}

    def fake_runner(code, day, config, tracker, fresh=False):
        captured["fresh"] = fresh
        captured["completed"] = list(tracker.completed_stages)
        tracker.saved_path = str(tmp_path)
        tracker.mark_complete({}, "Buy")

        class Thread:
            def join(self):
                return None

        return Thread()

    monkeypatch.setattr("web.runner.run_analysis_in_thread", fake_runner)
    run = runs.Run(
        id="r", kind="deep",
        params={"code": "600519", "date": "2026-12-08", "resume": True},
        title="深挖",
    )
    execute_run(run)
    assert captured["fresh"] is False
    assert captured["completed"] == ["market", "social"]


def test_sync_dispatch_covers_each_kind(monkeypatch, tmp_path):
    from cli import run as cli_run
    from service.runs import Run

    calls = {}

    def fake(name):
        def fn(*args, **kwargs):
            calls[name] = (args, kwargs)
            return tmp_path / f"{name}.md"
        return fn

    for name in ("run_brief", "run_market", "run_screen", "run_fund"):
        monkeypatch.setattr(cli_run, name, fake(name))

    execute_run(Run(id="b", kind="brief", params={"date": "2026-12-08"}, title="简报"))
    execute_run(Run(id="m", kind="market", params={"date": "2026-12-08"}, title="大盘"))
    execute_run(Run(id="s", kind="screen", params={"top": 10, "confirm": 5, "stocks": 5}, title="筛选"))
    execute_run(Run(id="f", kind="fund", params={"code": "005698"}, title="基金"))

    assert calls["run_brief"][1]["trade_date"] == "2026-12-08"
    assert calls["run_market"][1]["date"] == "2026-12-08"
    assert calls["run_screen"][0] == (10, 5, 5)
    assert calls["run_fund"][0] == ("005698",)


def test_new_manager_does_not_see_old_runs():
    first = RunManager(executor=lambda _run: None)
    run = first.submit("market", {})
    assert _wait(lambda: run.status in ("done", "failed"))
    second = RunManager(executor=lambda _run: None)
    with pytest.raises(RunNotFound):
        second.get(run.id)


def test_deleted_report_is_hidden_and_raises_not_found(tmp_path):
    report = tmp_path / "market.md"
    report.write_text("# md", encoding="utf-8")
    manager = RunManager(executor=lambda _run: report)
    run = manager.submit("market", {})
    assert _wait(lambda: run.status == "done")
    report.unlink()

    assert "report" not in manager.view(run)
    with pytest.raises(RunNotFound):
        manager.report(run, "md")


def test_stop_running_deep_marks_stopped():
    started = threading.Event()

    def fake(run):
        tracker = ProgressTracker(ticker="600519", trade_date="2026-12-08")
        tracker.is_running = True
        run.tracker = tracker
        started.set()
        while not tracker.stop_requested:
            time.sleep(0.01)
        tracker.mark_stopped()
        raise RunStopped()

    manager = RunManager(executor=fake)
    run = manager.submit("deep", {"code": "600519"})
    assert _wait(lambda: started.is_set())
    manager.stop(run.id)
    assert _wait(lambda: run.status == "stopped")
