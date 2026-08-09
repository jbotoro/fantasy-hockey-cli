"""Live draft companion commands."""

from __future__ import annotations

from dataclasses import replace

import typer
from rich.console import Console
from rich.table import Table

from fantasy_hockey.cli.formatters.draft import (
    display_draft_board,
    display_recommendations,
    display_scarcity,
    display_team_state,
    display_tiers,
)
from fantasy_hockey.core.context import LeagueContext, RosterSlot
from fantasy_hockey.core.draft import (
    DraftBoardError,
    DraftBoardService,
    DraftPick,
    DraftScarcityAnalyzer,
    DraftSession,
    DraftStrategyEngine,
    DraftValueEngine,
)
from fantasy_hockey.core.identity import normalize_positions, normalize_team_abbreviation
from fantasy_hockey.services.draft_projection_service import DraftProjectionService
from fantasy_hockey.services.draft_source_registry import DraftSource, DraftSourceRegistry
from fantasy_hockey.services.draft_session_store import DraftSessionStore

app = typer.Typer(help="Live draft companion commands")
sources_app = typer.Typer(help="Draft projection source commands")
app.add_typer(sources_app, name="sources")
console = Console()


@app.command("init")
def init_draft(
    league_key: str = typer.Option(..., "--league", help="Yahoo league key"),
    team_key: str = typer.Option(..., "--team", help="Your Yahoo team key"),
    draft_position: int = typer.Option(1, "--draft-position", min=1),
    num_teams: int = typer.Option(12, "--num-teams", min=2),
    draft_order: str | None = typer.Option(
        None,
        "--draft-order",
        help="Comma-separated team keys/names in round-one order",
    ),
    session_id: str | None = typer.Option(None, "--session-id"),
) -> None:
    """Create a manual snake draft session."""
    order = _build_draft_order(
        draft_order=draft_order,
        team_key=team_key,
        draft_position=draft_position,
        num_teams=num_teams,
    )
    context = LeagueContext(
        league_key=league_key,
        team_key=team_key,
        num_teams=num_teams,
        draft_type="snake",
        settings_source="manual",
    )
    session = DraftSession(
        session_id=session_id or DraftSession(context, order, team_key).session_id,
        league_context=context,
        draft_order=order,
        user_team_key=team_key,
    )

    path = DraftSessionStore().save(session)
    console.print(f"[bold green]Draft session created:[/bold green] {session.session_id}")
    console.print(f"[dim]Saved to {path}[/dim]")


@app.command("pick")
def add_pick(
    player_name: str = typer.Argument(..., help="Drafted player name"),
    team: str | None = typer.Option(None, "--team", help="Team key/name making the pick"),
    player_key: str = typer.Option("", "--player-key", help="Yahoo player key if known"),
    positions: str = typer.Option("", "--positions", help="Comma-separated eligible positions"),
    nhl_team: str = typer.Option("", "--nhl-team", help="NHL team abbreviation"),
    session_id: str | None = typer.Option(None, "--session-id"),
) -> None:
    """Manually add a completed draft pick."""
    store = DraftSessionStore()
    session = store.load(session_id) if session_id else store.latest()
    board = DraftBoardService()

    team_key = team or board.next_team_key(session)
    pick_number = session.current_pick
    pick = DraftPick(
        pick_number=pick_number,
        round=board.round_for_pick(session, pick_number),
        round_pick=board.round_pick_for_pick(session, pick_number),
        team_key=team_key,
        team_name=team_key,
        player_key=player_key,
        player_name=player_name,
        positions=normalize_positions(positions),
        nhl_team=normalize_team_abbreviation(nhl_team),
        source="manual",
    )

    try:
        board.apply_pick(session, pick)
    except DraftBoardError as exc:
        console.print(f"[bold red]Pick rejected:[/bold red] {exc}")
        raise typer.Exit(1) from exc

    store.save(session)
    console.print(
        f"[bold green]Added pick {pick.pick_number}:[/bold green] "
        f"{pick.player_name} to {pick.team_name}"
    )


@app.command("undo")
def undo_pick(session_id: str | None = typer.Option(None, "--session-id")) -> None:
    """Undo the most recent pick."""
    store = DraftSessionStore()
    session = store.load(session_id) if session_id else store.latest()
    board = DraftBoardService()

    try:
        removed = board.undo_last_pick(session)
    except DraftBoardError as exc:
        console.print(f"[bold red]Undo failed:[/bold red] {exc}")
        raise typer.Exit(1) from exc

    store.save(session)
    console.print(f"[bold yellow]Removed pick {removed.pick_number}:[/bold yellow] {removed.player_name}")


@app.command("board")
def show_board(session_id: str | None = typer.Option(None, "--session-id")) -> None:
    """Show the current draft board."""
    store = DraftSessionStore()
    session = store.load(session_id) if session_id else store.latest()
    display_draft_board(console, session)


@app.command("recommend")
def recommend(
    projections: str = typer.Option(..., "--projections", help="Projection CSV path"),
    session_id: str | None = typer.Option(None, "--session-id"),
    top: int = typer.Option(10, "--top", min=1, max=50),
    source_name: str = typer.Option("Projection Source", "--source-name"),
    categories: str | None = typer.Option(
        None,
        "--categories",
        help="Comma-separated category override, e.g. G,A,PPP,SOG,HIT,BLK,W,SV%,GAA",
    ),
    roster_slots: str | None = typer.Option(
        None,
        "--roster-slots",
        help="Comma-separated slots, e.g. C:2,LW:2,RW:2,D:4,G:2,UTIL:1,BN:4",
    ),
) -> None:
    """Recommend draft picks from a projection CSV and current session state."""
    session = _load_session(session_id)
    session.league_context = _context_with_overrides(
        session.league_context,
        categories=categories,
        roster_slots=roster_slots,
    )
    valued = _load_valued_projections(projections, session.league_context, source_name)
    recommendations = DraftStrategyEngine().recommend(session, valued, top_n=top)
    display_recommendations(console, recommendations)


@app.command("team")
def team_state(
    projections: str = typer.Option(..., "--projections", help="Projection CSV path"),
    session_id: str | None = typer.Option(None, "--session-id"),
    source_name: str = typer.Option("Projection Source", "--source-name"),
    categories: str | None = typer.Option(None, "--categories"),
    roster_slots: str | None = typer.Option(None, "--roster-slots"),
) -> None:
    """Show the user's current draft roster shape."""
    session = _load_session(session_id)
    session.league_context = _context_with_overrides(
        session.league_context,
        categories=categories,
        roster_slots=roster_slots,
    )
    valued = _load_valued_projections(projections, session.league_context, source_name)
    state = DraftStrategyEngine().build_team_state(session, valued, session.user_team_key)
    display_team_state(console, state)


@app.command("scarcity")
def scarcity(
    projections: str = typer.Option(..., "--projections", help="Projection CSV path"),
    session_id: str | None = typer.Option(None, "--session-id"),
    source_name: str = typer.Option("Projection Source", "--source-name"),
    categories: str | None = typer.Option(None, "--categories"),
    roster_slots: str | None = typer.Option(None, "--roster-slots"),
) -> None:
    """Show remaining position scarcity."""
    session = _load_session(session_id)
    session.league_context = _context_with_overrides(
        session.league_context,
        categories=categories,
        roster_slots=roster_slots,
    )
    valued = _load_valued_projections(projections, session.league_context, source_name)
    available = DraftBoardService().available_players(session, valued)
    display_scarcity(console, DraftScarcityAnalyzer().snapshots(available))


@app.command("tiers")
def tiers(
    projections: str = typer.Option(..., "--projections", help="Projection CSV path"),
    session_id: str | None = typer.Option(None, "--session-id"),
    source_name: str = typer.Option("Projection Source", "--source-name"),
    categories: str | None = typer.Option(None, "--categories"),
    roster_slots: str | None = typer.Option(None, "--roster-slots"),
) -> None:
    """Show available players grouped by tier."""
    session = _load_session(session_id)
    session.league_context = _context_with_overrides(
        session.league_context,
        categories=categories,
        roster_slots=roster_slots,
    )
    valued = _load_valued_projections(projections, session.league_context, source_name)
    available = DraftBoardService().available_players(session, valued)
    display_tiers(console, available)


@sources_app.command("watchlist")
def show_source_watchlist(
    season: str = typer.Option("", "--season", help="Draft season label"),
) -> None:
    """Show or seed the draft source watchlist."""
    registry = DraftSourceRegistry()
    sources = registry.ensure_watchlist(season=season)

    table = Table(title="Draft Source Watchlist", show_header=True)
    table.add_column("Source", style="cyan")
    table.add_column("Type")
    table.add_column("Weight", justify="right")
    table.add_column("Aggregate")
    table.add_column("Notes", style="dim")

    for source in sources:
        table.add_row(
            source.source_name,
            source.source_type,
            f"{source.source_weight:.2f}",
            "yes" if source.is_aggregate else "no",
            source.notes,
        )
    console.print(table)


@sources_app.command("import")
def import_source(
    path: str = typer.Argument(..., help="CSV projection/ranking source path"),
    source_name: str = typer.Option(..., "--source-name"),
    source_type: str = typer.Option("projection", "--source-type"),
    source_weight: float = typer.Option(1.0, "--source-weight"),
    version: str = typer.Option("v1", "--version"),
) -> None:
    """Import and audit a projection/ranking CSV source."""
    registry = DraftSourceRegistry()
    source = DraftSource(
        source_name=source_name,
        source_type=source_type,
        source_weight=source_weight,
        version=version,
    )
    projection_service = DraftProjectionService()
    result = projection_service.import_csv(path, source)

    source.unmatched_player_count = result.unmatched_count
    raw_path = registry.archive_raw_source(source, path)
    normalized_path = projection_service.write_normalized_csv(
        result.projections,
        registry.normalized_path(source),
    )
    manifest_path = registry.save_manifest(source)
    audit_path = registry.write_audit(source, result.audit())

    console.print(f"[bold green]Imported {result.matched_count} rows[/bold green]")
    if result.unmatched_count:
        console.print(f"[yellow]Unmatched rows: {result.unmatched_count}[/yellow]")
    console.print(f"[dim]Raw snapshot: {raw_path}[/dim]")
    console.print(f"[dim]Normalized snapshot: {normalized_path}[/dim]")
    console.print(f"[dim]Manifest: {manifest_path}[/dim]")
    console.print(f"[dim]Audit: {audit_path}[/dim]")


def _build_draft_order(
    *,
    draft_order: str | None,
    team_key: str,
    draft_position: int,
    num_teams: int,
) -> tuple[str, ...]:
    if draft_order:
        order = tuple(item.strip() for item in draft_order.split(",") if item.strip())
        if len(order) != num_teams:
            raise typer.BadParameter("--draft-order count must equal --num-teams")
        return order

    order = [f"team_{idx}" for idx in range(1, num_teams + 1)]
    order[draft_position - 1] = team_key
    return tuple(order)


def _load_session(session_id: str | None) -> DraftSession:
    store = DraftSessionStore()
    return store.load(session_id) if session_id else store.latest()


def _load_valued_projections(
    projection_path: str,
    context: LeagueContext,
    source_name: str,
):
    source = DraftSource(source_name=source_name)
    projections = DraftProjectionService().import_csv(projection_path, source).projections
    return DraftValueEngine().value_players(projections, context)


def _context_with_overrides(
    context: LeagueContext,
    *,
    categories: str | None,
    roster_slots: str | None,
) -> LeagueContext:
    updates = {}
    if categories:
        updates["stat_categories"] = tuple(
            category.strip() for category in categories.split(",") if category.strip()
        )
    if roster_slots:
        updates["roster_slots"] = tuple(_parse_roster_slot(item) for item in roster_slots.split(",") if item.strip())
    return replace(context, **updates) if updates else context


def _parse_roster_slot(raw_slot: str) -> RosterSlot:
    if ":" not in raw_slot:
        raise typer.BadParameter("Roster slots must use POSITION:COUNT format")
    position, count = raw_slot.split(":", 1)
    return RosterSlot(position=position.strip().upper(), count=int(count))
