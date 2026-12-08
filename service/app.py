"""HTTP service for the fund-manager stock research integration."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field

from service import reports
from service.runs import (
    RunConflict,
    RunError,
    RunManager,
    RunNotFound,
)
from service.watchlist import load_watchlist, save_watchlist


class RunRequest(BaseModel):
    kind: str
    params: dict[str, Any] = Field(default_factory=dict)


class WatchStock(BaseModel):
    code: str
    notes: str = ""


class WatchlistRequest(BaseModel):
    stocks: list[WatchStock] = Field(default_factory=list)


def create_app(manager: RunManager | None = None) -> FastAPI:
    runs = manager or RunManager()
    app = FastAPI(title="Stock Research Service")

    @app.get("/health")
    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/runs", status_code=202)
    def submit_run(body: RunRequest):
        try:
            run = runs.submit(body.kind, body.params)
        except RunError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return runs.view(run)

    @app.get("/api/runs")
    def list_runs(kind: str | None = None, limit: int = Query(50, ge=1, le=200)):
        return {"runs": [runs.view(run) for run in runs.list(kind)[:limit]]}

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        try:
            return runs.view(runs.get(run_id))
        except RunNotFound:
            raise HTTPException(status_code=404, detail="运行不存在") from None

    @app.post("/api/runs/{run_id}/stop", status_code=202)
    def stop_run(run_id: str):
        try:
            return runs.view(runs.stop(run_id))
        except RunNotFound:
            raise HTTPException(status_code=404, detail="运行不存在") from None
        except RunConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @app.get("/api/runs/{run_id}/report")
    def run_report(
        run_id: str,
        format: Literal["md", "html"] = "html",
        download: bool = False,
    ):
        try:
            run = runs.get(run_id)
            body, media, name = runs.report(run, format)
        except RunNotFound:
            raise HTTPException(status_code=404, detail="报告不存在") from None
        headers = {"Content-Disposition": f'attachment; filename="{name}"'} if download else {}
        return Response(content=body, media_type=media, headers=headers)

    @app.get("/api/reports")
    def list_report_files(
        kind: str | None = None,
        limit: int = Query(100, ge=1, le=200),
    ):
        return {"reports": reports.list_reports(kind, limit)}

    @app.get("/api/reports/{kind}/{key}")
    def get_report_file(
        kind: str,
        key: str,
        format: Literal["md", "html"] = "html",
        download: bool = False,
    ):
        try:
            body, media, name = reports.get_report(kind, key, format)
        except reports.ReportNotFound:
            raise HTTPException(status_code=404, detail="报告不存在") from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        headers = {"Content-Disposition": f'attachment; filename="{name}"'} if download else {}
        return Response(content=body, media_type=media, headers=headers)

    @app.get("/api/incomplete")
    def incomplete():
        return {"tasks": runs.incomplete()}

    @app.get("/api/watchlist")
    def get_watchlist():
        return {"stocks": load_watchlist()}

    @app.put("/api/watchlist")
    def put_watchlist(body: WatchlistRequest):
        try:
            saved = save_watchlist([item.model_dump() for item in body.stocks])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return {"stocks": saved}

    return app


app = create_app()


def main() -> None:
    import os

    import uvicorn

    host = os.getenv("TRADINGAGENTS_SERVICE_HOST", "127.0.0.1")
    port = int(os.getenv("TRADINGAGENTS_SERVICE_PORT", "8600"))
    uvicorn.run("service.app:app", host=host, port=port)


if __name__ == "__main__":
    main()
