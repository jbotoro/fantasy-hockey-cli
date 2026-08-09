"""Player comparison CLI commands."""

from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.utils.export import export_player_comparison

app = typer.Typer(help="Player comparison commands")
console = Console()

# Categories to compare
SKATER_CATEGORIES = ["G", "A", "PTS", "PPP", "SOG", "HIT", "BLK", "PIM", "+/-"]
GOALIE_CATEGORIES = ["W", "SV%", "GAA", "SHO", "SV"]


@app.command("players")
def compare_players(
    players: str = typer.Argument(..., help="Player names to compare (comma-separated, 2-4 players)"),
    per_game: bool = typer.Option(True, "--per-game/--totals", help="Show per-game stats (default) or season totals"),
    export: str = typer.Option(None, "--export", "-e", help="Export to file (csv or json)"),
    output_file: str = typer.Option(None, "--output", "-o", help="Custom output filename"),
):
    """Compare two or more players side by side."""
    console.print(f"\n[bold cyan]📊 Player Comparison[/bold cyan]\n")

    # Parse player names
    player_names = [name.strip() for name in players.split(",")]

    if len(player_names) < 2:
        console.print("[red]Please provide at least 2 players to compare (comma-separated)[/red]")
        raise typer.Exit(1)

    if len(player_names) > 4:
        console.print("[yellow]Limiting to first 4 players[/yellow]")
        player_names = player_names[:4]

    console.print(f"Comparing: [cyan]{', '.join(player_names)}[/cyan]\n")

    try:
        yahoo_service = YahooDataService()

        if not yahoo_service.is_authenticated():
            console.print("[red]Not authenticated. Run: fantasy-hockey auth login[/red]")
            raise typer.Exit(1)

        # Get roster first (fast)
        console.print("[cyan]Fetching your roster...[/cyan]")
        roster = yahoo_service.get_roster()
        console.print(f"[green]Loaded {len(roster)} roster players[/green]")

        # Try to find players in roster first
        all_players = roster
        missing_players = []
        for name in player_names:
            if not _find_player_by_name(name, roster):
                missing_players.append(name)

        # Only fetch FAs if we're missing players
        if missing_players:
            console.print(f"[cyan]Searching free agents for: {', '.join(missing_players)}...[/cyan]")
            free_agents = yahoo_service.get_free_agents(count=200)  # Limited fetch for speed
            all_players = roster + free_agents
            console.print(f"[green]Loaded {len(free_agents)} free agents[/green]")

        console.print()

        # Find the requested players
        matched_players = []
        for name in player_names:
            player = _find_player_by_name(name, all_players)
            if player:
                matched_players.append(player)
                console.print(f"[green]Found: {player.player_name} ({player.team})[/green]")
            else:
                console.print(f"[red]Not found: {name}[/red]")

        if len(matched_players) < 2:
            console.print("\n[red]Need at least 2 valid players to compare[/red]")
            raise typer.Exit(1)

        console.print()

        # Calculate z-scores for context (need enough players for meaningful z-scores)
        z_calc = ZScoreCalculator()
        z_scores = {}
        if len(all_players) >= 20:
            z_scores = z_calc.calculate_z_scores(all_players)
        else:
            console.print("[dim]Note: Z-scores require more players for meaningful comparison[/dim]\n")

        # Determine if comparing goalies or skaters
        is_goalie_comparison = all(
            "G" in p.position and len(p.position) <= 2
            for p in matched_players
        )

        categories = GOALIE_CATEGORIES if is_goalie_comparison else SKATER_CATEGORIES

        # Build comparison table
        table = Table(
            title="Player Comparison" + (" (Per Game)" if per_game else " (Season Totals)"),
            show_header=True,
            box=box.ROUNDED,
            border_style="cyan"
        )

        # Add columns
        table.add_column("Stat", style="bold white", width=10)
        for player in matched_players:
            table.add_column(
                f"{player.player_name}\n({player.team})",
                style="cyan",
                width=14,
                justify="right"
            )

        # Add basic info rows
        table.add_row("Position", *[p.position for p in matched_players])
        table.add_row("GP", *[str(p.games_played) for p in matched_players])
        table.add_row("", *["" for _ in matched_players])  # Spacer

        # Build stats dictionary for export
        stats_for_export = {}

        # Add stat rows
        for cat in categories:
            values = []
            z_values = []

            for player in matched_players:
                stat_value = _get_stat_value(player, cat, per_game)
                z_value = _get_z_score(player, cat, z_scores)

                values.append(stat_value)
                z_values.append(z_value)

                # Store for export
                if player.player_name not in stats_for_export:
                    stats_for_export[player.player_name] = {}
                stats_for_export[player.player_name][cat] = stat_value
                stats_for_export[player.player_name][f"{cat}_zscore"] = z_value

            # Format values with highlighting for best
            formatted = _format_with_highlight(values, cat)
            table.add_row(cat, *formatted)

        # Add z-score summary only if we have z-scores for these players
        overall_z = [0.0] * len(matched_players)
        has_z_scores = z_scores and any(
            player.player_id in z_scores and z_scores[player.player_id]
            for player in matched_players
        )
        if has_z_scores:
            table.add_row("", *["" for _ in matched_players])  # Spacer
            table.add_row("[bold]Z-Scores[/bold]", *["" for _ in matched_players])

            for cat in categories:
                z_values = []
                for player in matched_players:
                    z_value = _get_z_score(player, cat, z_scores)
                    z_values.append(z_value)

                formatted_z = _format_z_scores(z_values)
                table.add_row(f"  {cat}", *formatted_z)

            # Calculate overall z-score
            for i, player in enumerate(matched_players):
                total_z = sum(
                    _get_z_score(player, cat, z_scores) or 0
                    for cat in categories
                )
                overall_z[i] = total_z
                stats_for_export[player.player_name]["overall_zscore"] = round(total_z, 2)

            table.add_row("", *["" for _ in matched_players])
            formatted_overall = _format_z_scores(overall_z)
            table.add_row("[bold]TOTAL Z[/bold]", *formatted_overall)

        console.print(table)

        # Summary panel
        best_idx = overall_z.index(max(overall_z))
        best_player = matched_players[best_idx]

        summary_lines = []
        summary_lines.append(f"[green]Best Overall:[/green] {best_player.player_name} (Z-Score: {overall_z[best_idx]:.2f})")

        # Find category leaders
        for cat in categories[:5]:  # Top 5 categories
            cat_values = [_get_stat_value(p, cat, per_game) for p in matched_players]
            # Handle rate stats where lower is better
            if cat == "GAA":
                best_cat_idx = cat_values.index(min(v for v in cat_values if v > 0) if any(v > 0 for v in cat_values) else cat_values[0])
            else:
                best_cat_idx = cat_values.index(max(cat_values))
            leader = matched_players[best_cat_idx]
            summary_lines.append(f"  {cat} leader: {leader.player_name}")

        console.print()
        console.print(Panel(
            "\n".join(summary_lines),
            title="Summary",
            border_style="green"
        ))

        # Export if requested
        if export:
            try:
                export_path = export_player_comparison(
                    players=matched_players,
                    stats=stats_for_export,
                    format=export,
                    output_path=output_file
                )
                console.print(f"\n[green]Exported to: {export_path}[/green]")
            except Exception as e:
                console.print(f"\n[red]Export failed: {e}[/red]")

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


def _find_player_by_name(name: str, players: List[PlayerStats]) -> Optional[PlayerStats]:
    """Find a player by name (case-insensitive, partial match)."""
    name_lower = name.lower()

    # Try exact match first
    for player in players:
        if player.player_name.lower() == name_lower:
            return player

    # Try partial match
    for player in players:
        if name_lower in player.player_name.lower():
            return player

    return None


def _get_stat_value(player: PlayerStats, category: str, per_game: bool) -> float:
    """Get stat value for a category."""
    stat_map = {
        "G": player.goals,
        "A": player.assists,
        "PTS": player.points,
        "PPP": player.ppp,
        "PPG": player.ppg,
        "PPA": player.ppa,
        "SOG": player.shots,
        "HIT": player.hits,
        "BLK": player.blocks,
        "PIM": player.pim,
        "+/-": player.plus_minus,
        "W": player.wins,
        "SV%": player.save_percentage or 0,
        "GAA": player.gaa or 0,
        "SHO": player.shutouts,
        "SV": player.saves,
    }

    value = stat_map.get(category, 0)

    # Per-game calculation for counting stats
    if per_game and category not in ["SV%", "GAA", "+/-"] and player.games_played > 0:
        value = value / player.games_played

    return value


def _get_z_score(player: PlayerStats, category: str, z_scores: dict) -> Optional[float]:
    """Get z-score for a player in a category."""
    player_z = z_scores.get(player.player_id, {})

    # Map category names to z-score keys
    cat_map = {
        "G": "goals",
        "A": "assists",
        "PTS": "points",
        "PPP": "ppp",
        "PPG": "ppg",
        "PPA": "ppa",
        "SOG": "shots",
        "HIT": "hits",
        "BLK": "blocks",
        "PIM": "pim",
        "+/-": "plus_minus",
        "W": "wins",
        "SV%": "save_percentage",
        "GAA": "gaa",
        "SHO": "shutouts",
        "SV": "saves",
    }

    key = cat_map.get(category)
    if key and key in player_z:
        return player_z[key]
    return None


def _format_with_highlight(values: List[float], category: str) -> List[str]:
    """Format values with the best one highlighted."""
    if not values:
        return []

    # For GAA, lower is better
    if category == "GAA":
        valid_values = [v for v in values if v > 0]
        best_val = min(valid_values) if valid_values else values[0]
    else:
        best_val = max(values)

    formatted = []
    for v in values:
        if category in ["SV%"]:
            text = f"{v:.3f}"
        elif category in ["GAA"]:
            text = f"{v:.2f}"
        elif isinstance(v, float) and v < 10:
            text = f"{v:.2f}"
        else:
            text = f"{v:.1f}"

        if v == best_val and best_val != 0:
            text = f"[bold green]{text}[/bold green]"

        formatted.append(text)

    return formatted


def _format_z_scores(z_values: List[Optional[float]]) -> List[str]:
    """Format z-scores with coloring."""
    formatted = []
    valid_z = [z for z in z_values if z is not None]
    best_z = max(valid_z) if valid_z else None

    for z in z_values:
        if z is None:
            formatted.append("-")
        else:
            if z >= 1.5:
                color = "green"
            elif z >= 0.5:
                color = "cyan"
            elif z >= -0.5:
                color = "white"
            else:
                color = "red"

            text = f"{z:+.2f}"
            if z == best_z:
                text = f"[bold {color}]{text}[/bold {color}]"
            else:
                text = f"[{color}]{text}[/{color}]"

            formatted.append(text)

    return formatted


if __name__ == "__main__":
    app()
