"""Stream pick optimizer CLI commands."""

from datetime import timedelta

import typer
from rich.console import Console
from rich.table import Table

from fantasy_hockey.cli.formatters import display_playoff_banner
from fantasy_hockey.config.settings import settings
from fantasy_hockey.core.analyzers.stream_optimizer import StreamOptimizer
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import logger
from fantasy_hockey.utils.week_calculator import league_week_calculator

app = typer.Typer(help="Stream pick optimizer commands")
console = Console()


@app.command("analyze")
def analyze_stream_picks(
    days: int = typer.Option(None, help="Number of days to look ahead (defaults to rest of current week)"),
    top_n: int = typer.Option(10, help="Number of recommendations to show"),
    category: str = typer.Option(None, help="Prioritize specific category (e.g., 'G', 'A')"),
    sample: bool = typer.Option(False, "--sample", is_flag=True, help="Use sample data instead of real Yahoo data"),
    playoff: bool = typer.Option(False, "--playoff", "-p", help="Playoff mode: win-now optimization"),
):
    """Analyze and recommend best streaming picks."""
    is_playoff = playoff or settings.playoff_mode
    if is_playoff and not settings.playoff_mode:
        settings.playoff_mode = True
    if is_playoff:
        display_playoff_banner(console)
    console.print(f"\n[bold cyan]Stream Pick Analyzer[/bold cyan]")

    # Calculate date range based on league week if days not specified
    if days is None:
        start_date, end_date = league_week_calculator.get_days_remaining_this_week()
        days_remaining = league_week_calculator.days_until_week_end() + 1  # +1 to include today
        console.print(f"Looking ahead: Rest of current week ({days_remaining} days) | Top {top_n} picks\n")
    else:
        from datetime import date
        start_date = date.today()
        end_date = start_date + timedelta(days=days)
        console.print(f"Looking ahead: {days} days | Top {top_n} picks\n")

    try:
        # Try to use real Yahoo data if authenticated
        yahoo_service = YahooDataService()
        use_sample = sample if isinstance(sample, bool) else (sample == "True" or sample == "true" or sample == True)
        use_real_data = not use_sample

        available = []
        team = []
        schedule = {}

        if use_real_data and yahoo_service.is_authenticated():
            console.print("[green]✓ Using your Yahoo Fantasy data[/green]\n")

            # Get roster and free agents (fetch ALL available)
            team = yahoo_service.get_roster()
            all_free_agents = yahoo_service.get_free_agents(fetch_all=True)

            # Filter out IR players and players with too few games (small sample size)
            MIN_GAMES_PLAYED = 10  # Minimum games to avoid small sample size bias
            available = [
                p for p in all_free_agents
                if not p.is_injured
                and p.status not in ['IR', 'IR+', 'O', 'Out', 'SUSP']
                and p.games_played >= MIN_GAMES_PLAYED
            ]

            if len(all_free_agents) > len(available):
                filtered_count = len(all_free_agents) - len(available)
                injured_count = len([p for p in all_free_agents if p.is_injured or p.status in ['IR', 'IR+', 'O', 'Out', 'SUSP']])
                small_sample_count = len([p for p in all_free_agents if p.games_played < MIN_GAMES_PLAYED and not p.is_injured])
                console.print(f"[dim]Filtered out: {injured_count} injured, {small_sample_count} with <{MIN_GAMES_PLAYED} GP[/dim]")

            if not team or not available:
                console.print("[yellow]⚠️  Could not fetch data, using sample data[/yellow]\n")
                use_real_data = False
            else:
                console.print(f"[green]✓ Loaded {len(team)} roster players, {len(available)} free agents[/green]\n")

                # Get real game counts from NHL schedule (use calculated dates from above)
                schedule_service = ScheduleService()

                team_games = schedule_service.get_games_for_players(
                    available, start_date=start_date, end_date=end_date
                )

                schedule = {player.player_id: team_games.get(player.team, 0) for player in available}

                total_games = sum(team_games.values())
                if total_games > 0:
                    date_range_str = f"{start_date.strftime('%b %d')} - {end_date.strftime('%b %d')}"
                    console.print(f"[green]✓ Fetched schedules for {len(team_games)} teams ({date_range_str})[/green]\n")
                else:
                    console.print("[yellow]⚠️  No upcoming games found in schedule[/yellow]\n")

        if not use_real_data or not yahoo_service.is_authenticated():
            if not yahoo_service.is_authenticated():
                console.print("[yellow]⚠️  Not authenticated. Run: fantasy-hockey auth login[/yellow]")
            console.print("[yellow]⚠️  Using sample data[/yellow]\n")

            available = [
                PlayerStats(1, "Sample Player A", "TOR", "C", 15, goals=10, assists=12),
                PlayerStats(2, "Sample Player B", "BOS", "LW", 12, goals=8, assists=10),
            ]

            team = [
                PlayerStats(3, "Team Player", "MTL", "C", 20, goals=15, assists=18),
            ]

            schedule = {1: 4, 2: 3}

        optimizer = StreamOptimizer()
        league_players = team + available

        # Use actual days if not specified (for optimizer display)
        actual_days = days if days is not None else (league_week_calculator.days_until_week_end() + 1)

        recommendations = optimizer.analyze(
            available_players=available,
            team_roster=team,
            team_schedule=schedule,
            league_players=league_players,
            days=actual_days,
            top_n=top_n
        )

        if not recommendations:
            console.print("[yellow]No streaming recommendations found[/yellow]")
            return

        # Display results
        table = Table(title="Stream Pick Recommendations", show_header=True)
        table.add_column("Rank", style="cyan", width=6)
        table.add_column("Player", style="green", width=20)
        table.add_column("Team", style="yellow", width=6)
        table.add_column("Pos", style="magenta", width=5)
        table.add_column("Games", style="blue", width=7)
        table.add_column("Value", style="cyan", width=8)
        table.add_column("Reasoning", style="white", width=40)

        for i, rec in enumerate(recommendations, 1):
            games_str = str(rec.games_in_period)
            if is_playoff and rec.games_in_period >= 4:
                games_str = f"[bold green]{rec.games_in_period}[/bold green]"
            elif is_playoff and rec.games_in_period <= 2:
                games_str = f"[dim]{rec.games_in_period}[/dim]"
            table.add_row(
                str(i),
                rec.player_name,
                rec.team,
                rec.position,
                games_str,
                f"{rec.projected_value:.2f}",
                rec.reasoning
            )

        console.print(table)

        # Show drop candidates
        console.print("\n[bold]💡 Potential Drop Candidates:[/bold]")
        for rec in recommendations[:3]:
            if rec.drop_candidates:
                console.print(f"  For {rec.player_name}: {', '.join(rec.drop_candidates)}")

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        logger.error(f"Stream analysis failed: {e}")
        raise typer.Exit(1)


@app.command("schedule")
def show_schedule(
    team: str = typer.Option(None, help="NHL team abbreviation (e.g., TOR, BOS)"),
    days: int = typer.Option(7, help="Number of days to show"),
):
    """Show NHL game schedule for streaming analysis."""
    from fantasy_hockey.api.nhl.client import NHLAPIClient
    from datetime import date, timedelta

    console.print(f"\n[bold cyan]📅 NHL Schedule[/bold cyan]")

    try:
        client = NHLAPIClient()

        start = date.today()
        end = start + timedelta(days=days)

        games = client.get_schedule(team_abbrev=team, start_date=start, end_date=end)

        if not games:
            console.print("[yellow]No games found[/yellow]")
            return

        table = Table(title=f"Games: Next {days} Days", show_header=True)
        table.add_column("Date", style="cyan")
        table.add_column("Away", style="yellow")
        table.add_column("@", style="white")
        table.add_column("Home", style="green")
        table.add_column("Time", style="magenta")

        for game in games:
            game_date = game.game_date[:10] if game.game_date else "TBD"
            away = game.away_team.get("abbrev", "???")
            home = game.home_team.get("abbrev", "???")

            table.add_row(game_date, away, "@", home, "TBD")

        console.print(table)
        console.print(f"\nTotal games: {len(games)}")

    except Exception as e:
        console.print(f"[bold red]Error fetching schedule: {e}[/bold red]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
