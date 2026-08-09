"""Matchup insights and category importance analysis."""

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from fantasy_hockey.core.analyzers.category_importance_analyzer import (
    CategoryImportanceAnalyzer
)
from fantasy_hockey.core.analyzers.matchup_predictor import MatchupPredictor
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.services.schedule_service import ScheduleService

app = typer.Typer(help="Matchup insights and strategic analysis")
console = Console()


@app.command("categories")
def analyze_categories(
    week: int = typer.Option(None, help="Week number (current week if not specified)"),
):
    """Analyze which categories matter most in your matchup."""
    console.print(f"\n[bold cyan]📊 Category Importance Analysis[/bold cyan]")
    console.print("[dim]Identifies which categories to prioritize for maximum impact[/dim]\n")

    try:
        yahoo_service = YahooDataService()

        if not yahoo_service.is_authenticated():
            console.print("[red]❌ Not authenticated. Run: fantasy-hockey auth login[/red]")
            raise typer.Exit(1)

        # Get team info
        team_info = yahoo_service.get_user_team()
        if not team_info:
            console.print("[red]❌ Could not fetch team info[/red]")
            raise typer.Exit(1)

        team_name = team_info.get('team_name', 'Your Team')
        current_week = week or team_info.get('current_week', 1)

        console.print(f"[green]✓ Team: {team_name}[/green]")
        console.print(f"[green]✓ Week: {current_week}[/green]\n")

        # Get matchup data
        console.print("[cyan]📊 Fetching matchup data...[/cyan]")
        your_roster, opponent_roster, opponent_name = yahoo_service.get_matchup_data(week=current_week)

        if not your_roster or not opponent_roster:
            console.print("[red]❌ Could not fetch matchup data[/red]")
            raise typer.Exit(1)

        console.print(f"[green]✓ Opponent: {opponent_name}[/green]\n")

        # Get schedules
        console.print("[cyan]📅 Fetching NHL schedules...[/cyan]")
        schedule_service = ScheduleService()
        all_rosters = your_roster + opponent_roster
        team_games = schedule_service.get_games_for_players(all_rosters)

        your_schedule = {player.player_id: team_games.get(player.team, 0) for player in your_roster}
        opponent_schedule = {player.player_id: team_games.get(player.team, 0) for player in opponent_roster}

        console.print(f"[green]✓ Schedules loaded[/green]\n")

        # Get matchup predictions
        console.print("[cyan]🔮 Calculating projections...[/cyan]")
        predictor = MatchupPredictor()

        league_categories = [
            "G", "A", "PTS", "PIM", "PPG", "PPA", "PPP", "SOG", "FW", "HIT", "BLK",
            "W", "SV", "SV%", "SHO"
        ]

        prediction = predictor.analyze(
            team_roster=your_roster,
            opponent_roster=opponent_roster,
            team_schedule=your_schedule,
            opponent_schedule=opponent_schedule,
            league_players=your_roster + opponent_roster,
            week=current_week,
            team_name=team_name,
            opponent_name=opponent_name,
            categories=league_categories
        )

        # Extract projections
        your_projections = {}
        opponent_projections = {}
        for cat, pred in prediction.category_predictions.items():
            your_projections[cat] = pred['team_value']
            opponent_projections[cat] = pred['opponent_value']

        console.print(f"[green]✓ Projections complete[/green]\n")

        # Analyze category importance
        console.print("[cyan]🧠 Analyzing category importance...[/cyan]")
        analyzer = CategoryImportanceAnalyzer()

        analysis = analyzer.analyze_matchup_categories(
            your_roster=your_roster,
            opponent_roster=opponent_roster,
            your_projections=your_projections,
            opponent_projections=opponent_projections,
            league_players=your_roster + opponent_roster,
            categories=league_categories
        )

        console.print(f"[green]✓ Analysis complete![/green]\n")

        # Display strategic insights
        if analysis.categories_to_prioritize:
            priority_text = []
            for cat, reason in analysis.categories_to_prioritize:
                imp = analysis.category_importance[cat]
                status = "🟢 Winning" if imp.you_winning else "🔴 Losing"
                priority_text.append(f"{status} [bold]{cat}[/bold]: {reason}")

            console.print(Panel(
                "\n".join(priority_text),
                title="🎯 Categories to Prioritize",
                border_style="yellow",
                subtitle=f"Focus your pickups/lineup decisions here"
            ))
            console.print()

        # Display categories to ignore
        if analysis.categories_to_ignore:
            ignore_text = f"[dim]{', '.join(analysis.categories_to_ignore)}[/dim]"
            console.print(Panel(
                ignore_text,
                title="⏭️  Categories to Ignore",
                border_style="dim",
                subtitle="Already decided (huge lead/deficit)"
            ))
            console.print()

        # Main category importance table
        table = Table(
            title="📊 Category Importance Rankings",
            show_header=True,
            box=box.ROUNDED
        )
        table.add_column("Rank", style="cyan", width=5)
        table.add_column("Category", style="bold", width=8)
        table.add_column("Status", style="white", width=10)
        table.add_column("Margin", style="magenta", width=8)
        table.add_column("Scarcity", style="yellow", width=9)
        table.add_column("Closeness", style="green", width=10)
        table.add_column("Swing", style="blue", width=8)
        table.add_column("Overall", style="bold cyan", width=9)

        # Sort by overall importance
        sorted_cats = sorted(
            analysis.category_importance.items(),
            key=lambda x: x[1].overall_importance,
            reverse=True
        )

        for rank, (category, imp) in enumerate(sorted_cats, 1):
            # Status
            if imp.you_winning:
                status = f"🟢 +{imp.margin_percentage:.0%}"
            else:
                status = f"🔴 -{imp.margin_percentage:.0%}"

            # Closeness indicator
            if imp.is_very_close:
                closeness_text = "🔥 VERY CLOSE"
            elif imp.is_close:
                closeness_text = "⚠️  Close"
            else:
                closeness_text = f"{imp.closeness_score:.2f}"

            # Color code overall importance
            if imp.overall_importance >= 0.7:
                overall_color = "bold green"
            elif imp.overall_importance >= 0.5:
                overall_color = "yellow"
            else:
                overall_color = "dim"

            table.add_row(
                str(rank),
                category,
                status,
                f"{imp.your_value:.1f} vs {imp.opponent_value:.1f}",
                f"{imp.scarcity_score:.2f}",
                closeness_text,
                f"{imp.swing_potential:.2f}",
                f"[{overall_color}]{imp.overall_importance:.2f}[/{overall_color}]"
            )

        console.print(table)
        console.print()

        # Scarcity insights
        console.print("[bold cyan]💎 Category Scarcity Guide[/bold cyan]")
        console.print("[dim]Higher scarcity = harder to find, more valuable to win[/dim]\n")

        very_scarce = [cat for cat, imp in analysis.category_importance.items() if imp.scarcity_score > 0.7]
        scarce = [cat for cat, imp in analysis.category_importance.items() if 0.5 < imp.scarcity_score <= 0.7]
        common = [cat for cat, imp in analysis.category_importance.items() if imp.scarcity_score <= 0.5]

        if very_scarce:
            console.print(f"[bold red]Very Scarce (rare):[/bold red] {', '.join(very_scarce)}")
        if scarce:
            console.print(f"[bold yellow]Scarce (limited):[/bold yellow] {', '.join(scarce)}")
        if common:
            console.print(f"[bold green]Common (plentiful):[/bold green] {', '.join(common)}")

        console.print()

        # Key insights summary
        console.print("[bold cyan]📋 Strategic Summary[/bold cyan]\n")

        close_count = len(analysis.close_categories)
        very_close_count = len(analysis.very_close_categories)
        swing_count = len(analysis.swing_categories)

        console.print(f"  • [yellow]{very_close_count}[/yellow] categories are very close (within 5%)")
        console.print(f"  • [yellow]{close_count}[/yellow] categories are close (within 10%)")
        console.print(f"  • [blue]{swing_count}[/blue] categories have high swing potential")
        console.print(f"  • [green]{len(analysis.categories_to_prioritize)}[/green] categories to prioritize")
        console.print(f"  • [dim]{len(analysis.categories_to_ignore)}[/dim] categories to ignore")
        console.print()

        # Most important categories
        console.print("[bold]🏆 Top 5 Most Important Categories:[/bold]")
        for i, cat in enumerate(analysis.most_important, 1):
            imp = analysis.category_importance[cat]
            status = "🟢" if imp.you_winning else "🔴"
            console.print(f"  {i}. {status} [bold]{cat}[/bold] (importance: {imp.overall_importance:.2f})")

        console.print()

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
