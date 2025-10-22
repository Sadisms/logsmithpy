import json
import logging
import sys
import threading
from typing import Optional, List

_loggers = {}
_lock = threading.Lock()


class EnvironmentFilter(logging.Filter):
    def __init__(self, environment: str):
        super().__init__()
        self.environment = environment

    def filter(self, record):
        record.environment = self.environment
        return True


class ConsoleFormatterWithExtra(logging.Formatter):
    def __init__(self, fmt=None, datefmt=None, style='%', allowed_fields=None):
        super().__init__(fmt, datefmt, style)
        self.allowed_fields = allowed_fields if allowed_fields is not None else ['raw_json']
    
    def format(self, record):
        base_msg = super().format(record)
        
        extra_fields = {
            k: v for k, v in record.__dict__.items()
            if k in self.allowed_fields
        }
        
        if extra_fields:
            extra_str = ' '.join(f'{k}={v}' for k, v in extra_fields.items())
            return f"{base_msg} | {extra_str}"
        return base_msg


def setup_logger(
    name: str,
    level: int = logging.INFO,
    enable_stdout: bool = True,
    environment: str = "production",
    stdout_extra_fields: Optional[List[str]] = None,
    format: str = "[%(asctime)s][%(name)s][%(levelname)s][%(environment)s] %(message)s",
    date_format: str = "%m/%d/%Y %H:%M:%S",
) -> logging.Logger:
    with _lock:
        if name in _loggers:
            return _loggers[name]

        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False

        if logger.hasHandlers():
            logger.handlers.clear()

        env_filter = EnvironmentFilter(environment)
        logger.addFilter(env_filter)

        if enable_stdout:
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(level)
            console_formatter = ConsoleFormatterWithExtra(
                fmt=format,
                datefmt=date_format,
                allowed_fields=(
                    stdout_extra_fields 
                    if stdout_extra_fields is not None else 
                    ['raw_json']
                ),
            )
            console_handler.setFormatter(console_formatter)
            logger.addHandler(console_handler)

        _loggers[name] = logger
        return logger


def get_logger(name: str) -> logging.Logger:
    with _lock:
        if name in _loggers:
            return _loggers[name]
    return setup_logger(name)


def truncate_large_data(obj, max_len=100):
    if isinstance(obj, dict):
        return {k: truncate_large_data(v, max_len) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [truncate_large_data(item, max_len) for item in obj]
    elif isinstance(obj, str) and len(obj) > max_len:
        return f"<truncated: {len(obj)} chars>"
    return obj


def get_extra_from_json(data: dict, max_len: int = 100, key: str = "raw_json") -> dict:
    return {
        key: json.dumps(truncate_large_data(data, max_len), ensure_ascii=False, indent=2),
    }
