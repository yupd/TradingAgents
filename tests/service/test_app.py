import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from service.app import create_app
from service.runs import RunManager
from web.progress import ProgressTracker


def _wait(predicate, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _client(executor):
    manager = RunManager(executor=executor)
    return manager, TestClient(create_app(manager=manager))


def test_health():
    manager = RunManager(executor=lambda _run: None)
    client = TestClient(create_app(manager=manager))
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/health").json() == {"status": "ok"}


def test_submit_get_and_validation(tmp_path):
    manager, client = _client(lambda _run: tmp_path / "x.md")

    response = client.post("/api/runs", json={"kind": "pattern", "params": {"code": "600519"}})
    assert response.status_code == 202
    run_id = response.json()["id"]
    assert client.get(f"/api/runs/{run_id}").status_code == 200
    assert client.get("/api/runs/missing").status_code == 404

    bad = client.post("/api/runs", json={"kind": "deep", "params": {"code": "茅台"}})
    assert bad.status_code == 422
    assert "股票代码" in bad.json()["detail"]

    unknown = client.post("/api/runs", json={"kind": "nope", "params": {}})
    assert unknown.status_code == 422


def test_status_payload_excludes_report_body():
    release = threading.Event()
    started = threading.Event()

    def fake(run):
        tracker = ProgressTracker(ticker="600519", trade_date="2026-12-08")
        tracker.is_running = True
        tracker.mark_stage_done("market", "机密正文")
        run.tracker = tracker
        started.set()
        release.wait(2)
        return None

    manager, client = _client(fake)
    run_id = client.post("/api/runs", json={"kind": "deep", "params": {"code": "600519"}}).json()["id"]
    assert _wait(lambda: started.is_set())
    body = client.get(f"/api/runs/{run_id}").json()
    assert body["stages"][0]["status"] == "done"
    assert "stage_reports" not in body
    assert "机密正文" not in str(body)
    release.set()


def test_report_endpoint_and_download(tmp_path):
    report = tmp_path / "market.md"
    report.write_text("# 大盘\n\n<script>x</script>", encoding="utf-8")
    manager, client = _client(lambda _run: report)

    run_id = client.post("/api/runs", json={"kind": "market", "params": {}}).json()["id"]
    assert _wait(lambda: manager.get(run_id).status == "done")

    md = client.get(f"/api/runs/{run_id}/report?format=md")
    assert md.status_code == 200
    assert md.text.startswith("# 大盘")

    html = client.get(f"/api/runs/{run_id}/report?format=html&download=true")
    assert html.status_code == 200
    assert "&lt;script&gt;" in html.text
    assert "attachment" in html.headers["content-disposition"]

    assert client.get(f"/api/runs/{run_id}/report?format=pdf").status_code == 422
    assert client.get("/api/runs/missing/report").status_code == 404


def test_stop_conflicts_and_queued_stop():
    market_release = threading.Event()
    deep_release = threading.Event()

    def fake(run):
        if run.kind == "market":
            market_release.wait(2)
        if run.kind == "deep":
            deep_release.wait(2)
        return None

    manager, client = _client(fake)
    market_id = client.post("/api/runs", json={"kind": "market", "params": {}}).json()["id"]
    assert _wait(lambda: manager.get(market_id).status == "running")
    assert client.post(f"/api/runs/{market_id}/stop").status_code == 409
    market_release.set()
    assert _wait(lambda: manager.get(market_id).status == "done")

    first = client.post("/api/runs", json={"kind": "deep", "params": {"code": "600519"}}).json()["id"]
    assert _wait(lambda: manager.get(first).status == "running")
    second = client.post("/api/runs", json={"kind": "deep", "params": {"code": "000001"}}).json()["id"]
    stopped = client.post(f"/api/runs/{second}/stop")
    assert stopped.status_code == 202
    assert stopped.json()["status"] == "stopped"
    assert client.post("/api/runs/missing/stop").status_code == 404
    deep_release.set()
    assert _wait(lambda: manager.get(first).status == "done")


def test_history_and_file_report_endpoints(monkeypatch):
    monkeypatch.setattr(
        "service.app.reports.list_reports",
        lambda kind, limit: [{"kind": "market", "key": "market-2026-12-08"}],
    )
    monkeypatch.setattr(
        "service.app.reports.get_report",
        lambda kind, key, fmt: ("# md", "text/markdown; charset=utf-8", "x.md"),
    )
    manager = RunManager(executor=lambda _run: None)
    client = TestClient(create_app(manager=manager))

    listing = client.get("/api/reports?kind=market")
    assert listing.status_code == 200
    assert listing.json()["reports"][0]["key"] == "market-2026-12-08"

    report = client.get("/api/reports/market/market-2026-12-08?format=md")
    assert report.status_code == 200
    assert report.text == "# md"


def test_incomplete_endpoint(monkeypatch):
    manager = RunManager(executor=lambda _run: None)
    monkeypatch.setattr(manager, "incomplete", lambda: [{"ticker": "600519", "trade_date": "2026-12-08"}])
    client = TestClient(create_app(manager=manager))
    assert client.get("/api/incomplete").json()["tasks"][0]["ticker"] == "600519"


def test_watchlist_endpoints(monkeypatch):
    monkeypatch.setattr("service.app.load_watchlist", lambda: [{"code": "600519", "notes": "白酒"}])
    captured = {}

    def fake_save(stocks):
        captured["stocks"] = stocks
        return stocks

    monkeypatch.setattr("service.app.save_watchlist", fake_save)
    manager = RunManager(executor=lambda _run: None)
    client = TestClient(create_app(manager=manager))

    assert client.get("/api/watchlist").json()["stocks"][0]["code"] == "600519"
    saved = client.put("/api/watchlist", json={"stocks": [{"code": "000001", "notes": "银行"}]})
    assert saved.status_code == 200
    assert captured["stocks"] == [{"code": "000001", "notes": "银行"}]

    monkeypatch.setattr(
        "service.app.save_watchlist",
        lambda _stocks: (_ for _ in ()).throw(ValueError("股票代码必须是合法 A 股")),
    )
    bad = client.put("/api/watchlist", json={"stocks": [{"code": "x", "notes": ""}]})
    assert bad.status_code == 422


def test_form_post_is_rejected():
    manager = RunManager(executor=lambda _run: None)
    client = TestClient(create_app(manager=manager))
    response = client.post("/api/runs", data={"kind": "market"})
    assert response.status_code == 422


def test_history_missing_report_returns_404(monkeypatch):
    from service import reports as report_module

    def missing(_kind, _key, _fmt):
        raise report_module.ReportNotFound("missing")

    monkeypatch.setattr("service.app.reports.get_report", missing)
    client = TestClient(create_app(manager=RunManager(executor=lambda _run: None)))
    assert client.get("/api/reports/market/nope").status_code == 404


def test_deleted_report_returns_404(tmp_path):
    report = tmp_path / "market.md"
    report.write_text("# md", encoding="utf-8")
    manager, client = _client(lambda _run: report)
    run_id = client.post("/api/runs", json={"kind": "market", "params": {}}).json()["id"]
    assert _wait(lambda: manager.get(run_id).status == "done")
    report.unlink()

    assert "report" not in client.get(f"/api/runs/{run_id}").json()
    assert client.get(f"/api/runs/{run_id}/report?format=md").status_code == 404


def test_form_put_watchlist_is_rejected():
    manager = RunManager(executor=lambda _run: None)
    client = TestClient(create_app(manager=manager))
    response = client.put("/api/watchlist", data={"stocks": "600519"})
    assert response.status_code == 422
