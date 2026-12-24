import json
import logging
from uuid import uuid4

from shared.observability.logging import GatewayLogFormatter


def record(message, **extra):
    item = logging.LogRecord("gateway", logging.INFO, __file__, 1, message, (), None)
    item.__dict__.update(extra)
    return json.loads(GatewayLogFormatter().format(item))


def test_only_reviewed_events_and_safe_fields_are_emitted():
    item = record(
        "private-secret",
        request_id="private-token",
        status_code="private-header",
        duration_ms="private-cookie",
        authorization="private-bearer",
    )
    assert item["event"] == "other"
    assert "private" not in json.dumps(item)
    assert "request_id" not in item


def test_valid_request_correlation_is_preserved():
    identifier = str(uuid4())
    item = record("http_request_completed", request_id=identifier, status_code=200, duration_ms=3.5)
    assert item["request_id"] == identifier
    assert item["status_code"] == 200
    assert item["duration_ms"] == 3.5


def test_nonfinite_durations_and_invalid_status_are_omitted():
    item = record("http_request_aborted", status_code=999, duration_ms=float("nan"))
    assert "status_code" not in item and "duration_ms" not in item
