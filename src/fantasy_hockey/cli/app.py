"""Main CLI application entry point."""

import typer
from rich.console import Console
from rich.table import Table

from fantasy_hockey.config.settings import settings
from fantasy_hockey.utils.logger import logger

app = typer.Typer(
    name="fantasy-hockey",
    help="Fantasy Hockey Strategy CLI - Analyze matchups and optimize your team",
    add_completion=False,
)

console = Console()


@app.command()
def version():
    """Show version information."""
    console.print("[bold green]Fantasy Hockey CLI v0.1.0[/bold green]")
    console.print(f"Python: {settings.app_name}")


@app.command()
def status():
    """Show application status and configuration."""
    table = Table(title="Application Status", show_header=True)
    table.add_column("Setting", style="cyan")
    table.add_column("Value", style="green")

    table.add_row("App Name", settings.app_name)
    table.add_row("Debug Mode", str(settings.debug))
    table.add_row("Log Level", settings.log_level)
    table.add_row("Database", str(settings.database_path))
    table.add_row("Cache Directory", str(settings.cache_dir))
    table.add_row("Data Directory", str(settings.data_dir))

    console.print(table)


@app.command()
def init():
    """Initialize the database."""
    from fantasy_hockey.db.connection import init_db

    try:
        console.print("[yellow]Initializing database...[/yellow]")
        init_db()
        console.print("[bold green]✓ Database initialized successfully![/bold green]")
        console.print(f"Database location: {settings.database_path}")
    except Exception as e:
        console.print(f"[bold red]✗ Database initialization failed: {e}[/bold red]")
        raise typer.Exit(1)


# Import command modules
from fantasy_hockey.cli.commands import (
    alerts,
    compare,
    draft,
    insights,
    intel,
    lineup,
    matchup,
    pickups,
    schedule,
    stream,
    trade,
    waiver,
)

# Create subcommand groups
auth_app = typer.Typer(help="Authentication commands")
app.add_typer(auth_app, name="auth")

# Add analyzer commands
app.add_typer(stream.app, name="stream")
app.add_typer(waiver.app, name="waiver")
app.add_typer(pickups.app, name="pickups")
app.add_typer(insights.app, name="insights")
app.add_typer(lineup.app, name="lineup")
app.add_typer(matchup.app, name="matchup")
app.add_typer(trade.app, name="trade")
app.add_typer(schedule.app, name="schedule")
app.add_typer(compare.app, name="compare")
app.add_typer(alerts.app, name="alerts")
app.add_typer(draft.app, name="draft")
app.add_typer(intel.app, name="intel")


@auth_app.command("login")
def auth_login():
    """Authenticate with Yahoo Fantasy Sports."""
    from fantasy_hockey.api.yahoo.auth import YahooOAuthManager

    try:
        console.print("[bold yellow]Starting Yahoo authentication...[/bold yellow]")
        console.print("\n[cyan]You will need:[/cyan]")
        console.print("1. A Yahoo account")
        console.print("2. Yahoo Developer App credentials (Client ID & Secret)")
        console.print("\nIf you don't have credentials yet:")
        console.print("→ Visit https://developer.yahoo.com/apps/")
        console.print("→ Create a new app")
        console.print(f"→ Set redirect URI to: {settings.yahoo_redirect_uri}\n")

        if not typer.confirm("Do you have your Yahoo API credentials configured in .env?"):
            console.print("\n[yellow]Please configure your credentials in .env and try again.[/yellow]")
            console.print("Run: cp .env.example .env")
            console.print("Then edit .env with your credentials")
            raise typer.Exit(0)

        oauth_manager = YahooOAuthManager()
        oauth_manager.authenticate()

        console.print("\n[bold green]✓ Authentication successful![/bold green]")
        console.print("You can now use Yahoo Fantasy API features.")

    except Exception as e:
        console.print(f"\n[bold red]✗ Authentication failed: {e}[/bold red]")
        raise typer.Exit(1)


@auth_app.command("logout")
def auth_logout():
    """Remove stored authentication tokens."""
    from fantasy_hockey.api.yahoo.auth import YahooOAuthManager

    try:
        oauth_manager = YahooOAuthManager()
        oauth_manager.logout()
        console.print("[bold green]✓ Logged out successfully[/bold green]")
    except Exception as e:
        console.print(f"[bold red]✗ Logout failed: {e}[/bold red]")
        raise typer.Exit(1)


@auth_app.command("status")
def auth_status():
    """Check authentication status."""
    from fantasy_hockey.api.yahoo.auth import YahooOAuthManager

    try:
        oauth_manager = YahooOAuthManager()
        is_authenticated = oauth_manager.is_authenticated()

        if is_authenticated:
            console.print("[bold green]✓ Authenticated[/bold green]")
            console.print("You have a valid Yahoo OAuth token.")
        else:
            console.print("[bold yellow]✗ Not authenticated[/bold yellow]")
            console.print("Run 'fantasy-hockey auth login' to authenticate")

    except Exception as e:
        console.print(f"[bold red]Error checking status: {e}[/bold red]")


# Cache management commands
cache_app = typer.Typer(help="Cache management commands")
app.add_typer(cache_app, name="cache")


@cache_app.command("clear")
def cache_clear(
    cache_type: str = typer.Option(None, "--type", "-t", help="Specific cache type to clear (e.g., free_agents, games_played)"),
    force: bool = typer.Option(False, "--force", "-f", help="Skip confirmation"),
):
    """Clear cached data to force fresh API calls."""
    from fantasy_hockey.services.cache_manager import CacheManager
    from fantasy_hockey.config.constants import CACHE_TTL

    try:
        if cache_type and cache_type not in CACHE_TTL:
            console.print(f"[red]Unknown cache type: {cache_type}[/red]")
            console.print(f"[dim]Valid types: {', '.join(CACHE_TTL.keys())}[/dim]")
            raise typer.Exit(1)

        target = cache_type if cache_type else "ALL"

        if not force:
            if not typer.confirm(f"Clear {target} cache? This will force fresh API calls."):
                console.print("[yellow]Cancelled[/yellow]")
                raise typer.Exit(0)

        cache = CacheManager()
        cache.clear(cache_type)

        console.print(f"[bold green]✓ Cache cleared: {target}[/bold green]")
        console.print("[dim]Next command will fetch fresh data from APIs[/dim]")

    except Exception as e:
        console.print(f"[bold red]✗ Failed to clear cache: {e}[/bold red]")
        raise typer.Exit(1)


@cache_app.command("status")
def cache_status():
    """Show cache status and TTL settings."""
    from fantasy_hockey.config.constants import CACHE_TTL

    table = Table(title="Cache Settings", show_header=True)
    table.add_column("Cache Type", style="cyan")
    table.add_column("TTL", style="green")
    table.add_column("Description", style="dim")

    descriptions = {
        "roster": "Your team roster",
        "free_agents": "Available free agent pool",
        "games_played": "NHL games played per player",
        "player_id_mapping": "Yahoo → NHL player ID mappings",
        "schedule": "NHL game schedules",
        "matchup": "Weekly matchup data",
        "league_settings": "League configuration",
        "league_teams": "Teams in league",
        "user_leagues": "Your fantasy leagues",
        "player_stats": "Player statistics",
        "standings": "NHL standings",
    }

    for cache_type, ttl in sorted(CACHE_TTL.items()):
        hours = ttl / 3600
        if hours >= 24:
            ttl_str = f"{hours/24:.0f} days"
        elif hours >= 1:
            ttl_str = f"{hours:.0f} hours"
        else:
            ttl_str = f"{ttl/60:.0f} min"

        table.add_row(cache_type, ttl_str, descriptions.get(cache_type, ""))

    console.print(table)
    console.print("\n[dim]Use 'fantasy-hockey cache clear' to force fresh data[/dim]")


# Test command for Yahoo API
@app.command()
def test_yahoo():
    """Test Yahoo API connection (requires authentication)."""
    from fantasy_hockey.api.yahoo.client import YahooFantasyClient

    try:
        console.print("[yellow]Testing Yahoo API connection...[/yellow]")

        client = YahooFantasyClient()

        if not client.is_authenticated():
            console.print("[bold red]✗ Not authenticated[/bold red]")
            console.print("Run 'fantasy-hockey auth login' first")
            raise typer.Exit(1)

        console.print("[green]✓ Authentication valid[/green]")
        console.print("[yellow]Fetching your leagues...[/yellow]")

        leagues = client.get_user_leagues()

        if leagues:
            console.print(f"\n[bold green]✓ Found {len(leagues)} league(s):[/bold green]\n")

            table = Table(show_header=True)
            table.add_column("League Name", style="cyan")
            table.add_column("Season", style="yellow")
            table.add_column("Teams", style="green")
            table.add_column("Week", style="magenta")

            for league in leagues:
                table.add_row(
                    league.get("name", "N/A"),
                    league.get("season", "N/A"),
                    str(league.get("num_teams", "N/A")),
                    str(league.get("current_week", "N/A")),
                )

            console.print(table)
        else:
            console.print("[yellow]No leagues found[/yellow]")

    except Exception as e:
        console.print(f"[bold red]✗ Test failed: {e}[/bold red]")
        import traceback
        console.print(traceback.format_exc())
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
