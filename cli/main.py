import sys
from enum import StrEnum
from typing import Annotated

import typer
from rich.markup import escape

from cli.display import console
from cli.models import AnalystType, AssetType
from cli.prompts import filter_analysts_for_asset_type, parse_analysts
from cli.run import (
    FundDataUnavailable,
    MarketDataUnavailable,
    run_analysis,
    run_brief,
    run_deep,
    run_fund,
    run_market,
    run_pattern,
    run_screen,
)
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.llm_clients.openai_client import SIGNED_IN_PROVIDERS

# prompt_toolkit's win32 output module is importable only on Windows (it asserts
# the platform at import time), so gate on the platform rather than catching the
# failure — that way a genuinely broken prompt_toolkit on Windows still surfaces
# instead of silently disabling the handler below. Off Windows this stays an
# empty tuple, which `except` accepts and never matches (#1138).
if sys.platform == "win32":  # pragma: no cover - platform dependent
    from prompt_toolkit.output.win32 import NoConsoleScreenBufferError

    _NO_CONSOLE_ERRORS: tuple[type[BaseException], ...] = (NoConsoleScreenBufferError,)
else:
    _NO_CONSOLE_ERRORS = ()

app = typer.Typer(
    name="TradingAgents",
    help="TradingAgents CLI: Multi-Agents LLM Financial Trading Framework",
    add_completion=True,  # Enable shell completion
)


@app.callback(invoke_without_command=True)
def analyze(
    ctx: typer.Context,
    checkpoint: bool | None = typer.Option(
        None,
        "--checkpoint/--no-checkpoint",
        help="Enable/disable checkpoint-resume (save state after each node so a "
        "crashed run can resume). Omit to honor TRADINGAGENTS_CHECKPOINT_ENABLED.",
    ),
    clear_checkpoints: bool = typer.Option(
        False,
        "--clear-checkpoints",
        help="Delete all saved checkpoints before running (force fresh start).",
    ),
    ticker: str = typer.Option(None, "--ticker", help="Ticker to analyze, e.g. NVDA or 0700.HK; skips the prompt"),
    date: str = typer.Option(None, "--date", help="Analysis date, YYYY-MM-DD; skips the prompt"),
    analysts: str = typer.Option(
        None, "--analysts", help="Comma-separated analysts, e.g. market,news; skips the prompt"
    ),
    save: bool | None = typer.Option(
        None, "--save/--no-save", help="Save the report under results_dir without asking"
    ),
    show: bool | None = typer.Option(
        None, "--show/--no-show", help="Show the full report at the end without asking"
    ),
    html: bool | None = typer.Option(
        None, "--html/--no-html",
        help="Save the report as one HTML page too, complete_report.html, without asking (default: yes)",
    ),
):
    """Run an analysis. This is what a bare `tradingagents` does.

    Flags answer their questions; with provider, models, depth and language also
    set through TRADINGAGENTS_* variables, the run asks nothing.
    """
    if ctx.invoked_subcommand is not None:
        return
    if clear_checkpoints:
        from tradingagents.graph.checkpointer import clear_all_checkpoints
        n = clear_all_checkpoints(DEFAULT_CONFIG["data_cache_dir"])
        console.print(f"[yellow]Cleared {n} checkpoint(s).[/yellow]")
    try:
        flags = {"ticker": ticker, "date": date, "analysts": analysts, "save": save, "show": show, "html": html}
        run_analysis(checkpoint=checkpoint, flags=flags)
    except _NO_CONSOLE_ERRORS:
        # A terminal with no console buffer cannot host the interactive prompts.
        # Emit one actionable line on stderr instead of a prompt_toolkit
        # traceback; plain text, since rich may not render here either (#1138).
        typer.echo(
            "Error: no Windows console available. The interactive CLI needs a real "
            "console buffer — run it from Windows Terminal, PowerShell, or cmd.exe "
            "rather than a piped or embedded terminal.",
            err=True,
        )
        raise typer.Exit(code=1) from None


@app.command()
def deep(
    code: str = typer.Argument(..., help="A-share code or .HK code, e.g. 600519 or 0700.HK"),
    date: str = typer.Argument(None, help="Trade date, YYYY-MM-DD; defaults to the latest session"),
    debate: int = typer.Option(None, "--debate", help="Debate rounds; defaults to the config"),
    resume: bool = typer.Option(False, "--resume", help="Resume from the latest checkpoint"),
):
    """Run the full multi-analyst deep dive for one instrument."""
    from tradingagents.dataflows.vendors.a_share.market import market_of

    try:
        market = market_of(code)
    except ValueError:
        console.print(f"[red]Unsupported market for {code}: only A-share codes and .HK are served.[/red]")
        raise typer.Exit(code=2) from None
    analysts = (["market", "social", "news", "fundamentals", "policy", "hot_money", "lockup"]
                if market == "CN" else ["market", "social", "news", "fundamentals"])
    run_deep(code=code, date=date, selected_analysts=analysts, debate=debate, resume=resume)


@app.command()
def brief(
    date: str = typer.Option(None, "--date", help="Trade date, YYYY-MM-DD; defaults to today"),
    watchlist: str = typer.Option("watchlist.yaml", "--watchlist", help="Path to the watchlist YAML"),
):
    """Write the daily A-share brief for the watchlist."""
    path = run_brief(trade_date=date, watchlist=watchlist)
    console.print(f"[green]Brief written:[/green] {path}")


@app.command()
def pattern(
    code: str = typer.Argument(..., help="A-share code, e.g. 600519 or 600519.SH"),
    date: str = typer.Option(None, "--date", help="Trade date, YYYY-MM-DD; defaults to today"),
    window: int = typer.Option(60, "--window", help="Trading days to scan"),
):
    """Write the K-line pattern trend report for one A-share."""
    try:
        path = run_pattern(code, trade_date=date, window=window)
    except MarketDataUnavailable as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from None
    console.print(f"[green]Pattern report written:[/green] {path}")


@app.command()
def fund(
    code: str = typer.Argument(..., help="6-digit fund code, e.g. 005698"),
    json_output: bool = typer.Option(False, "--json", help="Also write a JSON sidecar"),
    out: str = typer.Option(None, "--out", help="Output Markdown path"),
):
    """Write a deterministic fund analysis report."""
    try:
        path = run_fund(code, output=out, as_json=json_output)
    except FundDataUnavailable as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from None
    console.print(f"[green]Fund report written:[/green] {path}")


@app.command()
def market(
    date: str = typer.Option(
        None, "--date", help="Trade date, YYYY-MM-DD; defaults to the latest session"
    ),
    fundamentals: bool = typer.Option(
        False, "--fundamentals", help="Add macro, valuation, margin and earnings sections"
    ),
):
    """Write the daily A-share market trend report."""
    try:
        path = run_market(date, fundamentals=fundamentals)
    except MarketDataUnavailable as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from None
    console.print(f"[green]Market report written:[/green] {path}")


@app.command()
def screen(
    rotation: bool = typer.Option(False, "--rotation", help="Industry momentum ranking plus constituent confirmation"),
    top: int = typer.Option(10, "--top", help="Number of top industries to show"),
    confirm: int = typer.Option(5, "--confirm", help="Number of top industries to confirm with constituents"),
    stocks: int = typer.Option(5, "--stocks", help="Number of stocks to show per confirmed industry"),
):
    """Write the deterministic A-share sector-rotation report."""
    if not rotation:
        console.print("[red]Only --rotation is supported.[/red]")
        raise typer.Exit(code=2)
    if top <= 0 or confirm < 0 or confirm > top or stocks <= 0:
        console.print("[red]Invalid arguments: require --top > 0, 0 <= --confirm <= --top, --stocks > 0.[/red]")
        raise typer.Exit(code=2)
    try:
        path = run_screen(top=top, confirm=confirm, stocks=stocks)
    except MarketDataUnavailable as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Rotation report written:[/green] {path}")


# The plans `login` and `logout` take: the providers signed in to, not keyed.
Plan = StrEnum("Plan", {name: name for name in SIGNED_IN_PROVIDERS})


@app.command()
def login(plan: Annotated[Plan, typer.Argument(help="The plan to sign in with")]):
    """Sign in with your ChatGPT Plus or Pro plan, for the chatgpt provider."""
    from tradingagents.llm_clients import chatgpt_auth

    try:
        # One unwrapped line, so the sign-in address can be copied whole.
        email = chatgpt_auth.sign_in(
            say=lambda line: console.print(line, soft_wrap=True, markup=False, highlight=False))
    except chatgpt_auth.ChatGPTAuthError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Signed in to ChatGPT as {escape(email)}.[/green]")


@app.command()
def logout(plan: Annotated[Plan, typer.Argument(help="The plan to sign out of")]):
    """Sign out of your ChatGPT plan: revoke this machine's access and forget it."""
    from tradingagents.llm_clients import chatgpt_auth

    outcome = chatgpt_auth.sign_out()
    if outcome == "revoked":
        console.print("Signed out of ChatGPT.")
    elif outcome == "forgotten":
        console.print("[yellow]Signed out here, but OpenAI could not be reached to revoke the sign-in; "
                      "it stays valid at OpenAI until it expires.[/yellow]")
    else:
        console.print("Not signed in to ChatGPT.")


if __name__ == "__main__":
    app()
