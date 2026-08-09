"""Formatting functions for the schedule command output."""

from typing import List

from rich.columns import Columns
from rich.console import Console
from rich.table import Table


def display_weekly_summary(console: Console, multi_week_schedule: object) -> None:
    """Display week-by-week schedule summary."""
    table = Table(title="Week-by-Week Schedule", show_header=True)
    table.add_column("Week", style="cyan", justify="center")
    table.add_column("Dates", style="dim")
    table.add_column("Total Games", justify="right")
    table.add_column("Avg/Team", justify="right")
    table.add_column("Heavy (4+)", justify="center")
    table.add_column("Light (≤2)", justify="center")
    table.add_column("Strength", justify="center")

    for week in multi_week_schedule.weeks:
        dates = f"{week.start_date.strftime('%b %d')} - {week.end_date.strftime('%b %d')}"

        if week.strength_score >= 0.8:
            strength = "[green]●●●●●[/green]"
        elif week.strength_score >= 0.6:
            strength = "[green]●●●●[/green]○"
        elif week.strength_score >= 0.4:
            strength = "[yellow]●●●[/yellow]○○"
        elif week.strength_score >= 0.2:
            strength = "[yellow]●●[/yellow]○○○"
        else:
            strength = "[red]●[/red]○○○○"

        heavy_count = f"[green]{len(week.heavy_weeks)}[/green]" if week.heavy_weeks else "[dim]0[/dim]"
        light_count = f"[red]{len(week.light_weeks)}[/red]" if week.light_weeks else "[dim]0[/dim]"

        table.add_row(
            f"Week {week.week_number}",
            dates,
            str(week.total_games),
            f"{week.avg_games_per_team:.1f}",
            heavy_count,
            light_count,
            strength
        )

    console.print(table)
    console.print()

    console.print("[dim]Strength: ●●●●● = Excellent (4+ avg), ●●● = Average (3 avg), ● = Poor (<2 avg)[/dim]")
    console.print("[dim]Heavy weeks = 4+ games, Light weeks = ≤2 games[/dim]\n")


def display_team_rankings(console: Console, multi_week_schedule: object) -> None:
    """Display best and worst team schedules side by side."""
    # Best schedules
    best_table = Table(title="Best Schedules", show_header=True)
    best_table.add_column("Rank", justify="center", style="cyan")
    best_table.add_column("Team", style="green")
    best_table.add_column("Total Games", justify="right", style="bold green")
    best_table.add_column("Avg/Week", justify="right")

    for i, (team, games) in enumerate(multi_week_schedule.best_schedules, 1):
        avg = multi_week_schedule.avg_games_by_team.get(team, 0)
        best_table.add_row(
            f"#{i}",
            team,
            str(games),
            f"{avg:.1f}"
        )

    # Worst schedules
    worst_table = Table(title="Worst Schedules", show_header=True)
    worst_table.add_column("Rank", justify="center", style="cyan")
    worst_table.add_column("Team", style="red")
    worst_table.add_column("Total Games", justify="right", style="bold red")
    worst_table.add_column("Avg/Week", justify="right")

    for i, (team, games) in enumerate(reversed(multi_week_schedule.worst_schedules), 1):
        avg = multi_week_schedule.avg_games_by_team.get(team, 0)
        worst_table.add_row(
            f"#{i}",
            team,
            str(games),
            f"{avg:.1f}"
        )

    console.print(Columns([best_table, worst_table]))
    console.print()


def display_roster_recommendations(
    console: Console,
    recommendations: list,
    roster: list,
) -> None:
    """Display roster planning recommendations grouped by type."""
    priority = [r for r in recommendations if r.recommendation == "PRIORITY"]
    favorable = [r for r in recommendations if r.recommendation == "FAVORABLE"]
    stream = [r for r in recommendations if r.recommendation == "STREAM"]
    avoid = [r for r in recommendations if r.recommendation == "AVOID"]

    if priority:
        console.print("[bold green]⭐ PRIORITY - Elite players with favorable schedules:[/bold green]\n")
        _display_recommendation_table(console, priority, roster)

    if favorable:
        console.print("[bold cyan]💡 FAVORABLE - Good schedule value:[/bold cyan]\n")
        _display_recommendation_table(console, favorable, roster)

    if stream:
        console.print("[bold yellow]🔄 STREAMING CANDIDATES - Limited games:[/bold yellow]\n")
        _display_recommendation_table(console, stream, roster)

    if avoid:
        console.print("[bold red]❌ AVOID - Unfavorable schedules:[/bold red]\n")
        _display_recommendation_table(console, avoid, roster)


def _display_recommendation_table(
    console: Console,
    recommendations: list,
    roster: list,
) -> None:
    """Display a table of schedule-based recommendations."""
    table = Table(show_header=True)
    table.add_column("Player", style="cyan")
    table.add_column("Team", justify="center")
    table.add_column("Status", justify="center")
    table.add_column("Games", justify="right")
    table.add_column("Schedule", justify="center")
    table.add_column("Value", justify="right")
    table.add_column("Analysis", style="dim")

    for rec in recommendations:
        player = rec.player
        sched = rec.schedule_analysis

        is_rostered = player in roster
        status = "[green]Rostered[/green]" if is_rostered else "[dim]FA[/dim]"

        if sched.schedule_rating == "Excellent":
            rating_display = f"[green]{sched.schedule_rating}[/green]"
        elif sched.schedule_rating == "Good":
            rating_display = f"[green]{sched.schedule_rating}[/green]"
        elif sched.schedule_rating == "Poor":
            rating_display = f"[red]{sched.schedule_rating}[/red]"
        else:
            rating_display = f"[yellow]{sched.schedule_rating}[/yellow]"

        if rec.schedule_adjusted_value > 1.0:
            value_display = f"[green]{rec.schedule_adjusted_value:.2f}[/green]"
        elif rec.schedule_adjusted_value > 0:
            value_display = f"[yellow]{rec.schedule_adjusted_value:.2f}[/yellow]"
        else:
            value_display = f"[dim]{rec.schedule_adjusted_value:.2f}[/dim]"

        analysis_parts: List[str] = []
        if sched.has_heavy_weeks:
            analysis_parts.append("Heavy weeks")
        if sched.games_vs_average > 1:
            analysis_parts.append(f"+{sched.games_vs_average:.1f} vs avg")
        elif sched.games_vs_average < -1:
            analysis_parts.append(f"{sched.games_vs_average:.1f} vs avg")

        analysis = ", ".join(analysis_parts) if analysis_parts else "Average"

        table.add_row(
            player.player_name,
            player.team,
            status,
            f"{sched.total_games}",
            rating_display,
            value_display,
            analysis
        )

    console.print(table)
    console.print()
