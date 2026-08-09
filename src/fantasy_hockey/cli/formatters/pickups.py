"""Formatting functions for the pickups command output."""

from typing import Dict, List, Optional

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from fantasy_hockey.config.settings import settings
from fantasy_hockey.core.analyzers.ir_analyzer import IRSlotAnalyzer
from fantasy_hockey.utils.trend_visualizer import get_trend_indicator_from_fields
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

# Tier labels (H.10, ADR-0001): the Total Score is an ordinal ranking key with
# no stable unit, so the headline shows rank + tier; the numeric score lives
# only in the detail panel.
TIER_ELITE = "Elite target"
TIER_STRONG = "Strong add"
TIER_MARGINAL = "Marginal"
TIER_WATCH = "Watch list"

# σ-bands within the rendered pool
_TIER_ELITE_MIN_Z = 1.0
_TIER_STRONG_MIN_Z = 0.3
_TIER_MARGINAL_MIN_Z = -0.3


def split_by_position(recommendations: List) -> tuple:
    """Split recommendations into (skaters, goalies), order preserved.

    ADR-0003: goalies rank in a separate section — goalie WEV divides over
    fewer categories and schedules count team games, not expected starts, so
    cross-position score comparison is not honest.
    """
    skaters = [r for r in recommendations if r.player.position != "G"]
    goalies = [r for r in recommendations if r.player.position == "G"]
    return skaters, goalies


def assign_tiers(recommendations: List) -> Dict[int, str]:
    """Assign σ-band tier labels within the rendered pool (H.10).

    Inactive players are always Watch list — a flagged data-quality problem
    can't be an Elite target no matter the score.
    """
    tiers: Dict[int, str] = {}
    scores = [r.total_score for r in recommendations if not r.is_inactive]

    mean = sum(scores) / len(scores) if scores else 0.0
    variance = (
        sum((s - mean) ** 2 for s in scores) / len(scores) if scores else 0.0
    )
    std = variance ** 0.5

    for rec in recommendations:
        if rec.is_inactive:
            tiers[rec.player.player_id] = TIER_WATCH
            continue

        z = (rec.total_score - mean) / std if std > 0 else 0.0
        if z >= _TIER_ELITE_MIN_Z:
            tiers[rec.player.player_id] = TIER_ELITE
        elif z >= _TIER_STRONG_MIN_Z:
            tiers[rec.player.player_id] = TIER_STRONG
        elif z >= _TIER_MARGINAL_MIN_Z:
            tiers[rec.player.player_id] = TIER_MARGINAL
        else:
            tiers[rec.player.player_id] = TIER_WATCH

    return tiers


def render_category_insights(console: Console, category_analysis: object) -> None:
    """Render category importance insights panel."""
    importance_info: List[str] = []
    if category_analysis.categories_to_prioritize:
        priority_cats = [cat for cat, _ in category_analysis.categories_to_prioritize[:3]]
        importance_info.append(f"🎯 [bold]Priority:[/bold] {', '.join(priority_cats)}")

    very_scarce = [
        cat for cat, imp in category_analysis.category_importance.items()
        if imp.scarcity_score > 0.8
    ][:3]
    if very_scarce:
        importance_info.append(f"💎 [bold]Most Valuable:[/bold] {', '.join(very_scarce)}")

    if category_analysis.very_close_categories:
        importance_info.append(
            f"🔥 [bold]Very Close:[/bold] "
            f"{', '.join(category_analysis.very_close_categories[:3])}"
        )

    if importance_info:
        console.print(Panel(
            "\n".join(importance_info),
            title="📊 Category Importance Insights",
            border_style="yellow",
            subtitle="Pickups weighted by these priorities",
        ))
        console.print()


def render_matchup_strategy(
    console: Console,
    data: object,
    ctx: object,
    league_categories: List[str],
) -> None:
    """Render matchup strategy panel with swingable/lockable categories."""
    key_matchups = ctx.predictor.identify_key_matchups(ctx.prediction, threshold=0.15)
    swing_cats: List[str] = []
    lock_cats: List[str] = []
    dont_chase_cats: List[str] = []

    for cat in league_categories:
        if cat in ctx.matchup_context.losing_categories:
            is_swingable = any(km["category"] == cat for km in key_matchups)
            if is_swingable:
                swing_cats.append(cat)
            else:
                dont_chase_cats.append(cat)
        elif cat in ctx.matchup_context.close_categories:
            swing_cats.append(cat)
        elif cat in ctx.matchup_context.winning_categories:
            is_close_win = any(km["category"] == cat for km in key_matchups)
            if is_close_win:
                lock_cats.append(cat)

    context_info: List[str] = []
    if swing_cats:
        context_info.append(
            f"🎯 [bold green]Target these (can flip!):[/bold green] "
            f"{', '.join(swing_cats[:5])}"
        )
    if lock_cats:
        context_info.append(
            f"🛡️  [bold yellow]Protect lead:[/bold yellow] {', '.join(lock_cats[:5])}"
        )
    if dont_chase_cats:
        context_info.append(
            f"🚫 [dim]Don't chase (too far behind):[/dim] {', '.join(dont_chase_cats[:5])}"
        )

    if ctx.matchup_context.losing_categories:
        cats = ", ".join(ctx.matchup_context.losing_categories[:5])
        context_info.append(f"\n📉 [red]Currently losing:[/red] {cats}")
    if ctx.matchup_context.close_categories:
        cats = ", ".join(ctx.matchup_context.close_categories[:5])
        context_info.append(f"⚖️  [yellow]Close:[/yellow] {cats}")
    if ctx.matchup_context.opponent_weaknesses:
        cats = ", ".join(ctx.matchup_context.opponent_weaknesses[:5])
        context_info.append(f"💡 [green]Opponent weak in:[/green] {cats}")

    if context_info:
        console.print(Panel(
            "\n".join(context_info),
            title="🎯 Matchup Strategy",
            border_style="cyan",
        ))
        console.print()


def render_opponent_activity(console: Console, data: object) -> None:
    """Render opponent recent transactions panel."""
    if not data.opponent_team_key:
        return

    try:
        opponent_moves = data.yahoo_service.get_opponent_transactions(
            data.opponent_team_key, days=7
        )
        if not opponent_moves:
            return

        activity_lines: List[str] = []
        adds = [m for m in opponent_moves if m["type"] == "add"][:3]
        drops = [m for m in opponent_moves if m["type"] == "drop"][:3]

        if adds:
            add_strs = [
                f"{m['player_name']} ({','.join(m['positions'][:2])}) - {m['days_ago']}d ago"
                for m in adds
            ]
            activity_lines.append(f"[green]📥 Recent adds:[/green] {'; '.join(add_strs)}")
        if drops:
            drop_strs = [
                f"{m['player_name']} ({','.join(m['positions'][:2])}) - {m['days_ago']}d ago"
                for m in drops
            ]
            activity_lines.append(f"[red]📤 Recent drops:[/red] {'; '.join(drop_strs)}")

        if activity_lines:
            console.print(Panel(
                "\n".join(activity_lines),
                title=f"👀 {data.opponent_name} Activity (Last 7 Days)",
                border_style="magenta",
            ))
            console.print()
    except Exception as e:
        logger.debug(f"Non-critical fetch failed: {e}")


def render_ir_analysis(console: Console, data: object) -> None:
    """Run and render IR slot analysis."""
    ir_analyzer = IRSlotAnalyzer()
    league_players = data.your_roster + data.opponent_roster
    ir_analysis = ir_analyzer.analyze_ir_slots(
        roster=data.your_roster,
        league_players=league_players,
        free_agents=data.available_players,
        z_scores=None,
        ir_slots_total=2,
    )

    if ir_analysis.used_ir_slots > 0:
        display_ir_analysis(console, ir_analysis)


def render_recommendations_table(console: Console, recommendations: list) -> None:
    """Render recommendations: skater section, then goalie section (ADR-0003).

    Sections never interleave — goalie scores are not comparable to skater
    scores (team games ≠ expected starts). Headline shows rank + tier (H.10);
    the numeric ordinal score lives in the detail panel.
    """
    skaters, goalies = split_by_position(recommendations)

    if skaters:
        _render_section_table(
            console, skaters, title=f"🏆 Top {len(skaters)} Skater Pickups"
        )
    if goalies:
        _render_section_table(
            console, goalies,
            title=f"🥅 Goalie Pickups (ranked separately — start counts are team-level)",
        )


def _render_section_table(console: Console, recommendations: list, title: str) -> None:
    """Render one ranked section of the recommendations output."""
    tiers = assign_tiers(recommendations)

    table = Table(
        title=title,
        show_header=True,
        box=box.ROUNDED,
    )
    table.add_column("#", style="cyan", width=3)
    table.add_column("Player", style="green", width=20)
    table.add_column("Team", style="yellow", width=5)
    table.add_column("Pos", style="magenta", width=5)
    table.add_column("Games", style="blue", width=10)
    table.add_column("Tier", style="cyan", width=16)
    table.add_column("Status", style="white", width=10)
    table.add_column("Primary Reason", style="white", width=35)

    for i, rec in enumerate(recommendations, 1):
        trend_indicator = get_trend_indicator_from_fields(
            is_hot_streak=rec.is_hot_streak,
            is_cold_streak=rec.is_cold_streak,
            trend_direction=rec.trend_direction,
            trend_acceleration=rec.trend_acceleration,
            detailed=False,
        )

        if rec.is_hot_streak:
            status = f"{trend_indicator} HOT"
        elif rec.is_cold_streak:
            status = f"{trend_indicator} COLD"
        elif rec.is_trending:
            status = f"📈 Trending"
        elif rec.consistency_score > 0.7:
            status = f"{trend_indicator} Steady"
        else:
            status = trend_indicator

        player_display = rec.player.player_name
        if not settings.playoff_mode:
            # Hold/Stream classification only applies in regular season
            if rec.hold_classification == "Stream":
                player_display = f"🔄 {player_display}"
            elif rec.hold_classification == "Hold":
                player_display = f"📌 {player_display}"

        has_bench = rec.startable_games is not None and rec.bench_games > 0
        raw_games = (
            f"{rec.startable_games}/{rec.games_this_week}"
            if has_bench
            else str(rec.games_this_week)
        )
        # Playoff mode: highlight by STARTABLE games (not total) since that's what matters
        effective = rec.startable_games if has_bench else rec.games_this_week
        if settings.playoff_mode and rec.plays_today:
            games_str = f"[bold green]{raw_games} TODAY[/bold green]"
        elif settings.playoff_mode and effective >= 4:
            games_str = f"[bold green]{raw_games}[/bold green]"
        elif settings.playoff_mode and effective <= 2:
            games_str = f"[dim]{raw_games}[/dim]"
        else:
            games_str = raw_games

        # Tier headline (H.10) — show swing-category count alongside when present
        tier = tiers.get(rec.player.player_id, TIER_MARGINAL)
        if rec.is_inactive:
            tier_str = f"[red]⚠ {tier}[/red]"
        elif rec.category_wins_impact > 0:
            tier_str = f"{tier} ({rec.category_wins_impact} cats)"
        else:
            tier_str = tier

        table.add_row(
            str(i),
            player_display,
            rec.player.team,
            rec.player.position,
            games_str,
            tier_str,
            status,
            rec.primary_reason[:35],
        )

    console.print(table)
    console.print()


def render_detailed_breakdown(
    console: Console,
    top_recs: list,
    include_trends: bool,
) -> None:
    """Render detailed analysis panels for top recommendations."""
    console.print("[bold cyan]📋 Detailed Analysis (Top 3)[/bold cyan]\n")

    for i, rec in enumerate(top_recs, 1):
        player_header = (
            f"#{i} {rec.player.player_name} ({rec.player.team} - {rec.player.position})"
        )
        if rec.is_hot_streak:
            player_header += " 🔥"
        if rec.is_trending:
            player_header += " 📈"

        breakdown: List[str] = []
        if rec.category_wins_impact > 0:
            breakdown.append(
                f"[bold]Total Score:[/bold] {rec.total_score:.2f} "
                f"(helps in {rec.category_wins_impact} swing categories)"
            )
        else:
            breakdown.append(f"[bold]Total Score:[/bold] {rec.total_score:.2f}")
        breakdown.append(f"  • Base Value: {rec.base_value:.2f}")
        if rec.startable_games is not None and rec.bench_games > 0:
            breakdown.append(
                f"  • Schedule: {rec.games_this_week} games "
                f"([yellow]can start {rec.startable_games}[/yellow])"
            )
        else:
            breakdown.append(
                f"  • Schedule: {rec.schedule_score:.2f} ({rec.games_this_week} games)"
            )
        form_label = "Recent Form" if include_trends else "Performance Edge"
        breakdown.append(f"  • {form_label}: {rec.recent_form_score:+.2f}")
        breakdown.append(f"  • Category Fit: {rec.category_alignment_score:.2f}")

        # Top projected stats (raw per_game * games, not weighted)
        stats_source = rec.projected_stats if rec.projected_stats else rec.category_impacts
        top_cats = sorted(
            stats_source.items(), key=lambda x: abs(x[1]), reverse=True
        )[:3]
        breakdown.append(f"\n[bold]Projected Weekly Stats:[/bold]")
        for cat, value in top_cats:
            color = "green" if value > 0 else "red"
            breakdown.append(f"  • {cat}: [{color}]{value:+.2f}[/{color}]")

        # Drop recommendation
        if rec.best_drop_candidate:
            breakdown.append(f"\n[bold]Drop Recommendation:[/bold]")
            breakdown.append(f"  • Drop: {rec.best_drop_candidate}")
            color = "green" if rec.net_value_gain > 0 else "red"
            breakdown.append(f"  • This Week Gain: [{color}]{rec.net_value_gain:+.2f}[/{color}]")

            if rec.drop_season_value > 0:
                sv_color = "yellow" if rec.drop_is_high_value else "dim"
                breakdown.append(
                    f"  • Drop's Season Value: [{sv_color}]{rec.drop_season_value:.2f}[/{sv_color}]"
                )
            if rec.drop_warning:
                breakdown.append(f"  [yellow]{rec.drop_warning}[/yellow]")

        # Slot warning
        if rec.slot_warning:
            breakdown.append(f"\n  [yellow]⚠️ {rec.slot_warning}[/yellow]")

        # Inactivity warning
        if rec.is_inactive:
            breakdown.append(
                f"\n  [red]⚠️ Limited recent activity — may be scratched/inactive[/red]"
            )

        # Schedule outlook
        if settings.playoff_mode:
            # Playoff mode: focus on THIS matchup's startable games, not future weeks
            today_tag = " — [bold green]plays today[/bold green]" if rec.plays_today else ""
            if rec.startable_games is not None and rec.bench_games > 0:
                breakdown.append(
                    f"\n[bold]📅 This Matchup:[/bold] "
                    f"[yellow]{rec.startable_games} startable of "
                    f"{rec.games_this_week} games[/yellow]{today_tag}"
                )
            else:
                breakdown.append(
                    f"\n[bold]📅 This Matchup:[/bold] "
                    f"{rec.games_this_week} games (all startable){today_tag}"
                )
        elif rec.future_games:
            # Regular season: show multi-week outlook with hold/stream classification
            outlook_str = (
                f"{rec.games_this_week} → {rec.future_games[0]} → {rec.future_games[1]}"
            )
            if rec.hold_classification == "Hold":
                breakdown.append(
                    f"\n[bold]📅 Schedule Outlook:[/bold] "
                    f"[green]{outlook_str} games (next 3 weeks) - Good long-term[/green]"
                )
            elif rec.hold_classification == "Stream":
                breakdown.append(
                    f"\n[bold]📅 Schedule Outlook:[/bold] "
                    f"[yellow]{outlook_str} games (next 3 weeks) - Stream candidate[/yellow]"
                )
            else:
                breakdown.append(
                    f"\n[bold]📅 Schedule Outlook:[/bold] "
                    f"{outlook_str} games (next 3 weeks)"
                )

        # Reasoning
        breakdown.append(f"\n[bold]Why this pickup?[/bold]")
        for reason in rec.detailed_reasoning[:4]:
            breakdown.append(f"  {reason}")

        console.print(Panel(
            "\n".join(breakdown),
            title=player_header,
            border_style="green" if i == 1 else "yellow",
        ))
        console.print()


def display_category_standings(
    console: Console,
    your_projections: dict,
    opponent_projections: dict,
    matchup_context: object,
    categories: list,
) -> None:
    """Display detailed category-by-category standings table."""
    standings_table = Table(
        title="📊 Category-by-Category Standings",
        show_header=True,
        box=box.ROUNDED,
        border_style="cyan",
    )

    standings_table.add_column("Category", style="white", width=10)
    standings_table.add_column("You", style="cyan", width=12, justify="right")
    standings_table.add_column("Opp", style="magenta", width=12, justify="right")
    standings_table.add_column("Margin", style="white", width=12, justify="right")
    standings_table.add_column("Status", style="white", width=15)

    for category in categories:
        your_val = your_projections.get(category, 0.0)
        opp_val = opponent_projections.get(category, 0.0)
        margin = your_val - opp_val

        if category in matchup_context.losing_categories:
            status = "📉 Losing"
            status_style = "red"
        elif category in matchup_context.close_categories:
            status = "⚖️  Close"
            status_style = "yellow"
        else:
            status = "✅ Winning"
            status_style = "green"

        if category in ["SV%"]:
            your_str = f"{your_val:.3f}"
            opp_str = f"{opp_val:.3f}"
            margin_str = f"{margin:+.3f}"
        elif category in ["GAA"]:
            your_str = f"{your_val:.2f}"
            opp_str = f"{opp_val:.2f}"
            if margin < 0:
                margin_str = f"[green]{margin:.2f}[/green]"
            else:
                margin_str = f"[red]+{margin:.2f}[/red]"
        else:
            your_str = f"{your_val:.1f}"
            opp_str = f"{opp_val:.1f}"
            if abs(margin) >= 10:
                margin_str = f"{margin:+.0f}"
            else:
                margin_str = f"{margin:+.1f}"

        if category != "GAA":
            if margin > 0:
                margin_str = f"[green]{margin_str}[/green]"
            elif margin < 0:
                margin_str = f"[red]{margin_str}[/red]"
            else:
                margin_str = f"[dim]{margin_str}[/dim]"

        standings_table.add_row(
            category,
            your_str,
            opp_str,
            margin_str,
            f"[{status_style}]{status}[/{status_style}]",
        )

    console.print(standings_table)
    console.print()


def display_ir_analysis(console: Console, ir_analysis: object) -> None:
    """Display IR slot analysis with keep scores and swap recommendations."""
    slot_status = f"{ir_analysis.used_ir_slots}/{ir_analysis.total_ir_slots}"
    if ir_analysis.available_ir_slots == 0:
        slot_status += " FULL"
        status_color = "red"
    elif ir_analysis.available_ir_slots == 1:
        status_color = "yellow"
    else:
        status_color = "green"

    ir_table = Table(
        title=f"🏥 IR Slot Status: [{status_color}]{slot_status}[/{status_color}]",
        show_header=True,
        box=box.ROUNDED,
        border_style="yellow",
    )

    ir_table.add_column("Player", style="cyan", width=20)
    ir_table.add_column("Return", style="white", width=12)
    ir_table.add_column("Keep Score", style="green", width=15)
    ir_table.add_column("Rec", style="yellow", width=18)
    ir_table.add_column("Quality", style="dim", width=8)

    for ir_player_analysis in ir_analysis.ir_players:
        player = ir_player_analysis.player
        keep_score = ir_player_analysis.keep_score

        if keep_score >= 80:
            score_color = "green"
            score_emoji = "✅"
        elif keep_score >= 60:
            score_color = "yellow"
            score_emoji = "⚠️"
        elif keep_score >= 40:
            score_color = "orange"
            score_emoji = "⚠️"
        else:
            score_color = "red"
            score_emoji = "❌"

        days = ir_player_analysis.days_until_return
        if days <= 7:
            return_str = f"{days}d (soon!)"
        elif days <= 21:
            return_str = f"{days}d (~{days//7}w)"
        else:
            return_str = f"{days}d (long-term)"

        rec = ir_player_analysis.recommendation
        if "HOLD" in rec:
            rec_display = f"[green]{rec}[/green]"
        elif "EVAL" in rec:
            rec_display = f"[yellow]{rec}[/yellow]"
        else:
            rec_display = f"[red]{rec}[/red]"

        quality = ir_player_analysis.quality_score
        if quality >= 35:
            quality_str = "Elite"
        elif quality >= 25:
            quality_str = "Good"
        elif quality >= 15:
            quality_str = "Average"
        else:
            quality_str = "Below Avg"

        ir_table.add_row(
            player.player_name,
            return_str,
            f"[{score_color}]{score_emoji} {keep_score}/100[/{score_color}]",
            rec_display,
            quality_str,
        )

    console.print(ir_table)

    console.print("\n[bold]💡 IR Analysis Details:[/bold]\n")
    for ir_player_analysis in ir_analysis.ir_players:
        player_name = ir_player_analysis.player.player_name
        console.print(f"  [cyan]• {player_name}:[/cyan]")
        for reason in ir_player_analysis.reasoning:
            console.print(f"    {reason}")
        console.print()

    if ir_analysis.ir_swap_recommendations:
        console.print("[bold yellow]🔄 IR Swap Opportunities:[/bold yellow]\n")

        for i, swap in enumerate(ir_analysis.ir_swap_recommendations[:3], 1):
            drop_player = swap["drop"]
            pickup_player = swap["pickup"]
            net_benefit = swap["net_benefit"]
            explanation = swap["explanation"]

            console.print(
                f"  [bold]#{i}[/bold] Drop [red]{drop_player.player_name}[/red] → "
                f"Pickup [green]{pickup_player.player_name}[/green]"
            )
            console.print(f"     Net benefit: [cyan]+{net_benefit:.1f}[/cyan] value")
            console.print(f"     [dim]{explanation}[/dim]\n")
    else:
        console.print("[dim]No IR swap opportunities found (hold current IR players)[/dim]\n")

    console.print()
