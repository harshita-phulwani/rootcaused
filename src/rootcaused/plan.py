"""Propose a next step. Nothing here runs a command: a person always decides."""
from __future__ import annotations

from dataclasses import dataclass, field

from .analyse import Finding

MIN_CONFIDENCE = 0.6
MIN_MARGIN = 0.2


@dataclass
class Plan:
    action: str
    command: str | None
    why: str
    checks: list[str] = field(default_factory=list)
    escalate: bool = False


def propose(findings: list[Finding]) -> Plan:
    if not findings:
        return Plan("No action", None, "No metric left its normal range.")
    top = findings[0]
    margin = top.confidence - (findings[1].confidence if len(findings) > 1 else 0.0)
    verify = [f"error_rate and latency_ms on {top.service} return to normal within 5 minutes",
              "if they do not, undo this step and look at the next candidate"]
    if top.confidence < MIN_CONFIDENCE or margin < MIN_MARGIN:
        names = " and ".join(f.service for f in findings[:2])
        return Plan("Ask a person to choose", None, f"The evidence does not separate {names} clearly.", escalate=True)
    if top.cause.startswith("bad ") and top.change:
        change = top.change
        if not change.get("previous"):
            return Plan("Ask the owner to fix forward", None, "There is no earlier version to return to.", escalate=True)
        if not change.get("reversible", True):
            return Plan("Ask the owner to fix forward", None,
                        f"{change['version']} is marked as not reversible, for example a schema change.", escalate=True)
        command = (f"kubectl rollout undo deployment/{top.service}" if change["kind"] == "deploy"
                   else f"restore {change['kind']} for {top.service} to {change['previous']}")
        return Plan(f"Roll back {top.service} to {change['previous']}", command, top.evidence[-1], verify)
    if top.cause == "memory leak":
        return Plan(f"Restart {top.service} one instance at a time", f"kubectl rollout restart deployment/{top.service}",
                    "A restart buys time. The leak still needs a fix.", verify)
    if top.cause in ("CPU saturation", "traffic spike"):
        return Plan(f"Add capacity to {top.service}", f"kubectl scale deployment/{top.service} --replicas=<current x 2>",
                    f"Likely {top.cause}.", verify)
    return Plan(f"Page the owner of {top.service}", None, f"Likely {top.cause}, with no safe automatic step.", escalate=True)
