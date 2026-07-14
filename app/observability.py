from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in ("request_id", "method", "path", "status_code", "duration_ms"):
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload, separators=(",", ":"))


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: Counter[tuple[str, str, int]] = Counter()
        self.duration_ms: Counter[tuple[str, str]] = Counter()
        self.chat_requests = 0
        self.chat_retrieval_ms = 0
        self.chat_generation_ms = 0

    def observe_request(self, method: str, path: str, status: int, duration_ms: int) -> None:
        route = normalize_route(path)
        with self._lock:
            self.requests[(method, route, status)] += 1
            self.duration_ms[(method, route)] += duration_ms

    def observe_chat(self, retrieval_ms: int, generation_ms: int) -> None:
        with self._lock:
            self.chat_requests += 1
            self.chat_retrieval_ms += retrieval_ms
            self.chat_generation_ms += generation_ms

    def render(self) -> str:
        lines = [
            "# HELP attune_http_requests_total Total HTTP requests.",
            "# TYPE attune_http_requests_total counter",
        ]
        for (method, route, status), count in sorted(self.requests.items()):
            lines.append(
                f'attune_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {count}'
            )
        lines.extend(
            [
                "# HELP attune_chat_requests_total Total grounded chat requests.",
                "# TYPE attune_chat_requests_total counter",
                f"attune_chat_requests_total {self.chat_requests}",
                "# HELP attune_chat_retrieval_ms_total Cumulative retrieval time.",
                "# TYPE attune_chat_retrieval_ms_total counter",
                f"attune_chat_retrieval_ms_total {self.chat_retrieval_ms}",
                "# HELP attune_chat_generation_ms_total Cumulative generation time.",
                "# TYPE attune_chat_generation_ms_total counter",
                f"attune_chat_generation_ms_total {self.chat_generation_ms}",
            ]
        )
        return "\n".join(lines) + "\n"


def normalize_route(path: str) -> str:
    parts = path.strip("/").split("/")
    normalized = ["{id}" if len(part) in (12, 16) and part.isalnum() else part for part in parts]
    return "/" + "/".join(normalized)
