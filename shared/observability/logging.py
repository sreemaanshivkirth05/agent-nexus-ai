import json
import logging
from datetime import UTC, datetime


class GatewayLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": "gateway",
            "event": record.msg,
        }
        for field in ("request_id", "status_code", "duration_ms"):
            if field in record.__dict__:
                entry[field] = record.__dict__[field]
        return json.dumps(entry)


def create_gateway_logger(level: str) -> logging.Logger:
    # Give each app its own handler and level without changing process-wide logging.
    logger = logging.Logger("agent_nexus.gateway", level=level)
    handler = logging.StreamHandler()
    handler.setFormatter(GatewayLogFormatter())
    logger.addHandler(handler)
    return logger
