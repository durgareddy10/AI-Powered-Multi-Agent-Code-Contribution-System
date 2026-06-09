# utils/logger.py
# Structured logging with JSON (production) and pretty (dev) formatters.

import logging
import json
import time
from datetime import datetime, timezone
from typing import Optional


# --- JSON Formatter ---
class JsonFormatter(logging.Formatter):
    EXCLUDED = {
        "name", "msg", "args", "levelname", "levelno", "pathname",
        "filename", "module", "exc_info", "exc_text", "stack_info",
        "lineno", "funcName", "created", "msecs", "relativeCreated",
        "thread", "threadName", "processName", "process", "message", "taskName"
    }

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "agent": record.name,
            "message": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in self.EXCLUDED:
                entry[k] = v
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


# --- Pretty Formatter ---
class PrettyFormatter(logging.Formatter):
    COLORS = {
        "DEBUG": "\033[36m", "INFO": "\033[32m",
        "WARNING": "\033[33m", "ERROR": "\033[31m", "CRITICAL": "\033[35m",
    }
    RESET = "\033[0m"
    EXCLUDED = {
        "name", "msg", "args", "levelname", "levelno", "pathname",
        "filename", "module", "exc_info", "exc_text", "stack_info",
        "lineno", "funcName", "created", "msecs", "relativeCreated",
        "thread", "threadName", "processName", "process", "message", "taskName"
    }

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelname, "")
        ts = datetime.now().strftime("%H:%M:%S")
        level = f"{color}{record.levelname:<8}{self.RESET}"
        agent = f"[{record.name}]"
        msg = record.getMessage()
        extras = {k: v for k, v in record.__dict__.items() if k not in self.EXCLUDED}
        extra_str = " | " + " ".join(f"{k}={v}" for k, v in extras.items()) if extras else ""
        line = f"[{ts}] {level} {agent:<18} {msg}{extra_str}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


# --- Timer context manager ---
class Timer:
    def __enter__(self):
        self.start = time.perf_counter()
        self._elapsed = None
        return self

    @property
    def elapsed_ms(self) -> float:
        if self._elapsed is not None:
            return self._elapsed
        return round((time.perf_counter() - self.start) * 1000, 2)

    def __exit__(self, *args):
        self._elapsed = self.elapsed_ms


# --- Factory ---
_LOG_LEVEL = "INFO"
_LOG_FORMAT = "pretty"


def configure_logging(level: str = "INFO", fmt: str = "pretty"):
    """Call once from main.py to set global log level/format."""
    global _LOG_LEVEL, _LOG_FORMAT
    _LOG_LEVEL = level
    _LOG_FORMAT = fmt


def get_logger(agent_name: str) -> logging.Logger:
    logger = logging.getLogger(agent_name)
    if logger.handlers:
        return logger

    level = getattr(logging, _LOG_LEVEL.upper(), logging.INFO)
    logger.setLevel(level)

    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(
        JsonFormatter() if _LOG_FORMAT == "json" else PrettyFormatter()
    )
    logger.addHandler(handler)
    logger.propagate = False
    return logger
