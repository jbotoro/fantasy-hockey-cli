"""Custom exceptions for the fantasy hockey application."""


class FantasyHockeyError(Exception):
    """Base exception for all fantasy hockey errors."""

    pass


class ConfigurationError(FantasyHockeyError):
    """Raised when there's a configuration issue."""

    pass


class AuthenticationError(FantasyHockeyError):
    """Raised when authentication fails."""

    pass


class TokenExpiredError(AuthenticationError):
    """Raised when the OAuth token has expired."""

    pass


class APIError(FantasyHockeyError):
    """Base exception for API-related errors."""

    def __init__(self, message: str, status_code: int = None, response_data: dict = None):
        """Initialize API error with optional status code and response data."""
        super().__init__(message)
        self.status_code = status_code
        self.response_data = response_data


class YahooAPIError(APIError):
    """Raised when Yahoo API request fails."""

    pass


class NHLAPIError(APIError):
    """Raised when NHL API request fails."""

    pass


class RateLimitError(APIError):
    """Raised when API rate limit is exceeded."""

    pass


class DatabaseError(FantasyHockeyError):
    """Raised when a database operation fails."""

    pass


class DataNotFoundError(DatabaseError):
    """Raised when requested data is not found in the database."""

    pass


class ValidationError(FantasyHockeyError):
    """Raised when data validation fails."""

    pass


class AnalysisError(FantasyHockeyError):
    """Raised when an analysis operation fails."""

    pass


class InsufficientDataError(AnalysisError):
    """Raised when there's not enough data to perform analysis."""

    pass


class OptimizationError(AnalysisError):
    """Raised when lineup optimization fails."""

    pass
