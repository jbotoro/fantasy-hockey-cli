"""Formatting functions for the insights command output."""

from typing import List

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table


def display_category_importance(
    console: Console,
    analysis: object,
    categories: List[str],
) -> None:
    """Display the full category importance analysis output.

    Includes: strategic insights panel, categories to ignore, importance table,
    scarcity guide, strategic summary, and top-5 ranking.
    """
    # Strategic insights
    if analysis.categories_to_prioritize:
        priority_text: List[str] = []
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

    # Categories to ignore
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

    sorted_cats = sorted(
        analysis.category_importance.items(),
        key=lambda x: x[1].overall_importance,
        reverse=True
    )

    for rank, (category, imp) in enumerate(sorted_cats, 1):
        if imp.you_winning:
            status = f"🟢 +{imp.margin_percentage:.0%}"
        else:
            status = f"🔴 -{imp.margin_percentage:.0%}"

        if imp.is_very_close:
            closeness_text = "🔥 VERY CLOSE"
        elif imp.is_close:
            closeness_text = "⚠️  Close"
        else:
            closeness_text = f"{imp.closeness_score:.2f}"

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
