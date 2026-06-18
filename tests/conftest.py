import pytest

import logsmithpy.logger as lg


@pytest.fixture(autouse=True)
def _reset_logger_state():
    lg._loggers.clear()
    lg._logger_configs.clear()
    yield
    lg._loggers.clear()
    lg._logger_configs.clear()
