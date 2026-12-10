import functools
import logging
import time
from typing import Any, Callable, TypeVar, Tuple
from sqlalchemy.exc import DBAPIError, OperationalError, DisconnectionError

logger = logging.getLogger(__name__)

# Transient error codes common to Azure SQL Serverless and cloud databases
# 40613: Database is not currently available (waking up from pause)
# 40197: Error processing request, retry again
# 40501: Service busy
# 49918, 49919, 49920: Resource limits / resume state
# 10054: Connection reset by peer
# 11001: Host not found
TRANSIENT_SQL_SERVER_ERROR_CODES = {
    40613,
    40197,
    40501,
    49918,
    49919,
    49920,
    10054,
    11001,
}

F = TypeVar("F", bound=Callable[..., Any])


def is_transient_error(exc: Exception) -> bool:
    """Check if an exception is considered transient for Azure SQL Serverless / Cloud DB."""
    if isinstance(exc, (OperationalError, DisconnectionError)):
        return True

    if isinstance(exc, DBAPIError):
        orig = getattr(exc, "orig", None)
        if orig is not None:
            # Check pyodbc args
            args = getattr(orig, "args", [])
            for arg in args:
                if isinstance(arg, (int, float)) and int(arg) in TRANSIENT_SQL_SERVER_ERROR_CODES:
                    return True
                if isinstance(arg, str):
                    for code in TRANSIENT_SQL_SERVER_ERROR_CODES:
                        if str(code) in arg:
                            return True
                    # Common messages
                    if any(
                        phrase in arg.lower()
                        for phrase in [
                            "temporarily unavailable",
                            "not currently available",
                            "connection reset",
                            "server is paused",
                            "communication link failure",
                            "could not connect to server",
                        ]
                    ):
                        return True
        return True

    return False


def with_db_retry(
    max_retries: int = 3,
    initial_delay: float = 2.0,
    backoff_factor: float = 2.0,
    allowed_exceptions: Tuple[type, ...] = (OperationalError, DisconnectionError, DBAPIError),
) -> Callable[[F], F]:
    """Decorator to retry database operations when encountering transient database disconnects."""

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            delay = initial_delay
            last_exception = None

            for attempt in range(1, max_retries + 1):
                try:
                    return fn(*args, **kwargs)
                except allowed_exceptions as exc:
                    last_exception = exc
                    if not is_transient_error(exc) or attempt == max_retries:
                        logger.error(
                            f"Database operation {fn.__name__} failed (attempt {attempt}/{max_retries}): {exc}"
                        )
                        raise

                    logger.warning(
                        f"Transient DB error in {fn.__name__} (attempt {attempt}/{max_retries}). "
                        f"Retrying in {delay:.1f}s... Error: {exc}"
                    )
                    time.sleep(delay)
                    delay *= backoff_factor

            if last_exception:
                raise last_exception

        return wrapper  # type: ignore

    return decorator
