"""Serialize fund facts into the plain-text block handed to the model."""

from __future__ import annotations

import re
from dataclasses import dataclass

_NA = "不可用"


def _num(value: float | None, pattern: str = "{:.2f}") -> str:
    return _NA if value is None else pattern.format(value)


def _pct(value: float | None, signed: bool = False) -> str:
    return _num(value, "{:+.2f}%" if signed else "{:.2f}%")


def _basic(facts) -> str:
    basic = facts.basic
    if basic is None:
        return _NA
    return "\n".join(
        [
            f"名称：{basic.name or _NA}",
            f"类型：{basic.fund_type or _NA}",
            f"成立：{basic.inception or _NA}",
            f"基金经理：{basic.manager or _NA}",
            f"基金公司：{basic.company or _NA}",
            f"规模：{basic.scale or _NA}",
            f"业绩比较基准：{basic.benchmark or _NA}",
        ]
    )


def _metrics(facts, metrics) -> str:
    return "\n".join(
        [
            f"数据截止：{facts.as_of or _NA}",
            f"最新净值：{_num(metrics.latest_nav, '{:.4f}')}",
            f"今年以来：{_pct(metrics.ret_ytd, signed=True)}",
            f"成立以来：{_pct(metrics.ret_since, signed=True)}",
            f"最大回撤：{_pct(metrics.max_drawdown)}",
            f"当前回撤：{_pct(metrics.current_drawdown)}",
            f"近1年波动：{_pct(metrics.vol_1y)}",
            f"近1年夏普：{_num(metrics.sharpe_1y)}",
            f"风险标签：{metrics.risk_label or '波动未知'}",
            f"前十大集中度：{_pct(metrics.top10_weight)}",
        ]
    )


def _peer(derived) -> str:
    peer = derived.peer
    if peer is None:
        return _NA
    return (
        f"近1年：{peer.rank}/{peer.total}"
        f"（排名百分位 {peer.top_pct:.1f}%，数值越小越靠前）"
    )


def _holdings(facts, metrics) -> str:
    if not facts.holdings:
        return _NA
    lines = [
        f"- {holding.name}（{holding.code}）：{_pct(holding.weight)}"
        for holding in facts.holdings
    ]
    count = metrics.holding_count if metrics.holding_count is not None else _NA
    lines.append(f"持仓数：{count}")
    return "\n".join(lines)


def _change(change) -> str:
    if not change.available:
        return change.reason or "无法对比"
    lines = []
    groups = (
        ("新进", change.new),
        ("退出", change.exited),
        ("加仓", change.increased),
        ("减仓", change.decreased),
    )
    for title, rows in groups:
        if not rows:
            continue
        items = []
        for row in rows:
            if title == "新进":
                items.append(f"{row.name}（{row.code}）{_pct(row.weight)}")
            elif title == "退出":
                items.append(f"{row.name}（{row.code}）{_pct(row.previous_weight)}")
            else:
                items.append(
                    f"{row.name}（{row.code}）{_pct(row.previous_weight)}"
                    f" -> {_pct(row.weight)}（{row.delta:+.2f}pct）"
                )
        lines.append(f"{title}：" + "；".join(items))
    lines.insert(
        0,
        f"报告期：{change.previous_quarter or _NA} -> {change.current_quarter or _NA}",
    )
    return "\n".join(lines)


def _industries(facts, derived) -> str:
    if not facts.industry_allocation:
        return _NA
    lines = [
        f"- {row.industry}：{_pct(row.weight)}"
        for row in facts.industry_allocation
    ]
    concentration = derived.industry_concentration
    if concentration.industry is not None:
        lines.append(
            f"最大行业：{concentration.industry} {_pct(concentration.weight)}"
            f"（{concentration.label}）"
        )
    return "\n".join(lines)


def _assets(facts) -> str:
    asset = facts.asset_allocation
    if asset is None:
        return _NA
    return "\n".join(
        [
            f"股票：{_pct(asset.stock)}",
            f"现金：{_pct(asset.cash)}",
            f"其他：{_pct(asset.other)}",
        ]
    )


def _profit(facts) -> str:
    if not facts.profit_probability:
        return _NA
    return "\n".join(
        f"- {row.holding_period}：{_pct(row.probability)}"
        f"（平均收益 {_pct(row.average_return, signed=True)}）"
        for row in facts.profit_probability
    )


def _fee_value(tier) -> str:
    if tier.fixed is not None:
        return f"{tier.fixed:.0f} 元"
    return _pct(tier.rate)


def _fee_tiers(tiers) -> str:
    if not tiers:
        return _NA
    return "；".join(
        f"{tier.condition or _NA}：{_fee_value(tier)}" for tier in tiers
    )


def _fees(facts) -> str:
    fees = facts.fees
    if fees is None:
        return _NA
    return "\n".join(
        [
            f"申购：{_fee_tiers(fees.subscription)}",
            f"赎回：{_fee_tiers(fees.redemption)}",
            f"管理费：{_pct(fees.management)}｜托管费：{_pct(fees.custody)}",
        ]
    )


def _gaps(facts) -> str:
    if not facts.gaps:
        return "无"
    return "\n".join(f"- {gap}" for gap in facts.gaps)


_SECTION_PRODUCT = "### 产品解读"
_SECTION_HOLDING = "### 持有期与成本"

_PROMPT = """你是一名基金研究助理。只解释下面给出的事实，不得补充事实之外的信息。

要求：
1. 输出以下两节，标题必须原样使用：
### 产品解读
- 3-5 条，每条以 "- " 开头，说明这是什么产品、持仓与行业结构、风格是否漂移、风险来自哪里。
### 持有期与成本
- 3-5 条，每条以 "- " 开头，说明历史持有期胜率、回撤承受、费率与持有期成本。
2. 所有数字必须来自事实块；数据缺失就写“不可用”，不得估算。
3. 不预测收益，不给出买入/卖出/持有建议，不使用“目标价”。
4. 不得改写确定性结论、风险标签和同类排名。
5. 持仓、行业与资产配置来自季报披露，存在滞后。

{block}
"""


@dataclass
class FundInterpretation:
    product: str
    holding: str
    dropped: int = 0


_NUMBER = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?")
_SENTENCE_END = re.compile(r"(?<=[。！？；\n])")
_CHINESE_NUMERAL = re.compile(r"[一二三四五六七八九十百千万两]+(?:成|倍|%)|翻[倍番]")


@dataclass
class ValidatedText:
    text: str
    dropped: int = 0


def _numbers(text: str) -> set[str]:
    values = set()
    for token in _NUMBER.findall(text):
        cleaned = token.replace(",", "").removeprefix("+")
        try:
            values.add(f"{float(cleaned):.10g}")
        except ValueError:
            continue
    return values


# shortcut: 数字按绝对值匹配，允许回撤正负写法差异；若要严格符号校验，
# 需改用带字段语义的匹配。
def _covered(numbers: set[str], known: set[str]) -> bool:
    return {value.lstrip("-") for value in numbers} <= {
        value.lstrip("-") for value in known
    }


def validate_numbers(text: str, facts_text: str) -> ValidatedText:
    """Drop any sentence that cites a number absent from the facts block."""
    known = _numbers(facts_text)
    kept: list[str] = []
    dropped = 0
    for chunk in _SENTENCE_END.split(text):
        numbers = _numbers(chunk)
        if _CHINESE_NUMERAL.search(chunk) or (
            numbers and not _covered(numbers, known)
        ):
            dropped += 1
            continue
        kept.append(chunk)
    return ValidatedText("".join(kept).strip(), dropped)


_ADVICE_MARKERS = (
    "建议",
    "可以买入",
    "可以卖出",
    "适合买入",
    "适合卖出",
    "逢低",
    "逢高",
    "目标价",
    "止损",
    "止盈",
)
_PREDICTION_MARKERS = ("预计", "预测", "有望", "将会", "未来收益", "翻倍")
_RANK_MARKERS = (
    "排名靠前",
    "排名靠后",
    "同类靠前",
    "同类靠后",
    "领先同类",
    "落后同类",
)
_RISK_WORDS = ("中高波动", "中等波动", "高波动", "低波动")


def filter_advice(text: str) -> str:
    """Drop sentences that turn research into advice or a forecast."""
    markers = _ADVICE_MARKERS + _PREDICTION_MARKERS + _RANK_MARKERS
    kept = []
    for chunk in _SENTENCE_END.split(text):
        if any(marker in chunk for marker in markers):
            continue
        kept.append(chunk)
    return "".join(kept).strip()


def filter_risk_claims(text: str, risk_label: str | None) -> str:
    """Drop sentences that contradict the rule-computed risk label."""
    if not risk_label:
        return text
    kept = []
    for chunk in _SENTENCE_END.split(text):
        matched = next((word for word in _RISK_WORDS if word in chunk), None)
        if matched is not None and matched != risk_label:
            continue
        kept.append(chunk)
    return "".join(kept).strip()


def _split_sections(text: str) -> tuple[str, str]:
    product = holding = ""
    if _SECTION_PRODUCT in text:
        remainder = text.split(_SECTION_PRODUCT, 1)[1]
        if _SECTION_HOLDING in remainder:
            product, holding = remainder.split(_SECTION_HOLDING, 1)
        else:
            product = remainder
    elif _SECTION_HOLDING in text:
        holding = text.split(_SECTION_HOLDING, 1)[1]
    return product.strip(), holding.strip()


def summarize_fund(facts, metrics, derived, llm) -> FundInterpretation:
    """One model call that explains the deterministic facts."""
    block = facts_block(facts, metrics, derived)
    result = llm.invoke(_PROMPT.format(block=block))
    text = result if isinstance(result, str) else result.content
    validated = validate_numbers(text, block)
    filtered = filter_advice(validated.text)
    filtered = filter_risk_claims(filtered, getattr(metrics, "risk_label", None))
    product, holding = _split_sections(filtered)
    return FundInterpretation(
        product=product, holding=holding, dropped=validated.dropped
    )


FAILED = "解读生成失败"


def safe_summarize(facts, metrics, derived, llm) -> FundInterpretation:
    """Degrade to a fixed line when the model fails or a section is empty."""
    try:
        interpretation = summarize_fund(facts, metrics, derived, llm)
    except Exception:
        return FundInterpretation(FAILED, FAILED)
    return FundInterpretation(
        interpretation.product or FAILED,
        interpretation.holding or FAILED,
        interpretation.dropped,
    )


def facts_block(facts, metrics, derived) -> str:
    """The fact block handed to the model; pure and I/O-free."""
    sections = [
        ("产品画像", _basic(facts)),
        ("收益与风险", _metrics(facts, metrics)),
        ("同类排名", _peer(derived)),
        ("持仓", _holdings(facts, metrics)),
        ("季度调仓", _change(derived.holdings_change)),
        ("行业配置", _industries(facts, derived)),
        ("资产配置", _assets(facts)),
        ("持有期盈利概率", _profit(facts)),
        ("费率", _fees(facts)),
        ("数据缺口", _gaps(facts)),
    ]
    lines = [f"# 基金事实 {facts.code}（数据截止 {facts.as_of or _NA}）"]
    lines.extend(f"## {title}\n{body}" for title, body in sections)
    return "\n\n".join(lines)
