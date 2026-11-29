"""Render a sector-rotation report as one Markdown document."""

from __future__ import annotations


def _num(value, pattern: str = "{:.2f}") -> str:
    return "—" if value is None else pattern.format(value)


def _pct(value) -> str:
    return "—" if value is None else f"{value * 100:+.2f}%"


def _ratio(value) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def _spct(value) -> str:
    """Stock returns arrive from Eastmoney already in percent units."""
    return "—" if value is None else f"{value:+.2f}%"


def _money(value) -> str:
    return "—" if value is None else f"{value / 1e8:.2f}"


def _metric_row(rank: int, metric) -> str:
    return (f"| {rank} | {metric.name}（{metric.code}） | {_pct(metric.ret_5)} | "
            f"{_pct(metric.ret_20)} | {_pct(metric.ret_60)} | {_pct(metric.rs_20)} | "
            f"{'多头' if metric.trend_ok else '空头'} | {_num(metric.vol_ratio)} | "
            f"{_num(metric.score, '{:.3f}')} |")


def _ranking_table(rows, start_rank: int) -> list[str]:
    lines = ["| 排名 | 行业 | 5日 | 20日 | 60日 | 20日超额 | 均线 | 量能 | 得分 |",
             "|---|---|---|---|---|---|---|---|---|"]
    lines += [_metric_row(start_rank + index, metric) for index, metric in enumerate(rows)]
    return lines


def _stock_table(stocks) -> list[str]:
    lines = ["| 代码 | 名称 | 当日 | 60日 | 量比 | 换手 | PE | PB | 市值(亿) | 权重 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for stock in stocks:
        lines.append(
            f"| {stock.code} | {stock.name} | {_spct(stock.change_pct)} | {_spct(stock.ret_60)} | "
            f"{_num(stock.volume_ratio)} | {_num(stock.turnover)} | {_num(stock.pe)} | "
            f"{_num(stock.pb)} | {_money(stock.market_cap)} | {_num(stock.weight)} |")
    return lines


def render_screen(report) -> str:
    lines = [
        f"# A 股行业动量轮动 {report.trade_date}",
        "",
        f"数据截止：{report.trade_date} 15:00；生成时刻：{report.generated_at}；"
        f"纳入排名：{report.industry_count} 个申万一级行业。",
        f"数据来源：{'、'.join(report.sources)}（第三方聚合口径，非官方）。",
        "",
        "## 行业动量排名",
        "",
        "得分 = 20 日收益 40% + 5 日收益 20% + 60 日收益 20% + 量能 10% + 均线结构 10%，"
        "各指标先转为横截面百分位。",
        "",
        f"### 前 {len(report.ranking.top)} 名",
        "",
        *_ranking_table(report.ranking.top, 1),
        "",
        "### 后 5 名",
        "",
        *_ranking_table(report.ranking.bottom,
                        len(report.ranking.ranked) - len(report.ranking.bottom) + 1),
        "",
        "## 强势行业成分股确认",
        "",
        "> 成分股为申万最新权重名单 + 当日快照，不是历史时点成分股，存在前视偏差。",
        "",
    ]
    if not report.confirmations:
        lines += ["（成分股批量行情不可用，已跳过成分股确认。）", ""]
    for index, confirmation in enumerate(report.confirmations, start=1):
        lines += [
            f"### {index}. {confirmation.name}（{confirmation.code}）",
            "",
            f"广度：当日上涨 {_ratio(confirmation.up_ratio)}；"
            f"60 日正收益 {_ratio(confirmation.strong_ratio)}；"
            f"有效样本 {confirmation.sample} 只。",
            "",
        ]
        if confirmation.ranked:
            lines += _stock_table(confirmation.stocks)
        else:
            lines += ["样本不足（少于 3 只），未排序。"]
            if confirmation.stocks:
                lines += [""] + _stock_table(confirmation.stocks)
        lines.append("")
    lines += ["## 数据缺口", ""]
    lines += [f"- {gap}" for gap in report.gaps] if report.gaps else ["- 无"]
    lines += [
        "",
        "## 说明",
        "",
        "本报告仅用于研究，不构成投资建议。动量排名不是未来收益预测或买卖信号；"
        "成分股为最新权重名单，存在前视偏差。",
        "",
    ]
    return "\n".join(lines)
