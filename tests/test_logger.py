import json
import logging
import re
import warnings

import pytest

from logsmithpy import (
    get_extra_from_json,
    get_logger,
    setup_logger,
    setup_root_logger,
    truncate_large_data,
)

ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def test_text_format_appends_extra(capsys):
    log = setup_logger("text-svc", environment="dev")
    log.info("hello", extra=get_extra_from_json({"user": "bob"}))
    out = capsys.readouterr().out
    assert "[text-svc]" in out
    assert "[dev]" in out
    assert 'raw_json={"user": "bob"}' in out


def test_text_format_renders_dict_extra_as_json(capsys):
    log = setup_logger("text-dict", environment="dev", stdout_extra_fields=["payload"])
    log.info("hello", extra={"payload": {"a": 1, "b": [2, 3]}})
    out = capsys.readouterr().out
    assert 'payload={"a": 1, "b": [2, 3]}' in out


def test_json_format_nests_helper_payload(capsys):
    log = setup_logger("json-helper", environment="dev", output_format="json")
    log.info("hello", extra=get_extra_from_json({"user": "bob"}))
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["raw_json"] == {"user": "bob"}


def test_helper_truncates_long_values(capsys):
    log = setup_logger("trunc-svc", environment="dev", output_format="json")
    log.info("hello", extra=get_extra_from_json({"x": "a" * 200}))
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["raw_json"]["x"] == "<truncated: 200 chars>"


def test_json_format_payload(capsys):
    log = setup_logger("json-svc", environment="dev", output_format="json")
    log.info("hello", extra={"user_id": 42})
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["level"] == "INFO"
    assert payload["name"] == "json-svc"
    assert payload["environment"] == "dev"
    assert payload["message"] == "hello"
    assert payload["user_id"] == 42
    assert ISO_UTC.match(payload["time"])


def test_json_includes_traceback(capsys):
    log = setup_logger("exc-svc", output_format="json")
    try:
        raise ValueError("boom")
    except ValueError:
        log.exception("failed")
    payload = json.loads(capsys.readouterr().out.strip())
    assert "ValueError: boom" in payload["exc_info"]


def test_invalid_output_format():
    with pytest.raises(ValueError):
        setup_logger("bad", output_format="xml")


def test_reconfigure_with_different_params_raises():
    setup_logger("dup", output_format="text")
    with pytest.raises(ValueError, match="already configured"):
        setup_logger("dup", output_format="json")


def test_same_config_is_cached():
    a = setup_logger("same", level=logging.DEBUG)
    b = setup_logger("same", level=logging.DEBUG)
    assert a is b


def test_warns_on_text_params_in_json_mode():
    with pytest.warns(UserWarning, match="output_format='json'"):
        setup_logger("warn-svc", output_format="json", date_format="%Y")


def test_get_logger_creates_default_and_caches():
    log = get_logger("fresh")
    assert isinstance(log, logging.Logger)
    assert get_logger("fresh") is log


def test_root_captures_third_party_logger(capsys):
    setup_root_logger(environment="dev")
    logging.getLogger("some.third.party").warning("from a lib")
    out = capsys.readouterr().out
    assert "[some.third.party]" in out
    assert "[dev]" in out
    assert "from a lib" in out


def test_root_injects_environment_on_propagated_records(capsys):
    # The filter must live on the handler, not the logger, or propagated
    # records arrive without the `environment` attribute and the formatter
    # blows up with KeyError.
    setup_root_logger(environment="staging", output_format="json")
    logging.getLogger("propagated.child").error("oops")
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["environment"] == "staging"
    assert payload["name"] == "propagated.child"


def test_root_quiet_suppresses_noisy_logger(capsys):
    setup_root_logger(quiet={"noisy": logging.ERROR})
    noisy = logging.getLogger("noisy")
    noisy.info("should be silenced")
    noisy.error("should pass")
    out = capsys.readouterr().out
    assert "should be silenced" not in out
    assert "should pass" in out


def test_root_reconfigure_does_not_duplicate_handlers(capsys):
    setup_root_logger(environment="dev")
    setup_root_logger(environment="dev")
    logging.getLogger("once").warning("single")
    out = capsys.readouterr().out
    assert out.count("single") == 1


def test_root_captures_warnings(capsys):
    setup_root_logger(capture_warnings=True)
    warnings.warn("deprecated thing", UserWarning)
    out = capsys.readouterr().out
    assert "deprecated thing" in out


def test_truncate_large_data_nested():
    data = {"long": "x" * 200, "nested": ["y" * 200, "ok"]}
    out = truncate_large_data(data, max_len=100)
    assert out["long"] == "<truncated: 200 chars>"
    assert out["nested"][0] == "<truncated: 200 chars>"
    assert out["nested"][1] == "ok"
