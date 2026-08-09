"""Base analyzer class."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class BaseAnalyzer(ABC):
    """Base class for all analyzers."""

    def __init__(self, name: str = None):
        """
        Initialize analyzer.

        Args:
            name: Analyzer name for logging
        """
        self.name = name or self.__class__.__name__
        self.logger = get_logger(f"{__name__}.{self.name}")

    @abstractmethod
    def analyze(self, *args, **kwargs) -> Any:
        """
        Perform analysis.

        Returns:
            Analysis results
        """
        pass

    def log_analysis_start(self, **params):
        """Log analysis start with parameters."""
        param_str = ", ".join(f"{k}={v}" for k, v in params.items())
        self.logger.info(f"{self.name} analysis started: {param_str}")

    def log_analysis_complete(self, result_count: int = None):
        """Log analysis completion."""
        msg = f"{self.name} analysis completed"
        if result_count is not None:
            msg += f": {result_count} results"
        self.logger.info(msg)
