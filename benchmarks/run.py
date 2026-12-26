"""How often is the true root cause ranked first? All incidents are simulated.

Scored on seeds from 50000, at three levels of mess (see sim.py).
Run: python benchmarks/run.py [--quick]
"""
import argparse
import json
import random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from rootcaused.analyse import analyse, anomalies
from rootcaused.plan import propose
from rootcaused.sim import FAULTS, LEVELS, simulate


def loudest(found, _):
    return sorted(found, key=lambda s: -max(a.score for a in found[s].values()))


def earliest(found, _):
    return sorted(found, key=lambda s: (min(a.onset for a in found[s].values()), s))


def latest_change(found, incident):
    changed = [c["service"] for c in sorted(incident.changes, key=lambda c: -c["minute"])]
    return list(dict.fromkeys(changed + loudest(found, None)))


BASELINES = {"loudest service": loudest, "earliest alarm": earliest, "latest change": latest_change}


def one(job):
    seed, fault, level = job
    incident = simulate(random.Random(seed), fault, level)
    truth, found, findings = incident.truth, anomalies(incident), analyse(incident)
    ranked = {"rootcaused": [f.service for f in findings], **{n: fn(found, incident) for n, fn in BASELINES.items()}}
    rank = {n: (r.index(truth["service"]) + 1 if truth["service"] in r else 99) for n, r in ranked.items()}
    plan = propose(findings)
    acted = plan.command is not None
    return fault, level, rank, acted, acted and rank["rootcaused"] == 1, rank["rootcaused"] == 1 and findings[0].cause == truth["fault"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="fewer incidents, and do not save results")
    quick = parser.parse_args().quick
    count = 10 if quick else 150
    jobs = [(50_000 + i, f, n) for f in FAULTS for n in LEVELS for i in range(count)]
    with ProcessPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(one, jobs, chunksize=50))

    def share(items, key):
        items = list(items)
        return round(sum(map(key, items)) / len(items), 4) if items else None

    methods = list(rows[0][2])
    results = {
        "incidents": len(rows),
        "top1": {m: share(rows, lambda r: r[2][m] == 1) for m in methods},
        "top3": {m: share(rows, lambda r: r[2][m] <= 3) for m in methods},
        "top1_by_fault": {f: share([r for r in rows if r[0] == f], lambda r: r[2]["rootcaused"] == 1) for f in FAULTS},
        "top1_by_level": {n: {m: share([r for r in rows if r[1] == n], lambda r: r[2][m] == 1) for m in methods} for n in LEVELS},
        "wrong_command_by_level": {n: share([r for r in rows if r[1] == n and r[3]], lambda r: not r[4]) for n in LEVELS},
        "service_and_fault_type_right": share(rows, lambda r: r[5]),
        "proposed_a_command": share(rows, lambda r: r[3]),
        "command_hit_the_right_service": share([r for r in rows if r[3]], lambda r: r[4]),
    }
    print(json.dumps(results, indent=2))
    if not quick:
        (Path(__file__).parent / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    assert results["top1"]["rootcaused"] > max(v for m, v in results["top1"].items() if m != "rootcaused")
