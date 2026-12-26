from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

from .analyse import analyse
from .model import Incident
from .plan import propose
from .report import markdown
from .sim import FAULTS, LEVELS, simulate


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="rootcaused", description="Rank root causes and propose a safe next step.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("analyse", help="analyse an incident folder")
    p.add_argument("folder")
    p.add_argument("-o", "--out", help="write the report to a file")
    p = sub.add_parser("simulate", help="write a simulated incident to a folder")
    p.add_argument("folder")
    p.add_argument("--fault", choices=FAULTS)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--level", choices=LEVELS, default="messy")
    p = sub.add_parser("demo", help="simulate an incident and analyse it")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--fault", choices=FAULTS, default="bad deploy")
    p.add_argument("--level", choices=LEVELS, default="messy")
    args = parser.parse_args(argv)
    try:
        if args.command == "simulate":
            simulate(random.Random(args.seed), args.fault, args.level).save(args.folder)
            print(f"Wrote {args.folder}. The answer is in truth.json.")
            return 0
        incident = simulate(random.Random(args.seed), args.fault, args.level) if args.command == "demo" else Incident.load(args.folder)
        findings = analyse(incident)
        report = markdown(findings, propose(findings))
        print(report)
        if args.command == "demo":
            print(f"Actual cause: {incident.truth['fault']} in {incident.truth['service']}")
        elif args.out:
            Path(args.out).write_text(report, encoding="utf-8", newline="\n")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"rootcaused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
