"""Mathematical utility functions for safe operations."""

from typing import Union


def safe_divide(
    numerator: Union[int, float],
    denominator: Union[int, float],
    default: Union[int, float] = 0.0
) -> float:
    """
    Safely divide two numbers, returning a default value if denominator is zero.

    Args:
        numerator: The numerator
        denominator: The denominator
        default: Value to return if denominator is zero (default: 0.0)

    Returns:
        Result of division or default value if denominator is zero

    Examples:
        >>> safe_divide(10, 2)
        5.0
        >>> safe_divide(10, 0)
        0.0
        >>> safe_divide(10, 0, default=None)
        None
        >>> safe_divide(7, 3)
        2.333...
    """
    if denominator == 0:
        return default
    return numerator / denominator


def safe_percentage(
    part: Union[int, float],
    total: Union[int, float],
    default: Union[int, float] = 0.0
) -> float:
    """
    Safely calculate a percentage, returning a default value if total is zero.

    Args:
        part: The part value
        total: The total value
        default: Value to return if total is zero (default: 0.0)

    Returns:
        Percentage (0.0-1.0) or default value if total is zero

    Examples:
        >>> safe_percentage(25, 100)
        0.25
        >>> safe_percentage(10, 0)
        0.0
        >>> safe_percentage(3, 4)
        0.75
    """
    return safe_divide(part, total, default)


def safe_average(
    total: Union[int, float],
    count: Union[int, float],
    default: Union[int, float] = 0.0
) -> float:
    """
    Safely calculate an average, returning a default value if count is zero.

    Args:
        total: The sum of values
        count: The number of values
        default: Value to return if count is zero (default: 0.0)

    Returns:
        Average value or default if count is zero

    Examples:
        >>> safe_average(100, 10)
        10.0
        >>> safe_average(15, 0)
        0.0
        >>> safe_average(7, 3)
        2.333...
    """
    return safe_divide(total, count, default)
