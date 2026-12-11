from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from smartpc.models import (
    DerivedRequirements,
    InferenceStep,
    KnowledgeSchema,
    KnowledgeValidationError,
    Rule,
    RuleConclusion,
    RuleCondition,
)

CONCRETE_DEVICE_TYPES = frozenset({"laptop", "desktop"})

CORE_DERIVED_KEYS = frozenset(
    {
        "recommended_device_types",
        "min_cpu_tier",
        "min_gpu_tier",
        "min_ram_gb",
        "min_ssd_gb",
        "min_vram_gb",
        "requires_dedicated_gpu",
        "reserve_peripheral_budget",
    }
)


def _is_strict_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _strict_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        if len(left) != len(right):
            return False
        return all(_strict_equal(a, b) for a, b in zip(left, right))
    return bool(left == right)


def _strict_contains(container: Any, target: Any) -> bool:
    if not isinstance(container, (list, tuple, set, frozenset)):
        return False
    return any(_strict_equal(item, target) for item in container)


def _evaluate_condition(working_facts: Mapping[str, Any], condition: RuleCondition) -> bool:
    if condition.fact not in working_facts:
        return False
    actual = working_facts[condition.fact]
    if actual is None:
        return False
    expected = condition.value
    op = condition.operator
    if op == "eq":
        return _strict_equal(actual, expected)
    if op == "ne":
        return not _strict_equal(actual, expected)
    if op == "contains":
        return _strict_contains(actual, expected)
    if op in {"gt", "gte", "lt", "lte"}:
        if not (_is_strict_number(actual) and _is_strict_number(expected)):
            return False
        if op == "gt":
            return bool(actual > expected)
        if op == "gte":
            return bool(actual >= expected)
        if op == "lt":
            return bool(actual < expected)
        return bool(actual <= expected)
    raise ValueError(f"Unsupported operator: {op}")


def _resolve_conclusion_value(
    conclusion: RuleConclusion,
    working_facts: Mapping[str, Any],
) -> tuple[bool, Any]:
    if conclusion.has_value:
        return True, conclusion.value
    if conclusion.value_from is None or conclusion.value_from not in working_facts:
        return False, None
    val = working_facts[conclusion.value_from]
    if val is None:
        return False, None
    return True, val


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _merge_value(current: Any, proposed: Any, merge_mode: str) -> Any:
    if merge_mode == "max":
        if not (_is_strict_int(current) and _is_strict_int(proposed)):
            raise ValueError(
                f"Merge 'max' requires integer operands, got {type(current).__name__} and {type(proposed).__name__}"
            )
        return max(current, proposed)
    if merge_mode == "or":
        if not (isinstance(current, bool) and isinstance(proposed, bool)):
            raise ValueError(
                f"Merge 'or' requires boolean operands, got {type(current).__name__} and {type(proposed).__name__}"
            )
        return bool(current or proposed)
    if merge_mode == "union":
        if not isinstance(current, list):
            raise ValueError(f"Merge 'union' requires list target, got {type(current).__name__}")
        if isinstance(proposed, (list, tuple, set, frozenset)):
            additions = list(proposed)
            if any(not _is_non_empty_str(item) for item in additions):
                raise ValueError("Merge 'union' list additions must contain non-empty strings")
        elif _is_non_empty_str(proposed):
            additions = [proposed]
        else:
            raise ValueError(
                f"Merge 'union' requires string or string collection addition, got {type(proposed).__name__}"
            )
        merged = list(current)
        for item in additions:
            if not any(_strict_equal(existing, item) for existing in merged):
                merged.append(item)
        return merged
    raise ValueError(f"Unsupported merge mode: {merge_mode}")


def _snapshot_value(value: Any) -> Any:
    if isinstance(value, list):
        return list(value)
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, dict):
        return copy.deepcopy(value)
    return value


def _inference_stages(schema: KnowledgeSchema) -> tuple[str, ...]:
    stages: list[str] = []
    for stage in schema.phase_order:
        if stage in {"candidate_search", "compatibility", "recommendation"}:
            break
        if stage == "validate_input":
            continue
        stages.append(stage)
    return tuple(stages)


def infer(
    input_facts: Mapping[str, Any],
    rules: Sequence[Rule],
    schema: KnowledgeSchema,
) -> tuple[DerivedRequirements, tuple[InferenceStep, ...]]:
    immutable_inputs: dict[str, Any] = {
        key: copy.deepcopy(val) for key, val in input_facts.items()
    }
    derived_facts: dict[str, Any] = schema.default_facts_dict()
    input_keys = set(schema.input_fact_names) | set(immutable_inputs.keys())
    fact_collisions = sorted(input_keys & set(derived_facts.keys()))
    if fact_collisions:
        raise KnowledgeValidationError(
            [f"Derived facts cannot share names with input facts: {', '.join(fact_collisions)}"]
        )
    if derived_facts.get("recommended_device_types"):
        raise KnowledgeValidationError(
            ["schema.default_derived_facts.recommended_device_types must be empty"]
        )
    if derived_facts.get("reserve_peripheral_budget") is not False:
        raise KnowledgeValidationError(
            ["schema.default_derived_facts.reserve_peripheral_budget must be false"]
        )
    derived_keys = set(derived_facts.keys())
    working_facts: dict[str, Any] = {**derived_facts, **immutable_inputs}
    explicit_pref = immutable_inputs.get("device_preference")
    has_explicit_device = isinstance(explicit_pref, str) and explicit_pref in CONCRETE_DEVICE_TYPES

    stages = _inference_stages(schema)
    trace: list[InferenceStep] = []

    for stage in stages:
        stage_rules = sorted(
            (rule for rule in rules if rule.stage == stage),
            key=lambda r: (-r.priority, r.id),
        )
        if not stage_rules:
            continue

        fired_rule_ids: set[str] = set()
        max_passes = len(stage_rules) * 4 + 4
        passes = 0

        while passes < max_passes:
            passes += 1
            stage_progressed = False

            for rule in stage_rules:
                if not all(_evaluate_condition(working_facts, cond) for cond in rule.conditions):
                    continue

                matched_facts = {
                    cond.fact: _snapshot_value(working_facts[cond.fact])
                    for cond in rule.conditions
                }

                proposed_records: list[dict[str, Any]] = []
                candidate_updates: dict[str, Any] = {}
                changed = False

                for conc in rule.conclusions:
                    if conc.fact in input_keys:
                        raise ValueError(f"Rule '{rule.id}' cannot mutate immutable input fact '{conc.fact}'")
                    if conc.fact not in derived_keys:
                        continue
                    ok_val, raw_proposed = _resolve_conclusion_value(conc, working_facts)
                    if not ok_val:
                        continue
                    current_val = candidate_updates.get(conc.fact, derived_facts[conc.fact])
                    new_val = _merge_value(current_val, raw_proposed, conc.merge)
                    if conc.fact == "recommended_device_types":
                        invalid_items = [item for item in new_val if item not in CONCRETE_DEVICE_TYPES]
                        if invalid_items:
                            raise ValueError(
                                f"Unsupported inferred device types: {', '.join(invalid_items)}"
                            )
                        if has_explicit_device:
                            new_val = [item for item in new_val if item == explicit_pref]
                    if not _strict_equal(current_val, new_val):
                        changed = True
                    candidate_updates[conc.fact] = new_val
                    proposed_records.append(
                        {
                            "fact": conc.fact,
                            "merge": conc.merge,
                            "proposed": _snapshot_value(raw_proposed),
                            "value_from": conc.value_from,
                        }
                    )

                if rule.id in fired_rule_ids and not changed:
                    continue

                for key, val in candidate_updates.items():
                    derived_facts[key] = val
                    working_facts[key] = val

                resulting_snapshot = {
                    key: _snapshot_value(derived_facts[key])
                    for key in candidate_updates
                }

                trace.append(
                    InferenceStep(
                        rule_id=rule.id,
                        stage=rule.stage,
                        priority=rule.priority,
                        explanation=rule.explanation,
                        matched_facts=matched_facts,
                        proposed_conclusions=tuple(proposed_records),
                        resulting_facts=resulting_snapshot,
                        changed=changed,
                    )
                )
                fired_rule_ids.add(rule.id)
                stage_progressed = True

            if not stage_progressed:
                break

        if stage == "device_fallback" and has_explicit_device:
            derived_facts["recommended_device_types"] = [explicit_pref]
            working_facts["recommended_device_types"] = [explicit_pref]

    extra = tuple(
        (key, tuple(val) if isinstance(val, list) else val)
        for key, val in sorted(derived_facts.items())
        if key not in CORE_DERIVED_KEYS
    )

    derived = DerivedRequirements(
        recommended_device_types=tuple(derived_facts["recommended_device_types"]),
        min_cpu_tier=int(derived_facts["min_cpu_tier"]),
        min_gpu_tier=int(derived_facts["min_gpu_tier"]),
        min_ram_gb=int(derived_facts["min_ram_gb"]),
        min_ssd_gb=int(derived_facts["min_ssd_gb"]),
        min_vram_gb=int(derived_facts["min_vram_gb"]),
        requires_dedicated_gpu=bool(derived_facts["requires_dedicated_gpu"]),
        reserve_peripheral_budget=bool(derived_facts["reserve_peripheral_budget"]),
        extra_facts=extra,
    )
    return derived, tuple(trace)
