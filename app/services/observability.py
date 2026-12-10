import logging
import os
from typing import Any, Optional

logger = logging.getLogger("recipe_platform")


def init_observability(app) -> None:
    """Configure structured logging and optional Application Insights telemetry."""
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    log_level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, log_level_name, logging.INFO)
    logger.setLevel(level)
    app.logger.setLevel(level)

    conn_str = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip()
    if conn_str:
        try:
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(connection_string=conn_str)
            logger.info("event=app_insights_initialized status=enabled")
        except Exception as exc:
            logger.warning(
                "event=app_insights_init_failed status=fallback error=%s", exc
            )
    else:
        logger.info("event=app_insights_initialized status=disabled")


def log_structured_event(
    event_name: str, level: int = logging.INFO, **fields: Any
) -> None:
    """Emit a structured log line with key=value context."""
    parts = [f"event={event_name}"]
    for key, value in fields.items():
        safe_val = str(value).replace("\n", " ").replace("\r", " ")
        parts.append(f"{key}={safe_val}")
    logger.log(level, " | ".join(parts))


def track_custom_event(
    event_name: str, properties: Optional[dict[str, Any]] = None
) -> None:
    """Track custom product/cloud telemetry events (e.g. recipe_submitted, recipe_approved, ingredient_search)."""
    props = properties or {}
    log_structured_event(event_name, level=logging.INFO, **props)

    try:
        from opentelemetry import trace

        span = trace.get_current_span()
        if span and span.is_recording():
            span.add_event(
                name=event_name,
                attributes={k: str(v) for k, v in props.items()},
            )
    except Exception:
        # Telemetry must never break user flows
        pass