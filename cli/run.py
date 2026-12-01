"""Running one analysis from the CLI: build the graph, stream it into the live view, save the report."""

import json
import os
import re
import sys
import time
import webbrowser
from dataclasses import asdict
from functools import wraps
from pathlib import Path

import typer
from rich.live import Live

from cli.display import (
    ANALYST_ORDER,
    AnalystWallTimeTracker,
    classify_message_type,
    console,
    create_layout,
    display_complete_report,
    message_buffer,
    update_analyst_statuses,
    update_display,
    update_research_team_status,
)
from cli.selections import depth_from_env, get_user_selections, unattended_gaps
from cli.stats_handler import StatsCallbackHandler
from tradingagents.agents.rating import is_review, run_rating
from tradingagents.dataflows.symbols import safe_ticker_component
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.graph.analyst_execution import (
    build_analyst_execution_plan,
)
from tradingagents.graph.trading_graph import TradingAgentsGraph


class MarketDataUnavailable(RuntimeError):
    """Every market source came back empty, so there is nothing to report."""


class FundDataUnavailable(RuntimeError):
    """Every fund source came back empty, so there is nothing to report."""


def _run_directory(config: dict, ticker: str, trade_date: str) -> Path:
    """Where this run writes, with the ticker validated as a path component.

    Every other path that interpolates a ticker checks it first; a value of
    ".." here would place the run outside the results directory.
    """
    return Path(config["results_dir"]) / safe_ticker_component(ticker) / trade_date


def _announce_checkpoint_state(graph, ticker: str, trade_date: str) -> None:
    """Say whether this run resumed a saved one, where the user can see it.

    The graph logs this, but nothing in the CLI configures logging and the live
    view owns the screen, so a resume was invisible.
    """
    if getattr(graph, "_resuming", False):
        message_buffer.add_message(
            "System", f"Resuming the saved run for {ticker} on {trade_date}"
        )
    else:
        message_buffer.add_message("System", f"Starting fresh for {ticker} on {trade_date}")


def _build_run_config(selections: dict, checkpoint: bool | None) -> dict:
    """Assemble the run config from interactive selections, honoring env precedence.

    Round counts and checkpoint follow "explicit env/flag wins": an env-applied
    value on DEFAULT_CONFIG is preserved unless the user overrode it on the CLI.
    """
    config = DEFAULT_CONFIG.copy()
    # Research depth sets both round counts, but an explicit env override
    # (TRADINGAGENTS_MAX_DEBATE_ROUNDS / _MAX_RISK_ROUNDS) wins over the
    # interactive selection — leave the env-applied value in place (#977).
    rounds = (("TRADINGAGENTS_MAX_DEBATE_ROUNDS", "max_debate_rounds"),
              ("TRADINGAGENTS_MAX_RISK_ROUNDS", "max_risk_discuss_rounds"))
    depth_was_asked = not depth_from_env()
    for env_var, key in rounds:
        if not os.environ.get(env_var):
            config[key] = selections["research_depth"]
        elif depth_was_asked:
            # The depth question appeared (it is skipped only when both are
            # set), so say which half of the answer the environment overrode.
            console.print(
                f"[green]✓ {key} from environment:[/green] {config[key]} "
                f"(set by {env_var}, so the research depth you chose does not apply to it)"
            )
    config["quick_think_llm"] = selections["quick_think_llm"]
    config["deep_think_llm"] = selections["deep_think_llm"]
    config["backend_url"] = selections["backend_url"]
    config["llm_provider"] = selections["llm_provider"].lower()
    # Provider-specific thinking configuration. Only the main provider's is
    # asked; a tier on another provider keeps its configured value (#1440).
    for key in ("google_thinking_level", "openai_reasoning_effort", "anthropic_effort"):
        if selections.get(key) is not None:
            config[key] = selections[key]
    config["output_language"] = selections.get("output_language", "English")
    # --checkpoint/--no-checkpoint overrides only when explicitly given; omitting
    # the flag preserves TRADINGAGENTS_CHECKPOINT_ENABLED / the default (#976).
    if checkpoint is not None:
        config["checkpoint_enabled"] = checkpoint
    return config


def run_analysis(checkpoint: bool | None = None, flags=None):
    flags = flags or {}
    # With no terminal nothing can answer a prompt: name every question still
    # open before any model is called, rather than stopping at the first one.
    if not (sys.stdin and sys.stdin.isatty()):
        gaps = unattended_gaps(flags)
        if gaps:
            console.print("[red]No terminal to answer the setup questions. Set:[/red]")
            for gap in gaps:
                console.print(f"  {gap}")
            raise typer.Exit(code=1)

    selections = get_user_selections(flags)

    config = _build_run_config(selections, checkpoint)
    from tradingagents.dataflows.vendors.a_share.market import apply_default_market_config

    config = apply_default_market_config(selections["ticker"], config)

    stats_handler = StatsCallbackHandler()

    # Normalize analyst selection to predefined order (selection is a 'set', order is fixed)
    selected_set = {analyst.value for analyst in selections["analysts"]}
    selected_analyst_keys = [a for a in ANALYST_ORDER if a in selected_set]
    analyst_execution_plan = build_analyst_execution_plan(selected_analyst_keys)
    analyst_wall_time_tracker = AnalystWallTimeTracker(analyst_execution_plan)

    graph = TradingAgentsGraph(
        selected_analyst_keys,
        config=config,
        debug=True,
        callbacks=[stats_handler],
    )

    message_buffer.init_for_analysis(selected_analyst_keys)

    # Track start time for elapsed display
    start_time = time.time()

    results_dir = _run_directory(config, selections["ticker"], selections["analysis_date"])
    results_dir.mkdir(parents=True, exist_ok=True)
    report_dir = results_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    log_file = results_dir / "message_tool.log"
    log_file.touch(exist_ok=True)

    def save_message_decorator(obj, func_name):
        func = getattr(obj, func_name)

        @wraps(func)
        def wrapper(*args, **kwargs):
            func(*args, **kwargs)
            timestamp, message_type, content = obj.messages[-1]
            content = content.replace("\n", " ")  # Replace newlines with spaces
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(f"{timestamp} [{message_type}] {content}\n")
        return wrapper

    def save_tool_call_decorator(obj, func_name):
        func = getattr(obj, func_name)

        @wraps(func)
        def wrapper(*args, **kwargs):
            func(*args, **kwargs)
            timestamp, tool_name, args = obj.tool_calls[-1]
            args_str = ", ".join(f"{k}={v}" for k, v in args.items())
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(f"{timestamp} [Tool Call] {tool_name}({args_str})\n")
        return wrapper

    def save_report_section_decorator(obj, func_name):
        func = getattr(obj, func_name)

        @wraps(func)
        def wrapper(section_name, content):
            func(section_name, content)
            if section_name in obj.report_sections and obj.report_sections[section_name] is not None:
                content = obj.report_sections[section_name]
                if content:
                    file_name = f"{section_name}.md"
                    text = "\n".join(str(item) for item in content) if isinstance(content, list) else content
                    with open(report_dir / file_name, "w", encoding="utf-8") as f:
                        f.write(text)
        return wrapper

    message_buffer.add_message = save_message_decorator(message_buffer, "add_message")
    message_buffer.add_tool_call = save_tool_call_decorator(message_buffer, "add_tool_call")
    message_buffer.update_report_section = save_report_section_decorator(message_buffer, "update_report_section")

    layout = create_layout()

    # The alternate screen keeps a layout taller than the window from redrawing
    # by scrolling; the final report prints after this block, on the normal screen.
    with Live(layout, refresh_per_second=4, screen=True):
        # Initial display
        update_display(layout, stats_handler=stats_handler, start_time=start_time)

        message_buffer.add_message("System", f"Selected ticker: {selections['ticker']}")
        if selections["asset_type"] != "stock":
            message_buffer.add_message("System", f"Detected asset type: {selections['asset_type']}")
        message_buffer.add_message(
            "System", f"Analysis date: {selections['analysis_date']}"
        )
        message_buffer.add_message(
            "System",
            f"Selected analysts: {', '.join(analyst.value for analyst in selections['analysts'])}",
        )
        update_display(layout, stats_handler=stats_handler, start_time=start_time)

        # The analysts start together.
        for spec in analyst_execution_plan.specs:
            message_buffer.update_agent_status(spec.agent_node, "in_progress")
            analyst_wall_time_tracker.mark_started(spec.key)
        update_display(layout, stats_handler=stats_handler, start_time=start_time)

        spinner_text = (
            f"Analyzing {selections['ticker']} on {selections['analysis_date']}..."
        )
        update_display(layout, spinner_text, stats_handler=stats_handler, start_time=start_time)

        # The same initial state propagate() builds, with the resolved
        # instrument identity.
        init_agent_state = graph.create_run_state(
            selections["ticker"], selections["analysis_date"], selections["asset_type"]
        )
        # Pass callbacks to graph config for tool execution tracking
        # (LLM tracking is handled separately via LLM constructor)
        args = graph.propagator.get_graph_args(callbacks=[stats_handler])

        # Recompile with a checkpointer and inject the thread_id so --checkpoint
        # actually saves and resumes on the CLI path (#1249); a no-op when
        # checkpointing is disabled. Torn down in the finally below.
        checkpoint_tid = graph.begin_checkpoint(
            selections["ticker"], selections["analysis_date"], selections["asset_type"]
        )
        if checkpoint_tid is not None:
            args.setdefault("config", {}).setdefault("configurable", {})["thread_id"] = checkpoint_tid
            _announce_checkpoint_state(graph, selections["ticker"], selections["analysis_date"])

        # Stream the analysis. On resume, feed None so LangGraph continues the
        # interrupted run instead of re-appending the initial state (#1249); the
        # try/finally tears the checkpointer down even if the stream raises.
        trace = []
        try:
            for messages, chunk in graph.stream_run(graph.checkpoint_input(init_agent_state), **args):
                for message in messages:
                    msg_id = getattr(message, "id", None)
                    if msg_id is not None:
                        if msg_id in message_buffer._processed_message_ids:
                            continue
                        message_buffer._processed_message_ids.add(msg_id)

                    msg_type, content = classify_message_type(message)
                    if content and content.strip():
                        message_buffer.add_message(msg_type, content)

                    if hasattr(message, "tool_calls") and message.tool_calls:
                        for tool_call in message.tool_calls:
                            if isinstance(tool_call, dict):
                                message_buffer.add_tool_call(tool_call["name"], tool_call["args"])
                            else:
                                message_buffer.add_tool_call(tool_call.name, tool_call.args)

                if chunk is None:   # a step inside an analyst's graph: messages only
                    update_display(layout, stats_handler=stats_handler, start_time=start_time)
                    continue

                update_analyst_statuses(
                    message_buffer,
                    chunk,
                    wall_time_tracker=analyst_wall_time_tracker,
                )

                # Research Team - Handle Investment Debate State
                if chunk.get("investment_debate_state"):
                    debate_state = chunk["investment_debate_state"]
                    bull_hist = debate_state.get("bull_history", "").strip()
                    bear_hist = debate_state.get("bear_history", "").strip()
                    judge = (chunk.get("investment_plan") or "").strip()

                    # Only update status when there's actual content
                    if bull_hist or bear_hist:
                        update_research_team_status("in_progress")
                    if bull_hist:
                        message_buffer.update_report_section(
                            "investment_plan", f"### Bull Researcher Analysis\n{bull_hist}"
                        )
                    if bear_hist:
                        message_buffer.update_report_section(
                            "investment_plan", f"### Bear Researcher Analysis\n{bear_hist}"
                        )
                    if judge:
                        message_buffer.update_report_section(
                            "investment_plan", f"### Research Manager Decision\n{judge}"
                        )
                        update_research_team_status("completed")
                        message_buffer.update_agent_status("Trader", "in_progress")

                # Trading Team
                if chunk.get("trader_investment_plan"):
                    message_buffer.update_report_section(
                        "trader_investment_plan", chunk["trader_investment_plan"]
                    )
                    if message_buffer.agent_status.get("Trader") != "completed":
                        message_buffer.update_agent_status("Trader", "completed")
                        message_buffer.update_agent_status("Aggressive Analyst", "in_progress")

                # Risk Management Team - Handle Risk Debate State
                if chunk.get("risk_debate_state"):
                    risk_state = chunk["risk_debate_state"]
                    agg_hist = risk_state.get("aggressive_history", "").strip()
                    con_hist = risk_state.get("conservative_history", "").strip()
                    neu_hist = risk_state.get("neutral_history", "").strip()
                    judge = (chunk.get("final_trade_decision") or "").strip()

                    if agg_hist:
                        if message_buffer.agent_status.get("Aggressive Analyst") != "completed":
                            message_buffer.update_agent_status("Aggressive Analyst", "in_progress")
                        message_buffer.update_report_section(
                            "final_trade_decision", f"### Aggressive Analyst Analysis\n{agg_hist}"
                        )
                    if con_hist:
                        if message_buffer.agent_status.get("Conservative Analyst") != "completed":
                            message_buffer.update_agent_status("Conservative Analyst", "in_progress")
                        message_buffer.update_report_section(
                            "final_trade_decision", f"### Conservative Analyst Analysis\n{con_hist}"
                        )
                    if neu_hist:
                        if message_buffer.agent_status.get("Neutral Analyst") != "completed":
                            message_buffer.update_agent_status("Neutral Analyst", "in_progress")
                        message_buffer.update_report_section(
                            "final_trade_decision", f"### Neutral Analyst Analysis\n{neu_hist}"
                        )
                    if judge and message_buffer.agent_status.get("Portfolio Manager") != "completed":
                        message_buffer.update_agent_status("Portfolio Manager", "in_progress")
                        message_buffer.update_report_section(
                            "final_trade_decision", f"### Portfolio Manager Decision\n{judge}"
                        )
                        message_buffer.update_agent_status("Aggressive Analyst", "completed")
                        message_buffer.update_agent_status("Conservative Analyst", "completed")
                        message_buffer.update_agent_status("Neutral Analyst", "completed")
                        message_buffer.update_agent_status("Portfolio Manager", "completed")

                update_display(layout, stats_handler=stats_handler, start_time=start_time)

                trace.append(chunk)

            # Streamed chunks are per-node deltas, not full state. Merge them
            # so every report field populated across the run is present.
            final_state = {}
            for chunk in trace:
                final_state.update(chunk)

            # Clean run: log the decision, then drop this run's checkpoint so a
            # later run starts fresh. A mid-stream failure skips both, keeping
            # the checkpoint for resume.
            graph.record_decision(selections["ticker"], selections["analysis_date"], final_state)
            graph.clear_checkpoint_on_success(
                selections["ticker"], selections["analysis_date"], selections["asset_type"]
            )
        finally:
            # Always restore the plain uncheckpointed graph, even on failure.
            graph.end_checkpoint()

        for agent in message_buffer.agent_status:
            message_buffer.update_agent_status(agent, "completed")

        message_buffer.add_message(
            "System", f"Completed analysis for {selections['analysis_date']}"
        )
        message_buffer.add_message("System", analyst_wall_time_tracker.format_summary())

        for section in message_buffer.report_sections:
            if section in final_state:
                message_buffer.update_report_section(section, final_state[section])

        update_display(layout, stats_handler=stats_handler, start_time=start_time)

    # Post-analysis prompts (outside Live context for clean interaction)
    console.print("\n[bold cyan]Analysis Complete![/bold cyan]\n")

    # A decision nobody can read is not a position. Say so here rather than
    # leaving the run to look like a normal result.
    if is_review(run_rating(final_state)):
        console.print(
            "[yellow]No rating could be read from the final decision, so this run "
            "is recorded for review rather than as a position. Re-run, or read the "
            "decision text below and judge it yourself.[/yellow]\n"
        )
    console.print(f"[dim]{analyst_wall_time_tracker.format_summary()}[/dim]")

    _offer_reports(final_state, graph, selections["ticker"],
                   save=flags.get("save"), show=flags.get("show"), html=flags.get("html"))


def _yes(question: str) -> bool:
    return typer.prompt(question, default="Y").strip().upper() in ("Y", "YES", "")


def _graphical_browser():
    """A browser that opens a page in its own window on this machine, or None.

    Over SSH the page sits on the remote machine, and a terminal browser (lynx,
    w3m, elinks) would take over the terminal, so neither is offered.
    """
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return None
    try:
        browser = webbrowser.get()
    except webbrowser.Error:
        return None
    if type(browser) is webbrowser.GenericBrowser or isinstance(browser, webbrowser.Elinks):
        return None
    return browser


def _open_page(page: Path) -> None:
    """Offer to open the saved page in a browser window, and say where it is if opening fails."""
    browser = _graphical_browser()
    if browser is None or not _yes("Open it in your browser?"):
        return
    try:
        opened = browser.open(page.as_uri())
    except (webbrowser.Error, OSError):
        opened = False
    if not opened:
        console.print(f"  [dim]Could not open a browser; the page is at:[/dim] {page}")


def _offer_reports(final_state, graph, ticker, save=None, show=None, html=None):
    """Save the report tree and show it; ``save``/``show``/``html`` answer the questions when given.

    A saved report includes the HTML page unless ``html`` is False. Someone
    answering the save question at the prompt is also asked about the page and
    offered to open it; a run whose flags answer the save question asks neither.
    """
    asked = save is None
    if asked:
        save = typer.prompt("Save report?", default="Y").strip().upper() in ("Y", "YES", "")
    if save:
        # Under results_dir, not the working directory: in Docker the working
        # directory is inside the container and the report goes with it, while
        # results_dir is the mounted volume the rest of the run already writes to.
        save_path = graph.default_report_path(ticker)
        if asked:   # someone at the prompt may pick another folder
            save_path = Path(typer.prompt(
                "Save path (press Enter for default)", default=str(save_path)
            ).strip())
        if html is None:
            html = _yes("Also save it as an HTML page?") if asked else True
        saved = False
        try:
            report_file = graph.save_reports(final_state, ticker, save_path, html=html)
            saved = True
            console.print(f"\n[green]✓ Report saved to:[/green] {save_path.resolve()}")
            console.print(f"  [dim]Complete report:[/dim] {report_file.name}")
        except Exception as e:
            console.print(f"[red]Error saving report: {e}[/red]")
        if saved and html:
            page = (save_path / "complete_report.html").resolve()
            console.print(f"  [dim]HTML report:[/dim] {page.name}")
            if asked:
                _open_page(page)

    if show is None:
        show = typer.prompt("\nDisplay full report on screen?", default="Y").strip().upper() in ("Y", "YES", "")
    if show:
        display_complete_report(final_state)


def run_brief(trade_date: str | None = None, watchlist: str = "watchlist.yaml"):
    """Collect facts, compute rule flags and write one Markdown brief."""
    from datetime import date
    from pathlib import Path

    from brief.fetch import collect_facts
    from brief.render import render_brief
    from brief.rules import compute_flags
    from brief.summarize import safe_summarize
    from brief.watchlist import load_watchlist
    from tradingagents.default_config import DEFAULT_CONFIG
    from tradingagents.llm_clients import create_tier_client

    day = trade_date or date.today().isoformat()
    items = load_watchlist(Path(watchlist))
    llm = create_tier_client(dict(DEFAULT_CONFIG), "quick").get_llm()
    entries = []
    # shortcut: 串行取数，30 只以内够用；更长的自选池再改成并发（上限 3）。
    for item in items:
        facts = collect_facts(item, day)
        entries.append(safe_summarize(facts, compute_flags(facts), llm))
    return render_brief(day, entries, Path("reports") / "brief")


def run_pattern(code: str, trade_date: str | None = None,
                window: int = 60) -> Path:
    """Write one A-share's K-line pattern trend report."""
    from datetime import date

    from tradingagents.dataflows.symbols import safe_ticker_component
    from tradingagents.dataflows.vendors.a_share.quotes import get_pattern_report
    from tradingagents.dataflows.vendors.a_share.symbols import parse_ashare

    sym = parse_ashare(code)
    filename = safe_ticker_component(sym.display)
    day = date.fromisoformat(trade_date or date.today().isoformat()).isoformat()
    text = get_pattern_report(code, day, window)
    if text.startswith("DATA_UNAVAILABLE"):
        raise MarketDataUnavailable(text)
    path = Path("reports") / "pattern" / day / f"{filename}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run_fund(code: str, output: str | None = None, as_json: bool = False) -> Path:
    """Write one fund's deterministic analysis report."""
    from fund.fetch import fetch_fund
    from fund.render import render_fund
    from fund.rules import compute_metrics, derive_fund
    from fund.summarize import FAILED, FundInterpretation, safe_summarize
    from tradingagents.default_config import DEFAULT_CONFIG
    from tradingagents.llm_clients import create_tier_client

    if not re.fullmatch(r"\d{6}", code or ""):
        raise ValueError("基金代码必须是 6 位数字")
    path = Path(output) if output else Path("reports") / "fund" / f"{code}.md"
    if as_json and path.suffix.lower() == ".json":
        raise ValueError("Markdown 输出不能以 .json 结尾，请换一个路径")
    facts = fetch_fund(code)
    if facts.basic is None and not facts.nav:
        raise FundDataUnavailable("没有可用的基金数据，未生成报告")
    metrics = compute_metrics(facts.nav, facts.holdings, facts.risk)
    derived = derive_fund(facts)
    try:
        llm = create_tier_client(dict(DEFAULT_CONFIG), "quick").get_llm()
        interpretation = safe_summarize(facts, metrics, derived, llm)
    except Exception:
        interpretation = FundInterpretation(FAILED, FAILED)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_fund(facts, metrics, derived=derived, interpretation=interpretation),
        encoding="utf-8",
    )
    if as_json:
        path.with_suffix(".json").write_text(
            json.dumps(
                {
                    "facts": asdict(facts),
                    "metrics": asdict(metrics),
                    "derived": asdict(derived),
                    "interpretation": asdict(interpretation),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return path


def run_market(date: str | None = None, fundamentals: bool = False) -> Path:
    """Collect market-wide facts, summarize them and write one Markdown report."""
    from market.fetch import (
        MarketFacts,
        fetch_indices,
        fetch_industries,
        fetch_news,
        fetch_sentiment,
        fetch_turnover,
    )
    from market.render import render_market
    from market.rules import classify_trend, collect_gaps, compute_flags, resolve_market_window
    from market.summarize import Summary, safe_summarize
    from tradingagents.default_config import DEFAULT_CONFIG
    from tradingagents.llm_clients import create_tier_client

    window = resolve_market_window(date)
    day, calendar_gap = window.day, window.gap
    indices = fetch_indices(day)
    turnover = fetch_turnover(day)
    sentiment = fetch_sentiment(day)
    industries_gap = None
    try:
        industries = fetch_industries(day)
    except Exception as exc:
        industries = None
        industries_gap = f"industries: {type(exc).__name__}: {exc}"
    news_result = fetch_news(day)
    # A historical date yields an empty Industries with a note and no network,
    # so the sentinel alone must not count as data.
    industries_empty = industries is None or not (industries.gainers or industries.losers)
    # A report built from nothing is worse than no report: say every source
    # failed before the LLM or the output directory is touched.
    if (
        all(quote.close is None for quote in indices)
        and turnover.sh is None
        and turnover.sz is None
        and sentiment.limit_up is None
        and sentiment.limit_down is None
        and sentiment.broken is None
        and industries_empty
        and not news_result.items
    ):
        raise MarketDataUnavailable("没有可用的市场数据，未生成报告")
    fundamental_facts = None
    if fundamentals:
        from market.fundamentals import Fundamentals, fetch_fundamentals

        latest = resolve_market_window(None).day
        if day == latest:
            fundamental_facts = fetch_fundamentals(day, True)
        else:
            fundamental_facts = Fundamentals(unavailable="历史模式不可用")
    benchmark = next((quote for quote in indices if quote.code == "sh000300"), None)
    trend = classify_trend(benchmark) if benchmark is not None else None
    flags = compute_flags(indices, sentiment)
    gaps = collect_gaps(
        indices,
        turnover,
        sentiment,
        industries,
        news_result,
        fundamentals=fundamental_facts,
        extra=[gap for gap in (calendar_gap, industries_gap) if gap],
    )
    facts = MarketFacts(
        trade_date=day,
        requested_date=date,
        as_of=day,
        cutoff=window.cutoff,
        indices=indices,
        turnover=turnover,
        sentiment=sentiment,
        industries=industries,
        news=news_result.items,
        trend=trend,
        flags=flags,
        gaps=gaps,
        sources=list(dict.fromkeys(quote.source for quote in indices if quote.source)),
        fundamentals=fundamental_facts,
    )
    try:
        llm = create_tier_client(dict(DEFAULT_CONFIG), "quick").get_llm()
        summary = safe_summarize(facts, llm)
    except Exception:
        summary = Summary("摘要生成失败")
    path = Path("reports") / "market" / f"{day}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_market(facts, summary), encoding="utf-8")
    return path


def run_screen(top: int = 10, confirm: int = 5, stocks: int = 5) -> Path:
    """Rank Shenwan industries by momentum and confirm the leaders' constituents."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime

    from screen.fetch import (
        fetch_constituent_map,
        fetch_constituent_quotes,
        fetch_histories,
        fetch_industry_meta,
    )
    from screen.render import render_screen
    from screen.rules import (
        IndustryConfirmation,
        ScreenReport,
        compute_metric,
        industry_breadth,
        rank_constituents,
        rank_industries,
        resolve_trade_date,
    )

    metas = fetch_industry_meta()
    if not metas:
        raise MarketDataUnavailable("申万一级行业分类不可用，未生成报告")
    names = {meta.code: meta.name for meta in metas}
    executor = ThreadPoolExecutor(max_workers=4)
    quotes = {}
    try:
        histories = fetch_histories([meta.code for meta in metas], executor=executor)
        if not histories:
            raise MarketDataUnavailable("没有可用的申万行业历史数据，未生成报告")
        for code, series in histories.items():
            series.name = names.get(code, series.name)
        trade_date = resolve_trade_date(histories.values())
        if trade_date is None:
            raise MarketDataUnavailable("行业历史没有有效日期，未生成报告")
        metrics = [compute_metric(series, trade_date) for series in histories.values()]
        ranking = rank_industries(metrics, top_n=top, bottom_n=5)
        if not ranking.ranked:
            raise MarketDataUnavailable("没有行业满足 61 根日线的排名条件，未生成报告")

        gaps = []
        for code, name in names.items():
            if code not in histories:
                gaps.append(f"industry: {name}（{code}）历史不可用")
        for series in histories.values():
            if series.as_of and series.as_of < trade_date:
                gaps.append(f"industry: {series.name}（{series.code}）数据滞后至 {series.as_of}")
        if ranking.dropped:
            gaps.append(f"industry: {ranking.dropped} 个行业历史不足，未参与排名")

        confirmations = []
        leaders = ranking.top[:confirm]
        if leaders:
            constituents = fetch_constituent_map([metric.code for metric in leaders],
                                                 executor=executor)
            codes = [item.code for items in constituents.values() for item in items]
            quotes = fetch_constituent_quotes(codes)
            if not quotes:
                gaps.append("quotes: 成分股批量行情不可用，跳过成分股确认")
            else:
                for metric in leaders:
                    items = constituents.get(metric.code)
                    if not items:
                        gaps.append(f"constituents: {metric.name}（{metric.code}）成分股不可用")
                        continue
                    up_ratio, strong_ratio, eligible = industry_breadth(items, quotes)
                    chosen, ranked = rank_constituents(eligible, top=stocks)
                    if not ranked:
                        gaps.append(f"constituents: {metric.name} 有效样本不足 3 只，未排序")
                    confirmations.append(IndustryConfirmation(
                        code=metric.code, name=metric.name, up_ratio=up_ratio,
                        strong_ratio=strong_ratio, stocks=chosen, ranked=ranked,
                        sample=len(eligible),
                    ))
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    report = ScreenReport(
        trade_date=trade_date,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        industry_count=len(ranking.ranked),
        ranking=ranking,
        confirmations=confirmations,
        gaps=gaps,
        sources=["申万宏源"] + (["东方财富"] if quotes else []),
    )
    path = Path("reports") / "screen" / f"{trade_date}-rotation.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_screen(report), encoding="utf-8")
    return path


def run_deep(code: str, date: str | None = None, selected_analysts: list[str] | None = None,
             debate: int | None = None, resume: bool = False) -> int:
    """Run the full graph for one instrument and write its report tree."""
    from datetime import date as _date
    from pathlib import Path

    from tradingagents.dataflows.vendors.a_share.calendar import previous_trade_date
    from tradingagents.dataflows.vendors.a_share.market import apply_market_config, market_of
    from tradingagents.default_config import DEFAULT_CONFIG
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    from tradingagents.reporting import write_report_tree

    market = market_of(code)
    day = date or _date.today().isoformat()
    if market == "CN":
        try:
            day = previous_trade_date(day)
        except Exception:
            # The calendar is unreachable; keep the user's date rather than crash.
            pass
    cfg = apply_market_config(code, DEFAULT_CONFIG)
    cfg = {**cfg, "checkpoint_enabled": True}
    if debate is not None:
        cfg = {**cfg, "max_debate_rounds": debate, "max_risk_discuss_rounds": max(1, debate - 1)}
    analysts = tuple(selected_analysts or ("market", "social", "news", "fundamentals"))
    graph = TradingAgentsGraph(selected_analysts=analysts, config=cfg)
    state, _signal = graph.propagate(code, day)
    out = Path("reports") / "deep" / code.upper().replace(".", "_") / day
    write_report_tree(state, code, out, settings={**graph.run_settings(), "data_as_of": day})
    return 0
