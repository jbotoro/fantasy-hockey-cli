"""Formatting functions for the matchup command output."""

from typing import Dict, List, Optional

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table


def display_prediction_table(console: Console, prediction: object) -> None:
    """Display the matchup prediction summary and category-by-category table."""
    console.print(f"[bold]Matchup Prediction - Week {prediction.week}[/bold]")
    console.print(f"{prediction.team_name} vs {prediction.opponent_name}\n")

    # Overall prediction
    console.print(f"[bold green]Projected Wins:[/bold green] {prediction.projected_wins}")
    console.print(f"[bold red]Projected Losses:[/bold red] {prediction.projected_losses}")
    console.print(f"[bold yellow]Projected Ties:[/bold yellow] {prediction.projected_ties}")
    console.print(f"[bold]Confidence:[/bold] {prediction.confidence:.1%}\n")

    # Category breakdown
    table = Table(title="Category-by-Category Prediction (Enhanced)", show_header=True)
    table.add_column("Category", style="cyan")
    table.add_column("Your Team", style="green", justify="right")
    table.add_column("Opponent", style="red", justify="right")
    table.add_column("Winner", style="yellow")
    table.add_column("Margin", style="magenta", justify="right")
    table.add_column("Confidence", style="blue", justify="right")

    for category, pred in prediction.category_predictions.items():
        team_val = pred["team_value"]
        opp_val = pred["opponent_value"]
        winner = pred["winner"]
        margin = pred["margin"]
        confidence = pred.get("confidence", 0.5)

        winner_display = "YOU" if winner == "team" else ("OPP" if winner == "opponent" else "TIE")
        winner_color = "green" if winner == "team" else ("red" if winner == "opponent" else "yellow")

        if confidence >= 0.7:
            conf_color = "green"
        elif confidence >= 0.5:
            conf_color = "yellow"
        else:
            conf_color = "red"

        table.add_row(
            category,
            f"{team_val:.1f}",
            f"{opp_val:.1f}",
            f"[{winner_color}]{winner_display}[/{winner_color}]",
            f"{margin:.1f}",
            f"[{conf_color}]{confidence:.0%}[/{conf_color}]"
        )

    console.print(table)
    console.print()

    # Win probability
    if prediction.projected_wins > prediction.projected_losses:
        console.print(f"[bold green]✓ You are projected to WIN this matchup![/bold green]")
    elif prediction.projected_losses > prediction.projected_wins:
        console.print(f"[bold red]✗ You are projected to LOSE this matchup.[/bold red]")
    else:
        console.print(f"[bold yellow]= Matchup projected to TIE.[/bold yellow]")

    console.print()


def display_playoff_lineup_leverage(
    console: Console,
    roster: list,
    schedule: Dict[int, int],
    prediction: object,
) -> None:
    """Display must-start and sit-candidate flags for playoff mode.

    Identifies players whose start/sit decision has outsized impact based on
    schedule density and production rate.

    Args:
        roster: Your team's roster (PlayerStats list).
        schedule: {player_id: games_remaining} for the week.
        prediction: MatchupPrediction with category_predictions.
    """
    must_start: List = []
    sit_candidates: List = []

    for player in roster:
        games = schedule.get(player.player_id, 0)
        ppg = 0.0
        if player.games_played > 0 and hasattr(player, "points"):
            ppg = player.points / player.games_played

        if games >= 4:
            must_start.append((player, games, "heavy schedule"))
        elif games >= 3 and ppg > 0.7:
            must_start.append((player, games, "high-impact producer"))
        elif games <= 1:
            sit_candidates.append((player, games, "minimal games"))
        elif games == 2 and ppg < 0.4:
            sit_candidates.append((player, games, "low production + light schedule"))

    if not must_start and not sit_candidates:
        return

    console.print(
        Panel(
            "[bold]Playoff Lineup Leverage[/bold]",
            border_style="red",
            padding=(0, 1),
        )
    )

    if must_start:
        table = Table(
            title="MUST-START", show_header=True, box=box.SIMPLE,
            title_style="bold green",
        )
        table.add_column("Player", style="green", width=22)
        table.add_column("Team", style="yellow", width=5)
        table.add_column("Pos", style="magenta", width=5)
        table.add_column("Games", style="bold green", width=6)
        table.add_column("Why", style="white", width=30)
        for player, games, reason in must_start:
            table.add_row(
                player.player_name, player.team, player.position,
                str(games), reason,
            )
        console.print(table)

    if sit_candidates:
        table = Table(
            title="SIT CANDIDATES", show_header=True, box=box.SIMPLE,
            title_style="bold red",
        )
        table.add_column("Player", style="red", width=22)
        table.add_column("Team", style="yellow", width=5)
        table.add_column("Pos", style="magenta", width=5)
        table.add_column("Games", style="dim", width=6)
        table.add_column("Why", style="white", width=30)
        for player, games, reason in sit_candidates:
            table.add_row(
                player.player_name, player.team, player.position,
                str(games), reason,
            )
        console.print(table)

    console.print()


def display_simulation_results(
    console: Console,
    results: Dict,
) -> None:
    """Display Monte Carlo simulation results and category probability table."""
    console.print("[bold]Simulation Results:[/bold]\n")
    console.print(f"[green]Your Win Probability:[/green] {results['team_win_probability']:.1%}")
    console.print(f"[red]Opponent Win Probability:[/red] {results['opponent_win_probability']:.1%}")
    console.print(f"[yellow]Tie Probability:[/yellow] {results['tie_probability']:.1%}\n")

    console.print(f"[bold]Expected Category Wins:[/bold]")
    console.print(f"  Your Team: {results['expected_team_wins']:.1f}")
    console.print(f"  Opponent: {results['expected_opponent_wins']:.1f}\n")

    # Category probabilities table
    table = Table(title="Category Win Probabilities", show_header=True)
    table.add_column("Category", style="cyan")
    table.add_column("You Win %", style="green", justify="right")
    table.add_column("Opp Win %", style="red", justify="right")
    table.add_column("Tie %", style="yellow", justify="right")

    for category, probs in list(results['category_probabilities'].items())[:8]:
        table.add_row(
            category,
            f"{probs['team_win_prob']:.1%}",
            f"{probs['opponent_win_prob']:.1%}",
            f"{probs['tie_prob']:.1%}"
        )

    console.print(table)
    console.print()
