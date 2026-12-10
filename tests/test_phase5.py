from unittest.mock import MagicMock, patch
import pytest
from sqlalchemy.exc import OperationalError

from app.services.db_resilience import (
    DB_WAKING_MESSAGE,
    execute_with_retry,
    is_transient_db_error,
)
from app.services.observability import init_observability, track_custom_event


def test_is_transient_db_error_detects_azure_serverless_codes():
    err = OperationalError("SELECT 1", {}, Exception("Error 40613: Database is currently unavailable"))
    assert is_transient_db_error(err) is True


def test_is_transient_db_error_ignores_non_transient_error():
    err = OperationalError("SELECT 1", {}, Exception("syntax error at or near SELECT"))
    assert is_transient_db_error(err) is False


@patch("app.services.db_resilience.time.sleep")
def test_execute_with_retry_succeeds_after_transient_failures(mock_sleep):
    attempts = {"count": 0}

    def flaky_op():
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise OperationalError("SELECT 1", {}, Exception("Login timeout expired"))
        return "ok"

    result = execute_with_retry(flaky_op, max_attempts=5, base_delay=0.2)
    assert result == "ok"
    assert attempts["count"] == 3
    assert mock_sleep.call_count == 2


@patch("app.services.db_resilience.time.sleep")
def test_execute_with_retry_exhausts_and_raises_friendly_message_context(mock_sleep):
    def always_sleeping():
        raise OperationalError("SELECT 1", {}, Exception("Error 40613: waking up"))

    with pytest.raises(OperationalError) as exc_info:
        execute_with_retry(always_sleeping, max_attempts=3, base_delay=0.1)

    assert "40613" in str(exc_info.value)
    assert DB_WAKING_MESSAGE == "Database is waking up, please refresh"
    assert mock_sleep.call_count == 2


def test_observability_init_and_custom_events(caplog):
    app = MagicMock()
    with patch.dict("os.environ", {"APPLICATIONINSIGHTS_CONNECTION_STRING": ""}, clear=False):
        init_observability(app)

    with caplog.at_level("INFO", logger="recipe_platform"):
        track_custom_event("recipe_submitted", {"recipe_id": 10, "status": "pending"})
        track_custom_event("recipe_approved", {"recipe_id": 10, "admin_id": 1})
        track_custom_event("ingredient_search", {"query": "tomato,egg", "results": 4})

    joined = "\n".join(caplog.messages)
    assert "event=recipe_submitted" in joined
    assert "event=recipe_approved" in joined
    assert "event=ingredient_search" in joined