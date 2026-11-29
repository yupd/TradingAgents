"""Pure rules: industry metrics, cross-sectional ranking and constituent confirmation."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

LOOKBACK_DAYS = 60
MIN_BARS = LOOKBACK_DAYS + 1

# Fixed weights from design.md D4; changing them changes the ranking's meaning.
WEIGHTS = {
    "ret_20": 0.40,
    "ret_5": 0.20,
    "ret_60": 0.20,
    "vol_ratio": 0.10,
    "trend_ok": 0.10,
}

# Fixed weights from design.md D5 for ranking stocks inside one industry.
STOCK_WEIGHTS = {
    "ret_60": 0.60,
    "change_pct": 0.40,
}

EXCLUDED_PREFIXES = ("N", "C")
EXCLUDED_CONTAINS = ("ST", "退")


@dataclass
class IndustryMetric:
    code: str
    name: str
    ret_5: float | None = None
    ret_20: float | None = None
    ret_60: float | None = None
    ma20: float | None = None
    ma60: float | None = None
    trend_ok: bool = False
    vol_ratio: float | None = None
    rs_20: float | None = None
    score: float | None = None
    as_of: str | None = None
    source: str | None = None


@dataclass
class Ranking:
    ranked: list[IndustryMetric] = field(default_factory=list)
    top: list[IndustryMetric] = field(default_factory=list)
    bottom: list[IndustryMetric] = field(default_factory=list)
    dropped: int = 0


@dataclass
class ConfirmedStock:
    code: str
    name: str
    change_pct: float
    ret_60: float
    volume_ratio: float | None = None
    turnover: float | None = None
    pe: float | None = None
    pb: float | None = None
    market_cap: float | None = None
    weight: float | None = None
    score: float | None = None


@dataclass
class IndustryConfirmation:
    code: str
    name: str
    up_ratio: float | None
    strong_ratio: float | None
    stocks: list[ConfirmedStock] = field(default_factory=list)
    ranked: bool = False
    sample: int = 0


@dataclass
class ScreenReport:
    trade_date: str
    generated_at: str
    industry_count: int
    ranking: Ranking
    confirmations: list[IndustryConfirmation] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def resolve_trade_date(series) -> str | None:
    dates = [item.as_of or (item.dates[-1] if item.dates else None) for item in series]
    present = [value for value in dates if value]
    return max(present) if present else None


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def compute_metric(series, trade_date: str) -> IndustryMetric:
    pairs = [(date, close, volume)
             for date, close, volume in zip(series.dates, series.closes, series.volumes)
             if date <= trade_date]
    metric = IndustryMetric(code=series.code, name=series.name,
                            as_of=pairs[-1][0] if pairs else None,
                            source=series.source)
    if len(pairs) < MIN_BARS:
        return metric
    closes = [pair[1] for pair in pairs]
    volumes = [pair[2] for pair in pairs]
    last = closes[-1]

    def ret(days: int) -> float | None:
        base = closes[-1 - days]
        return last / base - 1 if base else None

    metric.ret_5 = ret(5)
    metric.ret_20 = ret(20)
    metric.ret_60 = ret(60)
    metric.ma20 = _mean(closes[-20:])
    metric.ma60 = _mean(closes[-60:])
    metric.trend_ok = last > metric.ma20 > metric.ma60
    base_volume = _mean(volumes[-25:-5])
    metric.vol_ratio = _mean(volumes[-5:]) / base_volume if base_volume else None
    return metric


def percentile(values: list[float | None]) -> list[float | None]:
    present = [value for value in values if value is not None]
    count = len(present)
    if not count:
        return [None for _ in values]
    return [None if value is None else sum(1 for item in present if item <= value) / count
            for value in values]


def rank_industries(metrics: list[IndustryMetric], top_n: int = 10, bottom_n: int = 5) -> Ranking:
    required = ("ret_5", "ret_20", "ret_60", "vol_ratio")
    candidates = [metric for metric in metrics
                  if all(getattr(metric, name) is not None for name in required)]
    if candidates:
        median = statistics.median(metric.ret_20 for metric in candidates)
        for metric in metrics:
            if metric.ret_20 is not None:
                metric.rs_20 = metric.ret_20 - median
        columns = {name: [getattr(metric, name) for metric in candidates] for name in WEIGHTS
                   if name != "trend_ok"}
        columns["trend_ok"] = [1.0 if metric.trend_ok else 0.0 for metric in candidates]
        ranked_columns = {name: percentile(values) for name, values in columns.items()}
        for index, metric in enumerate(candidates):
            metric.score = sum(WEIGHTS[name] * ranked_columns[name][index] for name in WEIGHTS)
        ranked = sorted(candidates, key=lambda metric: (-metric.score, -metric.ret_20, metric.name))
    else:
        ranked = []
    return Ranking(ranked=ranked, top=ranked[:top_n],
                   bottom=ranked[-bottom_n:] if bottom_n else [], dropped=len(metrics) - len(candidates))


def _excluded(name: str) -> bool:
    upper = (name or "").upper()
    return upper.startswith(EXCLUDED_PREFIXES) or any(marker in upper for marker in EXCLUDED_CONTAINS)


def industry_breadth(constituents, spot: dict) -> tuple[float | None, float | None, list[ConfirmedStock]]:
    stocks = []
    for item in constituents:
        quote = spot.get(item.code)
        if quote is None or _excluded(quote.name):
            continue
        if quote.ret_60 is None or quote.change_pct is None:
            continue
        stocks.append(ConfirmedStock(
            code=quote.code, name=quote.name, change_pct=quote.change_pct, ret_60=quote.ret_60,
            volume_ratio=quote.volume_ratio, turnover=quote.turnover, pe=quote.pe,
            pb=quote.pb, market_cap=quote.market_cap, weight=item.weight,
        ))
    if not stocks:
        return None, None, []
    up_ratio = sum(1 for stock in stocks if stock.change_pct > 0) / len(stocks)
    strong_ratio = sum(1 for stock in stocks if stock.ret_60 > 0) / len(stocks)
    return up_ratio, strong_ratio, stocks


def rank_constituents(stocks: list[ConfirmedStock], top: int = 5) -> tuple[list[ConfirmedStock], bool]:
    if len(stocks) < 3:
        return stocks[:top], False
    ret_60 = percentile([stock.ret_60 for stock in stocks])
    change = percentile([stock.change_pct for stock in stocks])
    for stock, p60, pct in zip(stocks, ret_60, change):
        stock.score = STOCK_WEIGHTS["ret_60"] * p60 + STOCK_WEIGHTS["change_pct"] * pct
    ordered = sorted(stocks, key=lambda stock: (-stock.score, -stock.ret_60, stock.code))
    return ordered[:top], True
