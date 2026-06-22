import logging
import warnings

import pytest

import logsmithpy.logger as lg


@pytest.fixture(autouse=True)
def _reset_logger_state():
    lg._loggers.clear()
    lg._logger_configs.clear()
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    yield
    lg._loggers.clear()
    lg._logger_configs.clear()
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)
    logging.captureWarnings(False)
    warnings.resetwarnings()
