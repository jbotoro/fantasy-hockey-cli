"""Trend visualization utilities for CLI output."""

from typing import Tuple
from fantasy_hockey.core.analyzers.performance_analyzer import PlayerPerformanceProfile


def get_trend_indicator_from_fields(
    is_hot_streak: bool,
    is_cold_streak: bool,
    trend_direction: str,
    trend_acceleration: float = 0.0,
    detailed: bool = False
) -> str:
    """
    Generate visual trend indicator from individual fields.

    Args:
        is_hot_streak: Whether player is on hot streak
        is_cold_streak: Whether player is on cold streak
        trend_direction: "accelerating", "decelerating", or "stable"
        trend_acceleration: Rate of change (-1 to 1)
        detailed: If True, return multi-character indicator

    Returns:
        String with emoji/arrow trend indicator
    """
    # Create a minimal profile-like object
    class TrendData:
        pass

    data = TrendData()
    data.is_hot_streak = is_hot_streak
    data.is_cold_streak = is_cold_streak
    data.trend_direction = trend_direction
    data.trend_acceleration = trend_acceleration

    if detailed:
        return _get_detailed_indicator(data)
    else:
        return _get_compact_indicator(data)


def get_trend_indicator(profile: PlayerPerformanceProfile, detailed: bool = False) -> str:
    """
    Generate visual trend indicator for a player.

    Combines hot/cold status with trend direction for at-a-glance understanding.

    Args:
        profile: Player performance profile
        detailed: If True, return multi-character indicator. If False, return compact.

    Returns:
        String with emoji/arrow trend indicator

    Examples:
        Hot + Accelerating:    "🔥▲▲▲" (heating up!)
        Hot + Decelerating:    "🔥▼" (cooling off)
        Hot + Stable:          "🔥→" (steady hot)
        Cold + Decelerating:   "❄️▼▼" (ice cold)
        Cold + Accelerating:   "❄️▲" (warming up)
        Neutral + Accelerating: "📈" (trending up)
        Neutral + Decelerating: "📉" (trending down)
        Neutral + Stable:      "→" (steady)
    """
    if detailed:
        return _get_detailed_indicator(profile)
    else:
        return _get_compact_indicator(profile)


def _get_compact_indicator(profile: PlayerPerformanceProfile) -> str:
    """
    Generate compact trend indicator (1-2 characters).

    Used in tables where space is limited.
    """
    # Hot/Cold status
    if profile.is_hot_streak:
        if profile.trend_direction == "accelerating":
            return "🔥▲"  # Hot and heating up
        elif profile.trend_direction == "decelerating":
            return "🔥▼"  # Hot but cooling
        else:
            return "🔥"   # Hot and steady
    elif profile.is_cold_streak:
        if profile.trend_direction == "accelerating":
            return "❄️▲"  # Cold but warming
        elif profile.trend_direction == "decelerating":
            return "❄️▼"  # Cold and getting colder
        else:
            return "❄️"   # Cold and steady
    else:
        # Neutral - show trend direction only
        if profile.trend_direction == "accelerating":
            return "📈"   # Trending up
        elif profile.trend_direction == "decelerating":
            return "📉"   # Trending down
        else:
            return "→"    # Steady/neutral


def _get_detailed_indicator(profile: PlayerPerformanceProfile) -> str:
    """
    Generate detailed trend indicator with multiple arrows.

    Shows strength of trend through repeated arrows.
    Used in detailed views.
    """
    # Determine arrow count based on trend acceleration magnitude
    abs_accel = abs(profile.trend_acceleration)
    if abs_accel > 0.30:
        arrow_count = 3  # Very strong trend
    elif abs_accel > 0.15:
        arrow_count = 2  # Strong trend
    else:
        arrow_count = 1  # Moderate trend

    # Build indicator
    if profile.is_hot_streak:
        if profile.trend_direction == "accelerating":
            arrows = "▲" * arrow_count
            return f"🔥{arrows}"  # Hot and heating up
        elif profile.trend_direction == "decelerating":
            arrows = "▼" * min(arrow_count, 2)  # Limit to 2 for decel
            return f"🔥{arrows}"  # Hot but cooling
        else:
            return "🔥→"  # Hot and steady

    elif profile.is_cold_streak:
        if profile.trend_direction == "accelerating":
            arrows = "▲" * min(arrow_count, 2)  # Limit to 2 for cold
            return f"❄️{arrows}"  # Cold but warming
        elif profile.trend_direction == "decelerating":
            arrows = "▼" * arrow_count
            return f"❄️{arrows}"  # Cold and getting colder
        else:
            return "❄️→"  # Cold and steady

    else:
        # Neutral - show trend direction only
        if profile.trend_direction == "accelerating":
            arrows = "▲" * arrow_count
            return f"📈{arrows}"  # Trending up
        elif profile.trend_direction == "decelerating":
            arrows = "▼" * arrow_count
            return f"📉{arrows}"  # Trending down
        else:
            return "→"  # Steady/neutral


def get_trend_description(profile: PlayerPerformanceProfile) -> str:
    """
    Generate human-readable trend description.

    Args:
        profile: Player performance profile

    Returns:
        String description of trend

    Examples:
        "Hot streak - Heating up! (accelerating +0.35)"
        "Cold streak - Warming up (accelerating +0.12)"
        "Trending upward (+0.18)"
    """
    # Base status
    if profile.is_hot_streak:
        base = "Hot streak"
    elif profile.is_cold_streak:
        base = "Cold streak"
    else:
        base = "Neutral"

    # Direction modifier
    if profile.trend_direction == "accelerating":
        if profile.is_hot_streak:
            direction = "Heating up!"
        elif profile.is_cold_streak:
            direction = "Warming up"
        else:
            direction = "Trending upward"
    elif profile.trend_direction == "decelerating":
        if profile.is_hot_streak:
            direction = "Cooling off"
        elif profile.is_cold_streak:
            direction = "Getting colder"
        else:
            direction = "Trending downward"
    else:
        direction = "Steady"

    # Add acceleration value
    accel_str = f"{profile.trend_acceleration:+.2f}"

    return f"{base} - {direction} ({accel_str})"


def get_trend_sparkline(recent_weeks: list, stat_name: str = "points") -> str:
    """
    Generate ASCII sparkline showing recent performance trend.

    Args:
        recent_weeks: List of PlayerStats (most recent first)
        stat_name: Stat to visualize (default: points)

    Returns:
        String with sparkline characters

    Example:
        [3pts, 1pt, 4pts, 2pts, 5pts] → "▃▁▅▂▇"
    """
    if not recent_weeks:
        return ""

    # Get stat values (reverse to chronological order)
    values = []
    for week in reversed(recent_weeks):
        if week.games_played > 0:
            value = getattr(week, stat_name, 0) / week.games_played
            values.append(value)

    if not values or all(v == 0 for v in values):
        return "━" * len(values)  # Flat line for all zeros

    # Normalize to 0-7 range (8 levels for block characters)
    min_val = min(values)
    max_val = max(values)

    if max_val == min_val:
        # All same value - middle line
        return "▄" * len(values)

    # Map to sparkline characters (8 levels)
    sparkline_chars = " ▁▂▃▄▅▆▇█"

    normalized = []
    for val in values:
        # Normalize to 0-8 range
        norm = int(((val - min_val) / (max_val - min_val)) * 7)
        normalized.append(norm)

    return "".join(sparkline_chars[n] for n in normalized)


def get_consistency_indicator(consistency_score: float) -> Tuple[str, str]:
    """
    Get consistency indicator emoji and label.

    Args:
        consistency_score: Consistency score (0-1)

    Returns:
        Tuple of (emoji, label)

    Examples:
        0.85 → ("💎", "Very Consistent")
        0.65 → ("✅", "Consistent")
        0.45 → ("⚡", "Volatile")
        0.25 → ("🎲", "Unpredictable")
    """
    if consistency_score > 0.8:
        return ("💎", "Very Consistent")
    elif consistency_score > 0.6:
        return ("✅", "Consistent")
    elif consistency_score > 0.4:
        return ("⚡", "Volatile")
    else:
        return ("🎲", "Unpredictable")
