"""Detect changes in calls to well-known external services
(QA Oracle Phase 2, Task 2.3).

Regex-based: finds ``<service>.<method>(<args>)`` where ``<service>`` is a known
SDK/root name, then diffs old vs new by ``(service, method)`` — reporting
``added`` / ``removed`` / ``params_changed``. Returns ``[]`` on any parse error.
"""

from __future__ import annotations

import re
from typing import Any

_KNOWN_SERVICES = frozenset(
    {
        "stripe", "boto3", "botocore", "s3", "sqs", "sns", "dynamodb",
        "redis", "requests", "httpx", "urllib3", "aiohttp",
        "github", "gitlab", "datadog", "statsd", "slack", "sendgrid",
        "twilio", "openai", "anthropic", "kafka", "pika", "elasticsearch",
        "mongo", "pymongo", "psycopg2", "sqlalchemy",
    }
)

_CALL_RE = re.compile(
    r"\b([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\s*\(([^()]*)\)"
)


class ExternalAPIChangeDetector:
    def detect_external_changes(
        self,
        old_code: str,
        new_code: str,
        old_functions: Any = None,
        new_functions: Any = None,
    ) -> list[dict[str, Any]]:
        try:
            old_calls = _external_calls(old_code or "")
            new_calls = _external_calls(new_code or "")
        except Exception:  # pragma: no cover - defensive
            return []

        old_by_key = {(c["service"], c["method"]): c for c in old_calls}
        new_by_key = {(c["service"], c["method"]): c for c in new_calls}

        changes: list[dict[str, Any]] = []
        for key, old_call in old_by_key.items():
            new_call = new_by_key.get(key)
            if new_call is None:
                changes.append(
                    {
                        "service": old_call["service"],
                        "method": old_call["method"],
                        "old_call": old_call["call"],
                        "new_call": None,
                        "change_type": "removed",
                    }
                )
            elif (
                old_call["arity"] != new_call["arity"]
                or old_call["args"] != new_call["args"]
            ):
                changes.append(
                    {
                        "service": old_call["service"],
                        "method": old_call["method"],
                        "old_call": old_call["call"],
                        "new_call": new_call["call"],
                        "change_type": "params_changed",
                    }
                )
        for key, new_call in new_by_key.items():
            if key not in old_by_key:
                changes.append(
                    {
                        "service": new_call["service"],
                        "method": new_call["method"],
                        "old_call": None,
                        "new_call": new_call["call"],
                        "change_type": "added",
                    }
                )
        return changes


def _external_calls(code: str) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for match in _CALL_RE.finditer(code):
        service, method, args = match.group(1), match.group(2), match.group(3).strip()
        if service.lower() not in _KNOWN_SERVICES:
            continue
        arity = 0 if not args else args.count(",") + 1
        calls.append(
            {
                "service": service,
                "method": method,
                "call": match.group(0).strip(),
                "args": re.sub(r"\s+", "", args),
                "arity": arity,
            }
        )
    return calls


__all__ = ["ExternalAPIChangeDetector"]
