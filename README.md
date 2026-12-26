<p align="center"><img src="docs/hero.svg" alt="rootcaused: many symptoms, one root cause" width="100%"></p>

<p align="center">
<a href="https://github.com/harshita-phulwani/rootcaused/actions/workflows/ci.yml"><img alt="CI status" src="https://github.com/harshita-phulwani/rootcaused/actions/workflows/ci.yml/badge.svg"></a>
<img alt="python: 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square">
<img alt="dependencies: none" src="https://img.shields.io/badge/dependencies-none-2ea44f?style=flat-square">
<img alt="cost: free" src="https://img.shields.io/badge/cost-free-2ea44f?style=flat-square">
<img alt="license: MIT" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

**When one service breaks, ten alarms ring.** rootcaused reads metrics, logs, recent changes and the service map, ranks the likely culprits with evidence for and against each, and proposes a next step. It never runs that step itself.

## Results

<p align="center"><img src="docs/results.svg" alt="Bar chart: rootcaused ranks the true cause first in 100, 86 and 71 percent of clean, messy and hostile incidents, ahead of simple baselines" width="100%"></p>

Measured on 2,700 [simulated incidents](src/rootcaused/sim.py) across 6 kinds of fault.

| | |
|---|---|
| True cause among the first three | 99.8% |
| It was sure enough to propose a command | 59% of incidents |
| That command targeted the right service | 97.8% |
| Wrong target on hostile incidents | 6.1% of commands |

## Quick start

```sh
pip install git+https://github.com/harshita-phulwani/rootcaused
rootcaused demo
```

```text
**Most likely cause:** bad deploy in `catalog`
**Roll back catalog to v8.0.7**. deploy v8.5.1 went out 0 min before

Proposed command, not run:
  kubectl rollout undo deployment/catalog

1. `catalog`, bad deploy
   - for: 3 of 3 other failing services depend on it
   - for: new error in its own logs, 11 times: "TypeError: cannot read field 'total' ..."
2. `gateway`, slow or failing service
   - against: its dependency catalog failed at the same time or earlier
```

## How it works

```mermaid
flowchart LR
  M[Metrics] --> A[When did each service<br/>leave its normal range?]
  L[Logs] --> B[Which errors are new,<br/>and whom do they blame?]
  C[Changes] --> D[What went out<br/>just before?]
  T[Service map] --> E[Which failures does<br/>a broken dependency explain?]
  A & B & D & E --> R[Ranked causes<br/>with evidence] --> P{Clear winner?}
  P -->|yes| S[Safe step for a person to run]
  P -->|no| H[Ask a person to choose]
```

The key idea is that a symptom already explained by a broken dependency counts for little.

**Safety rules:** no command when two causes are close, when a change is marked as not reversible, or when there is no earlier version to return to.

## Analyse your own incident

```sh
rootcaused simulate my-incident     # shows the four file formats
rootcaused analyse my-incident -o report.md
```

| File | One entry |
|---|---|
| `topology.json` | `{"web": ["gateway"], "gateway": []}` |
| `metrics.jsonl` | `{"minute": 0, "service": "web", "latency_ms": 41, "error_rate": 0.002, "cpu": 0.3, "memory": 0.4, "rps": 120}` |
| `logs.jsonl` | `{"minute": 31, "service": "web", "level": "ERROR", "message": "timeout calling gateway"}` |
| `changes.json` | `{"minute": 30, "service": "web", "kind": "deploy", "version": "v2", "previous": "v1", "reversible": true}` |

## Limits

- The simulator and the analyser share an author. Real incidents will be harder than "hostile".
- It assumes one root cause, and that the first 40% of the window is healthy.
- The weights compare candidates. They are not calibrated probabilities.

## Development

```sh
git clone https://github.com/harshita-phulwani/rootcaused
cd rootcaused
pip install -e .
python -m unittest discover -s tests
python benchmarks/run.py          # rewrites benchmarks/results.json
```

The parts: [analyse](src/rootcaused/analyse.py), [logs](src/rootcaused/logs.py), [plan](src/rootcaused/plan.py), [sim](src/rootcaused/sim.py).

## License

[MIT](LICENSE)
