"""Waiver wire ranking CLI commands."""

import typer
from rich.console import Console
from rich.table import Table

from fantasy_hockey.core.analyzers.waiver_ranker import WaiverWireRanker
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.core.models import PlayerStats

app = typer.Typer(help="Waiver wire ranking commands")
console = Console()


@app.command("rank")
def rank_waiver_wire(
    position: str = typer.Option(None, help="Filter by position (C, LW, RW, D, G)"),
    category: str = typer.Option(None, help="Rank by specific category (G, A, etc.)"),
    top_n: int = typer.Option(25, help="Number of players to show"),
    sample: bool = typer.Option(False, "--sample", is_flag=True, help="Use sample data instead of real Yahoo data"),
):
    """Rank available free agents by value."""
    console.print(f"\n[bold cyan]🎯 Waiver Wire Rankings[/bold cyan]")

    if position:
        console.print(f"Position: {position}")
    if category:
        console.print(f"Category: {category}")
    console.print(f"Top: {top_n}\n")

    try:
        # Try to use real Yahoo data if authenticated
        yahoo_service = YahooDataService()
        use_sample = sample if isinstance(sample, bool) else (sample == "True" or sample == "true" or sample == True)
        use_real_data = not use_sample

        available = []
        league_players = []

        if use_real_data and yahoo_service.is_authenticated():
            console.print("[green]✓ Using your Yahoo Fantasy data[/green]\n")

            # Get free agents (fetch ALL available)
            all_free_agents = yahoo_service.get_free_agents(position=position, fetch_all=True)

            # Filter out IR players and players with too few games (small sample size)
            MIN_GAMES_PLAYED = 10
            available = [
                p for p in all_free_agents
                if not p.is_injured
                and p.status not in ['IR', 'IR+', 'O', 'Out', 'SUSP']
                and p.games_played >= MIN_GAMES_PLAYED
            ][:top_n]  # Take top N after filtering

            if len(all_free_agents) > len(available):
                injured_count = len([p for p in all_free_agents if p.is_injured or p.status in ['IR', 'IR+', 'O', 'Out', 'SUSP']])
                small_sample_count = len([p for p in all_free_agents if p.games_played < MIN_GAMES_PLAYED and not p.is_injured])
                console.print(f"[dim]Filtered out: {injured_count} injured, {small_sample_count} with <{MIN_GAMES_PLAYED} GP[/dim]\n")

            # Get roster for z-score normalization
            roster = yahoo_service.get_roster()
            league_players = roster + available  # Combine for better z-score context

            if not available:
                console.print("[yellow]⚠️  Could not fetch free agents, using sample data[/yellow]\n")
                use_real_data = False
            else:
                console.print(f"[green]✓ Loaded {len(available)} free agents[/green]\n")

        if not use_real_data or not yahoo_service.is_authenticated():
            if not yahoo_service.is_authenticated():
                console.print("[yellow]⚠️  Not authenticated. Run: fantasy-hockey auth login[/yellow]")
            console.print("[yellow]⚠️  Using sample data[/yellow]\n")

            available = [
                PlayerStats(1, "FA Player A", "TOR", "C", 20, goals=15, assists=20, points=35),
                PlayerStats(2, "FA Player B", "BOS", "C", 20, goals=12, assists=18, points=30),
                PlayerStats(3, "FA Player C", "MTL", "LW", 18, goals=10, assists=15, points=25),
                PlayerStats(4, "FA Player D", "OTT", "D", 20, goals=5, assists=18, points=23),
            ]
            league_players = available

        ranker = WaiverWireRanker()

        if category:
            # Rank by specific category
            rankings = ranker.rank_by_category(available, league_players, category, top_n)

            table = Table(title=f"Top {category} Performers", show_header=True)
            table.add_column("Rank", style="cyan", width=6)
            table.add_column("Player", style="green", width=25)
            table.add_column("Team", style="yellow", width=6)
            table.add_column("Pos", style="magenta", width=5)
            table.add_column(f"{category} Z-Score", style="blue", width=12)

            for i, (player, z_score) in enumerate(rankings, 1):
                table.add_row(
                    str(i),
                    player.player_name,
                    player.team,
                    player.position,
                    f"{z_score:.2f}"
                )
        else:
            # Overall rankings
            rankings = ranker.analyze(
                available, league_players, position_filter=position, top_n=top_n
            )

            table = Table(title="Overall Value Rankings", show_header=True)
            table.add_column("Rank", style="cyan", width=6)
            table.add_column("Player", style="green", width=25)
            table.add_column("Team", style="yellow", width=6)
            table.add_column("Pos", style="magenta", width=5)
            table.add_column("GP", style="blue", width=5)
            table.add_column("Value", style="cyan", width=10)

            for i, (player, score, z_scores) in enumerate(rankings, 1):
                table.add_row(
                    str(i),
                    player.player_name,
                    player.team,
                    player.position,
                    str(player.games_played),
                    f"{score:.2f}"
                )

        console.print(table)

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        raise typer.Exit(1)


@app.command("specialists")
def find_specialists(
    categories: str = typer.Argument(help="Comma-separated categories (e.g., 'G,A,PPP')"),
    min_z: float = typer.Option(1.0, help="Minimum z-score threshold"),
    sample: bool = typer.Option(False, "--sample", is_flag=True, help="Use sample data instead of real Yahoo data"),
):
    """Find category specialists on waiver wire."""
    console.print(f"\n[bold cyan]⭐ Category Specialists[/bold cyan]")
    console.print(f"Categories: {categories}")
    console.print(f"Min Z-Score: {min_z}\n")

    try:
        cats = [c.strip() for c in categories.split(",")]

        # Try to use real Yahoo data if authenticated
        yahoo_service = YahooDataService()
        use_sample = sample if isinstance(sample, bool) else (sample == "True" or sample == "true" or sample == True)
        use_real_data = not use_sample

        available = []
        league_players = []

        if use_real_data and yahoo_service.is_authenticated():
            console.print("[green]✓ Using your Yahoo Fantasy data[/green]\n")

            # Get free agents (fetch ALL available)
            all_free_agents = yahoo_service.get_free_agents(fetch_all=True)

            # Filter out IR players and players with too few games (small sample size)
            MIN_GAMES_PLAYED = 10
            available = [
                p for p in all_free_agents
                if not p.is_injured
                and p.status not in ['IR', 'IR+', 'O', 'Out', 'SUSP']
                and p.games_played >= MIN_GAMES_PLAYED
            ][:50]  # Take top 50 after filtering

            if len(all_free_agents) > len(available):
                injured_count = len([p for p in all_free_agents if p.is_injured or p.status in ['IR', 'IR+', 'O', 'Out', 'SUSP']])
                small_sample_count = len([p for p in all_free_agents if p.games_played < MIN_GAMES_PLAYED and not p.is_injured])
                console.print(f"[dim]Filtered out: {injured_count} injured, {small_sample_count} with <{MIN_GAMES_PLAYED} GP[/dim]\n")

            # Get roster for z-score normalization
            roster = yahoo_service.get_roster()
            league_players = roster + available

            if not available:
                console.print("[yellow]⚠️  Could not fetch free agents, using sample data[/yellow]\n")
                use_real_data = False
            else:
                console.print(f"[green]✓ Loaded {len(available)} free agents[/green]\n")

        if not use_real_data or not yahoo_service.is_authenticated():
            if not yahoo_service.is_authenticated():
                console.print("[yellow]⚠️  Not authenticated. Run: fantasy-hockey auth login[/yellow]")
            console.print("[yellow]⚠️  Using sample data[/yellow]\n")

            available = [
                PlayerStats(1, "Goal Scorer", "TOR", "LW", 20, goals=25, assists=10),
                PlayerStats(2, "Playmaker", "BOS", "C", 20, goals=8, assists=30),
            ]
            league_players = available

        ranker = WaiverWireRanker()
        specialists = ranker.find_category_specialists(
            available, league_players, cats, min_z
        )

        for category, players in specialists.items():
            if players:
                console.print(f"[bold]{category} Specialists:[/bold]")
                for player, z_score in players[:5]:
                    console.print(f"  • {player.player_name} ({player.team}): {z_score:.2f}")
                console.print()

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
