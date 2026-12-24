import json
import logging
from datetime import UTC, datetime
from math import isfinite
from uuid import UUID

EVENTS = frozenset(
    {
        "gateway_started",
        "gateway_stopped",
        "http_request_completed",
        "http_request_aborted",
        "memory_maintenance_unavailable",
        "invoice_queue_unavailable",
    }
)


class GatewayLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": "gateway",
            "event": record.msg
            if isinstance(record.msg, str) and record.msg in EVENTS
            else "other",
        }
        request_id = record.__dict__.get("request_id")
        try:
            parsed = UUID(request_id) if isinstance(request_id, str) else None
            if parsed and parsed.version == 4 and str(parsed) == request_id:
                entry["request_id"] = request_id
        except ValueError:
            pass
        status = record.__dict__.get("status_code")
        if type(status) is int and 100 <= status <= 599:
            entry["status_code"] = status
        duration = record.__dict__.get("duration_ms")
        if type(duration) in (int, float) and isfinite(duration) and duration >= 0:
            entry["duration_ms"] = duration
        return json.dumps(entry)


def create_gateway_logger(level: str) -> logging.Logger:
    # Give each app its own handler and level without changing process-wide logging.
    logger = logging.Logger("agent_nexus.gateway", level=level)
    handler = logging.StreamHandler()
    handler.setFormatter(GatewayLogFormatter())
    logger.addHandler(handler)
    return logger
