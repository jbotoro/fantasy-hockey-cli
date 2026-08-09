"""Formatting functions for the matchup gameday command output."""

from typing import List, Optional

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from fantasy_hockey.core.analyzers.last_day_models import (
    CategoryStatus,
    GamedayAnalysis,
)


_STATUS_STYLE = {
    CategoryStatus.LOCKED_WIN: ("bold green", "LOCKED"),
    CategoryStatus.PROTECT: ("bold yellow", "PROTECT"),
    CategoryStatus.FLIP_TARGET: ("bold cyan", "FLIP"),
    CategoryStatus.CONCEDE: ("dim", "CONCEDE"),
}


def render_gameday_analysis(
    console: Console,
    analysis: GamedayAnalysis,
    opponent_name: str = "Opponent",
    is_playoff: bool = False,
) -> None:
    """Render the full gameday analysis."""
    _display_banner(console, analysis, opponent_name)
    _display_category_board(console, analysis)
    _display_lineup_today(console, analysis)
    _display_goalie_decision(console, analysis)
    _display_opponent_intel(console, analysis, opponent_name)
    if analysis.streaming_strategy:
        _display_streaming_strategy(console, analysis)
    elif analysis.adds_remaining > 0 and analysis.streaming_targets:
        _display_streaming_targets(console, analysis)


def _display_banner(
    console: Console, analysis: GamedayAnalysis, opponent_name: str,
) -> None:
    """Show the gameday banner with current score."""
    day_label = "LAST DAY" if analysis.is_last_day else "GAMEDAY"
    majority = sum(1 for _ in analysis.classifications) // 2 + 1

    lines = [
        f"[bold]Current Score:[/bold] {analysis.current_score}",
        f"[bold]Locked Wins:[/bold] {analysis.locked_wins}  |  "
        f"[bold]In Play:[/bold] {analysis.in_play}  |  "
        f"[bold]Conceded:[/bold] {analysis.locked_losses}",
    ]
    if analysis.wins_needed > 0:
        lines.append(
            f"[bold red]Need {analysis.wins_needed} more win(s) "
            f"to reach {majority}[/bold red]"
        )
    else:
        lines.append("[bold green]On track to WIN the matchup![/bold green]")

    console.print(Panel(
        "\n".join(lines),
        title=f"🏒 {day_label} ANALYSIS — vs {opponent_name}",
        border_style="red" if analysis.wins_needed > 0 else "green",
    ))
    console.print()


def _display_category_board(console: Console, analysis: GamedayAnalysis) -> None:
    """Show the category-by-category board with classifications."""
    table = Table(
        title="📊 Category Board",
        show_header=True,
        box=box.ROUNDED,
    )
    table.add_column("Category", style="white", width=10)
    table.add_column("You", justify="right", width=8)
    table.add_column("Opp", justify="right", width=8)
    table.add_column("Margin", justify="right", width=8)
    table.add_column("Status", width=12)
    table.add_column("Action", width=30)

    # Sort: PROTECT first, then FLIP, then LOCKED, then CONCEDE
    order = {
        CategoryStatus.PROTECT: 0,
        CategoryStatus.FLIP_TARGET: 1,
        CategoryStatus.LOCKED_WIN: 2,
        CategoryStatus.CONCEDE: 3,
    }
    sorted_cats = sorted(
        analysis.classifications.values(),
        key=lambda c: (order.get(c.status, 4), -abs(c.margin)),
    )

    for cls in sorted_cats:
        style, label = _STATUS_STYLE[cls.status]

        # Format values
        if cls.category == "SV%":
            y_str = f"{cls.your_value:.3f}"
            o_str = f"{cls.opponent_value:.3f}"
            m_str = f"{cls.margin:+.3f}"
        elif cls.category == "GAA":
            y_str = f"{cls.your_value:.2f}"
            o_str = f"{cls.opponent_value:.2f}"
            m_str = f"{cls.margin:+.2f}"
        else:
            y_str = f"{cls.your_value:.0f}"
            o_str = f"{cls.opponent_value:.0f}"
            m_str = f"{cls.margin:+.0f}"

        icon = {"LOCKED": "✅", "PROTECT": "🛡️", "FLIP": "🎯", "CONCEDE": "❌"}
        status_str = f"[{style}]{icon.get(label, '')} {label}[/{style}]"

        table.add_row(cls.category, y_str, o_str, m_str, status_str, cls.action)

    console.print(table)
    console.print()


def _display_lineup_today(console: Console, analysis: GamedayAnalysis) -> None:
    """Show your players who play today with per-category leverage."""
    skaters = [c for c in analysis.your_players_today if not c.is_goalie]
    if not skaters:
        console.print("[yellow]No skaters with games today.[/yellow]\n")
        return

    table = Table(
        title=f"🏒 Your Skaters Today ({len(skaters)} active)",
        show_header=True,
        box=box.ROUNDED,
    )
    table.add_column("Player", style="green", width=20)
    table.add_column("Team", style="yellow", width=5)
    table.add_column("Pos", style="magenta", width=6)
    table.add_column("Leverage", style="cyan", width=8)
    table.add_column("Helps (PROTECT / FLIP)", width=35)

    for contrib in skaters:
        p = contrib.player
        helps_str = ", ".join(contrib.helps_categories[:6]) if contrib.helps_categories else "—"
        table.add_row(
            p.player_name,
            p.team,
            p.position,
            f"{contrib.gameday_leverage:.2f}",
            helps_str,
        )

    console.print(table)
    console.print("[dim]Leverage = sum of per-game rates in actionable categories. Higher = more impactful.[/dim]\n")


def _display_goalie_decision(console: Console, analysis: GamedayAnalysis) -> None:
    """Show goalie start/sit recommendation with B2B detection."""
    if not analysis.goalie_recommendations:
        return

    console.print("[bold cyan]🥅 Goalie Decision[/bold cyan]\n")

    for rec in analysis.goalie_recommendations:
        p = rec.player

        if rec.recommendation == "START":
            border = "green"
            icon = "✅"
        elif rec.recommendation == "LIKELY_BACKUP":
            border = "yellow"
            icon = "⚠️"
        elif rec.recommendation == "RISKY":
            border = "yellow"
            icon = "⚡"
        else:
            border = "dim"
            icon = "🪑"

        lines = []
        for reason in rec.reasoning:
            lines.append(f"  {reason}")

        header = f"{icon} {p.player_name} ({p.team}) — {rec.recommendation}"
        console.print(Panel(
            "\n".join(lines),
            title=header,
            border_style=border,
        ))
    console.print()


def _display_opponent_intel(
    console: Console, analysis: GamedayAnalysis, opponent_name: str,
) -> None:
    """Show opponent intelligence: who plays today, recent streaming adds."""
    intel = analysis.opponent_intel
    lines: List[str] = []

    opp_skaters = [c for c in intel.players_today if not c.is_goalie]
    opp_goalies = [c for c in intel.players_today if c.is_goalie]

    if opp_skaters:
        names = [f"{c.player.player_name} ({c.player.team})" for c in opp_skaters[:8]]
        lines.append(
            f"[bold]{len(opp_skaters)} skaters active today:[/bold] "
            + ", ".join(names)
        )
    else:
        lines.append("[green]No opponent skaters play today![/green]")

    if opp_goalies:
        for c in opp_goalies:
            lines.append(
                f"[bold]Goalie:[/bold] {c.player.player_name} ({c.player.team})"
            )

    # Flag streaming adds that play today
    if intel.streaming_adds_today:
        for name in intel.streaming_adds_today:
            lines.append(
                f"[red]⚠️ {name} — recently added, STREAMING against you today[/red]"
            )

    # Recent moves summary
    if intel.recent_adds:
        add_strs = [
            f"{t['player_name']} ({t.get('days_ago', '?')}d ago)"
            for t in intel.recent_adds[:3]
        ]
        lines.append(f"\n[dim]Recent adds: {', '.join(add_strs)}[/dim]")
    if intel.recent_drops:
        drop_strs = [
            f"{t['player_name']} ({t.get('days_ago', '?')}d ago)"
            for t in intel.recent_drops[:3]
        ]
        lines.append(f"[dim]Recent drops: {', '.join(drop_strs)}[/dim]")

    # Show which PROTECT categories opponent threatens
    threatened: List[str] = []
    for c in opp_skaters + opp_goalies:
        for cat in c.helps_categories:
            if cat not in threatened:
                threatened.append(cat)
    if threatened:
        lines.append(
            f"\n[yellow]Threatens your:[/yellow] {', '.join(threatened[:8])}"
        )

    console.print(Panel(
        "\n".join(lines),
        title=f"👀 {opponent_name} — Opponent Intelligence",
        border_style="magenta",
    ))
    console.print()


def _display_streaming_strategy(console: Console, analysis: GamedayAnalysis) -> None:
    """Show strategic streaming plan: win path + recommended pickups."""
    strategy = analysis.streaming_strategy
    if not strategy:
        return

    # Difficulty styling
    diff_style = {
        "POSSIBLE": ("green", "POSSIBLE"),
        "TOUGH": ("yellow", "TOUGH"),
        "LONGSHOT": ("red", "LONGSHOT"),
    }
    d_color, d_label = diff_style.get(strategy.difficulty, ("white", strategy.difficulty))

    # Win path panel
    lines: List[str] = [
        f"[bold]Need {strategy.wins_needed} more win(s) "
        f"to reach majority ({strategy.majority}/{len(analysis.classifications)})[/bold]",
        f"[bold]Difficulty:[/bold] [{d_color}]{d_label}[/{d_color}]",
        "",
        f"[bold]Win Path:[/bold] {strategy.path_description}",
    ]

    if strategy.stretch_targets:
        lines.append(
            f"[dim]Stretch targets (close CONCEDEs): "
            f"{', '.join(strategy.stretch_targets)}[/dim]"
        )

    # Show target categories with context
    lines.append("")
    lines.append("[bold]Target Categories:[/bold]")
    for cat in strategy.target_categories:
        cls = analysis.classifications.get(cat)
        if not cls:
            continue
        if cls.status == CategoryStatus.FLIP_TARGET:
            if cat in ("SV%", "GAA"):
                lines.append(f"  🎯 {cat}: you {cls.your_value:.3f} vs {cls.opponent_value:.3f} "
                             f"(gap: {cls.margin:+.3f}) — [cyan]FLIP[/cyan]")
            else:
                lines.append(f"  🎯 {cat}: you {cls.your_value:.0f} vs {cls.opponent_value:.0f} "
                             f"(gap: {cls.margin:+.0f}) — [cyan]FLIP[/cyan]")
        elif cls.margin == 0:
            lines.append(f"  ⚔️  {cat}: TIED at {cls.your_value:.0f} "
                         f"— [yellow]any production wins[/yellow]")
        else:
            lines.append(f"  🛡️  {cat}: leading by {cls.margin:+.0f} "
                         f"— [green]HOLD[/green]")

    border = "red" if strategy.difficulty == "LONGSHOT" else "yellow"
    console.print(Panel(
        "\n".join(lines),
        title=f"🚨 Streaming Strategy ({strategy.adds_remaining} add(s) remaining)",
        border_style=border,
    ))
    console.print()

    # Recommended pickups table
    if not strategy.recommended_adds:
        console.print("[dim]No suitable streaming targets found for today.[/dim]\n")
        return

    use_count = min(len(strategy.recommended_adds), strategy.adds_remaining)
    table = Table(
        title=f"📥 Recommended Pickups (use {use_count} of {strategy.adds_remaining} adds)",
        show_header=True,
        box=box.ROUNDED,
    )
    table.add_column("Player", style="green", no_wrap=True)
    table.add_column("Team", style="yellow", no_wrap=True)
    table.add_column("Pos", style="magenta", no_wrap=True)
    table.add_column("Score", style="cyan", justify="right", no_wrap=True)
    table.add_column("Targets")
    table.add_column("Key Rates (/gm)")

    for target in strategy.recommended_adds:
        p = target.player
        # Show which target categories this FA helps
        target_helps = [c for c in target.helps_categories
                        if c in strategy.target_categories or c in strategy.stretch_targets]
        helps_str = ", ".join(target_helps[:5]) if target_helps else ", ".join(target.helps_categories[:5])

        # Show top per-game rates in target categories
        target_rates = [
            (cat, target.per_game_rates.get(cat, 0))
            for cat in target_helps if target.per_game_rates.get(cat, 0) > 0
        ]
        target_rates.sort(key=lambda x: -x[1])
        rates_str = ", ".join(f"{c}: {r:.1f}" for c, r in target_rates[:3])

        table.add_row(
            p.player_name,
            p.team,
            p.position,
            f"{target.leverage_score:.2f}",
            helps_str,
            rates_str,
        )

    console.print(table)
    console.print(
        "[dim]Score = weighted sum of per-game rates in win-path categories. "
        "Higher = more impact on flipping the matchup.[/dim]\n"
    )


def _display_streaming_targets(console: Console, analysis: GamedayAnalysis) -> None:
    """Show top streaming pickup targets for today only."""
    table = Table(
        title=f"📥 Streaming Targets ({analysis.adds_remaining} add(s) remaining)",
        show_header=True,
        box=box.ROUNDED,
    )
    table.add_column("Player", style="green", width=20)
    table.add_column("Team", style="yellow", width=5)
    table.add_column("Pos", style="magenta", width=6)
    table.add_column("Leverage", style="cyan", width=8)
    table.add_column("Helps", width=30)

    for target in analysis.streaming_targets[:5]:
        p = target.player
        helps = ", ".join(target.helps_categories[:5])
        table.add_row(
            p.player_name,
            p.team,
            p.position,
            f"{target.leverage_score:.2f}",
            helps,
        )

    console.print(table)
    console.print()
