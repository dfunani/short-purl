import json
import logging
import os
import sys
from datetime import datetime
from typing import Any

# Disable the uvicorn.error logger
uvicorn_error_logger = logging.getLogger("uvicorn.error")
uvicorn_error_logger.disabled = True


class URLShortenerLogger:
    """Enhanced logger for URL Shortener service with context support"""

    def __init__(
        self, name: str = "url-shortener", context: dict[str, Any] | None = None
    ):
        self.name = name
        self.context = context or {}
        self.logger = logging.getLogger(name)

        # Configure logger if not already configured
        if not self.logger.handlers:
            self._setup_logger()

    def _setup_logger(self) -> None:
        """Setup logger with appropriate handler and formatter"""
        # Get environment
        env = os.getenv("ENVIRONMENT", "development").lower()
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()

        # Set log level
        self.logger.setLevel(getattr(logging, log_level))

        # Create handler
        if env in ["production", "staging"]:
            # Structured JSON logging for production
            handler = logging.StreamHandler(sys.stdout)
            formatter = logging.Formatter(
                "%(message)s"
            )  # JSON will be the full message
        else:
            # Human-readable logging for development
            handler = logging.StreamHandler(sys.stderr)
            formatter = logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )

        handler.setFormatter(formatter)
        self.logger.addHandler(handler)

    def _format_message(self, level: str, message: str, **kwargs: Any) -> str:
        """Format log message based on environment"""
        env = os.getenv("ENVIRONMENT", "development").lower()

        if env in ["production", "staging"]:
            # Structured JSON logging
            log_entry = {
                "timestamp": datetime.now().isoformat(),
                "level": level.upper(),
                "logger": self.name,
                "message": message,
                "service": "url-shortener",
                **self.context,
                **kwargs,
            }
            # Remove None values
            return json.dumps(
                {k: str(v) for k, v in log_entry.items() if v is not None}
            )
        else:
            # Human-readable logging
            context_str = ""
            if self.context or kwargs:
                context_parts: list[str] = []
                for key, value in {**self.context, **kwargs}.items():
                    if value is not None:
                        context_parts.append(f"{key}={value}")
                if context_parts:
                    context_str = f" [{', '.join(context_parts)}]"

            return f"{message}{context_str}"

    def debug(self, message: str, **kwargs: Any) -> None:
        """Log debug message"""
        formatted_message = self._format_message("DEBUG", message, **kwargs)
        self.logger.debug(formatted_message)

    def info(self, message: str, **kwargs: Any) -> None:
        """Log info message"""
        formatted_message = self._format_message("INFO", message, **kwargs)
        self.logger.info(formatted_message)

    def warning(self, message: str, **kwargs: Any) -> None:
        """Log warning message"""
        formatted_message = self._format_message("WARNING", message, **kwargs)
        self.logger.warning(formatted_message)

    def error(self, message: str, **kwargs: Any) -> None:
        """Log error message"""
        formatted_message = self._format_message("ERROR", message, **kwargs)
        self.logger.error(formatted_message)

    def exception(self, message: str, **kwargs: Any) -> None:
        """Log error message with exception traceback (use in except blocks)."""
        formatted_message = self._format_message("ERROR", message, **kwargs)
        self.logger.exception(formatted_message)

    def critical(self, message: str, **kwargs: Any) -> None:
        """Log critical message"""
        formatted_message = self._format_message("CRITICAL", message, **kwargs)
        self.logger.critical(formatted_message)

    def with_context(self, **kwargs: Any) -> "URLShortenerLogger":
        """Create new logger with additional context"""
        new_context = {**self.context, **kwargs}
        return URLShortenerLogger(self.name, new_context)
