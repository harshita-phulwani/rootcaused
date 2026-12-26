from __future__ import annotations

from .analyse import Finding
from .plan import Plan


def markdown(findings: list[Finding], plan: Plan, limit: int = 3) -> str:
    if not findings:
        return "# Incident report\n\nNo anomaly found.\n"
    out = ["# Incident report", "", f"**Most likely cause:** {findings[0].cause} in `{findings[0].service}`", "",
           "## Next step", "", f"**{plan.action}**. {plan.why}", ""]
    if plan.command:
        out += ["Proposed command, not run:", "", "```sh", plan.command, "```", ""]
    if plan.checks:
        out += ["Then check:", ""] + [f"- {c}" for c in plan.checks] + [""]
    out += ["## Candidates", ""]
    for i, f in enumerate(findings[:limit], 1):
        out.append(f"{i}. **`{f.service}`**, {f.cause} (weight {f.confidence:.0%})")
        out += [f"   - for: {e}" for e in f.evidence] + [f"   - against: {a}" for a in f.against]
    out += ["", "_Weights compare the candidates with each other. They are not calibrated probabilities._"]
    return "\n".join(out) + "\n"
