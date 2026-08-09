"""Multi-week schedule planning CLI commands."""

import typer
from rich.console import Console
from datetime import date

from fantasy_hockey.core.analyzers.multi_week_planner import MultiWeekPlanner
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.cli.formatters.schedule import (
    display_weekly_summary,
    display_team_rankings,
    display_roster_recommendations,
)

app = typer.Typer(help="Multi-week schedule planning commands")
console = Console()


@app.command("view")
def view_schedule(
    weeks: int = typer.Option(4, help="Number of weeks to analyze"),
):
    """View multi-week schedule calendar."""
    console.print(f"\n[bold cyan]📅 Multi-Week Schedule ({weeks} weeks)[/bold cyan]\n")

    try:
        planner = MultiWeekPlanner()

        # Get multi-week schedule
        console.print("[cyan]Fetching NHL schedules...[/cyan]")
        multi_week_schedule = planner.get_multi_week_schedule(weeks=weeks)
        console.print(f"[green]✓ Loaded {weeks}-week schedule[/green]\n")

        # Display week-by-week summary
        display_weekly_summary(console, multi_week_schedule)

        # Display best and worst schedules
        display_team_rankings(console, multi_week_schedule)

    except Exception as e:
        console.print(f"[red]Error viewing schedule: {str(e)}[/red]")
        import traceback
        traceback.print_exc()


@app.command("plan")
def plan_roster(
    weeks: int = typer.Option(4, help="Number of weeks to analyze"),
    top_n: int = typer.Option(15, help="Number of recommendations to show"),
):
    """Plan roster for upcoming weeks based on schedules."""
    console.print(f"\n[bold cyan]📊 Multi-Week Roster Planning ({weeks} weeks)[/bold cyan]\n")

    try:
        # Initialize services
        yahoo_service = YahooDataService()
        if not yahoo_service.is_authenticated():
            console.print("[red]❌ Not authenticated. Run: fantasy-hockey auth login[/red]")
            return

        planner = MultiWeekPlanner()
        z_score_calc = ZScoreCalculator()

        # Get roster
        console.print("[cyan]Fetching your roster...[/cyan]")
        roster = yahoo_service.get_roster()
        console.print(f"[green]✓ Loaded {len(roster)} players[/green]\n")

        # Get free agents
        console.print("[cyan]Fetching free agents...[/cyan]")
        free_agents = yahoo_service.get_free_agents(limit=200, fetch_all=True)
        console.print(f"[green]✓ Loaded {len(free_agents)} free agents[/green]\n")

        # Calculate player values
        console.print("[cyan]Calculating player values...[/cyan]")
        all_players = roster + free_agents
        z_scores = z_score_calc.calculate_z_scores(all_players, by_position=True)

        player_values = {}
        for player_id, scores in z_scores.items():
            composite = z_score_calc.calculate_composite_score(scores)
            player_values[player_id] = composite

        console.print(f"[green]✓ Analyzed {len(all_players)} players[/green]\n")

        # Get multi-week schedule
        console.print("[cyan]Fetching multi-week schedules...[/cyan]")
        multi_week_schedule = planner.get_multi_week_schedule(weeks=weeks)
        console.print(f"[green]✓ Loaded {weeks}-week schedule[/green]\n")

        # Generate recommendations
        console.print("[cyan]Generating schedule-based recommendations...[/cyan]\n")
        recommendations = planner.generate_roster_recommendations(
            roster=roster,
            free_agents=free_agents,
            multi_week_schedule=multi_week_schedule,
            player_values=player_values,
            top_n=top_n
        )

        # Display recommendations
        display_roster_recommendations(console, recommendations, roster)

    except Exception as e:
        console.print(f"[red]Error planning roster: {str(e)}[/red]")
        import traceback
        traceback.print_exc()


