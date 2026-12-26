"""Turn raw log lines into templates and find the ones that are new."""
from __future__ import annotations

import re
from collections import Counter

_MASKS = [
    (re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I), "<uuid>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<ip>"),
    (re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,}\b", re.I), "<hex>"),
    (re.compile(r"\d+(?:\.\d+)?"), "<n>"),
]


def template(message: str) -> str:
    for pattern, token in _MASKS:
        message = pattern.sub(token, message)
    return message


def novel(logs: list[dict], start: int) -> dict[str, list[tuple[str, int, str]]]:
    """Error templates per service that jumped after ``start``: (template, count, example)."""
    before, after, example = Counter(), Counter(), {}
    first = min((l["minute"] for l in logs), default=0)
    last = max((l["minute"] for l in logs), default=0)
    for line in logs:
        if line["level"] not in ("ERROR", "FATAL"):
            continue
        key = (line["service"], template(line["message"]))
        (after if line["minute"] >= start else before)[key] += 1
        if line["minute"] >= start:
            example.setdefault(key, line["message"])
    scale = max(1, last - start + 1) / max(1, start - first)
    found: dict[str, list[tuple[str, int, str]]] = {}
    for (service, text), count in after.most_common():
        if count >= 3 and count > 3 * before[(service, text)] * scale:
            found.setdefault(service, []).append((text, count, example[(service, text)]))
    return found


def blames(message: str, services: list[str]) -> str | None:
    """The service a message points at, as in 'timeout calling payments'."""
    for service in sorted(services, key=len, reverse=True):
        if re.search(rf"(?<![\w-]){re.escape(service)}(?![\w-])", message):
            return service
    return None
