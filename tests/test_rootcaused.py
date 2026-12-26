import json
import random
import tempfile
import unittest
from pathlib import Path

from rootcaused import Finding, Incident, analyse
from rootcaused.analyse import detect
from rootcaused.cli import main
from rootcaused.logs import blames, novel, template
from rootcaused.model import METRICS
from rootcaused.plan import propose
from rootcaused.sim import simulate


def flat(level=100.0, n=60):
    return [level + (i % 3) for i in range(n)]


class Detection(unittest.TestCase):
    def test_steady_series_and_single_spike_are_ignored(self):
        self.assertIsNone(detect(flat(), "latency_ms"))
        series = flat()
        series[40] = 5000
        self.assertIsNone(detect(series, "latency_ms"))

    def test_step_is_found_at_the_right_minute(self):
        series = flat()[:35] + [600.0] * 25
        self.assertEqual(detect(series, "latency_ms").onset, 35)


class Logs(unittest.TestCase):
    def test_templates_hide_volatile_parts(self):
        a = template("timeout after 31 ms at 10.0.0.1:80 id 9f8e7d6c5b")
        self.assertEqual(a, template("timeout after 9 ms at 10.2.3.4:81 id 1a2b3c4d5e"))

    def test_only_new_errors_are_reported(self):
        logs = [{"minute": m, "service": "a", "level": "ERROR", "message": f"old {m}"} for m in range(60)]
        logs += [{"minute": m, "service": "a", "level": "ERROR", "message": "new"} for m in range(40, 50)]
        self.assertEqual([t for t, _, _ in novel(logs, 40)["a"]], ["new"])

    def test_blame_prefers_whole_names(self):
        self.assertEqual(blames("timeout calling catalog-db", ["catalog", "catalog-db"]), "catalog-db")
        self.assertIsNone(blames("authentic", ["auth"]))


class Analysis(unittest.TestCase):
    def incident(self, **kw):
        topology = {"web": ["api"], "api": ["db"], "db": []}
        metrics = {s: {m: flat(1.0 if m != "latency_ms" else 100.0) for m in METRICS} for s in topology}
        for s in topology:
            metrics[s]["latency_ms"][36:] = [900.0] * 24
        return Incident(topology, metrics, **kw)

    def test_deepest_failing_dependency_wins(self):
        self.assertEqual(analyse(self.incident())[0].service, "db")

    def test_innocent_change_on_a_victim_does_not_win(self):
        change = {"minute": 35, "service": "web", "kind": "deploy", "version": "v2", "previous": "v1", "reversible": True}
        self.assertEqual(analyse(self.incident(changes=[change]))[0].service, "db")

    def test_service_its_callers_do_not_blame_drops(self):
        incident = self.incident(logs=[{"minute": m, "service": "web", "level": "ERROR", "message": "timeout calling cache"} for m in range(37, 50)])
        incident.topology.update(web=["api", "cache"], cache=[])
        incident.metrics["cache"] = incident.metrics["db"]
        incident.metrics["db"] = {m: flat(1.0) for m in METRICS}
        top = analyse(incident)
        self.assertEqual(top[0].service, "cache")
        self.assertTrue(any("blames something else" in a for f in top if f.service == "api" for a in f.against))

    def test_healthy_system_gives_no_findings(self):
        incident = self.incident()
        for s in incident.metrics:
            incident.metrics[s]["latency_ms"] = flat()
        self.assertEqual(analyse(incident), [])
        self.assertIsNone(propose([]).command)

    def test_bad_topology_is_rejected(self):
        with self.assertRaises(ValueError):
            Incident({"a": ["ghost"]}, {"a": {}})


class Plans(unittest.TestCase):
    def finding(self, confidence=0.95, **change):
        c = {"kind": "deploy", "version": "v2", "previous": "v1", "reversible": True, **change}
        return [Finding("api", 5, "bad deploy", ["deploy v2 went out 1 min before"], change=c, confidence=confidence)]

    def test_rollback_only_when_safe(self):
        self.assertIn("undo", propose(self.finding()).command)
        for unsafe in (self.finding(reversible=False), self.finding(previous=None), self.finding(confidence=0.4)):
            plan = propose(unsafe)
            self.assertIsNone(plan.command)
            self.assertTrue(plan.escalate)

    def test_close_call_goes_to_a_person(self):
        findings = self.finding(0.61) + [Finding("db", 4.9, "unknown", confidence=0.45)]
        self.assertTrue(propose(findings).escalate)


class Files(unittest.TestCase):
    def test_round_trip_gives_the_same_ranking(self):
        incident = simulate(random.Random(3), "memory leak")
        with tempfile.TemporaryDirectory() as d:
            incident.save(d)
            self.assertEqual([f.service for f in analyse(Incident.load(d))], [f.service for f in analyse(incident)])
            self.assertEqual(main(["analyse", d, "-o", str(Path(d) / "r.md")]), 0)
            self.assertIn("## Next step", (Path(d) / "r.md").read_text(encoding="utf-8"))
            json.loads((Path(d) / "truth.json").read_text(encoding="utf-8"))
        self.assertEqual(main(["analyse", "missing"]), 2)


if __name__ == "__main__":
    unittest.main()
