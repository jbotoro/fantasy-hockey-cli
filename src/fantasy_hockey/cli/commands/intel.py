"""League Intelligence commands (spec §5).

`intel profiles` — manager tendency cards with evidence counts.
`intel norms` — league category distributions (+ self-calibration if team given).
(`intel sync` arrives with issue I.5 once Yahoo API access is restored.)
"""

from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box

from fantasy_hockey.core.intel.adjustment_composer import (
    AdjustmentComposer,
    intel_enabled,
    sigma_blend_weight,
)
from fantasy_hockey.core.intel.norms import (
    compute_league_norms,
    compute_self_calibration,
)
from fantasy_hockey.core.intel.profile_analyzer import ManagerProfileAnalyzer
from fantasy_hockey.db.connection import get_db_session
from fantasy_hockey.services.projection_snapshot_service import current_season
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

app = typer.Typer(help="League Intelligence: profiles, norms, adjustments")
console = Console()


@app.command("profiles")
def show_profiles(
    manager: Optional[str] = typer.Option(
        None, "--manager", help="Filter by manager display name (substring)"
    ),
):
    """Show Manager Profiles derived from observed league behavior."""
    with get_db_session() as session:
        profiles = ManagerProfileAnalyzer().compute(
            session, current_season=current_season()
        )

    if not profiles:
        console.print(
            "[yellow]No observations yet — run `intel sync --backfill` once "
            "Yahoo API access is available.[/yellow]"
        )
        raise typer.Exit(0)

    shown = 0
    for profile in sorted(
        profiles.values(), key=lambda p: -p.streaming_adds_per_week
    ):
        if manager and manager.lower() not in profile.display_name.lower():
            continue
        shown += 1

        lines = [
            f"[bold]Streaming:[/bold] {profile.streaming_adds_per_week:.1f} adds/week "
            f"({profile.n_adds} adds over {profile.n_weeks_observed} weeks)",
        ]
        if profile.n_faab_bids:
            lines.append(
                f"[bold]FAAB:[/bold] avg bid {profile.avg_faab_bid:.0f} "
                f"({profile.n_faab_bids} bids)"
            )
        if profile.category_build:
            strong = sorted(
                profile.category_build.items(), key=lambda kv: -kv[1]
            )[:3]
            weak = sorted(profile.category_build.items(), key=lambda kv: kv[1])[:2]
            lines.append(
                "[bold]Wins:[/bold] "
                + ", ".join(f"{c} {rate:.0%}" for c, rate in strong)
                + "   [bold]Bleeds:[/bold] "
                + ", ".join(f"{c} {rate:.0%}" for c, rate in weak)
            )
        if profile.trade_count:
            lines.append(
                f"[bold]Trades:[/bold] {profile.trade_count} "
                f"(partners: {len(profile.trade_partners)})"
            )
        lines.append(
            f"[dim]Seasons observed: {', '.join(profile.seasons)}[/dim]"
        )

        console.print(Panel(
            "\n".join(lines),
            title=f"👤 {profile.display_name}",
            border_style="cyan",
        ))

    if manager and shown == 0:
        console.print(f"[yellow]No manager matching '{manager}'[/yellow]")


@app.command("norms")
def show_norms(
    team_key: Optional[str] = typer.Option(
        None, "--team-key", help="Your team key — adds self-calibration section"
    ),
):
    """Show league category norms (what a winning week looks like HERE)."""
    with get_db_session() as session:
        norms = compute_league_norms(session)
        calibration = (
            compute_self_calibration(session, team_key=team_key)
            if team_key else {}
        )

    if not norms:
        console.print(
            "[yellow]No observations yet — run `intel sync --backfill` once "
            "Yahoo API access is available.[/yellow]"
        )
        raise typer.Exit(0)

    table = Table(title="📐 League Norms (weekly team totals)", box=box.ROUNDED)
    table.add_column("Cat", style="magenta")
    table.add_column("N", justify="right", style="dim")
    table.add_column("Mean", justify="right")
    table.add_column("σ", justify="right")
    table.add_column("p25/p50/p75", justify="right")
    table.add_column("Winning median", justify="right", style="green")

    for category in sorted(norms):
        norm = norms[category]
        table.add_row(
            category,
            str(norm.n_team_weeks),
            f"{norm.mean:.1f}",
            f"{norm.std:.1f}",
            f"{norm.p25:.0f}/{norm.p50:.0f}/{norm.p75:.0f}",
            f"{norm.winning_value_median:.1f}",
        )
    console.print(table)

    if calibration:
        cal_table = Table(
            title="🎯 Self-calibration (model bias vs actuals)", box=box.ROUNDED
        )
        cal_table.add_column("Cat", style="magenta")
        cal_table.add_column("Bias", justify="right")
        cal_table.add_column("N weeks", justify="right", style="dim")
        cal_table.add_column("Status")

        for category in sorted(calibration):
            entry = calibration[category]
            status = (
                "[green]active[/green]" if entry.active
                else "[dim]gathering (below gate)[/dim]"
            )
            cal_table.add_row(
                category, f"{entry.bias_pct:+.1%}", str(entry.n_weeks), status
            )
        console.print(cal_table)


@app.command("adjustments")
def show_adjustments(
    team_key: Optional[str] = typer.Option(
        None, "--team-key", help="Your team key — enables calibration adjustments"
    ),
    opponent: Optional[str] = typer.Option(
        None, "--opponent", help="Opponent manager guid — enables opponent shading"
    ),
):
    """Show the active Intel Adjustment set with evidence sentences."""
    if not intel_enabled():
        console.print(
            "[yellow]Intel adjustments are OFF (INTEL_ADJUSTMENTS=off) — "
            "running vanilla Phase-H behavior.[/yellow]"
        )
        raise typer.Exit(0)

    with get_db_session() as session:
        adjustments = AdjustmentComposer().compose(
            session,
            current_season=current_season(),
            team_key=team_key,
            opponent_guid=opponent,
        )

    if not adjustments:
        console.print(
            "[dim]No active adjustments — either no observations yet, or "
            "nothing has passed its N-gate. The model runs pure Phase-H "
            "behavior until evidence accumulates.[/dim]"
        )
        raise typer.Exit(0)

    table = Table(title="🧠 Intel adjustments active", box=box.ROUNDED)
    table.add_column("Type", style="cyan")
    table.add_column("Target", style="magenta")
    table.add_column("Value", justify="right")
    table.add_column("N", justify="right", style="dim")
    table.add_column("Evidence", style="white", max_width=60)

    for adj in adjustments:
        if adj.type == "sigma":
            value = f"σ={adj.value:.1f} (w={sigma_blend_weight(adj.n):.0%})"
        elif adj.type == "calibration":
            value = f"{adj.value:+.0%}"
        else:
            value = f"{adj.value:+.0f} band"
        table.add_row(adj.type, adj.target, value, str(adj.n), adj.evidence_sentence)

    console.print(table)
