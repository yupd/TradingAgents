import threading
import time
from concurrent.futures import ThreadPoolExecutor

import akshare as ak
import pandas as pd

from screen import fetch
from screen.fetch import Constituent, IndustryMeta, IndustrySeries, StockQuote


def test_meta_optional_fields_default_to_none():
    meta = IndustryMeta(code="801010", name="农林牧渔")
    assert meta.members is None
    assert meta.pe_ttm is None
    assert meta.pb is None
    assert meta.dividend is None


def test_series_optional_fields_default_to_none():
    series = IndustrySeries(code="801010", name="农林牧渔", dates=[], closes=[], volumes=[])
    assert series.as_of is None
    assert series.source is None


def test_constituent_optional_fields_default_to_none():
    item = Constituent(code="000505", name="京粮控股")
    assert item.weight is None
    assert item.included_on is None


def test_stock_quote_optional_fields_default_to_none():
    quote = StockQuote(code="000505", name="京粮控股")
    assert quote.change_pct is None
    assert quote.ret_60 is None
    assert quote.volume_ratio is None
    assert quote.turnover is None
    assert quote.pe is None
    assert quote.pb is None
    assert quote.market_cap is None


def test_fetch_industry_meta_maps_and_strips_suffix(monkeypatch):
    frame = pd.DataFrame({
        "行业代码": ["801010.SI", "801030.SI"],
        "行业名称": ["农林牧渔", "基础化工"],
        "成份个数": [104, 413],
        "TTM(滚动)市盈率": [32.84, 17.59],
        "市净率": [1.80, 1.90],
        "静态股息率": [2.31, 1.90],
    })
    monkeypatch.setattr(ak, "index_first_info_sw", lambda: frame)
    metas = fetch.fetch_industry_meta()
    assert [meta.code for meta in metas] == ["801010", "801030"]
    assert metas[0].name == "农林牧渔"
    assert metas[0].members == 104
    assert metas[0].pe_ttm == 32.84
    assert metas[0].pb == 1.80
    assert metas[0].dividend == 2.31


def test_fetch_industry_meta_failure_returns_empty(monkeypatch):
    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(ak, "index_first_info_sw", boom)
    assert fetch.fetch_industry_meta() == []


def test_fetch_industry_history_parses_dates_and_numbers(monkeypatch):
    frame = pd.DataFrame({
        "日期": ["2026-11-26", "2026-11-27"],
        "收盘": [2400.0, 2450.0],
        "成交量": [100.0, 120.0],
    })
    seen = {}

    def fake(symbol, period):
        seen.update(symbol=symbol, period=period)
        return frame

    monkeypatch.setattr(ak, "index_hist_sw", fake)
    series = fetch.fetch_industry_history("801010", name="农林牧渔")
    assert seen == {"symbol": "801010", "period": "day"}
    assert series.dates == ["2026-11-26", "2026-11-27"]
    assert series.closes == [2400.0, 2450.0]
    assert series.volumes == [100.0, 120.0]
    assert series.as_of == "2026-11-27"
    assert series.source == "申万宏源"


def test_fetch_industry_history_failure_returns_none(monkeypatch):
    def boom(symbol, period):
        raise RuntimeError("down")

    monkeypatch.setattr(ak, "index_hist_sw", boom)
    assert fetch.fetch_industry_history("801010", name="农林牧渔") is None


def test_fetch_constituents_maps_fields(monkeypatch):
    frame = pd.DataFrame({
        "证券代码": ["000505", "000592"],
        "证券名称": ["京粮控股", "平潭发展"],
        "最新权重": [0.2759, 1.7156],
        "计入日期": ["2021-12-13", "2021-12-13"],
    })
    monkeypatch.setattr(ak, "index_component_sw", lambda symbol: frame)
    items = fetch.fetch_constituents("801010")
    assert [item.code for item in items] == ["000505", "000592"]
    assert items[0].name == "京粮控股"
    assert items[0].weight == 0.2759
    assert items[0].included_on == "2021-12-13"


def test_fetch_constituent_quotes_maps_eastmoney_fields(monkeypatch):
    rows = [{"f12": "000505", "f14": "京粮控股", "f3": 2.5, "f24": 12.0,
             "f10": 1.4, "f8": 3.2, "f9": 25.0, "f23": 1.8, "f20": 5000000000.0}]
    monkeypatch.setattr(fetch, "_quote_batch", lambda codes: rows)
    quote = fetch.fetch_constituent_quotes(["000505"])["000505"]
    assert quote.name == "京粮控股"
    assert quote.change_pct == 2.5
    assert quote.ret_60 == 12.0
    assert quote.volume_ratio == 1.4
    assert quote.turnover == 3.2
    assert quote.pe == 25.0
    assert quote.pb == 1.8
    assert quote.market_cap == 5000000000.0


def test_fetch_constituent_quotes_missing_fields_become_none(monkeypatch):
    rows = [{"f12": "000505", "f14": "京粮控股"}]
    monkeypatch.setattr(fetch, "_quote_batch", lambda codes: rows)
    quote = fetch.fetch_constituent_quotes(["000505"])["000505"]
    assert quote.change_pct is None
    assert quote.ret_60 is None


def test_fetch_constituent_quotes_batches(monkeypatch):
    batches = []

    def batch(codes):
        batches.append(list(codes))
        return [{"f12": code, "f14": "甲"} for code in codes]

    monkeypatch.setattr(fetch, "_quote_batch", batch)
    codes = [f"{i:06d}" for i in range(301)]
    quotes = fetch.fetch_constituent_quotes(codes)
    assert [len(batch_codes) for batch_codes in batches] == [300, 1]
    assert len(quotes) == 301


def test_fetch_constituent_quotes_failure_returns_empty(monkeypatch):
    def boom(codes):
        raise RuntimeError("down")

    monkeypatch.setattr(fetch, "_quote_batch", boom)
    assert fetch.fetch_constituent_quotes(["000505"]) == {}


def test_secid_maps_exchanges():
    assert fetch._secid("600519") == "1.600519"
    assert fetch._secid("000001") == "0.000001"
    assert fetch._secid("920992") == "0.920992"
    assert fetch._secid("900901") == "1.900901"
    assert fetch._secid("430047") == "0.430047"


def test_fetch_histories_caps_concurrency_at_four(monkeypatch):
    active = 0
    peak = 0
    lock = threading.Lock()

    def fake(code, name=""):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return IndustrySeries(code=code, name=name or code, dates=["2026-11-27"],
                              closes=[1.0], volumes=[1.0])

    monkeypatch.setattr(fetch, "fetch_industry_history", fake)
    out = fetch.fetch_histories([str(i) for i in range(8)])
    assert len(out) == 8
    assert peak <= 4


def test_shared_executor_caps_concurrency_across_stages(monkeypatch):
    active = 0
    peak = 0
    lock = threading.Lock()

    def slow_history(code, name=""):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.2)
        with lock:
            active -= 1
        return IndustrySeries(code=code, name=name or code, dates=["2026-11-27"],
                              closes=[1.0], volumes=[1.0])

    monkeypatch.setattr(fetch, "fetch_industry_history", slow_history)
    monkeypatch.setattr(fetch, "fetch_constituents", lambda code: [Constituent(code, "x")])
    executor = ThreadPoolExecutor(max_workers=4)
    try:
        fetch.fetch_histories(["1", "2", "3", "4"], timeout=0.02, executor=executor)
        fetch.fetch_constituent_map(["a", "b", "c", "d"], timeout=0.02, executor=executor)
    finally:
        executor.shutdown(wait=True)
    assert peak <= 4


def test_fetch_constituent_map_isolates_failure(monkeypatch):
    def fake(code):
        if code == "bad":
            return []
        return [Constituent(code="000505", name="京粮控股")]

    monkeypatch.setattr(fetch, "fetch_constituents", fake)
    out = fetch.fetch_constituent_map(["good", "bad"])
    assert "good" in out
    assert "bad" not in out


def test_fetch_histories_isolates_timeout_and_failure(monkeypatch):
    def fake(code, name=""):
        if code == "slow":
            time.sleep(0.3)
        if code == "fail":
            return None
        return IndustrySeries(code=code, name=name or code, dates=["2026-11-27"],
                              closes=[1.0], volumes=[1.0])

    monkeypatch.setattr(fetch, "fetch_industry_history", fake)
    out = fetch.fetch_histories(["fast", "slow", "fail"], timeout=0.05)
    assert "fast" in out
    assert "slow" not in out
    assert "fail" not in out
