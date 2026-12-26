"""Rank root causes. Each service collects evidence for and against itself.

The core idea: a symptom that a broken dependency explains is weak evidence,
and a symptom nothing downstream explains is strong evidence.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median

from .logs import blames, novel
from .model import Incident

BASELINE = 0.4       # the first part of the window is assumed healthy
THRESHOLD = 6.0      # robust z-score that counts as abnormal
CHANGE_WINDOW = 15   # minutes before the onset in which a change is suspicious
FLOOR = {"latency_ms": 4.0, "error_rate": 0.004, "cpu": 0.03, "memory": 0.02, "rps": 5.0}


@dataclass
class Anomaly:
    metric: str
    onset: int
    score: float
    before: float
    after: float


@dataclass
class Finding:
    service: str
    score: float
    cause: str
    evidence: list[str] = field(default_factory=list)
    against: list[str] = field(default_factory=list)
    change: dict | None = None
    confidence: float = 0.0


def detect(series: list[float], metric: str) -> Anomaly | None:
    """First minute from which the metric stays far above its healthy level."""
    split = max(5, int(len(series) * BASELINE))
    healthy = series[:split]
    centre = median(healthy)
    spread = max(1.4826 * median(abs(v - centre) for v in healthy), FLOOR[metric], 0.03 * centre)
    scores = [(v - centre) / spread for v in series]
    for i in range(split, len(series) - 2):
        window = scores[i:i + 3]
        if min(window) > THRESHOLD:
            tail = series[i:]
            # Step back to where a slow climb began to leave the noise.
            start = i
            while start > split and scores[start - 1] > 2.5:
                start -= 1
            return Anomaly(metric, start, sum(scores[i:]) / len(tail), centre, max(tail))
    return None


def anomalies(incident: Incident) -> dict[str, dict[str, Anomaly]]:
    found = {}
    for service, metrics in incident.metrics.items():
        hits = {m: a for m, series in metrics.items() if (a := detect(series, m))}
        if hits:
            found[service] = hits
    return found


def _descendants(topology: dict[str, list[str]], service: str) -> set[str]:
    seen, stack = set(), list(topology[service])
    while stack:
        node = stack.pop()
        if node not in seen:
            seen.add(node)
            stack.extend(topology[node])
    return seen


def analyse(incident: Incident) -> list[Finding]:
    found = anomalies(incident)
    if not found:
        return []
    user_facing = {s: [a for m, a in hits.items() if m in ("latency_ms", "error_rate")] for s, hits in found.items()}
    failing = {s for s, hits in user_facing.items() if hits}
    start = min(a.onset for hits in found.values() for a in hits.values())
    onset = {s: min(a.onset for a in hits.values()) for s, hits in found.items()}
    errors = novel(incident.logs, start - 1)
    blamed: dict[str, set[str]] = {}
    for service, lines in errors.items():
        for _, _, example in lines:
            if (target := blames(example, list(incident.topology))) and target != service:
                blamed.setdefault(target, set()).add(service)

    findings = []
    for service, hits in found.items():
        f = Finding(service, 0.0, "unknown")
        below = _descendants(incident.topology, service)

        reach = {s for s in failing if service in _descendants(incident.topology, s)}
        others = failing - {service}
        if others:
            share = len(reach & others) / len(others)
            f.score += 3 * share
            if share >= 0.5:
                f.evidence.append(f"{len(reach)} of {len(others)} other failing services depend on it")

        if user_facing[service]:
            worst = max(user_facing[service], key=lambda a: a.score)
            f.score += 1 + min(1.0, math.log10(max(1.0, worst.score)) / 2)
            f.evidence.append(f"{worst.metric} went from {worst.before:.3g} to {worst.after:.3g} at minute {worst.onset}")

        suspects = [d for d in incident.topology[service] if d in failing and onset[d] <= onset[service] + 1]
        if suspects:
            f.score -= 2.5
            f.against.append(f"its dependency {', '.join(suspects)} failed at the same time or earlier")
        elif below & failing:
            f.score -= 0.8
            f.against.append("something further downstream is also failing")

        f.score += max(0.0, 1.0 - 0.25 * (onset[service] - start))

        own = [l for l in errors.get(service, []) if blames(l[2], list(incident.topology)) in (None, service)]
        if own:
            f.score += 1.5
            f.evidence.append(f'new error in its own logs, {own[0][1]} times: "{own[0][2]}"')
        if accusers := blamed.get(service):
            f.score += min(1.5, 0.5 * len(accusers))
            f.evidence.append(f"blamed in the logs of {', '.join(sorted(accusers))}")

        callers = {s for s in failing if service in incident.topology[s]}
        elsewhere = {a for target, who in blamed.items() if target != service for a in who & callers}
        if elsewhere and not callers & blamed.get(service, set()):
            f.score -= 2.5
            f.against.append(f"{', '.join(sorted(elsewhere))} calls it, but blames something else")

        recent = [c for c in incident.changes if c["service"] == service and 0 <= onset[service] - c["minute"] <= CHANGE_WINDOW]
        if recent:
            f.change = max(recent, key=lambda c: c["minute"])
            gap = onset[service] - f.change["minute"]
            f.score += 2.0 * (1 - gap / (CHANGE_WINDOW + 1))
            f.evidence.append(f"{f.change['kind']} {f.change['version']} went out {gap} min before")

        f.cause = _name_cause(hits, f, own)
        if f.cause in ("memory leak", "CPU saturation", "traffic spike"):
            f.score += 1.0
        findings.append(f)

    findings.sort(key=lambda f: -f.score)
    weights = [math.exp(f.score) for f in findings]
    for f, w in zip(findings, weights):
        f.confidence = w / sum(weights)
    return findings


def _name_cause(hits: dict[str, Anomaly], f: Finding, own: list) -> str:
    text = " ".join(l[2].lower() for l in own)
    memory, cpu, rps = hits.get("memory"), hits.get("cpu"), hits.get("rps")
    if memory:
        f.evidence.append(f"memory climbed from {memory.before:.0%} to {memory.after:.0%}")
        if not f.change or "memory" in text:
            return "memory leak"
    if rps and (not cpu or rps.onset <= cpu.onset + 1):
        f.evidence.append(f"traffic rose from {rps.before:.0f} to {rps.after:.0f} requests a second")
        return "traffic spike"
    if f.change:
        return f"bad {f.change['kind']}"
    if cpu:
        f.evidence.append(f"CPU rose from {cpu.before:.0%} to {cpu.after:.0%}")
        return "CPU saturation"
    if "connection refused" in text or "unreachable" in text or "upstream provider" in text:
        return "dependency outage"
    return "slow or failing service"
