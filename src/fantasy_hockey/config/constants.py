"""Application constants."""

from typing import Final

# Fantasy Hockey Categories
SKATER_CATEGORIES: Final[list[str]] = [
    "G",    # Goals
    "A",    # Assists
    "PTS",  # Points
    "+/-",  # Plus/Minus
    "PIM",  # Penalty Minutes
    "PPP",  # Power Play Points
    "SHP",  # Short Handed Points
    "SOG",  # Shots on Goal
    "HIT",  # Hits
    "BLK",  # Blocks
]

GOALIE_CATEGORIES: Final[list[str]] = [
    "W",    # Wins
    "GAA",  # Goals Against Average
    "SV%",  # Save Percentage
    "SHO",  # Shutouts
    "SV",   # Saves
]

ALL_CATEGORIES: Final[list[str]] = SKATER_CATEGORIES + GOALIE_CATEGORIES

# Category membership sets (ADR-0002): used to split an arbitrary league-category
# list into skater vs goalie groups for z-score calculation. The lists above are
# default fallbacks; the league's actual categories come from Yahoo settings via
# YahooDataService.get_league_categories().
SKATER_CATEGORY_SET: Final[frozenset[str]] = frozenset([
    "G", "A", "PTS", "+/-", "PIM", "PPG", "PPA", "PPP",
    "SHG", "SHA", "SHP", "SOG", "FW", "HIT", "BLK",
])
GOALIE_CATEGORY_SET: Final[frozenset[str]] = frozenset([
    "W", "GAA", "SV%", "SHO", "SV",
])

# Minimum games played for a player to enter FA analysis (unified — was 5 in the
# analyzer and 10 in the pickups CLI, which silently disagreed)
MIN_GAMES_PLAYED: Final[int] = 10

# Stat Type Classifications
# Counting stats: Accumulate over games, should be divided by GP for per-game averages
COUNTING_STATS: Final[list[str]] = [
    "G",    # Goals
    "A",    # Assists
    "PTS",  # Points
    "PIM",  # Penalty Minutes
    "PPG",  # Power Play Goals
    "PPA",  # Power Play Assists
    "PPP",  # Power Play Points (composite)
    "SHG",  # Short Handed Goals
    "SHA",  # Short Handed Assists
    "SHP",  # Short Handed Points (composite)
    "SOG",  # Shots on Goal
    "HIT",  # Hits
    "BLK",  # Blocks
    "FW",   # Faceoff Wins
    "W",    # Wins (goalie)
    "SV",   # Saves (goalie)
    "SHO",  # Shutouts (goalie)
]

# Rate stats: Already expressed as rates/percentages, should NOT be divided by GP
RATE_STATS: Final[list[str]] = [
    "SV%",  # Save Percentage
    "GAA",  # Goals Against Average
    "+/-",  # Plus/Minus (already a per-game differential)
]

# Inverted stats: Lower values are better (for z-score calculation)
INVERTED_STATS: Final[list[str]] = [
    "GAA",  # Goals Against Average
]

# Player Positions
SKATER_POSITIONS: Final[list[str]] = ["C", "LW", "RW", "D"]
GOALIE_POSITIONS: Final[list[str]] = ["G"]
UTILITY_POSITIONS: Final[list[str]] = ["UTIL", "BN", "IR", "IR+"]
ALL_POSITIONS: Final[list[str]] = (
    SKATER_POSITIONS + GOALIE_POSITIONS + UTILITY_POSITIONS
)

# NHL Teams (as of 2024-25 season)
NHL_TEAMS: Final[list[str]] = [
    "ANA", "ARI", "BOS", "BUF", "CGY", "CAR", "CHI", "COL", "CBJ", "DAL",
    "DET", "EDM", "FLA", "LAK", "MIN", "MTL", "NSH", "NJD", "NYI", "NYR",
    "OTT", "PHI", "PIT", "SJS", "SEA", "STL", "TBL", "TOR", "VAN", "VGK",
    "WPG", "WSH",
]

# Player Status
PLAYER_STATUS: Final[dict[str, str]] = {
    "ACTIVE": "Active",
    "DTD": "Day-to-Day",
    "IR": "Injured Reserve",
    "O": "Out",
    "SUSP": "Suspended",
    "NA": "Not Available",
}

# Cache TTLs (in seconds)
# Optimized for daily use pattern (run once at start of day before games)
CACHE_TTL: Final[dict[str, int]] = {
    "roster": 14400,        # 4 hours - only changes when YOU make a move
    "player_stats": 3600,   # 1 hour - stats update slowly during week
    "player_weekly_stats": 21600,  # 6 hours - past week stats don't change
    "schedule": 21600,      # 6 hours - NHL schedules rarely change mid-day
    "standings": 3600,      # 1 hour - standings update gradually
    "free_agents": 43200,   # 12 hours - pool only changes at waiver processing (overnight)
    "matchup": 3600,        # 1 hour - matchup data updates slowly
    "league_settings": 86400,  # 24 hours - settings rarely change
    "league_teams": 86400,  # 24 hours - teams don't change mid-season
    "user_leagues": 86400,  # 24 hours - user leagues don't change
    "player_id_mapping": 2592000,  # 30 days - player IDs never change
    "games_played": 21600,  # 6 hours - games played updates after each game day
    "transactions": 7200,   # 2 hours - league transactions update frequently
}

# API Rate Limits (requests per second)
RATE_LIMITS: Final[dict[str, float]] = {
    "yahoo": 1.0,   # 1 request per second
    "nhl": 2.0,     # 2 requests per second
}

# Analysis Defaults
DEFAULT_ANALYSIS_WINDOWS: Final[list[int]] = [7, 14, 30]  # days
DEFAULT_SIMULATION_ITERATIONS: Final[int] = 1000
DEFAULT_STREAM_DAYS: Final[int] = 7
DEFAULT_TOP_N_RECOMMENDATIONS: Final[int] = 10

# Z-Score Thresholds
Z_SCORE_EXCELLENT: Final[float] = 2.0
Z_SCORE_VERY_GOOD: Final[float] = 1.5
Z_SCORE_GOOD: Final[float] = 1.0
Z_SCORE_AVERAGE: Final[float] = 0.0
Z_SCORE_BELOW_AVERAGE: Final[float] = -1.0

# League-Average Fallback Values (used when no goalie data available)
LEAGUE_AVG_SV_PCT: Final[float] = 0.900
LEAGUE_AVG_GAA: Final[float] = 3.00

# MoneyPuck Integration
MONEYPUCK_CACHE_TTL: Final[int] = 86400  # 24 hours
MONEYPUCK_SKATER_CSV_URL: Final[str] = (
    "https://moneypuck.com/moneypuck/playerData/seasonSummary/{season}/regular/skaters.csv"
)
MONEYPUCK_GOALIE_CSV_URL: Final[str] = (
    "https://moneypuck.com/moneypuck/playerData/seasonSummary/{season}/regular/goalies.csv"
)

# xG Blending (actual goals vs expected goals)
XG_BLEND_ACTUAL_WEIGHT: Final[float] = 0.5
XG_BLEND_XG_WEIGHT: Final[float] = 0.5

# GSAx Projection
GSAX_MIN_GAMES: Final[int] = 10  # Minimum games for full GSAx adjustment
GSAX_SV_PCT_FLOOR: Final[float] = 0.880
GSAX_SV_PCT_CEILING: Final[float] = 0.940

# σ-based standing bands (ADR-0004): category standing is measured in units of
# the pool's weekly team-total standard deviation, giving one unit-free scale
# for counting AND rate stats. Bands are mutually exclusive by construction:
#   |s| <= TIED_MAX          -> TIED
#   |s| <= CLOSE_MAX         -> LOSING_CLOSE / WINNING_CLOSE
#   |s| <= BIG_MAX           -> LOSING_BIG / WINNING_BIG
#   beyond                   -> LOSING_HUGE / WINNING_BIG (no winning_huge)
STANDING_TIED_MAX_SIGMA: Final[float] = 0.25
STANDING_CLOSE_MAX_SIGMA: Final[float] = 0.75
STANDING_BIG_MAX_SIGMA: Final[float] = 2.0

# Pool-σ estimation inputs: weekly team total ≈ sum of starters' weekly output
DEFAULT_GAMES_PER_WEEK: Final[float] = 3.5
SKATER_STARTER_COUNT: Final[int] = 10
GOALIE_STARTER_COUNT: Final[int] = 2

# Average-type categories: the weekly team value is an average of player rates,
# not a sum (σ shrinks with √n instead of growing)
AVERAGE_TYPE_CATEGORIES: Final[frozenset[str]] = frozenset(["SV%", "GAA"])

# Category marginal values by matchup state (regular season).
# The canonical table consumed by MatchupContext.marginal_values() — shared by
# the waiver analyzer AND the lineup optimizer (H.2: one marginal system).
CATEGORY_MARGINAL_VALUES: Final[dict[str, float]] = {
    "losing_close": 3.0,   # Losing by small margin - can flip!
    "tied": 2.5,           # Tied - small edge wins
    "losing_big": 1.5,     # Losing by a lot - need volume, still matters
    "winning_close": 1.0,  # Winning small - protect lead
    "losing_huge": 0.5,    # Losing by >25% - very hard to flip
    "winning_big": 0.2,    # Winning big - already won, don't need
}

# ---------------------------------------------------------------------------
# Playoff Mode Constants
# When playoff_mode is active, these override regular-season defaults.
# Core philosophy: only this week matters, recent form > season averages,
# schedule density is decisive, risk tolerance drops.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Normalized scoring model (ADR-0001)
# Total Score = w_fa·norm(WEV) − w_drop·norm(drop value) + w_form·norm(form)
# Components z-normalize across the FA pool before weights apply, so a weight
# IS the component's realized influence. Weights are named for what they
# multiply — the old weekly_value/mvor parametrization hid an effective 0.80
# on WEV and a near-zero playoff drop weight.
# ---------------------------------------------------------------------------

WAIVER_COMPONENT_WEIGHTS: Final[dict[str, float]] = {
    "fa_wev": 0.80,       # FA's weekly expected value (normalized)
    "drop_value": 0.30,   # Value surrendered by the drop (subtracted)
    "recent_form": 0.20,  # Trend evidence (redistributed when absent)
}

STREAMING_COMPONENT_WEIGHTS: Final[dict[str, float]] = {
    "fa_wev": 0.85,
    "drop_value": 0.45,   # End of week: who you drop matters most
    "recent_form": 0.15,
}

PLAYOFF_WAIVER_COMPONENT_WEIGHTS: Final[dict[str, float]] = {
    "fa_wev": 0.70,
    "drop_value": 0.25,   # Q11: a bad drop in a knockout week is expensive —
    "recent_form": 0.30,  # near-zero drop sensitivity was an accident
}

PLAYOFF_STREAMING_COMPONENT_WEIGHTS: Final[dict[str, float]] = {
    "fa_wev": 0.75,
    "drop_value": 0.25,
    "recent_form": 0.25,
}

# Additive score adjustments in normalized (σ) units (H.5). Additive offsets
# can never invert on a negative base score the way multipliers did.
TRENDING_OFFSET_PER_ADD: Final[float] = 0.10   # Behavioral hint, not evidence
TRENDING_OFFSET_CAP: Final[float] = 0.30
BENCH_OFFSET_PER_GAME: Final[float] = 0.20     # Real, roughly linear cost
PLAYS_TODAY_OFFSET: Final[float] = 0.25        # Playoff mode only
MULTI_WEEK_HOLD_OFFSET: Final[float] = 0.05
MULTI_WEEK_STREAM_OFFSET: Final[float] = -0.02

# Sample-confidence gate: below this, trend data is treated as absent and the
# recent_form weight redistributes to fa_wev/drop_value (H.6)
TREND_CONFIDENCE_GATE: Final[float] = 0.3

# League Intelligence (spec: .scratch/league-intelligence/spec.md)
PROJECTION_MODEL_VERSION: Final[str] = "phase-h-1"  # bump on scoring-model changes
INTEL_MIN_LEAGUE_OBSERVATIONS: Final[int] = 20   # team-weeks before a league pattern surfaces
INTEL_MIN_SELF_WEEKS: Final[int] = 5             # weeks before self-calibration activates
INTEL_EFFECT_THRESHOLD_SIGMA: Final[float] = 1.5  # binomial-noise deviation to surface
INTEL_CALIBRATION_CAP: Final[float] = 0.15       # ± cap on self-calibration offsets
INTEL_STALENESS_NAG_DAYS: Final[int] = 8
INTEL_PROFILE_SEASON_WINDOW: Final[int] = 2

# z-based Category Impact thresholds (H.8): impacts are z × marginal value —
# one scale for both modes (playoff amplification comes from marginals).
SWING_Z_THRESHOLD: Final[float] = 0.5        # z needed to count a swing category
REASONING_IMPACT_THRESHOLD: Final[float] = 0.5  # "Strong in categories you need"
REASONING_ELITE_THRESHOLD: Final[float] = 2.0   # "⭐ Elite producer"

# Performance analysis — let recent data dominate faster
PLAYOFF_MAX_RECENT_WEIGHT: Final[float] = 0.90   # vs 0.70 regular
PLAYOFF_MIN_SAMPLE_SIZE: Final[int] = 5           # vs 10 regular

# Drop protection — more aggressive drops allowed (only truly elite protected)
PLAYOFF_ELITE_ZSCORE_THRESHOLD: Final[float] = 1.5  # vs 1.0 regular

# Category marginal values — amplified urgency on flippable categories
PLAYOFF_CATEGORY_MARGINAL_VALUES: Final[dict[str, float]] = {
    "losing_close": 5.0,     # vs 3.0 — must flip!
    "tied": 4.0,             # vs 2.5 — edge wins the week
    "losing_big": 2.5,       # vs 1.5 — still worth trying
    "winning_close": 1.5,    # vs 1.0 — protect the lead harder
    "losing_huge": 0.8,      # vs 0.5 — worth a shot in playoffs
    "winning_big": 0.1,      # vs 0.2 — already locked in
}

# Cache TTLs — more aggressive refresh when stakes are highest
PLAYOFF_CACHE_TTL: Final[dict[str, int]] = {
    "roster": 7200,               # 2h (vs 4h)
    "player_stats": 1800,         # 30min (vs 1h)
    "player_weekly_stats": 10800, # 3h (vs 6h)
    "schedule": 10800,            # 3h (vs 6h)
    "standings": 1800,            # 30min (vs 1h)
    "free_agents": 14400,         # 4h (vs 12h)
    "matchup": 1800,              # 30min (vs 1h)
    "league_settings": 86400,     # unchanged
    "league_teams": 86400,        # unchanged
    "user_leagues": 86400,        # unchanged
    "player_id_mapping": 2592000, # unchanged
    "games_played": 7200,         # 2h (vs 6h)
    "transactions": 3600,         # 1h (vs 2h)
}
