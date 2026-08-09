"""Trade analyzer CLI commands."""

from typing import Optional

import typer
from rich.console import Console

from fantasy_hockey.core.analyzers.trade_analyzer import TradeAnalyzer
from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.core.analyzers.multi_week_planner import MultiWeekPlanner
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.services.moneypuck_service import MoneyPuckService
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.cli.formatters import display_playoff_banner
from fantasy_hockey.cli.formatters.trade import display_trade_evaluation
from fantasy_hockey.config.settings import settings
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

app = typer.Typer(help="Trade analysis commands")
console = Console()


@app.command("analyze")
def analyze_trade(
    give: str = typer.Option(..., "--give", "-g", help="Players you're giving up (comma-separated names)"),
    receive: str = typer.Option(..., "--receive", "-r", help="Players you're receiving (comma-separated names)"),
    weeks_remaining: int = typer.Option(10, "--weeks", "-w", help="Weeks remaining in season"),
    playoff: bool = typer.Option(False, "--playoff", "-p", help="Playoff mode: evaluate for this week only"),
):
    """Analyze a trade proposal."""
    is_playoff = playoff or settings.playoff_mode
    if is_playoff and not settings.playoff_mode:
        settings.playoff_mode = True
    if is_playoff:
        display_playoff_banner(console)
    console.print(f"\n[bold cyan]Trade Analyzer[/bold cyan]\n")

    try:
        # Parse player names
        give_names = [name.strip() for name in give.split(",")]
        receive_names = [name.strip() for name in receive.split(",")]

        console.print(f"[yellow]Analyzing trade:[/yellow]")
        console.print(f"  Give: {', '.join(give_names)}")
        console.print(f"  Receive: {', '.join(receive_names)}\n")

        # Try to use real Yahoo data
        yahoo_service = YahooDataService()

        if not yahoo_service.is_authenticated():
            console.print("[red]❌ Not authenticated. Run: fantasy-hockey auth login[/red]")
            return

        # Get your roster
        console.print("[cyan]Fetching your roster...[/cyan]")
        your_roster = yahoo_service.get_roster()
        console.print(f"[green]✓ Loaded {len(your_roster)} players[/green]\n")

        # Get current matchup opponent (optional)
        console.print("[cyan]Fetching matchup data...[/cyan]")
        opponent_roster = None
        try:
            _, opponent_roster, opp_name = yahoo_service.get_matchup_data()
            if opponent_roster:
                console.print(f"[green]✓ Loaded opponent roster ({opp_name})[/green]\n")
        except Exception as e:
            console.print("[yellow]⚠️  Could not load opponent data[/yellow]\n")

        # Get all league players for z-score context
        console.print("[cyan]Fetching league data...[/cyan]")
        league_players = yahoo_service.get_free_agents(count=500, fetch_all=True)
        all_league_players = your_roster + league_players
        if opponent_roster:
            all_league_players += opponent_roster
        console.print(f"[green]✓ Loaded {len(all_league_players)} players for context[/green]\n")

        # Find players by name
        console.print("[cyan]Matching player names...[/cyan]")
        players_out = _find_players_by_names(give_names, your_roster, all_league_players)
        players_in = _find_players_by_names(receive_names, all_league_players, all_league_players)

        if not players_out:
            console.print(f"[red]❌ Could not find players you're giving: {', '.join(give_names)}[/red]")
            return

        if not players_in:
            console.print(f"[red]❌ Could not find players you're receiving: {', '.join(receive_names)}[/red]")
            return

        console.print(f"[green]✓ Matched {len(players_out)} + {len(players_in)} players[/green]\n")

        # Initialize MoneyPuck-enhanced analyzer
        console.print("[cyan]Analyzing trade impact...[/cyan]")
        moneypuck = _get_moneypuck_service()
        perf_analyzer = (
            PerformanceAnalyzer(moneypuck_service=moneypuck, playoff_mode=is_playoff)
            if moneypuck
            else PerformanceAnalyzer(playoff_mode=is_playoff) if is_playoff
            else None
        )
        analyzer = TradeAnalyzer(
            performance_analyzer=perf_analyzer, playoff_mode=is_playoff
        )

        # Fetch multi-week schedule for playoff weighting
        schedule_data = _get_schedule_data(weeks_remaining)
        console.print()

        evaluation = analyzer.evaluate_trade(
            players_out=players_out,
            players_in=players_in,
            your_roster=your_roster,
            opponent_roster=opponent_roster,
            league_players=all_league_players,
            weeks_remaining=weeks_remaining,
            schedule_data=schedule_data,
        )

        # Display results
        display_trade_evaluation(console, evaluation)

    except Exception as e:
        console.print(f"[red]Error analyzing trade: {str(e)}[/red]")
        import traceback
        traceback.print_exc()


def _find_players_by_names(
    names: list,
    primary_roster: list,
    fallback_roster: list
) -> list:
    """Find players by name, searching primary roster first, then fallback."""
    found_players = []

    for name in names:
        # Try exact match first in primary roster
        player = next(
            (p for p in primary_roster if p.player_name.lower() == name.lower()),
            None
        )

        # Try partial match in primary roster
        if not player:
            player = next(
                (p for p in primary_roster if name.lower() in p.player_name.lower()),
                None
            )

        # Try fallback roster
        if not player:
            player = next(
                (p for p in fallback_roster if p.player_name.lower() == name.lower()),
                None
            )

        # Try partial match in fallback
        if not player:
            player = next(
                (p for p in fallback_roster if name.lower() in p.player_name.lower()),
                None
            )

        if player:
            found_players.append(player)

    return found_players


def _get_moneypuck_service() -> Optional[MoneyPuckService]:
    """Try to initialize MoneyPuck service. Returns None on failure."""
    try:
        svc = MoneyPuckService()
        svc.fetch_skater_stats()
        svc.fetch_goalie_stats()
        console.print("[green]✓ MoneyPuck xG/GSAx data loaded[/green]")
        return svc
    except Exception as e:
        logger.debug(f"MoneyPuck data unavailable: {e}")
        console.print("[dim]MoneyPuck xG/GSAx data unavailable — using standard projections[/dim]")
        return None


def _get_schedule_data(weeks_remaining: int):
    """Fetch multi-week schedule for playoff weighting. Returns None on failure."""
    try:
        schedule_service = ScheduleService()
        planner = MultiWeekPlanner(schedule_service)
        schedule = planner.get_multi_week_schedule(weeks=min(weeks_remaining, 4))
        console.print(f"[green]✓ Schedule data loaded ({len(schedule.weeks)} weeks)[/green]")
        return schedule
    except Exception as e:
        logger.debug(f"Multi-week schedule unavailable: {e}")
        console.print("[dim]Schedule weighting unavailable[/dim]")
        return None


if __name__ == "__main__":
    app()
