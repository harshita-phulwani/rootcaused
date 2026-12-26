"""Simulated incidents with a known answer, plus noise and misleading changes."""
from __future__ import annotations

import random

from .model import METRICS, Incident

TOPOLOGY = {
    "web": ["gateway"], "mobile-api": ["gateway"],
    "gateway": ["auth", "catalog", "checkout"],
    "auth": ["user-db"], "catalog": ["search", "catalog-db"], "search": [],
    "checkout": ["payments", "inventory", "auth"], "payments": ["ledger-db"],
    "inventory": ["catalog-db"], "user-db": [], "catalog-db": [], "ledger-db": [],
}
FAULTS = ("bad deploy", "bad config", "memory leak", "CPU saturation", "dependency outage", "traffic spike")
MINUTES = 60
# How messy the telemetry is. Each value is a probability, except skew (minutes).
LEVELS = {
    "clean": {"silent": 0.0, "faint": 0.0, "bystander": 0.0, "stale_edge": 0.0, "lost_logs": 0.0, "skew": 0},
    "messy": {"silent": 0.3, "faint": 0.2, "bystander": 0.4, "stale_edge": 0.2, "lost_logs": 0.1, "skew": 1},
    "hostile": {"silent": 0.6, "faint": 0.4, "bystander": 0.8, "stale_edge": 0.5, "lost_logs": 0.3, "skew": 3},
}
OWN_ERRORS = {
    "bad deploy": "TypeError: cannot read field 'total' of request {n}",
    "bad config": "invalid value for POOL_SIZE, refusing request {n}",
    "memory leak": "OutOfMemoryError: java heap space after {n} ms",
    "CPU saturation": "request {n} dropped, worker queue is full",
    "dependency outage": "connection refused by upstream provider at 10.0.{b}.{b}:443",
    "traffic spike": "rate limit reached, rejecting request {n}",
}


def simulate(rng: random.Random, fault: str | None = None, level: str = "clean") -> Incident:
    """``level`` adds what makes real incidents hard:

    silent: the culprit logs nothing and shows no CPU or memory symptom
    faint: the culprit looks healthier than the services it breaks
    bystander: an unrelated service has its own problem at the same time
    stale_edge: the topology file is missing one real dependency
    lost_logs: a service's logs never arrived
    skew: service clocks disagree by up to this many minutes
    """
    mess = LEVELS[level]
    silent, faint = rng.random() < mess["silent"], rng.random() < mess["faint"]
    fault = fault or rng.choice(FAULTS)
    root = rng.choice([s for s in TOPOLOGY if s not in ("web", "mobile-api")])
    start = rng.randint(30, 42)
    metrics, base = {}, {}
    for s in TOPOLOGY:
        base[s] = {"latency_ms": rng.uniform(20, 120), "error_rate": rng.uniform(0.001, 0.006),
                   "cpu": rng.uniform(0.2, 0.5), "memory": rng.uniform(0.3, 0.55), "rps": rng.uniform(80, 400)}
        wobble = {"latency_ms": 0.06, "error_rate": 0.3, "cpu": 0.06, "memory": 0.02, "rps": 0.05}
        metrics[s] = {m: [max(0.0, base[s][m] * (1 + rng.gauss(0, wobble[m]))) for _ in range(MINUTES)] for m in METRICS}

    severity = {root: rng.uniform(0.5, 1.0)}
    delay = {root: 0}
    logs = []
    frontier = [root]
    while frontier:  # trouble spreads from a service to the ones that call it
        service = frontier.pop(0)
        for caller, deps in TOPOLOGY.items():
            if service in deps and caller not in severity and rng.random() < 0.9:
                severity[caller] = severity[service] * rng.uniform(0.55, 1.15)
                delay[caller] = delay[service] + rng.choice([0, 0, 1, 2])
                frontier.append(caller)
    severity = {s: min(1.0, v) for s, v in severity.items()}
    if faint:
        severity[root] *= 0.25
    affected = dict(severity)
    if rng.random() < mess["bystander"]:
        if healthy := [s for s in TOPOLOGY if s not in severity]:
            other = rng.choice(healthy)
            severity[other], delay[other] = rng.uniform(0.3, 1.0), rng.randint(-4, 4)

    for s, level in severity.items():
        for t in range(start + delay[s], MINUTES):
            ramp = min(1.0, (t - start - delay[s] + 1) / (12 if fault == "memory leak" else 2))
            hit = level * ramp
            metrics[s]["latency_ms"][t] += base[s]["latency_ms"] * 6 * hit * rng.uniform(0.7, 1.3)
            metrics[s]["error_rate"][t] += 0.35 * hit * rng.uniform(0.6, 1.4)
            if s == root and not silent:
                if fault == "memory leak":
                    metrics[s]["memory"][t] = min(0.99, base[s]["memory"] + 0.6 * ramp)
                if fault in ("CPU saturation", "traffic spike"):
                    metrics[s]["cpu"][t] = min(1.0, base[s]["cpu"] + 0.5 * ramp)
                if fault == "traffic spike":
                    metrics[s]["rps"][t] *= 1 + 3 * ramp
            if rng.random() < 0.8 * hit + 0.1:
                if s == root:
                    if not silent and rng.random() < 0.7:  # the culprit does not always say so
                        text = OWN_ERRORS[fault].format(n=rng.randint(1000, 99999), b=rng.randint(1, 250))
                        logs.append({"minute": t, "service": s, "level": "ERROR", "message": text})
                else:
                    down = [d for d in TOPOLOGY[s] if d in affected] if s in affected else []
                    text = (f"timeout calling {rng.choice(down)} after {rng.randint(900, 5000)} ms" if down
                            else f"disk write failed with code {rng.randint(1, 40)}")
                    logs.append({"minute": t, "service": s, "level": "ERROR", "message": text})

    for s in TOPOLOGY:  # everyday chatter
        for _ in range(rng.randint(3, 10)):
            logs.append({"minute": rng.randrange(MINUTES), "service": s, "level": rng.choice(["INFO", "WARN", "ERROR"]),
                         "message": rng.choice(["cache miss for key {n}", "retry {n} succeeded", "slow query took {n} ms"]).format(n=rng.randint(1, 9999))})
    logs.sort(key=lambda l: l["minute"])

    def change(service: str, kind: str, minute: int) -> dict:
        major = rng.randint(1, 9)
        return {"minute": minute, "service": service, "kind": kind, "version": f"v{major}.{rng.randint(1, 9)}.1",
                "previous": f"v{major}.0.{rng.randint(0, 9)}", "reversible": rng.random() < 0.85}
    changes = [change(rng.choice([s for s in TOPOLOGY if s != root]), rng.choice(["deploy", "config"]), rng.randint(5, start))
               for _ in range(rng.randint(1, 4))]  # innocent changes that look guilty
    if fault in ("bad deploy", "bad config"):
        changes.append(change(root, fault.split()[1], start - rng.randint(0, 5)))
    changes.sort(key=lambda c: c["minute"])
    for s in TOPOLOGY:
        if mess["skew"] and (shift := rng.randint(-mess["skew"], mess["skew"])):
            for m in METRICS:
                series = metrics[s][m]
                metrics[s][m] = series[shift:] + series[-1:] * shift if shift > 0 else series[:1] * -shift + series[:shift]
            for line in logs:
                if line["service"] == s:
                    line["minute"] = min(MINUTES - 1, max(0, line["minute"] - shift))
    lost = {s for s in TOPOLOGY if rng.random() < mess["lost_logs"]}
    topology = {s: list(d) for s, d in TOPOLOGY.items()}
    if rng.random() < mess["stale_edge"]:
        caller = rng.choice([s for s in topology if topology[s]])
        topology[caller].remove(rng.choice(topology[caller]))
    logs = sorted((l for l in logs if l["service"] not in lost), key=lambda l: l["minute"])
    return Incident(topology, metrics, logs, changes, {"service": root, "fault": fault, "minute": start})
