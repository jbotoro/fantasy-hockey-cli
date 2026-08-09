"""Lineup optimizer CLI commands."""

import typer
from rich.console import Console
from rich.table import Table
from datetime import date as dt

from fantasy_hockey.core.analyzers.lineup_optimizer import LineupOptimizer
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.core.models import PlayerStats

app = typer.Typer(help="Lineup optimization commands")
console = Console()


@app.command("optimize")
def optimize_lineup(
    date_str: str = typer.Option(None, "--date", help="Date for lineup (YYYY-MM-DD), today if not specified"),
    sample: bool = typer.Option(False, "--sample", is_flag=True, help="Use sample data instead of real Yahoo data"),
):
    """Optimize lineup for maximum value."""
    console.print(f"\n[bold cyan]⚡ Lineup Optimizer[/bold cyan]")

    if date_str:
        console.print(f"Date: {date_str}")
    else:
        date_str = dt.today().strftime("%Y-%m-%d")
        console.print(f"Date: {date_str} (today)")

    console.print()

    try:
        # Try to use real Yahoo data if authenticated
        yahoo_service = YahooDataService()
        # Convert sample to boolean (typer sometimes returns string)
        use_sample = sample if isinstance(sample, bool) else (sample == "True" or sample == "true" or sample == True)
        use_real_data = not use_sample

        if use_real_data and yahoo_service.is_authenticated():
            console.print("[green]✓ Using your Yahoo Fantasy data[/green]\n")

            # Get roster from Yahoo
            roster = yahoo_service.get_roster()
            console.print(f"[dim]Debug: Got {len(roster) if roster else 0} players[/dim]")

            if not roster:
                console.print("[yellow]⚠️  Could not fetch roster, using sample data[/yellow]\n")
                use_real_data = False
            else:
                console.print(f"[green]✓ Loaded {len(roster)} players from your roster[/green]\n")

                # For now, assume all players are playing (we'd need NHL API for real schedule)
                schedule = {player.player_id: True for player in roster}

                # Default roster positions (can get from league settings later)
                positions = {"C": 2, "LW": 2, "RW": 2, "D": 4, "G": 2, "BN": 4}

                optimizer = LineupOptimizer()
                lineup = optimizer.analyze(roster, schedule, positions, league_players=roster)

                # Display lineup
                table = Table(title="Optimized Lineup", show_header=True)
                table.add_column("Position", style="cyan", width=8)
                table.add_column("Player", style="green", width=25)
                table.add_column("Team", style="yellow", width=6)
                table.add_column("Status", style="magenta", width=12)

                for pos in ["C", "LW", "RW", "D", "G"]:
                    if pos in lineup and lineup[pos]:
                        for idx, player in enumerate(lineup[pos]):
                            status = "✓ Playing" if schedule.get(player.player_id) else "✗ No game"
                            pos_display = pos if idx == 0 else ""
                            table.add_row(
                                pos_display,
                                player.player_name[:25],
                                player.team,
                                status
                            )

                # Bench
                if "BN" in lineup and lineup["BN"]:
                    table.add_row("", "", "", "")  # Separator
                    for idx, player in enumerate(lineup["BN"]):
                        status = "✓ Playing" if schedule.get(player.player_id) else "✗ No game"
                        pos_display = "BENCH" if idx == 0 else ""
                        table.add_row(
                            pos_display,
                            player.player_name[:25],
                            player.team,
                            status
                        )

                console.print(table)
                console.print()
                return

        # Fall back to sample data
        if not yahoo_service.is_authenticated():
            console.print("[yellow]⚠️  Not authenticated. Run: fantasy-hockey auth login[/yellow]")
        console.print("[yellow]⚠️  Using sample data[/yellow]\n")

        roster = [
            PlayerStats(1, "Center 1", "TOR", "C", 20, goals=15, assists=20),
            PlayerStats(2, "Center 2", "BOS", "C", 18, goals=10, assists=15),
            PlayerStats(3, "Winger 1", "MTL", "LW", 20, goals=12, assists=18),
            PlayerStats(4, "Winger 2", "OTT", "RW", 15, goals=8, assists=12),
            PlayerStats(5, "Defense 1", "TOR", "D", 20, goals=5, assists=18),
            PlayerStats(6, "Bench Player", "BOS", "C", 12, goals=5, assists=8),
        ]

        schedule = {1: True, 2: False, 3: True, 4: True, 5: True, 6: False}
        positions = {"C": 1, "LW": 1, "RW": 1, "D": 1, "BN": 2}

        optimizer = LineupOptimizer()
        lineup = optimizer.analyze(roster, schedule, positions)

        # Display lineup
        for pos in ["C", "LW", "RW", "D"]:
            if pos in lineup and lineup[pos]:
                console.print(f"[bold green]{pos:4}[/bold green]", end="")
                for player in lineup[pos]:
                    status = "✓ Playing" if schedule.get(player.player_id) else "✗ No game"
                    console.print(f"  {player.player_name:20} ({player.team}) - {status}")

        if "BN" in lineup and lineup["BN"]:
            console.print(f"\n[bold yellow]BENCH[/bold yellow]")
            for player in lineup["BN"]:
                status = "✓ Playing" if schedule.get(player.player_id) else "✗ No game"
                console.print(f"  {player.player_name:20} ({player.team}) - {status}")

        console.print()

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        console.print(f"[dim]{traceback.format_exc()}[/dim]")
        raise typer.Exit(1)


@app.command("weekly")
def weekly_lineup():
    """Show optimal lineups for the entire week."""
    console.print(f"\n[bold cyan]📅 Weekly Lineup Planner[/bold cyan]\n")

    console.print("[yellow]⚠️  Weekly planning not yet fully implemented[/yellow]")
    console.print("This feature will show optimal lineups for each day of the week.\n")


@app.command("suggest")
def suggest_changes():
    """Suggest lineup changes from current to optimal."""
    console.print(f"\n[bold cyan]💡 Lineup Change Suggestions[/bold cyan]\n")

    try:
        console.print("[yellow]⚠️  Using sample data[/yellow]\n")

        changes = [
            {"action": "activate", "player": "Player A", "reason": "playing and higher value"},
            {"action": "bench", "player": "Player B", "reason": "not playing today"},
        ]

        if not changes:
            console.print("[green]✓ Your lineup is already optimal![/green]")
            return

        console.print("[bold]Recommended Changes:[/bold]\n")

        for change in changes:
            action = change["action"]
            player = change["player"]
            reason = change["reason"]

            if action == "activate":
                console.print(f"  [green]▲ ACTIVATE[/green] {player} - {reason}")
            else:
                console.print(f"  [yellow]▼ BENCH[/yellow] {player} - {reason}")

        console.print()

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
