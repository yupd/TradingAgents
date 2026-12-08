"""Report discovery, safe lookup and Markdown-to-HTML rendering."""

from __future__ import annotations

import html
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt

from tradingagents.default_config import DEFAULT_CONFIG

_CACHE_TTL = 2.0
_cache: tuple[float, tuple[Path, Path], list[dict[str, Any]]] | None = None


class ReportNotFound(Exception):
    """Raised when a report key is unknown or its file is missing."""


def reports_dir() -> Path:
    return Path("reports")


def results_dir() -> Path:
    return Path(DEFAULT_CONFIG["results_dir"])


def invalidate() -> None:
    global _cache
    _cache = None


def _iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(
        timespec="seconds"
    )


def _add(
    items: list[dict[str, Any]],
    *,
    kind: str,
    key: str,
    path: Path,
    title: str,
    date: str = "",
    code: str = "",
) -> None:
    if not path.is_file():
        return
    formats = ["md"]
    if kind == "deep" and path.with_suffix(".html").is_file():
        formats.append("html")
    elif kind != "deep":
        formats.append("html")
    items.append(
        {
            "kind": kind,
            "key": key,
            "title": title,
            "date": date,
            "code": code,
            "created_at": _iso(path),
            "formats": formats,
            "_path": path,
            "_mtime": path.stat().st_mtime,
        }
    )


def scan_reports(
    *,
    reports: Path | None = None,
    results: Path | None = None,
) -> list[dict[str, Any]]:
    """Return all known reports, newest first. The result is a short-lived cache."""
    global _cache
    now = time.monotonic()
    report_root = Path(reports) if reports is not None else reports_dir()
    result_root = Path(results) if results is not None else results_dir()
    roots = (report_root, result_root)
    if _cache is not None and now - _cache[0] < _CACHE_TTL and _cache[1] == roots:
        return [dict(item) for item in _cache[2]]

    items: list[dict[str, Any]] = []

    for md in sorted((result_root / "reports").glob("*/complete_report.md")):
        folder = md.parent.name
        ticker, _, stamp = folder.partition("_")
        day = stamp[:8]
        date = f"{day[:4]}-{day[4:6]}-{day[6:8]}" if len(day) == 8 else ""
        _add(
            items,
            kind="deep",
            key=f"deep-web-{folder}",
            path=md,
            title=f"深挖 {ticker} {date}".strip(),
            date=date,
            code=ticker,
        )

    for md in sorted((report_root / "deep").glob("*/*/complete_report.md")):
        date, code = md.parent.name, md.parent.parent.name
        _add(
            items,
            kind="deep",
            key=f"deep-cli-{code}-{date}",
            path=md,
            title=f"深挖 {code} {date}",
            date=date,
            code=code,
        )

    for md in sorted((report_root / "market").glob("*.md")):
        date = md.stem
        _add(items, kind="market", key=f"market-{date}", path=md, title=f"大盘复盘 {date}", date=date)

    for md in sorted((report_root / "brief").glob("*.md")):
        date = md.stem
        _add(items, kind="brief", key=f"brief-{date}", path=md, title=f"每日简报 {date}", date=date)

    for md in sorted((report_root / "pattern").glob("*/*.md")):
        date, code = md.parent.name, md.stem
        _add(
            items,
            kind="pattern",
            key=f"pattern-{date}-{code}",
            path=md,
            title=f"K线形态 {code} {date}",
            date=date,
            code=code,
        )

    for md in sorted((report_root / "screen").glob("*-rotation.md")):
        date = md.stem.removesuffix("-rotation")
        _add(items, kind="screen", key=f"screen-{date}", path=md, title=f"行业筛选 {date}", date=date)

    for md in sorted((report_root / "fund").glob("*.md")):
        code = md.stem
        _add(items, kind="fund", key=f"fund-{code}", path=md, title=f"基金分析 {code}", code=code)

    items.sort(key=lambda item: item["_mtime"], reverse=True)
    _cache = (now, roots, items)
    return [dict(item) for item in items]


def find_report(
    kind: str,
    key: str,
    *,
    reports: Path | None = None,
    results: Path | None = None,
) -> Path:
    for item in scan_reports(reports=reports, results=results):
        if item["kind"] == kind and item["key"] == key:
            return Path(item["_path"])
    raise ReportNotFound(f"unknown report: {kind}/{key}")


def list_reports(
    kind: str | None = None,
    limit: int = 100,
    *,
    reports: Path | None = None,
    results: Path | None = None,
) -> list[dict[str, Any]]:
    items = scan_reports(reports=reports, results=results)
    if kind:
        items = [item for item in items if item["kind"] == kind]
    return [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in items[:limit]
    ]


def _markdown(text: str) -> str:
    return MarkdownIt("commonmark", {"html": False}).enable("table").render(text)


def render_markdown_html(title: str, text: str) -> str:
    safe_title = html.escape(title)
    body = _markdown(text)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{safe_title}</title>
<style>
:root {{ color-scheme: light dark; --paper:#fbfbfa; --ink:#1c2126; --muted:#5d6670; --rule:#e2e5e8; }}
@media (prefers-color-scheme: dark) {{ :root {{ --paper:#131a1f; --ink:#e4e8eb; --muted:#9aa6af; --rule:#263239; }} }}
body {{ margin:0; background:var(--paper); color:var(--ink); font:16px/1.7 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif; }}
main {{ max-width: 900px; margin: 0 auto; padding: 32px 24px 64px; }}
h1,h2,h3 {{ line-height:1.3; margin:1.4em 0 .5em; }}
table {{ border-collapse:collapse; width:100%; margin:1em 0; font-size:14px; }}
th,td {{ border:1px solid var(--rule); padding:6px 8px; text-align:left; }}
th {{ background:color-mix(in srgb, var(--rule) 45%, transparent); }}
code,pre {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }}
pre {{ overflow:auto; padding:12px; border:1px solid var(--rule); border-radius:6px; }}
blockquote {{ margin:1em 0; padding-left:12px; border-left:3px solid var(--rule); color:var(--muted); }}
hr {{ border:0; border-top:1px solid var(--rule); }}
</style>
</head>
<body><main>{body}</main></body>
</html>"""


def get_report(
    kind: str,
    key: str,
    fmt: str = "html",
    *,
    reports: Path | None = None,
    results: Path | None = None,
) -> tuple[str, str, str]:
    """Return (body, media_type, download_name) for one report."""
    path = find_report(kind, key, reports=reports, results=results)
    if fmt == "html":
        deep_html = path.with_suffix(".html")
        if kind == "deep" and deep_html.is_file():
            return deep_html.read_text(encoding="utf-8"), "text/html; charset=utf-8", deep_html.name
        text = path.read_text(encoding="utf-8")
        title = path.parent.name if kind == "deep" else path.stem
        return (
            render_markdown_html(title, text),
            "text/html; charset=utf-8",
            f"{key}.html",
        )
    if fmt == "md":
        return path.read_text(encoding="utf-8"), "text/markdown; charset=utf-8", f"{key}.md"
    raise ValueError(f"unsupported report format: {fmt}")
