"""Matchup prediction CLI commands."""

from datetime import date, timedelta
from typing import Optional

import typer
from rich.console import Console

from fantasy_hockey.core.analyzers.last_day_analyzer import LastDayAnalyzer
from fantasy_hockey.core.analyzers.matchup_predictor import MatchupPredictor
from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.services.multi_week_stats_service import MultiWeekStatsService
from fantasy_hockey.services.moneypuck_service import MoneyPuckService
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.cli.formatters import display_playoff_banner
from fantasy_hockey.cli.formatters.gameday import render_gameday_analysis
from fantasy_hockey.cli.formatters.matchup import (
    display_playoff_lineup_leverage,
    display_prediction_table,
    display_simulation_results,
)
from fantasy_hockey.config.settings import settings
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

app = typer.Typer(help="Matchup prediction commands")
console = Console()


@app.command("predict")
def predict_matchup(
    week: int = typer.Option(None, help="Week number (current week if not specified)"),
    sample: bool = typer.Option(False, "--sample", is_flag=True, help="Use sample data instead of real Yahoo data"),
    playoff: bool = typer.Option(False, "--playoff", "-p", help="Playoff mode: win-now optimization"),
):
    """Predict weekly matchup outcome."""
    is_playoff = playoff or settings.playoff_mode
    if is_playoff and not settings.playoff_mode:
        settings.playoff_mode = True
    if is_playoff:
        display_playoff_banner(console)
    console.print(f"\n[bold cyan]Matchup Predictor[/bold cyan]")

    week_num = week or "Current"
    console.print(f"Week: {week_num}\n")

    try:
        # Try to use real Yahoo data if authenticated
        yahoo_service = YahooDataService()
        use_sample = sample if isinstance(sample, bool) else (sample == "True" or sample == "true" or sample == True)
        use_real_data = not use_sample

        your_team = []
        opponent_team = []
        your_schedule = {}
        opp_schedule = {}
        team_name = "Your Team"
        opponent_name = "Opponent"
        current_week = week or 1

        # Bug #1 Fix: Track weekly rosters for actual + projected calculation
        your_weekly_team = []
        opponent_weekly_team = []

        if use_real_data and yahoo_service.is_authenticated():
            console.print("[green]✓ Using your Yahoo Fantasy data[/green]\n")

            # Get team info
            team_info = yahoo_service.get_user_team()
            if team_info:
                team_name = team_info.get('team_name', 'Your Team')
                current_week = week or team_info.get('current_week', 1)
                week_num = current_week

            # Bug #1 Fix: Get matchup data with both season and weekly stats
            matchup_data = yahoo_service.get_matchup_data_with_weekly(week=current_week)
            your_team = matchup_data['user_season']
            your_weekly_team = matchup_data['user_weekly']
            opponent_team = matchup_data['opponent_season']
            opponent_weekly_team = matchup_data['opponent_weekly']
            opp_name = matchup_data['opponent_name']

            if opp_name:
                opponent_name = opp_name

            if not your_team or not opponent_team:
                console.print("[yellow]⚠️  Could not fetch matchup data, using sample data[/yellow]\n")
                use_real_data = False
            else:
                console.print(f"[green]✓ Loaded matchup: {len(your_team)} vs {len(opponent_team)} players[/green]")
                if your_weekly_team:
                    console.print(f"[green]✓ Loaded weekly stats for actual + projected calculation[/green]\n")
                else:
                    console.print("[yellow]⚠️  Weekly stats not available, using projected only[/yellow]\n")

                # Get real game counts from NHL schedule
                schedule_service = ScheduleService()
                team_games = schedule_service.get_games_for_players(your_team + opponent_team)

                your_schedule = {player.player_id: team_games.get(player.team, 0) for player in your_team}
                opp_schedule = {player.player_id: team_games.get(player.team, 0) for player in opponent_team}

                total_games = sum(team_games.values())
                if total_games > 0:
                    console.print(f"[green]✓ Fetched NHL schedules for {len(team_games)} teams[/green]\n")
                else:
                    console.print("[yellow]⚠️  No upcoming games found in schedule[/yellow]\n")

        if not use_real_data or not yahoo_service.is_authenticated():
            if not yahoo_service.is_authenticated():
                console.print("[yellow]⚠️  Not authenticated. Run: fantasy-hockey auth login[/yellow]")
            console.print("[yellow]⚠️  Using sample data[/yellow]\n")

            your_team = [
                PlayerStats(1, "Your Center", "TOR", "C", 20, goals=15, assists=20, points=35),
                PlayerStats(2, "Your Winger", "BOS", "LW", 20, goals=12, assists=18, points=30),
            ]

            opponent_team = [
                PlayerStats(3, "Opp Center", "MTL", "C", 20, goals=10, assists=15, points=25),
                PlayerStats(4, "Opp Winger", "OTT", "LW", 18, goals=8, assists=12, points=20),
            ]

            your_schedule = {1: 3, 2: 4}  # Games remaining
            opp_schedule = {3: 3, 4: 3}

        # Define league categories (customize based on your league settings)
        league_categories = [
            "G", "A", "PTS", "PIM", "PPG", "PPA", "PPP", "SOG", "FW", "HIT", "BLK",  # Skater stats
            "W", "SV", "SV%", "SHO"  # Goalie stats
        ]

        # Initialize MoneyPuck-enhanced predictor
        moneypuck = _get_moneypuck_service()
        perf_analyzer = (
            PerformanceAnalyzer(moneypuck_service=moneypuck, playoff_mode=is_playoff)
            if moneypuck
            else PerformanceAnalyzer(playoff_mode=is_playoff) if is_playoff
            else None
        )
        predictor = MatchupPredictor(performance_analyzer=perf_analyzer)
        league_players = your_team + opponent_team

        # Try to use enhanced prediction with recent performance data
        prediction = None
        if use_real_data and your_team and opponent_team:
            try:
                console.print("[cyan]Fetching recent performance data...[/cyan]")

                # Get team keys for fetching multi-week stats
                team_info = yahoo_service.get_user_team()
                if team_info:
                    team_key = team_info['team_key']

                    # Get opponent team key from matchup
                    client = yahoo_service.client
                    matchup = client.get_matchup(team_key, current_week)

                    if matchup and 'opponent_team_key' in matchup:
                        opponent_team_key = matchup['opponent_team_key']

                        # Fetch recent 3 weeks of performance
                        multi_week_service = MultiWeekStatsService()
                        team_recent, opp_recent = multi_week_service.get_matchup_recent_performance(
                            team_key, opponent_team_key, current_week, num_weeks=3
                        )

                        console.print(f"[green]✓ Loaded {len(team_recent)} players' recent performance[/green]\n")

                        # Use enhanced prediction
                        prediction = predictor.analyze_with_performance_data(
                            team_roster=your_team,
                            opponent_roster=opponent_team,
                            team_schedule=your_schedule,
                            opponent_schedule=opp_schedule,
                            team_recent_performance=team_recent,
                            opponent_recent_performance=opp_recent,
                            week=current_week,
                            team_name=team_name,
                            opponent_name=opponent_name,
                            categories=league_categories
                        )
            except Exception as e:
                console.print(f"[yellow]⚠️  Could not fetch recent performance: {e}[/yellow]")
                console.print("[yellow]⚠️  Falling back to basic prediction[/yellow]\n")

        # Fall back to basic prediction if enhanced failed or not available
        if prediction is None:
            # Bug #1 Fix: Pass weekly rosters for actual + projected calculation
            prediction = predictor.analyze(
                team_roster=your_team,
                opponent_roster=opponent_team,
                team_schedule=your_schedule,
                opponent_schedule=opp_schedule,
                league_players=league_players,
                week=current_week,
                team_name=team_name,
                opponent_name=opponent_name,
                categories=league_categories,
                team_weekly_roster=your_weekly_team,
                opponent_weekly_roster=opponent_weekly_team
            )

        # Bank this week's projections as observations for self-calibration
        # (League Intelligence I.2). Best-effort: a snapshot failure must
        # never break a prediction.
        try:
            from fantasy_hockey.db.connection import get_db_session
            from fantasy_hockey.services.projection_snapshot_service import (
                persist_projection_snapshots,
            )

            with get_db_session() as db_session:
                persist_projection_snapshots(
                    prediction, week=current_week, session=db_session
                )
                db_session.commit()
        except Exception as snapshot_error:
            logger.debug(f"Projection snapshot skipped: {snapshot_error}")

        # Display prediction
        display_prediction_table(console, prediction)

        # Playoff mode: show must-start / sit candidates
        if is_playoff and your_team and your_schedule:
            display_playoff_lineup_leverage(
                console, your_team, your_schedule, prediction
            )

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        raise typer.Exit(1)


@app.command("simulate")
def simulate_matchup(
    week: int = typer.Option(None, help="Week number"),
    iterations: int = typer.Option(1000, help="Number of Monte Carlo simulations"),
    sample: bool = typer.Option(False, "--sample", is_flag=True, help="Use sample data instead of real Yahoo data"),
):
    """Run Monte Carlo simulation of matchup."""
    console.print(f"\n[bold cyan]🎲 Monte Carlo Matchup Simulator[/bold cyan]")
    console.print(f"Iterations: {iterations:,}\n")

    try:
        # Try to use real Yahoo data if authenticated
        yahoo_service = YahooDataService()
        use_sample = sample if isinstance(sample, bool) else (sample == "True" or sample == "true" or sample == True)
        use_real_data = not use_sample

        your_team = []
        opponent_team = []
        your_schedule = {}
        opp_schedule = {}
        current_week = week or 1

        if use_real_data and yahoo_service.is_authenticated():
            console.print("[green]✓ Using your Yahoo Fantasy data[/green]\n")

            # Get team info for current week
            team_info = yahoo_service.get_user_team()
            if team_info:
                current_week = week or team_info.get('current_week', 1)

            # Get matchup data
            your_team, opponent_team, _ = yahoo_service.get_matchup_data(week=current_week)

            if not your_team or not opponent_team:
                console.print("[yellow]⚠️  Could not fetch matchup data, using sample data[/yellow]\n")
                use_real_data = False
            else:
                console.print(f"[green]✓ Loaded matchup: {len(your_team)} vs {len(opponent_team)} players[/green]\n")

                # Get real game counts from NHL schedule
                schedule_service = ScheduleService()
                team_games = schedule_service.get_games_for_players(your_team + opponent_team)

                your_schedule = {player.player_id: team_games.get(player.team, 0) for player in your_team}
                opp_schedule = {player.player_id: team_games.get(player.team, 0) for player in opponent_team}

                total_games = sum(team_games.values())
                if total_games > 0:
                    console.print(f"[green]✓ Fetched NHL schedules for {len(team_games)} teams[/green]\n")
                else:
                    console.print("[yellow]⚠️  No upcoming games found in schedule[/yellow]\n")

        if not use_real_data or not yahoo_service.is_authenticated():
            if not yahoo_service.is_authenticated():
                console.print("[yellow]⚠️  Not authenticated. Run: fantasy-hockey auth login[/yellow]")
            console.print("[yellow]⚠️  Using sample data[/yellow]\n")

            your_team = [
                PlayerStats(1, "Your Center", "TOR", "C", 20, goals=15, assists=20),
                PlayerStats(2, "Your Winger", "BOS", "LW", 20, goals=12, assists=18),
            ]

            opponent_team = [
                PlayerStats(3, "Opp Center", "MTL", "C", 20, goals=10, assists=15),
                PlayerStats(4, "Opp Winger", "OTT", "LW", 18, goals=8, assists=12),
            ]

            your_schedule = {1: 3, 2: 4}
            opp_schedule = {3: 3, 4: 3}

        # Initialize MoneyPuck-enhanced predictor
        moneypuck = _get_moneypuck_service()
        perf_analyzer = PerformanceAnalyzer(moneypuck_service=moneypuck) if moneypuck else None
        predictor = MatchupPredictor(performance_analyzer=perf_analyzer)
        league_players = your_team + opponent_team

        with console.status(f"[bold green]Running {iterations:,} simulations..."):
            results = predictor.simulate_matchup(
                team_roster=your_team,
                opponent_roster=opponent_team,
                team_schedule=your_schedule,
                opponent_schedule=opp_schedule,
                league_players=league_players,
                week=current_week,
                iterations=iterations
            )

        display_simulation_results(console, results)

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        raise typer.Exit(1)


@app.command("gameday")
def gameday_analysis(
    playoff: bool = typer.Option(False, "--playoff", "-p", help="Playoff mode"),
):
    """Last-day matchup analysis: optimal lineup, goalie decisions, streaming targets."""
    is_playoff = playoff or settings.playoff_mode
    if is_playoff and not settings.playoff_mode:
        settings.playoff_mode = True
    if is_playoff:
        display_playoff_banner(console)

    console.print("\n[bold cyan]🏒 Gameday Matchup Analyzer[/bold cyan]\n")

    try:
        yahoo_service = YahooDataService()
        if not yahoo_service.is_authenticated():
            console.print("[red]Not authenticated. Run: fantasy-hockey auth login[/red]")
            raise typer.Exit(1)

        team_info = yahoo_service.get_user_team()
        if not team_info:
            console.print("[red]Could not load team info[/red]")
            raise typer.Exit(1)

        current_week = team_info.get("current_week", 1)
        team_key = team_info["team_key"]

        # Check if last day
        is_last_day = yahoo_service.is_last_day_of_week(week=current_week)
        if is_last_day:
            console.print("[bold red]⚠️  LAST DAY OF MATCHUP[/bold red]\n")
        else:
            console.print("[yellow]Note: Not the last day — results still useful for planning[/yellow]\n")

        # Get matchup data (season + weekly stats)
        with console.status("[cyan]Loading matchup data..."):
            matchup_data = yahoo_service.get_matchup_data_with_weekly(week=current_week)

        your_season = matchup_data["user_season"]
        your_weekly = matchup_data["user_weekly"]
        opp_season = matchup_data["opponent_season"]
        opp_weekly = matchup_data["opponent_weekly"]
        opp_name = matchup_data.get("opponent_name", "Opponent")
        opp_team_key = matchup_data.get("opponent_team_key")

        if not your_season or not opp_season:
            console.print("[red]Could not load matchup rosters[/red]")
            raise typer.Exit(1)

        console.print(f"[green]✓ Loaded matchup: {len(your_season)} vs {len(opp_season)} players[/green]")

        # Get today's and yesterday's schedule
        with console.status("[cyan]Loading schedules..."):
            schedule_service = ScheduleService()
            today = date.today()
            yesterday = today - timedelta(days=1)
            daily_schedule = schedule_service.get_daily_team_schedule(yesterday, today)

        teams_today = daily_schedule.get(today.isoformat(), set())
        teams_yesterday = daily_schedule.get(yesterday.isoformat(), set())
        console.print(f"[green]✓ {len(teams_today)} teams playing today[/green]")

        # Opponent transactions
        opp_transactions = []
        if opp_team_key:
            try:
                opp_transactions = yahoo_service.get_opponent_transactions(
                    opp_team_key, days=7
                )
            except Exception as e:
                logger.debug(f"Could not fetch opponent transactions: {e}")

        # Adds remaining + free agents for streaming
        adds_remaining = 0
        free_agents_today = []
        try:
            adds_info = yahoo_service.get_adds_remaining()
            adds_remaining = adds_info.get("adds_remaining", 0)
            with console.status("[cyan]Loading free agents..."):
                all_fas = yahoo_service.get_free_agents(fetch_all=True)
            free_agents_today = [
                fa for fa in all_fas
                if fa.team in teams_today and not fa.is_injured
            ]
            console.print(f"[green]✓ {len(free_agents_today)} free agents playing today "
                          f"({adds_remaining} adds remaining)[/green]")
        except Exception as e:
            logger.debug(f"Could not fetch streaming data: {e}")

        # League categories — fetch from settings, fall back to defaults
        league_categories = yahoo_service.get_league_categories()
        console.print(f"[green]✓ {len(league_categories)} scoring categories[/green]")

        console.print()

        # Run analysis
        analyzer = LastDayAnalyzer()
        analysis = analyzer.analyze(
            your_roster_season=your_season,
            opponent_roster_season=opp_season,
            your_weekly=your_weekly,
            opponent_weekly=opp_weekly,
            categories=league_categories,
            teams_today=teams_today,
            teams_yesterday=teams_yesterday,
            opponent_transactions=opp_transactions,
            free_agents_today=free_agents_today,
            adds_remaining=adds_remaining,
            is_last_day=is_last_day,
        )

        render_gameday_analysis(console, analysis, opp_name, is_playoff)

    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        logger.exception("Gameday analysis failed")
        raise typer.Exit(1)


@app.command("keys")
def key_matchups():
    """Identify key categories that could swing the matchup."""
    console.print(f"\n[bold cyan]🔑 Key Matchup Categories[/bold cyan]\n")

    console.print("[yellow]⚠️  Feature not yet implemented[/yellow]")
    console.print("This will show close categories where small changes could swing the outcome.\n")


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


if __name__ == "__main__":
    app()
