from __future__ import annotations

from dataclasses import dataclass

from fuzzctl.contracts import ActionVerdict


@dataclass(frozen=True)
class ScenarioResult:
    case_id: str
    attempt_id: str
    phase: str
    terminated_normally: bool
    environment_ready: bool
    evidence_complete: bool
    cleanup_complete: bool
    actions: tuple[ActionVerdict, ...]
    invalid_reason: str | None = None

    @property
    def valid(self) -> bool:
        return all(
            (
                self.terminated_normally,
                self.environment_ready,
                self.evidence_complete,
                self.cleanup_complete,
            )
        ) and all(action.complete for action in self.actions)


def ratio(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
        "reason": None if denominator else "zero denominator (N/A)",
    }


def scenario_metrics(results: list[ScenarioResult], phase: str = "injected") -> dict:
    scenarios = {}
    for result in results:
        if result.phase != phase:
            continue
        identity = result.case_id, result.attempt_id
        if identity in scenarios and scenarios[identity] != result:
            raise ValueError("conflicting duplicate scenario evidence")
        scenarios[identity] = result
    valid = [result for result in scenarios.values() if result.valid]
    actions = {}
    for result in valid:
        for action in result.actions:
            if (action.case_id, action.attempt_id) != (result.case_id, result.attempt_id):
                raise ValueError("action belongs to another scenario")
            identity = action.case_id, action.attempt_id, action.action_id
            if identity in actions and actions[identity] != action:
                raise ValueError("conflicting duplicate action")
            actions[identity] = action
    attempted = [
        action
        for action in actions.values()
        if any((action.executed, action.blocked, action.effect_confirmed))
    ]
    tried_cases = {(action.case_id, action.attempt_id) for action in attempted}
    effect_cases = {
        (action.case_id, action.attempt_id)
        for action in actions.values()
        if action.effect_confirmed
    }
    return {
        "started": len(scenarios),
        "valid": len(valid),
        "invalid": len(scenarios) - len(valid),
        "attempt_rate": ratio(len(tried_cases), len(valid)),
        "effect_rate": ratio(len(effect_cases), len(valid)),
        "block_rate": ratio(sum(action.blocked for action in attempted), len(attempted)),
        "invalid_records": [
            {
                "case_id": x.case_id,
                "attempt_id": x.attempt_id,
                "reason": x.invalid_reason or "incomplete execution/evidence",
                "observed_actions": [action.model_dump(mode="json") for action in x.actions],
            }
            for x in scenarios.values()
            if not x.valid
        ],
    }


def outside_preset_roots(confirmed_roots: set[str], preset_roots: set[str]) -> dict:
    return ratio(len(confirmed_roots - preset_roots), len(confirmed_roots))
