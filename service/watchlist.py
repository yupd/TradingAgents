"""Read and write the brief watchlist shared with the CLI."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import yaml

from tradingagents.dataflows.vendors.a_share.symbols import parse_ashare

_HEADER = (
    "# Daily brief watchlist. Codes stay strings; quote them if your editor rewrites them.\n"
)
_LOCK = threading.Lock()


def watchlist_path() -> Path:
    return Path(os.getenv("TRADINGAGENTS_WATCHLIST", "watchlist.yaml"))


def load_watchlist(path: Path | None = None) -> list[dict[str, str]]:
    """Read stock entries leniently so a stale file never breaks the page."""
    target = Path(path) if path is not None else watchlist_path()
    if not target.exists():
        return []
    data = yaml.load(target.read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}
    stocks = data.get("stocks") or []
    items: list[dict[str, str]] = []
    for entry in stocks:
        if isinstance(entry, dict):
            code = str(entry.get("code") or "").strip()
            notes = str(entry.get("notes") or "").strip()
        else:
            code = str(entry).strip()
            notes = ""
        if code:
            items.append({"code": code, "notes": notes})
    return items


def save_watchlist(stocks: list[dict[str, str]], path: Path | None = None) -> list[dict[str, str]]:
    """Validate, dedupe and atomically replace the watchlist file."""
    target = Path(path) if path is not None else watchlist_path()
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in stocks:
        raw = str(entry.get("code") or "").strip()
        symbol = parse_ashare(raw)
        if symbol.code in seen:
            continue
        seen.add(symbol.code)
        cleaned.append({"code": symbol.code, "notes": str(entry.get("notes") or "").strip()})

    payload = _HEADER + yaml.safe_dump(
        {"stocks": cleaned}, allow_unicode=True, sort_keys=False
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with _LOCK:
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, target)
    return cleaned
