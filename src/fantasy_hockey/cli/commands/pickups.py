"""Enhanced waiver/stream pickup recommendations with matchup awareness."""

from dataclasses import dataclass, field
from datetime import date as date_type
from typing import Dict, List, Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
    create_matchup_context
)
from fantasy_hockey.core.analyzers.matchup_predictor import MatchupPredictor
from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.core.analyzers.category_importance_analyzer import CategoryImportanceAnalyzer
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.services.multi_week_stats_service import MultiWeekStatsService
from fantasy_hockey.services.moneypuck_service import MoneyPuckService
from fantasy_hockey.utils.export import export_recommendations
from fantasy_hockey.utils.logger import get_logger
from fantasy_hockey.cli.formatters import display_playoff_banner
from fantasy_hockey.cli.formatters.pickups import (
    render_category_insights,
    render_matchup_strategy,
    render_opponent_activity,
    render_ir_analysis,
    render_recommendations_table,
    render_detailed_breakdown,
    display_category_standings,
)
from fantasy_hockey.config.constants import MIN_GAMES_PLAYED
from fantasy_hockey.config.settings import settings

logger = get_logger(__name__)

app = typer.Typer(help="Enhanced pickup recommendations")
console = Console()

UNAVAILABLE_STATUSES = {"IR", "IR+", "O", "Out", "SUSP"}


@dataclass
class PickupData:
    """Intermediate state passed between pickup analysis phases."""

    # Team info
    team_name: str = ""
    current_week: int = 1
    team_key: str = ""
    opponent_name: str = ""
    opponent_team_key: Optional[str] = None

    # League scoring categories fetched from Yahoo settings (ADR-0002)
    league_categories: List[str] = field(default_factory=list)

    # Rosters
    your_roster: List[PlayerStats] = field(default_factory=list)
    your_weekly_roster: Optional[List[PlayerStats]] = None
    opponent_roster: List[PlayerStats] = field(default_factory=list)
    opponent_weekly_roster: Optional[List[PlayerStats]] = None

    # Schedules
    your_schedule: Dict[int, int] = field(default_factory=dict)
    opponent_schedule: Dict[int, int] = field(default_factory=dict)
    team_games: Dict[str, int] = field(default_factory=dict)
    daily_schedule: Optional[Dict] = None
    roster_positions: Optional[Dict] = None
    multi_week_schedules: Optional[Dict] = None
    matchup_start: Optional[date_type] = None
    matchup_end: Optional[date_type] = None

    # Adds info
    max_adds: int = 0
    adds_used: int = 0
    adds_remaining: int = 0
    is_last_day: bool = False
    week_start: str = ""
    week_end: str = ""

    # Free agents
    available_players: List[PlayerStats] = field(default_factory=list)
    fa_schedules: Dict[int, int] = field(default_factory=dict)
    all_free_agents_count: int = 0
    injured_count: int = 0
    waiver_count: int = 0
    small_sample_count: int = 0
    trending_players: Optional[Dict] = None

    # Services (passed through for re-use)
    yahoo_service: Optional[YahooDataService] = None
    schedule_service: Optional[ScheduleService] = None


@app.command("recommend")
def recommend_pickups(
    position: str = typer.Option(None, "--position", help="Filter by position (C, LW, RW, D, G)"),
    count: int = typer.Option(50, "--count", "-c", help="Number of free agents to analyze"),
    top_n: int = typer.Option(10, "--top-n", "-n", help="Number of recommendations to show"),
    include_trends: bool = typer.Option(False, "--include-trends", "-t", help="Fetch recent performance data for top candidates (slower but more accurate)"),
    trend_candidates: int = typer.Option(15, "--trend-candidates", help="Number of top candidates to fetch trends for (default: 15)"),
    sort_by: str = typer.Option("score", "--sort-by", "-s", help="Sort by: score, games, value, trend"),
    export: str = typer.Option(None, "--export", "-e", help="Export results to file (csv or json)"),
    output_file: str = typer.Option(None, "--output", "-o", help="Custom output filename for export"),
    compact: bool = typer.Option(False, "--compact", help="Compact output - just the recommendations table"),
    playoff: bool = typer.Option(False, "--playoff", "-p", help="Playoff mode: win-now optimization"),
):
    """Get intelligent pickup recommendations based on your matchup."""
    streaming = True
    is_playoff = playoff or settings.playoff_mode

    # Sync the global settings so formatters can read playoff_mode
    if is_playoff and not settings.playoff_mode:
        settings.playoff_mode = True

    # Playoff mode: auto-enable trend analysis (recent form has 30% weight,
    # needs real data, not the weak composite_z proxy)
    if is_playoff and not include_trends:
        include_trends = True

    if not compact:
        if is_playoff:
            display_playoff_banner(console)
        console.print(f"\n[bold cyan]Smart Pickup Recommendations[/bold cyan]")
        if is_playoff:
            console.print(
                "[dim]PLAYOFF: Prioritizing this week's production, "
                "schedule density, and recent form[/dim]\n"
            )
        else:
            console.print("[dim]Prioritizing games and category fit over player quality[/dim]\n")

    try:
        data = _fetch_pickup_data(position, count, compact)
        recommendations, analysis_ctx = _analyze_pickups(
            data, include_trends, trend_candidates, compact, top_n, streaming,
            playoff_mode=is_playoff,
        )
        _render_pickup_results(
            recommendations, data, analysis_ctx, compact,
            include_trends, sort_by, export, output_file, top_n
        )
    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


@dataclass
class AnalysisContext:
    """Results from the analysis phase needed by rendering."""

    prediction: Optional[object] = None
    category_analysis: Optional[object] = None
    matchup_context: Optional[object] = None
    your_projections: Dict[str, float] = field(default_factory=dict)
    opponent_projections: Dict[str, float] = field(default_factory=dict)
    predictor: Optional[MatchupPredictor] = None


def _fetch_pickup_data(
    position: Optional[str],
    count: int,
    compact: bool,
) -> PickupData:
    """Fetch all data needed for pickup analysis: team, matchup, schedules, free agents."""
    data = PickupData()
    yahoo_service = YahooDataService()
    data.yahoo_service = yahoo_service

    if not yahoo_service.is_authenticated():
        console.print("[red]❌ Not authenticated. Run: fantasy-hockey auth login[/red]")
        raise typer.Exit(1)

    if not compact:
        console.print("[cyan]📊 Fetching your matchup data...[/cyan]")

    # Team info
    team_info = yahoo_service.get_user_team()
    if not team_info:
        console.print("[red]❌ Could not fetch team info[/red]")
        raise typer.Exit(1)

    data.team_name = team_info.get("team_name", "Your Team")
    data.current_week = team_info.get("current_week", 1)
    data.team_key = team_info["team_key"]

    # League scoring categories — single source of truth (ADR-0002)
    data.league_categories = yahoo_service.get_league_categories()

    if not compact:
        console.print(f"[green]✓ Team: {data.team_name}[/green]")
        console.print(f"[green]✓ Week: {data.current_week}[/green]")

    # Adds remaining and week schedule
    adds_data = yahoo_service.get_adds_remaining()
    week_schedule = yahoo_service.get_week_schedule()
    data.is_last_day = yahoo_service.is_last_day_of_week()
    data.max_adds = adds_data.get("max_adds_per_week", 0)
    data.adds_used = adds_data.get("adds_used", 0)
    data.adds_remaining = adds_data.get("adds_remaining", 0)
    data.week_start = week_schedule.get("week_start", "")
    data.week_end = week_schedule.get("week_end", "")

    if not compact:
        if data.max_adds > 0:
            console.print(
                f"[green]✓ Weekly Adds: {data.adds_used}/{data.max_adds} "
                f"used ({data.adds_remaining} remaining)[/green]"
            )
        if data.week_start and data.week_end:
            console.print(f"[dim]  Week {data.current_week}: {data.week_start} to {data.week_end}[/dim]")
        if data.is_last_day and data.adds_remaining > 0:
            console.print(
                f"\n[bold yellow]⚠️  LAST DAY OF MATCHUP! "
                f"{data.adds_remaining} add(s) remaining - stream for stats![/bold yellow]"
            )
        elif data.is_last_day:
            console.print(f"\n[bold yellow]⚠️  LAST DAY OF MATCHUP![/bold yellow]")
        console.print()

    # Matchup data with weekly stats
    if not compact:
        console.print("[cyan]📊 Analyzing current matchup...[/cyan]")

    matchup_data = yahoo_service.get_matchup_data_with_weekly(week=data.current_week)
    data.your_roster = matchup_data["user_season"]
    data.your_weekly_roster = matchup_data["user_weekly"]
    data.opponent_roster = matchup_data["opponent_season"]
    data.opponent_weekly_roster = matchup_data["opponent_weekly"]
    data.opponent_name = matchup_data["opponent_name"]
    data.opponent_team_key = matchup_data.get("opponent_team_key")

    if not data.your_roster or not data.opponent_roster:
        console.print("[red]❌ Could not fetch matchup data[/red]")
        raise typer.Exit(1)

    if not compact:
        console.print(f"[green]✓ Opponent: {data.opponent_name}[/green]")
        console.print(f"[green]✓ Your roster: {len(data.your_roster)} players[/green]")
        console.print(f"[green]✓ Opponent roster: {len(data.opponent_roster)} players[/green]")
        if data.your_weekly_roster:
            console.print(f"[green]✓ Using ACTUAL weekly stats for current standings[/green]\n")
        else:
            console.print(f"[yellow]⚠️  Weekly stats unavailable, using projections[/yellow]\n")

    # Schedules
    if not compact:
        console.print("[cyan]📅 Fetching NHL schedules...[/cyan]")

    schedule_service = ScheduleService()
    data.schedule_service = schedule_service
    all_rosters = data.your_roster + data.opponent_roster

    # Parse matchup dates
    if data.week_start and data.week_end:
        try:
            data.matchup_start = date_type.fromisoformat(data.week_start)
            data.matchup_end = date_type.fromisoformat(data.week_end)
            today = date_type.today()
            if data.matchup_start < today:
                data.matchup_start = today
        except ValueError:
            pass

    data.team_games = schedule_service.get_games_for_players(
        all_rosters, data.matchup_start, data.matchup_end
    )
    data.your_schedule = {
        p.player_id: data.team_games.get(p.team, 0) for p in data.your_roster
    }
    data.opponent_schedule = {
        p.player_id: data.team_games.get(p.team, 0) for p in data.opponent_roster
    }

    # Daily schedule for position slot simulation
    data.daily_schedule = schedule_service.get_daily_team_schedule(
        data.matchup_start, data.matchup_end
    )

    # League roster positions
    try:
        league_settings = yahoo_service.get_league_settings()
        if league_settings and "roster_positions" in league_settings:
            data.roster_positions = {
                rp["position"]: rp["count"]
                for rp in league_settings["roster_positions"]
                if rp.get("position") and rp.get("count")
            }
    except Exception as e:
        logger.debug(f"Non-critical fetch failed: {e}")

    # Multi-week schedules
    try:
        data.multi_week_schedules = schedule_service.get_multi_week_team_games(
            num_future_weeks=2
        )
    except Exception as e:
        logger.debug(f"Non-critical fetch failed: {e}")

    if not compact:
        console.print(f"[green]✓ Fetched schedules for {len(data.team_games)} NHL teams[/green]")
        if data.daily_schedule and data.roster_positions:
            console.print(
                f"[green]✓ Position slot simulation enabled "
                f"({len(data.daily_schedule)} game days)[/green]"
            )
        else:
            console.print(f"[dim]Position slot simulation unavailable[/dim]")
        if data.multi_week_schedules:
            console.print(f"[green]✓ Multi-week outlook enabled (next 2 weeks)[/green]\n")
        else:
            console.print(f"[dim]Multi-week outlook unavailable[/dim]\n")

    # Free agents
    all_free_agents = yahoo_service.get_free_agents(position=position, fetch_all=True)
    waiver_keys = yahoo_service.get_waiver_player_keys()
    data.all_free_agents_count = len(all_free_agents)

    data.available_players = [
        p for p in all_free_agents
        if not p.is_injured
        and p.status not in UNAVAILABLE_STATUSES
        and not any(pos in UNAVAILABLE_STATUSES for pos in (p.position or "").split(","))
        and p.games_played >= MIN_GAMES_PLAYED
        and p.player_key not in waiver_keys
    ][:count]

    if not compact and data.all_free_agents_count > len(data.available_players):
        data.injured_count = len([
            p for p in all_free_agents
            if p.is_injured or p.status in UNAVAILABLE_STATUSES
        ])
        data.waiver_count = len([
            p for p in all_free_agents if p.player_key in waiver_keys
        ])
        data.small_sample_count = len([
            p for p in all_free_agents
            if p.games_played < MIN_GAMES_PLAYED and not p.is_injured
        ])
        console.print(
            f"[dim]Filtered out: {data.injured_count} unavailable (injured/suspended), "
            f"{data.waiver_count} on waivers, "
            f"{data.small_sample_count} with <{MIN_GAMES_PLAYED} GP[/dim]\n"
        )

    if not data.available_players:
        console.print("[red]❌ No free agents found after filtering[/red]")
        raise typer.Exit(1)

    if not compact:
        console.print(f"[green]✓ Found {len(data.available_players)} available players[/green]\n")
        console.print("[cyan]📅 Fetching schedules for free agents...[/cyan]")

    fa_team_games = schedule_service.get_games_for_players(
        data.available_players, data.matchup_start, data.matchup_end
    )
    data.fa_schedules = {
        p.player_id: fa_team_games.get(p.team, 0) for p in data.available_players
    }

    if not compact:
        console.print(f"[green]✓ Schedule data ready[/green]\n")

    # Trending players
    data.trending_players = yahoo_service.get_trending_players(days=7)
    if data.trending_players and not compact:
        console.print(
            f"[green]✓ Loaded trending data "
            f"({len(data.trending_players)} recently added players)[/green]"
        )

    return data


def _analyze_pickups(
    data: PickupData,
    include_trends: bool,
    trend_candidates: int,
    compact: bool,
    top_n: int,
    streaming: bool,
    playoff_mode: bool = False,
) -> tuple:
    """Run analysis: matchup prediction, category importance, waiver ranking."""
    if not compact:
        if include_trends:
            console.print(
                f"[cyan]📈 Will fetch recent performance for top {trend_candidates} "
                f"candidates after initial ranking...[/cyan]\n"
            )
        else:
            console.print(
                "[dim]ℹ️  Using season stats only. "
                "Use --include-trends for hot/cold streak analysis (slower)[/dim]\n"
            )

    ctx = AnalysisContext()

    # Initialize MoneyPuck service for xG/GSAx-enhanced projections
    moneypuck = _get_moneypuck_service(compact)
    perf_analyzer = (
        PerformanceAnalyzer(moneypuck_service=moneypuck, playoff_mode=playoff_mode)
        if moneypuck
        else PerformanceAnalyzer(playoff_mode=playoff_mode) if playoff_mode
        else None
    )

    if not compact:
        console.print("[cyan]🔮 Calculating current matchup standings...[/cyan]")

    # Current standings from actual weekly stats
    your_actuals = _calculate_actual_standings(data.your_weekly_roster, data.league_categories)
    opponent_actuals = _calculate_actual_standings(data.opponent_weekly_roster, data.league_categories)

    # Matchup prediction (with xG/GSAx if MoneyPuck available)
    predictor = MatchupPredictor(performance_analyzer=perf_analyzer)
    ctx.predictor = predictor
    ctx.prediction = predictor.analyze(
        team_roster=data.your_roster,
        opponent_roster=data.opponent_roster,
        team_schedule=data.your_schedule,
        opponent_schedule=data.opponent_schedule,
        league_players=data.your_roster + data.opponent_roster,
        week=data.current_week,
        team_name=data.team_name,
        opponent_name=data.opponent_name,
        categories=data.league_categories,
        team_weekly_roster=data.your_weekly_roster,
        opponent_weekly_roster=data.opponent_weekly_roster,
    )

    # Determine projections source
    if data.your_weekly_roster and data.opponent_weekly_roster:
        ctx.your_projections = your_actuals
        ctx.opponent_projections = opponent_actuals
        if not compact:
            console.print(f"[green]✓ Using ACTUAL current standings[/green]\n")
    else:
        ctx.your_projections = {}
        ctx.opponent_projections = {}
        for cat, pred in ctx.prediction.category_predictions.items():
            ctx.your_projections[cat] = pred["team_value"]
            ctx.opponent_projections[cat] = pred["opponent_value"]
        if not compact:
            console.print(
                f"[yellow]⚠️  Using projected standings (weekly stats unavailable)[/yellow]\n"
            )

    # Category importance
    if not compact:
        console.print("[cyan]📊 Analyzing category importance...[/cyan]")

    importance_analyzer = CategoryImportanceAnalyzer()
    games_available = max(data.team_games.values()) if data.team_games else 1

    ctx.category_analysis = importance_analyzer.analyze_matchup_categories(
        your_roster=data.your_roster,
        opponent_roster=data.opponent_roster,
        your_projections=ctx.your_projections,
        opponent_projections=ctx.opponent_projections,
        league_players=data.your_roster + data.opponent_roster,
        categories=data.league_categories,
        games_available=games_available,
    )

    if not compact:
        console.print(f"[green]✓ Category importance calculated[/green]\n")

    # Matchup context
    ctx.matchup_context = create_matchup_context(
        current_week=data.current_week,
        your_roster=data.your_roster,
        opponent_roster=data.opponent_roster,
        your_projections=ctx.your_projections,
        opponent_projections=ctx.opponent_projections,
        categories=data.league_categories,
        category_importance=ctx.category_analysis.category_importance,
    )

    # Run waiver analysis
    if not compact:
        console.print("[cyan]🧠 Running intelligent analysis...[/cyan]")

    analyzer = EnhancedWaiverAnalyzer(
        performance_analyzer=perf_analyzer, playoff_mode=playoff_mode
    )
    league_players = data.your_roster + data.opponent_roster
    fa_recent_performance: Dict = {}

    # Extract teams playing today for "plays today" boost
    today_str = date_type.today().isoformat()
    plays_today_teams = (
        data.daily_schedule.get(today_str, set()) if data.daily_schedule else set()
    )

    recommendations = analyzer.analyze_with_matchup_context(
        available_players=data.available_players,
        matchup_context=ctx.matchup_context,
        player_schedules=data.fa_schedules,
        league_players=league_players,
        recent_performance=fa_recent_performance,
        top_n=trend_candidates if include_trends else top_n,
        streaming_mode=streaming,
        daily_schedule=data.daily_schedule,
        roster_positions=data.roster_positions,
        multi_week_schedules=data.multi_week_schedules,
        trending_players=data.trending_players,
        plays_today_teams=plays_today_teams,
    )

    # Re-analyze with trend data if requested
    if include_trends and recommendations:
        recommendations = _fetch_trends_and_reanalyze(
            data, recommendations, analyzer, ctx.matchup_context,
            league_players, fa_recent_performance,
            trend_candidates, top_n, streaming, compact,
        )

    if not compact:
        console.print(f"[green]✓ Analysis complete![/green]\n")

    return recommendations, ctx


def _fetch_trends_and_reanalyze(
    data: PickupData,
    recommendations: list,
    analyzer: EnhancedWaiverAnalyzer,
    matchup_context: object,
    league_players: list,
    fa_recent_performance: dict,
    trend_candidates: int,
    top_n: int,
    streaming: bool,
    compact: bool,
) -> list:
    """Fetch recent performance for top candidates and re-run analysis."""
    if not compact:
        console.print(
            f"\n[cyan]📈 Fetching recent performance for top "
            f"{len(recommendations)} candidates...[/cyan]"
        )
        console.print("[dim]This may take 30-60 seconds due to API rate limits...[/dim]")

    top_candidates = [rec.player for rec in recommendations]

    if not compact:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            console=console,
        ) as progress:
            task = progress.add_task("Fetching player stats...", total=len(top_candidates))

            def update_progress(current: int, total: int) -> None:
                progress.update(task, completed=current)

            fa_recent_performance = data.yahoo_service.get_free_agent_recent_stats(
                players=top_candidates,
                current_week=data.current_week,
                num_weeks=3,
                progress_callback=update_progress,
            )

        console.print(
            f"[green]✓ Fetched trends for "
            f"{len(fa_recent_performance)}/{len(top_candidates)} players[/green]\n"
        )
        console.print("[cyan]🔄 Re-analyzing with trend data...[/cyan]")
    else:
        fa_recent_performance = data.yahoo_service.get_free_agent_recent_stats(
            players=top_candidates,
            current_week=data.current_week,
            num_weeks=3,
            progress_callback=None,
        )

    today_str = date_type.today().isoformat()
    plays_today_teams = (
        data.daily_schedule.get(today_str, set()) if data.daily_schedule else set()
    )

    return analyzer.analyze_with_matchup_context(
        available_players=top_candidates,
        matchup_context=matchup_context,
        player_schedules=data.fa_schedules,
        league_players=league_players,
        recent_performance=fa_recent_performance,
        top_n=top_n,
        streaming_mode=streaming,
        daily_schedule=data.daily_schedule,
        roster_positions=data.roster_positions,
        multi_week_schedules=data.multi_week_schedules,
        trending_players=data.trending_players,
        plays_today_teams=plays_today_teams,
    )


def _render_pickup_results(
    recommendations: list,
    data: PickupData,
    ctx: AnalysisContext,
    compact: bool,
    include_trends: bool,
    sort_by: str,
    export_fmt: Optional[str],
    output_file: Optional[str],
    top_n: int,
) -> None:
    """Render all pickup output: sorting, panels, tables, and detail breakdowns."""
    # Sort
    if sort_by and sort_by != "score" and recommendations:
        sort_key_map = {
            "games": lambda r: (-r.games_this_week, -r.total_score),
            "value": lambda r: (-r.base_value, -r.total_score),
            "trend": lambda r: (
                0 if r.is_hot_streak else (2 if r.is_cold_streak else 1),
                -r.recent_form_score,
                -r.total_score,
            ),
        }
        if sort_by in sort_key_map:
            recommendations = sorted(recommendations, key=sort_key_map[sort_by])
            if not compact:
                console.print(f"[dim]Sorted by: {sort_by}[/dim]\n")
        elif not compact:
            console.print(f"[yellow]Unknown sort option '{sort_by}', using default (score)[/yellow]\n")

    # Export
    if export_fmt and recommendations:
        try:
            export_path = export_recommendations(
                recommendations=recommendations, format=export_fmt, output_path=output_file
            )
            console.print(f"[green]📁 Exported to: {export_path}[/green]\n")
        except Exception as e:
            console.print(f"[red]Export failed: {e}[/red]\n")

    # Insight panels (full mode only)
    if not compact:
        render_category_insights(console, ctx.category_analysis)
        render_matchup_strategy(console, data, ctx, data.league_categories)
        render_opponent_activity(console, data)
        display_category_standings(
            console, ctx.your_projections, ctx.opponent_projections,
            ctx.matchup_context, data.league_categories,
        )
        render_ir_analysis(console, data)

    # Recommendations table
    if not recommendations:
        console.print("[yellow]No recommendations found with current filters[/yellow]")
        return

    render_recommendations_table(console, recommendations)

    # Detailed breakdown (full mode only)
    if not compact:
        render_detailed_breakdown(console, recommendations[:3], include_trends)


def _calculate_actual_standings(weekly_roster: list, categories: list) -> dict:
    """
    Calculate actual category totals from weekly roster stats.

    Args:
        weekly_roster: List of PlayerStats with this week's actual stats
        categories: List of category names to calculate

    Returns:
        Dict mapping category -> total value
    """
    if not weekly_roster:
        return {}

    totals = {cat: 0.0 for cat in categories}

    category_map = {
        "G": "goals",
        "A": "assists",
        "PTS": "points",
        "PIM": "pim",
        "PPG": "ppg",
        "PPA": "ppa",
        "PPP": "ppp",
        "SOG": "shots",
        "FW": "faceoff_wins",
        "HIT": "hits",
        "BLK": "blocks",
        "W": "wins",
        "SV": "saves",
        "SHO": "shutouts",
    }

    goalie_gaa_weighted = 0.0
    goalie_svp_weighted = 0.0
    goalie_games = 0

    for player in weekly_roster:
        if player.selected_position in ["IR", "IR+"]:
            continue

        for category in categories:
            if category in ["GAA", "SV%"]:
                continue

            attr = category_map.get(category)
            if attr:
                value = getattr(player, attr, 0) or 0
                totals[category] += value

        if player.position == "G" and player.games_played and player.games_played > 0:
            if player.gaa is not None:
                goalie_gaa_weighted += player.gaa * player.games_played
                goalie_games += player.games_played
            if player.save_percentage is not None:
                goalie_svp_weighted += player.save_percentage * player.games_played

    if goalie_games > 0:
        if "GAA" in categories:
            totals["GAA"] = goalie_gaa_weighted / goalie_games
        if "SV%" in categories:
            totals["SV%"] = goalie_svp_weighted / goalie_games

    return totals


def _get_moneypuck_service(compact: bool) -> Optional[MoneyPuckService]:
    """Try to initialize MoneyPuck service. Returns None on failure."""
    try:
        svc = MoneyPuckService()
        svc.fetch_skater_stats()
        svc.fetch_goalie_stats()
        if not compact:
            skater_count = len(svc._skater_lookup)
            goalie_count = len(svc._goalie_lookup)
            if skater_count > 0 or goalie_count > 0:
                console.print(
                    f"[green]✓ MoneyPuck xG/GSAx data loaded "
                    f"({skater_count} skaters, {goalie_count} goalies)[/green]"
                )
        return svc
    except Exception as e:
        logger.debug(f"MoneyPuck data unavailable: {e}")
        if not compact:
            console.print(
                "[dim]MoneyPuck xG/GSAx data unavailable — "
                "using standard projections[/dim]"
            )
        return None


if __name__ == "__main__":
    app()
