"""Statistical value validators and normalizers for fantasy hockey data."""

from typing import Optional

from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


def validate_save_percentage(value: Optional[float], player_name: str = "Unknown") -> Optional[float]:
    """
    Validate and normalize save percentage.

    SV% should be in the range 0.0-1.0 (e.g., 0.915 for 91.5%).
    Some sources may provide it as 0-100 (e.g., 91.5), which we normalize to 0.0-1.0.

    Args:
        value: Raw save percentage value
        player_name: Player name for logging

    Returns:
        Normalized save percentage (0.0-1.0) or None if invalid

    Examples:
        >>> validate_save_percentage(0.915)
        0.915
        >>> validate_save_percentage(91.5)  # Normalize 0-100 to 0.0-1.0
        0.915
        >>> validate_save_percentage(150.0)  # Invalid
        None
    """
    if value is None:
        return None

    # Normalize if value is in 0-100 range instead of 0.0-1.0
    if value > 1.0:
        if value <= 100.0:
            normalized = value / 100.0
            logger.debug(
                f"{player_name}: Normalized SV% from {value:.1f} to {normalized:.3f}"
            )
            return normalized
        else:
            logger.warning(
                f"{player_name}: Invalid SV% value {value:.3f} (expected 0.0-1.0 or 0-100). "
                "Setting to None."
            )
            return None

    # Value is already in 0.0-1.0 range
    # Typical NHL SV% range: 0.850-0.950
    if value < 0.0 or value > 1.0:
        logger.warning(
            f"{player_name}: SV% {value:.3f} outside expected range (0.0-1.0). "
            "Setting to None."
        )
        return None

    # Flag suspiciously low values (but still keep them)
    if value < 0.800:
        logger.info(
            f"{player_name}: Unusually low SV% {value:.3f} (below 0.800). "
            "This may indicate limited games or poor performance."
        )

    # Flag suspiciously high values (but still keep them)
    if value > 0.970:
        logger.info(
            f"{player_name}: Unusually high SV% {value:.3f} (above 0.970). "
            "This may indicate very limited games or exceptional performance."
        )

    return value


def validate_gaa(value: Optional[float], player_name: str = "Unknown") -> Optional[float]:
    """
    Validate goals against average.

    GAA should typically be in the range 1.5-4.0 for NHL goalies.
    Values outside this range are flagged but still returned.

    Args:
        value: Raw GAA value
        player_name: Player name for logging

    Returns:
        GAA value or None if invalid

    Examples:
        >>> validate_gaa(2.50)
        2.50
        >>> validate_gaa(0.5)  # Flag but keep
        0.5
        >>> validate_gaa(-1.0)  # Invalid
        None
    """
    if value is None:
        return None

    # GAA cannot be negative
    if value < 0.0:
        logger.warning(
            f"{player_name}: Invalid GAA {value:.2f} (cannot be negative). "
            "Setting to None."
        )
        return None

    # Flag suspiciously low values (exceptional performance or small sample)
    if value < 1.5:
        logger.info(
            f"{player_name}: Unusually low GAA {value:.2f} (below 1.5). "
            "This may indicate limited games or exceptional performance."
        )

    # Flag suspiciously high values (poor performance or small sample)
    if value > 4.0:
        logger.info(
            f"{player_name}: High GAA {value:.2f} (above 4.0). "
            "This may indicate limited games or poor performance."
        )

    # Extremely high GAA (likely data error)
    if value > 10.0:
        logger.warning(
            f"{player_name}: Extremely high GAA {value:.2f} (above 10.0). "
            "This is likely a data error. Setting to None."
        )
        return None

    return value


def validate_plus_minus(value: Optional[int], player_name: str = "Unknown") -> Optional[int]:
    """
    Validate plus/minus rating.

    Plus/minus can be positive or negative. Flag extreme values.

    Args:
        value: Raw +/- value
        player_name: Player name for logging

    Returns:
        Plus/minus value or None if invalid

    Examples:
        >>> validate_plus_minus(15)
        15
        >>> validate_plus_minus(-10)
        -10
        >>> validate_plus_minus(100)  # Flag but keep
        100
    """
    if value is None:
        return None

    # Flag extremely positive values (exceptional or data error)
    if value > 50:
        logger.info(
            f"{player_name}: Unusually high +/- {value:+d} (above +50). "
            "This may indicate exceptional performance or a data error."
        )

    # Flag extremely negative values (poor performance or data error)
    if value < -50:
        logger.info(
            f"{player_name}: Unusually low +/- {value:+d} (below -50). "
            "This may indicate poor performance or a data error."
        )

    return value
