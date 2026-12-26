"""An incident is a folder: topology.json, metrics.jsonl, logs.jsonl, changes.json."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

METRICS = ("latency_ms", "error_rate", "cpu", "memory", "rps")


@dataclass
class Incident:
    topology: dict[str, list[str]]                      # service -> services it calls
    metrics: dict[str, dict[str, list[float]]]          # service -> metric -> one value a minute
    logs: list[dict] = field(default_factory=list)      # {minute, service, level, message}
    changes: list[dict] = field(default_factory=list)   # {minute, service, kind, version, previous, reversible}
    truth: dict | None = None                           # simulated incidents know the answer

    def __post_init__(self) -> None:
        unknown = {d for deps in self.topology.values() for d in deps} - set(self.topology)
        if unknown:
            raise ValueError(f"topology mentions undeclared services: {', '.join(sorted(unknown))}")
        missing = set(self.topology) - set(self.metrics)
        if missing:
            raise ValueError(f"no metrics for: {', '.join(sorted(missing))}")

    @classmethod
    def load(cls, folder: str | Path) -> "Incident":
        folder = Path(folder)
        read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
        rows = [json.loads(l) for l in (folder / "metrics.jsonl").read_text(encoding="utf-8").splitlines() if l]
        metrics: dict[str, dict[str, list[float]]] = {}
        for row in sorted(rows, key=lambda r: r["minute"]):
            series = metrics.setdefault(row["service"], {m: [] for m in METRICS})
            for m in METRICS:
                series[m].append(float(row[m]))
        logs = [json.loads(l) for l in (folder / "logs.jsonl").read_text(encoding="utf-8").splitlines() if l]
        truth = read("truth.json") if (folder / "truth.json").exists() else None
        return cls(read("topology.json"), metrics, logs, read("changes.json"), truth)

    def save(self, folder: str | Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)

        def write(name: str, text: str) -> None:
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        write("topology.json", json.dumps(self.topology, indent=2) + "\n")
        write("changes.json", json.dumps(self.changes, indent=2) + "\n")
        write("logs.jsonl", "".join(json.dumps(l) + "\n" for l in self.logs))
        write("metrics.jsonl", "".join(
            json.dumps({"minute": i, "service": s, **{m: round(series[m][i], 4) for m in METRICS}}) + "\n"
            for s, series in self.metrics.items() for i in range(len(series["rps"]))))
        if self.truth:
            write("truth.json", json.dumps(self.truth, indent=2) + "\n")
