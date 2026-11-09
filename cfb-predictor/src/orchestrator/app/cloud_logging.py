"""Log lines as JSON when LOG_FORMAT=json (set on Cloud Run), so Cloud Logging stores them as
structured entries: `severity` becomes the entry's level, and the fields passed to event()
become searchable jsonPayload fields that log-based metrics count (see docs/monitoring.md).
Without LOG_FORMAT, logs stay plain text for docker compose. Each service keeps its own copy
of this file, since the services don't share code."""
import json
import logging
import os
import sys


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if record.exc_info:      # keep the traceback in the message, where Error Reporting looks
            message += "\n" + self.formatException(record.exc_info)
        entry = {"severity": record.levelname, "message": message, "logger": record.name}
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry, default=str)


def setup():
    handler = logging.StreamHandler(sys.stdout)
    if os.getenv("LOG_FORMAT") == "json":
        handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def event(log: logging.Logger, name: str, message: str, level: int = logging.INFO,
          exc_info: bool = False, **fields):
    """A log line with a machine-readable name (jsonPayload.event) plus any numbers or labels."""
    log.log(level, message, exc_info=exc_info, extra={"fields": {"event": name, **fields}})
