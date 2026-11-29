"""Collect Shenwan industry data and constituent quotes; a failed source is recorded, not fatal."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass

import akshare as ak

from tradingagents.dataflows.vendors.a_share import http

logger = logging.getLogger(__name__)

FUTURE_TIMEOUT = 8.0
WORKERS = 4
SHENWAN_SOURCE = "申万宏源"

QUOTE_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"
QUOTE_BATCH = 300
QUOTE_TIMEOUT = 8
QUOTE_FIELDS = "f3,f8,f9,f10,f12,f14,f20,f23,f24"


@dataclass
class IndustryMeta:
    code: str
    name: str
    members: int | None = None
    pe_ttm: float | None = None
    pb: float | None = None
    dividend: float | None = None


@dataclass
class IndustrySeries:
    code: str
    name: str
    dates: list[str]
    closes: list[float]
    volumes: list[float]
    as_of: str | None = None
    source: str | None = None


@dataclass
class Constituent:
    code: str
    name: str
    weight: float | None = None
    included_on: str | None = None


@dataclass
class StockQuote:
    code: str
    name: str
    change_pct: float | None = None
    ret_60: float | None = None
    volume_ratio: float | None = None
    turnover: float | None = None
    pe: float | None = None
    pb: float | None = None
    market_cap: float | None = None


def _num(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _stock_code(value) -> str:
    code = _text(value)
    return code.zfill(6) if code.isdigit() else code


def fetch_industry_meta() -> list[IndustryMeta]:
    try:
        frame = ak.index_first_info_sw()
    except Exception as exc:  # noqa: BLE001 - a source failure must not abort the report
        logger.warning("index_first_info_sw failed: %s", exc)
        return []
    if frame is None or frame.empty:
        return []
    metas = []
    for _, row in frame.iterrows():
        code = _text(row.get("行业代码")).split(".")[0]
        name = _text(row.get("行业名称"))
        if not code or not name:
            continue
        metas.append(IndustryMeta(
            code=code,
            name=name,
            members=_int(row.get("成份个数")),
            pe_ttm=_num(row.get("TTM(滚动)市盈率")),
            pb=_num(row.get("市净率")),
            dividend=_num(row.get("静态股息率")),
        ))
    return metas


def fetch_industry_history(code: str, name: str = "") -> IndustrySeries | None:
    try:
        frame = ak.index_hist_sw(symbol=code, period="day")
    except Exception as exc:  # noqa: BLE001 - a source failure must not abort the report
        logger.warning("index_hist_sw(%s) failed: %s", code, exc)
        return None
    if frame is None or frame.empty:
        return None
    if not {"日期", "收盘", "成交量"} <= set(frame.columns):
        return None
    dates: list[str] = []
    closes: list[float] = []
    volumes: list[float] = []
    for _, row in frame.iterrows():
        close = _num(row.get("收盘"))
        volume = _num(row.get("成交量"))
        if close is None or volume is None:
            continue
        dates.append(_text(row.get("日期"))[:10])
        closes.append(close)
        volumes.append(volume)
    if not dates:
        return None
    return IndustrySeries(code=code, name=name or code, dates=dates, closes=closes,
                          volumes=volumes, as_of=dates[-1], source=SHENWAN_SOURCE)


def fetch_constituents(code: str) -> list[Constituent]:
    try:
        frame = ak.index_component_sw(symbol=code)
    except Exception as exc:  # noqa: BLE001 - a source failure must not abort the report
        logger.warning("index_component_sw(%s) failed: %s", code, exc)
        return []
    if frame is None or frame.empty:
        return []
    items = []
    for _, row in frame.iterrows():
        stock = _stock_code(row.get("证券代码"))
        if not stock:
            continue
        items.append(Constituent(
            code=stock,
            name=_text(row.get("证券名称")),
            weight=_num(row.get("最新权重")),
            included_on=_text(row.get("计入日期")) or None,
        ))
    return items


def _secid(code: str) -> str:
    if code.startswith(("4", "8")) or code.startswith("920"):
        return f"0.{code}"
    if code.startswith(("5", "6", "9")):
        return f"1.{code}"
    return f"0.{code}"


def _quote_batch(codes: list[str]) -> list[dict]:
    params = {
        "fltt": "2",
        "invt": "2",
        "fields": QUOTE_FIELDS,
        "secids": ",".join(_secid(code) for code in codes),
    }
    response = http.em_get(QUOTE_URL, params, timeout=QUOTE_TIMEOUT, retries=1)
    data = (response.json() or {}).get("data") or {}
    return data.get("diff") or []


def _quotes_from_rows(rows: list[dict]) -> dict[str, StockQuote]:
    quotes: dict[str, StockQuote] = {}
    for row in rows:
        code = _stock_code(row.get("f12"))
        if not code:
            continue
        quotes[code] = StockQuote(
            code=code,
            name=_text(row.get("f14")),
            change_pct=_num(row.get("f3")),
            ret_60=_num(row.get("f24")),
            volume_ratio=_num(row.get("f10")),
            turnover=_num(row.get("f8")),
            pe=_num(row.get("f9")),
            pb=_num(row.get("f23")),
            market_cap=_num(row.get("f20")),
        )
    return quotes


def fetch_constituent_quotes(codes) -> dict[str, StockQuote]:
    """Batch-quote only the constituents we need; one failed batch skips confirmation."""
    unique = list(dict.fromkeys(codes))
    if not unique:
        return {}
    quotes: dict[str, StockQuote] = {}
    for start in range(0, len(unique), QUOTE_BATCH):
        try:
            rows = _quote_batch(unique[start:start + QUOTE_BATCH])
        except Exception as exc:  # noqa: BLE001 - a source failure must not abort the report
            logger.warning("constituent quote batch failed: %s", exc)
            return {}
        quotes.update(_quotes_from_rows(rows))
    return quotes


def _fetch_many(codes, fetch_one, timeout: float, executor=None) -> dict:
    """Fetch in waves of WORKERS; a timed-out or failed code is absent from the result."""
    result = {}
    if not codes:
        return result
    pool = executor or ThreadPoolExecutor(max_workers=WORKERS)
    try:
        for start in range(0, len(codes), WORKERS):
            wave = list(codes[start:start + WORKERS])
            futures = {pool.submit(fetch_one, code): code for code in wave}
            done, _ = wait(futures, timeout=timeout)
            for future in done:
                code = futures[future]
                try:
                    value = future.result()
                except Exception as exc:  # noqa: BLE001 - one code's failure is isolated
                    logger.warning("screen fetch for %s failed: %s", code, exc)
                    continue
                if value:
                    result[code] = value
    finally:
        if executor is None:
            pool.shutdown(wait=False, cancel_futures=True)
    return result


def fetch_histories(codes, timeout: float = FUTURE_TIMEOUT, executor=None) -> dict[str, IndustrySeries]:
    return _fetch_many(codes, fetch_industry_history, timeout, executor=executor)


def fetch_constituent_map(codes, timeout: float = FUTURE_TIMEOUT, executor=None) -> dict[str, list[Constituent]]:
    return _fetch_many(codes, fetch_constituents, timeout, executor=executor)
