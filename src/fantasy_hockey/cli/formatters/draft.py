"""Rich formatters for draft commands."""

from rich.console import Console
from rich.table import Table

from fantasy_hockey.core.draft.models import (
    DraftPlayerProjection,
    DraftRecommendation,
    DraftSession,
    DraftTeamState,
)
from fantasy_hockey.core.draft.scarcity import ScarcitySnapshot


def display_draft_board(console: Console, session: DraftSession) -> None:
    """Display current draft picks."""
    table = Table(title=f"Draft Board: {session.session_id}", show_header=True)
    table.add_column("Pick", justify="right", style="cyan")
    table.add_column("Round", justify="right")
    table.add_column("Team")
    table.add_column("Player", style="green")
    table.add_column("Pos")
    table.add_column("NHL")
    table.add_column("Source")

    for pick in session.picks:
        table.add_row(
            str(pick.pick_number),
            str(pick.round),
            pick.team_name or pick.team_key,
            pick.player_name,
            ",".join(pick.positions),
            pick.nhl_team,
            pick.source,
        )

    console.print(table)
    console.print(
        f"[dim]Next pick: {session.current_pick} | "
        f"Round: {session.current_round} | "
        f"Mode: {session.source_mode}[/dim]"
    )


def display_recommendations(
    console: Console,
    recommendations: list[DraftRecommendation],
) -> None:
    """Display draft recommendations."""
    table = Table(title="Draft Recommendations", show_header=True)
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Player", style="green")
    table.add_column("Pos")
    table.add_column("NHL")
    table.add_column("Score", justify="right")
    table.add_column("Base", justify="right")
    table.add_column("VOR", justify="right")
    table.add_column("Why", style="dim")

    for rec in recommendations:
        table.add_row(
            str(rec.rank),
            rec.player_name,
            ",".join(rec.positions),
            rec.nhl_team,
            f"{rec.draft_score:.2f}",
            f"{rec.base_value:.2f}",
            f"{rec.replacement_value:.2f}",
            "; ".join(rec.why[:2]),
        )

    console.print(table)

    warned = [rec for rec in recommendations if rec.warnings]
    for rec in warned[:5]:
        console.print(f"[yellow]{rec.player_name}:[/yellow] {'; '.join(rec.warnings)}")


def display_team_state(console: Console, state: DraftTeamState) -> None:
    """Display a team's draft state."""
    table = Table(title=f"Draft Team State: {state.team_name or state.team_key}", show_header=True)
    table.add_column("Position")
    table.add_column("Filled", justify="right")
    table.add_column("Open", justify="right")
    table.add_column("Exposure", justify="right")

    positions = sorted(set(state.filled_slots) | set(state.open_slots) | set(state.position_exposure))
    for position in positions:
        table.add_row(
            position,
            str(state.filled_slots.get(position, 0)),
            str(state.open_slots.get(position, 0)),
            str(state.position_exposure.get(position, 0)),
        )

    console.print(table)


def display_scarcity(console: Console, snapshots: dict[str, ScarcitySnapshot]) -> None:
    """Display remaining position scarcity."""
    table = Table(title="Position Scarcity", show_header=True)
    table.add_column("Position")
    table.add_column("Remaining", justify="right")
    table.add_column("Tiers", style="dim")

    for position, snapshot in sorted(snapshots.items()):
        tiers = ", ".join(
            f"T{tier}:{count}" for tier, count in sorted(snapshot.tier_counts.items())
        )
        table.add_row(position, str(snapshot.remaining), tiers)

    console.print(table)


def display_tiers(console: Console, available: list[DraftPlayerProjection]) -> None:
    """Display available players grouped by tier."""
    table = Table(title="Available Tiers", show_header=True)
    table.add_column("Tier", justify="right")
    table.add_column("Player")
    table.add_column("Pos")
    table.add_column("VOR", justify="right")

    tiered = sorted(
        (player for player in available if player.tier is not None),
        key=lambda player: (player.tier or 999, -player.replacement_value),
    )
    for player in tiered[:60]:
        table.add_row(
            str(player.tier),
            player.player_name,
            ",".join(player.eligible_positions),
            f"{player.replacement_value:.2f}",
        )

    console.print(table)
