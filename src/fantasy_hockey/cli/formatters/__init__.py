"""CLI formatting modules for Rich output rendering."""

from rich.console import Console
from rich.panel import Panel


def display_playoff_banner(console: Console) -> None:
    """Display a playoff mode indicator banner."""
    console.print(
        Panel(
            "[bold red]PLAYOFF MODE[/bold red]  "
            "[white]Win-now optimizations active — "
            "recent form weighted heavily, evaluation horizon collapsed to this week[/white]",
            border_style="red",
            padding=(0, 1),
        )
    )
    console.print()
