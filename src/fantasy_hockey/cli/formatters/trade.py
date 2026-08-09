"""Formatting functions for the trade command output."""

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


def display_trade_evaluation(console: Console, evaluation: object) -> None:
    """Display trade evaluation results with recommendation, category impact, and analysis."""
    # Overall recommendation panel
    if evaluation.recommendation == "ACCEPT":
        color = "green"
        icon = "✅"
    elif evaluation.recommendation == "REJECT":
        color = "red"
        icon = "❌"
    else:
        color = "yellow"
        icon = "🤔"

    rec_text = Text()
    rec_text.append(f"{icon} {evaluation.recommendation}", style=f"bold {color}")
    rec_text.append(f" ({evaluation.confidence} confidence)", style=color)

    console.print(Panel(rec_text, title="[bold]Recommendation[/bold]", border_style=color))
    console.print()

    # Net value summary
    console.print("[bold]Overall Value:[/bold]")
    if evaluation.net_value_z_score > 0:
        console.print(f"  Net gain: [green]+{evaluation.net_value_z_score:.2f}[/green] (composite z-score)")
    elif evaluation.net_value_z_score < 0:
        console.print(f"  Net loss: [red]{evaluation.net_value_z_score:.2f}[/red] (composite z-score)")
    else:
        console.print(f"  Even trade: [yellow]{evaluation.net_value_z_score:.2f}[/yellow]")
    console.print()

    # Category summary
    console.print("[bold]Category Impact:[/bold]")
    console.print(f"  Categories won before: {evaluation.categories_won_before}/{evaluation.total_categories}")
    console.print(f"  Categories won after:  {evaluation.categories_won_after}/{evaluation.total_categories}")

    if evaluation.net_categories_change > 0:
        console.print(f"  Net change: [green]+{evaluation.net_categories_change}[/green] 📈")
    elif evaluation.net_categories_change < 0:
        console.print(f"  Net change: [red]{evaluation.net_categories_change}[/red] 📉")
    else:
        console.print(f"  Net change: [yellow]{evaluation.net_categories_change}[/yellow]")
    console.print()

    # Category details table
    table = Table(title="Category-by-Category Analysis", show_header=True)
    table.add_column("Category", style="cyan")
    table.add_column("Before", justify="right")
    table.add_column("Players Out", justify="right")
    table.add_column("Players In", justify="right")
    table.add_column("Net Change", justify="right")
    table.add_column("After", justify="right")
    table.add_column("Status", justify="center")

    for category, impact in evaluation.category_impacts.items():
        before_val = f"{impact.current_value:.1f}"
        out_val = f"-{impact.players_out_contribution:.1f}"
        in_val = f"+{impact.players_in_contribution:.1f}"

        if impact.net_change > 0.5:
            net_val = f"[green]+{impact.net_change:.1f}[/green]"
        elif impact.net_change < -0.5:
            net_val = f"[red]{impact.net_change:.1f}[/red]"
        else:
            net_val = f"[yellow]{impact.net_change:.1f}[/yellow]"

        after_val = f"{impact.new_value:.1f}"

        if impact.flipped:
            if impact.flip_direction == "loss_to_win":
                status = "🔄 [green]W[/green]"
            else:
                status = "🔄 [red]L[/red]"
        elif impact.currently_winning:
            if impact.new_winning:
                status = "[green]W→W[/green]"
            else:
                status = "[yellow]W→?[/yellow]"
        else:
            if impact.new_winning:
                status = "[green]L→W[/green]"
            else:
                status = "[red]L→L[/red]"

        table.add_row(
            category,
            before_val,
            out_val,
            in_val,
            net_val,
            after_val,
            status
        )

    console.print(table)
    console.print()

    # Flipped categories
    if evaluation.categories_flipped:
        console.print("[bold]🔄 Categories Flipped:[/bold]")
        for cat in evaluation.categories_flipped:
            impact = evaluation.category_impacts[cat]
            if impact.flip_direction == "loss_to_win":
                console.print(f"  • {cat}: [red]L[/red] → [green]W[/green] ✅")
            else:
                console.print(f"  • {cat}: [green]W[/green] → [red]L[/red] ⚠️")
        console.print()

    # Strengths and weaknesses
    if evaluation.strengths_gained:
        console.print("[bold green]💪 Strengths Gained:[/bold green]")
        for cat in evaluation.strengths_gained:
            console.print(f"  • {cat}")
        console.print()

    if evaluation.weaknesses_created:
        console.print("[bold red]⚠️  Weaknesses Created:[/bold red]")
        for cat in evaluation.weaknesses_created:
            console.print(f"  • {cat}")
        console.print()

    # Reasoning
    console.print("[bold]Analysis:[/bold]")
    for reason in evaluation.reasoning:
        console.print(f"  {reason}")
    console.print()
