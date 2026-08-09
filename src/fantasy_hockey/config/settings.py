"""Application settings and configuration management."""

from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# Get project root directory
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Fantasy Hockey CLI"
    debug: bool = Field(default=False, alias="DEBUG")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Database
    database_url: str = Field(
        default=f"sqlite:///{DATA_DIR}/fantasy_hockey.db",
        alias="DATABASE_URL",
    )

    # Yahoo API
    yahoo_client_id: str = Field(default="", alias="YAHOO_CLIENT_ID")
    yahoo_client_secret: str = Field(default="", alias="YAHOO_CLIENT_SECRET")
    yahoo_redirect_uri: str = Field(
        default="https://localhost:8000/callback",
        alias="YAHOO_REDIRECT_URI",
    )
    yahoo_api_base_url: str = "https://fantasysports.yahooapis.com/fantasy/v2"

    # NHL API
    nhl_api_base_url: str = Field(
        default="https://api-web.nhle.com/v1",
        alias="NHL_API_BASE_URL",
    )

    # Cache
    cache_dir: Path = Field(default=DATA_DIR / "cache", alias="CACHE_DIR")
    cache_ttl_seconds: int = Field(default=3600, alias="CACHE_TTL_SECONDS")

    # Team
    team_name: str = Field(
        default="Toskala my salad",
        alias="FANTASY_TEAM_NAME",
    )

    # Analysis
    default_lookback_days: int = Field(default=14, alias="DEFAULT_LOOKBACK_DAYS")
    streaming_schedule_days: int = Field(default=7, alias="STREAMING_SCHEDULE_DAYS")

    # Playoff Mode — shifts all analysis to win-now optimization
    playoff_mode: bool = Field(default=False, alias="PLAYOFF_MODE")

    # Paths
    data_dir: Path = Field(default=DATA_DIR)
    log_dir: Path = Field(default=DATA_DIR / "logs")

    def __init__(self, **kwargs):
        """Initialize settings and create necessary directories."""
        super().__init__(**kwargs)
        # Ensure directories exist
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    @property
    def database_path(self) -> Path:
        """Get the database file path."""
        if self.database_url.startswith("sqlite:///"):
            return Path(self.database_url.replace("sqlite:///", ""))
        return self.data_dir / "fantasy_hockey.db"


# Global settings instance
settings = Settings()
