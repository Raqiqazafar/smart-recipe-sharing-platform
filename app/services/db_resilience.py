import time
from functools import wraps
from typing import Callable, TypeVar

from sqlalchemy.exc import DBAPIError, OperationalError

from app.services.observability import log_structured_event

F = TypeVar("F", bound=Callable[..., object])

TRANSIENT_MARKERS = (
    "40613",  # Azure SQL Database is not currently available / waking up
    "40197",  # Service error processing request
    "40501",  # Service is currently busy
    "49918",  # Cannot process request due to not enough resources
    "49919",  # Cannot process create or update request
    "49920",  # Cannot process request due to too many operations
    "timeout",
    "timed out",
    "connection reset",
    "forcibly closed",
    "cannot open database",
    "resource temporarily unavailable",
)

DB_WAKING_MESSAGE = "Database is waking up, please refresh"


def is_transient_db_error(exc: BaseException) -> bool:
    """Detect transient database errors common during Azure SQL Serverless resume."""
    if isinstance(exc, (OperationalError, DBAPIError)):
        if getattr(exc, "connection_invalidated", False):
            return True
    message = str(exc).lower()
    return any(marker in message for marker in TRANSIENT_MARKERS)


def execute_with_retry(
    func: Callable[[], object],
    max_attempts: int = 5,
    base_delay: float = 0.5,
) -> object:
    """Execute a DB callable with exponential backoff on transient failures."""
    last_exc: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return func()
        except Exception as exc:
            if not is_transient_db_error(exc):
                raise
            last_exc = exc
            log_structured_event(
                "db_transient_retry",
                attempt=attempt,
                max_attempts=max_attempts,
                error=str(exc),
            )
            if attempt < max_attempts:
                sleep_time = base_delay * (2 ** (attempt - 1))
                time.sleep(sleep_time)

    assert last_exc is not None
    raise last_exc


def retry_on_transient_db(
    max_attempts: int = 5, base_delay: float = 0.5
) -> Callable[[F], F]:
    """Decorator to retry route/service calls on transient DB errors."""

    def decorator(fn: F) -> F:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            return execute_with_retry(
                lambda: fn(*args, **kwargs),
                max_attempts=max_attempts,
                base_delay=base_delay,
            )

        return wrapper  # type: ignore[return-value]

    return decorator