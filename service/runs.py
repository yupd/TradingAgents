"""Run registry, serial queue and execution adapters."""

from __future__ import annotations

import queue
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from service import reports
from service.watchlist import watchlist_path
from web.progress import ProgressTracker

KINDS = ("deep", "market", "brief", "pattern", "screen", "fund")
SHANGHAI = timezone(timedelta(hours=8))
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class RunError(ValueError):
    """A submitted run is invalid and was not enqueued."""


class RunConflict(Exception):
    """The run exists but the action does not apply to it."""


class RunNotFound(Exception):
    """No run with that id."""


class RunStopped(Exception):
    """The executor stopped before producing a report."""


class RunFailure(Exception):
    """The executor failed with a user-readable message."""


def _now() -> str:
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


def _validate_date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if _DATE.fullmatch(text) is None:
        raise RunError("日期格式必须为 YYYY-MM-DD")
    try:
        parsed = date_cls.fromisoformat(text)
    except ValueError:
        raise RunError("日期格式必须为 YYYY-MM-DD") from None
    if parsed > datetime.now(SHANGHAI).date():
        raise RunError("不能选择未来日期")
    return text


def _int_param(params: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    try:
        value = int(params.get(key, default))
    except (TypeError, ValueError):
        raise RunError(f"{key} 必须是整数") from None
    if not low <= value <= high:
        raise RunError(f"{key} 必须在 {low}–{high} 之间")
    return value


def normalize(kind: str, params: dict[str, Any] | None) -> dict[str, Any]:
    if kind not in KINDS:
        raise RunError(f"未知分析类型: {kind}")
    source = dict(params or {})
    if kind in ("deep", "pattern"):
        from tradingagents.dataflows.vendors.a_share.symbols import parse_ashare

        raw = str(source.get("code") or "").strip()
        try:
            code = parse_ashare(raw).code
        except ValueError:
            raise RunError("股票代码必须是合法 A 股，如 600519") from None
        normalized: dict[str, Any] = {"code": code, "date": _validate_date(source.get("date"))}
        if kind == "pattern":
            normalized["window"] = _int_param(source, "window", 60, 20, 250)
        if kind == "deep":
            normalized["resume"] = bool(source.get("resume", False))
        return normalized
    if kind == "fund":
        code = str(source.get("code") or "").strip()
        if re.fullmatch(r"\d{6}", code) is None:
            raise RunError("基金代码必须是 6 位数字")
        return {"code": code}
    if kind == "screen":
        return {
            "top": _int_param(source, "top", 10, 1, 50),
            "confirm": _int_param(source, "confirm", 5, 1, 20),
            "stocks": _int_param(source, "stocks", 5, 1, 20),
        }
    return {"date": _validate_date(source.get("date"))}


def _title(kind: str, params: dict[str, Any]) -> str:
    day = params.get("date") or ""
    if kind == "deep":
        return f"深挖 {params['code']} {day}".strip()
    if kind == "market":
        return f"大盘复盘 {day}".strip()
    if kind == "brief":
        return f"每日简报 {day}".strip()
    if kind == "pattern":
        return f"K线形态 {params['code']} {day}".strip()
    if kind == "screen":
        return "行业筛选"
    return f"基金分析 {params['code']}"


@dataclass
class Run:
    id: str
    kind: str
    params: dict[str, Any]
    title: str
    status: str = "queued"
    created_at: str = field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    tracker: ProgressTracker | None = None
    report_path: Path | None = None
    stop_requested: bool = False


def _deep_config(code: str) -> dict[str, Any]:
    from tradingagents.dataflows.vendors.a_share.market import apply_default_market_config
    from tradingagents.default_config import DEFAULT_CONFIG

    config = apply_default_market_config(code, DEFAULT_CONFIG.copy())
    config["checkpoint_enabled"] = True
    return config


def _seed_resume(tracker: ProgressTracker, code: str, day: str) -> None:
    from web.history import get_incomplete_history

    for entry in get_incomplete_history():
        if entry.get("ticker", "").upper() == code.upper() and entry.get("trade_date") == day:
            for stage in entry.get("completed_stages", []):
                tracker.mark_stage_done(stage)
            return


def _execute_deep(run: Run) -> Path | None:
    from tradingagents.dataflows.vendors.a_share.calendar import previous_trade_date
    from web.runner import run_analysis_in_thread

    code = run.params["code"]
    day = run.params.get("date") or datetime.now(SHANGHAI).date().isoformat()
    try:
        day = previous_trade_date(day)
    except Exception:
        pass

    tracker = ProgressTracker(ticker=code, trade_date=day)
    if run.params.get("resume"):
        _seed_resume(tracker, code, day)
    run.tracker = tracker
    thread = run_analysis_in_thread(code, day, _deep_config(code), tracker, fresh=not run.params.get("resume"))
    if run.stop_requested:
        tracker.request_stop()
    thread.join()

    if tracker.is_complete:
        if not tracker.saved_path:
            return None
        saved = Path(tracker.saved_path)
        # web.runner records complete_report.md; the report tree is its parent.
        return saved if saved.is_dir() else saved.parent
    if tracker.error:
        raise RunFailure(tracker.error)
    raise RunStopped()


def _execute_sync(run: Run) -> Path:
    from cli.run import run_brief, run_fund, run_market, run_pattern, run_screen

    params = run.params
    if run.kind == "brief":
        return run_brief(trade_date=params.get("date"), watchlist=str(watchlist_path()))
    if run.kind == "market":
        return run_market(date=params.get("date"))
    if run.kind == "pattern":
        return run_pattern(params["code"], trade_date=params.get("date"), window=params["window"])
    if run.kind == "screen":
        return run_screen(params["top"], params["confirm"], params["stocks"])
    return run_fund(params["code"])


def execute_run(run: Run) -> Path | None:
    if run.kind == "deep":
        return _execute_deep(run)
    return _execute_sync(run)


class RunManager:
    def __init__(self, executor: Callable[[Run], Path | None] | None = None) -> None:
        self._executor = executor or execute_run
        self._runs: dict[str, Run] = {}
        self._lock = threading.RLock()
        self._queue: queue.Queue[str] = queue.Queue()
        self._worker: threading.Thread | None = None

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._loop, daemon=True, name="research-runs")
                self._worker.start()

    def _loop(self) -> None:
        while True:
            run_id = self._queue.get()
            try:
                with self._lock:
                    run = self._runs.get(run_id)
                    if run is None or run.status != "queued":
                        continue
                    run.status = "running"
                    run.started_at = _now()
                try:
                    path = self._executor(run)
                except RunStopped:
                    self._finish(run, "stopped")
                except Exception as exc:
                    self._finish(run, "failed", error=str(exc) or type(exc).__name__)
                else:
                    self._finish(run, "done", report_path=path)
            finally:
                reports.invalidate()
                self._queue.task_done()

    def _finish(self, run: Run, status: str, *, error: str | None = None, report_path: Path | None = None) -> None:
        with self._lock:
            run.status = status
            run.finished_at = _now()
            run.error = error
            run.report_path = report_path

    def submit(self, kind: str, params: dict[str, Any] | None) -> Run:
        normalized = normalize(kind, params)
        run = Run(id=uuid.uuid4().hex[:12], kind=kind, params=normalized, title=_title(kind, normalized))
        with self._lock:
            self._runs[run.id] = run
        self._ensure_worker()
        self._queue.put(run.id)
        return run

    def get(self, run_id: str) -> Run:
        with self._lock:
            run = self._runs.get(run_id)
        if run is None:
            raise RunNotFound(run_id)
        return run

    def list(self, kind: str | None = None) -> list[Run]:
        with self._lock:
            runs = list(self._runs.values())
        if kind:
            runs = [run for run in runs if run.kind == kind]
        runs.sort(key=lambda run: run.created_at, reverse=True)
        return runs

    def stop(self, run_id: str) -> Run:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                raise RunNotFound(run_id)
            if run.kind != "deep" or run.status not in ("queued", "running"):
                raise RunConflict("只有进行中的深挖可以停止")
            run.stop_requested = True
            if run.status == "queued":
                run.status = "stopped"
                run.finished_at = _now()
                return run
            tracker = run.tracker
        if tracker is not None:
            tracker.request_stop()
        return run

    def _queue_position(self, run: Run) -> int | None:
        with self._lock:
            if run.status != "queued":
                return None
            queued = sorted(
                (item for item in self._runs.values() if item.status == "queued"),
                key=lambda item: item.created_at,
            )
            return queued.index(run) + 1 if run in queued else None

    def _elapsed(self, run: Run) -> float | None:
        if run.started_at is None:
            return None
        end = datetime.fromisoformat(run.finished_at) if run.finished_at else datetime.now(SHANGHAI)
        return max(0.0, (end - datetime.fromisoformat(run.started_at)).total_seconds())

    def view(self, run: Run) -> dict[str, Any]:
        with self._lock:
            data = {
                "id": run.id,
                "kind": run.kind,
                "title": run.title,
                "status": run.status,
                "params": dict(run.params),
                "created_at": run.created_at,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "elapsed_seconds": self._elapsed(run),
                "error": run.error,
                "stop_requested": run.stop_requested,
                "queue_position": self._queue_position(run),
            }
            tracker = run.tracker
            report_path = run.report_path
        if tracker is not None:
            snapshot = tracker.snapshot()
            data["stages"] = snapshot["stages"]
            data["stats"] = snapshot["stats"]
            data["stop_requested"] = data["stop_requested"] or snapshot["stop_requested"]
            if snapshot["error"] and not data["error"]:
                data["error"] = snapshot["error"]
            if data["elapsed_seconds"] is None:
                data["elapsed_seconds"] = snapshot["elapsed_seconds"]
        if report_path is not None:
            if report_path.is_dir():
                has_md = (report_path / "complete_report.md").is_file()
                has_html = (report_path / "complete_report.html").is_file()
                formats = (["md"] if has_md else []) + (["html"] if has_html or has_md else [])
            else:
                formats = ["md", "html"] if report_path.is_file() else []
            if formats:
                data["report"] = {"formats": formats}
        return data

    def report(self, run: Run, fmt: str) -> tuple[str, str, str]:
        if fmt not in ("md", "html"):
            raise RunNotFound("unsupported report format")
        if run.report_path is None:
            raise RunNotFound("report not ready")
        path = run.report_path

        def read(target: Path) -> str:
            try:
                return target.read_text(encoding="utf-8")
            except OSError:
                raise RunNotFound("report not found") from None

        if path.is_dir():
            target = path / f"complete_report.{fmt}"
            if target.is_file():
                media = "text/html; charset=utf-8" if fmt == "html" else "text/markdown; charset=utf-8"
                return read(target), media, target.name
            if fmt == "html":
                md = path / "complete_report.md"
                if md.is_file():
                    return (
                        reports.render_markdown_html(run.title, read(md)),
                        "text/html; charset=utf-8",
                        f"{run.id}.html",
                    )
            raise RunNotFound("report not found")
        if fmt == "html":
            return reports.render_markdown_html(run.title, read(path)), "text/html; charset=utf-8", f"{run.id}.html"
        return read(path), "text/markdown; charset=utf-8", f"{run.id}.md"

    def incomplete(self) -> list[dict[str, Any]]:
        from web.history import get_incomplete_history

        return get_incomplete_history()
