"""Bounded-cardinality gauges for scraping an individual runtime."""

from forge_agent.domain.models import AttemptStatus, RunStatus, WaitingReason
from forge_agent.observability.models import Metrics


def render(metrics: Metrics) -> str:
    lines = []
    for name, label, states, counts in (
        ("runs", "status", RunStatus, metrics.runs),
        ("waiting_runs", "reason", WaitingReason, metrics.waiting),
        ("attempts", "status", AttemptStatus, metrics.attempts),
    ):
        lines.append(f"# TYPE forge_{name} gauge")
        for state in states:
            lines.append(f'forge_{name}{{{label}="{state.value}"}} {counts.get(state, 0)}')
    lines.append("# TYPE forge_active_drivers gauge")
    lines.append(f"forge_active_drivers {metrics.active_drivers}")
    if metrics.mean_duration_ms is not None:
        lines.append("# TYPE forge_run_duration_seconds_mean gauge")
        lines.append(f"forge_run_duration_seconds_mean {metrics.mean_duration_ms / 1000}")
    return "\n".join(lines) + "\n"
