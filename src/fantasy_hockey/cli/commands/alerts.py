"""Alert system CLI commands."""

from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from fantasy_hockey.core.alerts.alert_manager import AlertManager, Alert
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

app = typer.Typer(help="Alert system for tracking player changes")
console = Console()


@app.command("check")
def check_alerts(
    roster: bool = typer.Option(True, "--roster/--no-roster", help="Check roster for injury/schedule alerts"),
    watch_list: bool = typer.Option(True, "--watch-list/--no-watch-list", help="Check watch list availability"),
):
    """Check for new alerts (injury changes, availability, etc.)."""
    console.print("\n[bold cyan]🔔 Checking for Alerts[/bold cyan]\n")

    try:
        yahoo_service = YahooDataService()
        if not yahoo_service.is_authenticated():
            console.print("[red]Not authenticated. Run: fantasy-hockey auth login[/red]")
            raise typer.Exit(1)

        manager = AlertManager()
        console.print("[cyan]Scanning for changes...[/cyan]")

        alerts = manager.check_alerts(
            include_roster=roster,
            include_watch_list=watch_list
        )

        if not alerts:
            console.print("\n[green]✓ No new alerts[/green]")
            console.print("[dim]Everything looks good![/dim]\n")
            return

        # Group alerts by priority
        high_priority = [a for a in alerts if a.priority == "high"]
        medium_priority = [a for a in alerts if a.priority == "medium"]
        low_priority = [a for a in alerts if a.priority == "low"]

        console.print(f"\n[bold]Found {len(alerts)} alert(s)[/bold]\n")

        # Show high priority alerts
        if high_priority:
            console.print("[bold red]🚨 HIGH PRIORITY[/bold red]")
            for alert in high_priority:
                _display_alert(alert)
            console.print()

        # Show medium priority alerts
        if medium_priority:
            console.print("[bold yellow]⚠️  ATTENTION[/bold yellow]")
            for alert in medium_priority:
                _display_alert(alert)
            console.print()

        # Show low priority alerts
        if low_priority:
            console.print("[bold blue]ℹ️  INFO[/bold blue]")
            for alert in low_priority:
                _display_alert(alert)
            console.print()

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("watch")
def add_watch(
    player_name: str = typer.Argument(..., help="Player name to watch"),
    reason: Optional[str] = typer.Option(None, "--reason", "-r", help="Why you're watching this player"),
):
    """Add a player to your watch list."""
    console.print(f"\n[cyan]Adding {player_name} to watch list...[/cyan]")

    try:
        # Try to find the player to get more details
        yahoo_service = YahooDataService()
        team = None
        position = None
        player_key = None

        if yahoo_service.is_authenticated():
            try:
                # Search in free agents
                free_agents = yahoo_service.get_free_agents(count=100)
                for fa in free_agents:
                    if player_name.lower() in fa.player_name.lower():
                        team = fa.team
                        position = fa.position
                        player_key = fa.player_key
                        player_name = fa.player_name  # Use exact name
                        break
            except Exception as e:
                logger.debug(f"Failed to fetch alert player details: {e}")

        manager = AlertManager()
        success = manager.add_to_watch_list(
            player_name=player_name,
            team=team,
            position=position,
            reason=reason,
            player_key=player_key
        )

        if success:
            console.print(f"[green]✓ Added {player_name} to watch list[/green]")
            if team:
                console.print(f"[dim]  Team: {team}, Position: {position}[/dim]")
            if reason:
                console.print(f"[dim]  Reason: {reason}[/dim]")
        else:
            console.print(f"[yellow]Already watching {player_name}[/yellow]")

        console.print()

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("unwatch")
def remove_watch(
    player_name: str = typer.Argument(..., help="Player name to remove from watch list"),
):
    """Remove a player from your watch list."""
    console.print(f"\n[cyan]Removing {player_name} from watch list...[/cyan]")

    try:
        manager = AlertManager()
        success = manager.remove_from_watch_list(player_name)

        if success:
            console.print(f"[green]✓ Removed {player_name} from watch list[/green]\n")
        else:
            console.print(f"[yellow]{player_name} was not in watch list[/yellow]\n")

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("list")
def list_watch():
    """Show your watch list."""
    console.print("\n[bold cyan]👀 Watch List[/bold cyan]\n")

    try:
        manager = AlertManager()
        watch_list = manager.get_watch_list()

        if not watch_list:
            console.print("[dim]Your watch list is empty.[/dim]")
            console.print("[dim]Use 'fantasy-hockey alerts watch \"Player Name\"' to add players.[/dim]\n")
            return

        table = Table(
            show_header=True,
            box=box.ROUNDED,
            border_style="cyan"
        )
        table.add_column("Player", style="bold white")
        table.add_column("Team", style="cyan")
        table.add_column("Position", style="green")
        table.add_column("Reason", style="dim")
        table.add_column("Added", style="dim")

        for entry in watch_list:
            added = entry["created_at"].strftime("%Y-%m-%d") if entry["created_at"] else "-"
            table.add_row(
                entry["player_name"],
                entry["team"] or "-",
                entry["position"] or "-",
                entry["reason"] or "-",
                added
            )

        console.print(table)
        console.print(f"\n[dim]Watching {len(watch_list)} player(s)[/dim]\n")

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("clear")
def clear_watch(
    force: bool = typer.Option(False, "--force", "-f", help="Skip confirmation"),
    history_only: bool = typer.Option(False, "--history-only", help="Only clear alert history, keep watch list"),
):
    """Clear watch list and/or alert history."""
    try:
        manager = AlertManager()

        if history_only:
            if not force:
                if not typer.confirm("Clear all alert history?"):
                    console.print("[yellow]Cancelled[/yellow]")
                    raise typer.Exit(0)

            count = manager.clear_alert_history()
            console.print(f"[green]✓ Cleared {count} alert history entries[/green]\n")
        else:
            if not force:
                if not typer.confirm("Clear watch list and alert history?"):
                    console.print("[yellow]Cancelled[/yellow]")
                    raise typer.Exit(0)

            watch_count = manager.clear_watch_list()
            history_count = manager.clear_alert_history()
            console.print(f"[green]✓ Cleared {watch_count} watch list entries[/green]")
            console.print(f"[green]✓ Cleared {history_count} alert history entries[/green]\n")

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)


def _display_alert(alert: Alert) -> None:
    """Display a single alert."""
    # Choose color based on type
    type_colors = {
        "injury_change": "red",
        "now_available": "green",
        "low_games": "yellow",
        "status_change": "cyan",
    }
    color = type_colors.get(alert.alert_type, "white")

    # Choose icon based on type
    type_icons = {
        "injury_change": "🏥",
        "now_available": "🎯",
        "low_games": "📅",
        "status_change": "📊",
    }
    icon = type_icons.get(alert.alert_type, "•")

    console.print(f"  {icon} [{color}]{alert.message}[/{color}]")
    if alert.details:
        console.print(f"     [dim]{alert.details}[/dim]")


if __name__ == "__main__":
    app()
