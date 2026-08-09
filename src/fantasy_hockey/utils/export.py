"""Export utilities for CLI output."""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


def export_recommendations(
    recommendations: List[Any],
    format: str,
    output_path: Optional[str] = None,
) -> str:
    """
    Export pickup recommendations to CSV or JSON.

    Args:
        recommendations: List of recommendation objects
        format: Export format ('csv' or 'json')
        output_path: Optional custom output path. If not provided,
                     generates a timestamped filename in current directory.

    Returns:
        Path to the exported file
    """
    if not recommendations:
        raise ValueError("No recommendations to export")

    # Generate default filename if not provided
    if not output_path:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = f"pickups_{timestamp}.{format}"

    # Convert recommendations to exportable format
    data = []
    for i, rec in enumerate(recommendations, 1):
        row = {
            "rank": i,
            "player_name": rec.player.player_name,
            "team": rec.player.team,
            "position": rec.player.position,
            "games_this_week": rec.games_this_week,
            "total_score": round(rec.total_score, 3),
            "base_value": round(rec.base_value, 3),
            "schedule_score": round(rec.schedule_score, 3),
            "recent_form_score": round(rec.recent_form_score, 3),
            "category_alignment_score": round(rec.category_alignment_score, 3),
            "opponent_target_score": round(rec.opponent_target_score, 3),
            "is_hot_streak": rec.is_hot_streak,
            "is_cold_streak": rec.is_cold_streak,
            "trend_direction": rec.trend_direction or "stable",
            "consistency_score": round(rec.consistency_score, 3),
            "primary_reason": rec.primary_reason,
            "drop_candidate": rec.best_drop_candidate or "",
            "net_value_gain": round(rec.net_value_gain, 3) if rec.net_value_gain else 0,
        }

        # Add top 3 category impacts
        top_impacts = sorted(
            rec.category_impacts.items(),
            key=lambda x: abs(x[1]),
            reverse=True
        )[:3]
        for j, (cat, impact) in enumerate(top_impacts, 1):
            row[f"impact_{j}_category"] = cat
            row[f"impact_{j}_value"] = round(impact, 3)

        data.append(row)

    # Export based on format
    if format.lower() == "csv":
        _export_csv(data, output_path)
    elif format.lower() == "json":
        _export_json(data, output_path)
    else:
        raise ValueError(f"Unsupported format: {format}. Use 'csv' or 'json'.")

    logger.info(f"Exported {len(data)} recommendations to {output_path}")
    return output_path


def _export_csv(data: List[Dict], output_path: str) -> None:
    """Export data to CSV file."""
    if not data:
        return

    fieldnames = list(data[0].keys())

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(data)


def _export_json(data: List[Dict], output_path: str) -> None:
    """Export data to JSON file."""
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def export_trade_analysis(
    analysis: Any,
    format: str,
    output_path: Optional[str] = None,
) -> str:
    """
    Export trade analysis to CSV or JSON.

    Args:
        analysis: Trade analysis result object
        format: Export format ('csv' or 'json')
        output_path: Optional custom output path

    Returns:
        Path to the exported file
    """
    if not output_path:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = f"trade_analysis_{timestamp}.{format}"

    data = {
        "recommendation": analysis.recommendation,
        "confidence": analysis.confidence,
        "net_value_change": round(analysis.net_value_change, 3),
        "give_players": [p.player_name for p in analysis.give_players],
        "receive_players": [p.player_name for p in analysis.receive_players],
        "category_impacts": {
            cat: {
                "before": round(impact.before_value, 3),
                "after": round(impact.after_value, 3),
                "change": round(impact.change, 3),
                "flips_category": impact.flips_category,
            }
            for cat, impact in analysis.category_impacts.items()
        },
        "categories_improved": analysis.categories_improved,
        "categories_hurt": analysis.categories_hurt,
        "categories_flipped": analysis.categories_flipped,
    }

    if format.lower() == "csv":
        # Flatten for CSV
        flat_data = [{
            "recommendation": data["recommendation"],
            "confidence": data["confidence"],
            "net_value_change": data["net_value_change"],
            "give_players": ", ".join(data["give_players"]),
            "receive_players": ", ".join(data["receive_players"]),
            "categories_improved": ", ".join(data["categories_improved"]),
            "categories_hurt": ", ".join(data["categories_hurt"]),
            "categories_flipped": ", ".join(data["categories_flipped"]),
        }]
        _export_csv(flat_data, output_path)
    elif format.lower() == "json":
        _export_json(data, output_path)
    else:
        raise ValueError(f"Unsupported format: {format}. Use 'csv' or 'json'.")

    logger.info(f"Exported trade analysis to {output_path}")
    return output_path


def export_player_comparison(
    players: List[Any],
    stats: Dict[str, Dict],
    format: str,
    output_path: Optional[str] = None,
) -> str:
    """
    Export player comparison to CSV or JSON.

    Args:
        players: List of PlayerStats objects
        stats: Dictionary of computed stats per player
        format: Export format ('csv' or 'json')
        output_path: Optional custom output path

    Returns:
        Path to the exported file
    """
    if not output_path:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = f"player_comparison_{timestamp}.{format}"

    data = []
    for player in players:
        player_stats = stats.get(player.player_name, {})
        row = {
            "player_name": player.player_name,
            "team": player.team,
            "position": player.position,
            "games_played": player.games_played,
            **player_stats
        }
        data.append(row)

    if format.lower() == "csv":
        _export_csv(data, output_path)
    elif format.lower() == "json":
        _export_json(data, output_path)
    else:
        raise ValueError(f"Unsupported format: {format}. Use 'csv' or 'json'.")

    logger.info(f"Exported player comparison to {output_path}")
    return output_path
