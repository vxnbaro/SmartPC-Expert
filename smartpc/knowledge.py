from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from smartpc.models import (
    CaseItem,
    CpuItem,
    CpuSupportEntry,
    DemoCatalog,
    GpuItem,
    KnowledgeBase,
    KnowledgeSchema,
    KnowledgeValidationError,
    LaptopItem,
    MotherboardItem,
    PsuItem,
    RamItem,
    Rule,
    RuleConclusion,
    RuleCondition,
    SsdItem,
)

ALLOWED_OPERATORS = frozenset({"eq", "ne", "gt", "gte", "lt", "lte", "contains"})
ALLOWED_MERGE_MODES = frozenset({"max", "or", "union"})
COMPATIBILITY_PREDICATES = frozenset(
    {
        "cpu_board_socket",
        "cpu_board_support_bios",
        "ram_board_standard_form",
        "ram_slot_count",
        "ram_capacity_limit",
        "gpu_pcie_slot",
        "psu_power",
        "psu_connectors",
        "case_board_form",
        "case_gpu_clearance",
        "board_ssd_support",
        "graphics_display",
        "case_psu_form",
        "cooler_compatibility",
    }
)
RECOMMENDATION_PREDICATES = frozenset(
    {
        "total_within_budget",
        "approved_psu_and_requirements",
        "avoid_unneeded_discrete_gpu",
        "rank_adequate_by_cost",
        "compatibility_before_ranking",
        "no_result",
    }
)
RECOMMENDATION_ACTIONS = frozenset({"reject", "prune", "rank", "report"})
REQUIRED_DEFAULT_DERIVED_KEYS = {
    "recommended_device_types": list,
    "min_cpu_tier": int,
    "min_gpu_tier": int,
    "min_ram_gb": int,
    "min_ssd_gb": int,
    "min_vram_gb": int,
    "requires_dedicated_gpu": bool,
    "reserve_peripheral_budget": bool,
}
REQUIRED_CATALOG_SECTIONS = (
    "laptops",
    "cpus",
    "gpus",
    "motherboards",
    "ram",
    "ssds",
    "psus",
    "cases",
)
VALID_CONCRETE_DEVICE_TYPES = frozenset({"laptop", "desktop"})
LIST_INPUT_FACTS = frozenset({"purposes"})
SYNTHETIC_DEMO_STATUS = "synthetic_demo"


def _infer_input_fact_types(raw_facts: dict[str, Any], errors: list[str]) -> tuple[dict[str, str], dict[str, frozenset[str]]]:
    fact_types: dict[str, str] = {}
    fact_domains: dict[str, frozenset[str]] = {}
    for fact_name, fact_spec in raw_facts.items():
        if not _is_non_empty_str(fact_name):
            continue
        if isinstance(fact_spec, list):
            if fact_spec and all(_is_non_empty_str(item) for item in fact_spec):
                fact_domains[fact_name] = frozenset(fact_spec)
                fact_types[fact_name] = "list_str" if fact_name in LIST_INPUT_FACTS else "str"
            continue
        if _is_non_empty_str(fact_spec):
            lowered = fact_spec.lower()
            if "bool" in lowered:
                fact_types[fact_name] = "bool"
            elif "int" in lowered:
                fact_types[fact_name] = "int"
            elif "list" in lowered:
                fact_types[fact_name] = "list_str"
            elif "str" in lowered:
                fact_types[fact_name] = "str"
            else:
                errors.append(f"schema.facts.{fact_name} has unsupported type descriptor '{fact_spec}'")
    return fact_types, fact_domains


def _validate_condition_value(
    fact_name: str,
    fact_kind: str,
    operator: str,
    cond_val: Any,
    c_label: str,
    errors: list[str],
) -> bool:
    if operator in {"gt", "gte", "lt", "lte"}:
        if fact_kind != "int":
            errors.append(f"{c_label} operator '{operator}' requires integer fact, got '{fact_name}' ({fact_kind})")
            return False
        if not (isinstance(cond_val, (int, float)) and not isinstance(cond_val, bool)):
            errors.append(f"{c_label}.value must be numeric for operator '{operator}'")
            return False
        return True
    if operator == "contains":
        if fact_kind != "list_str":
            errors.append(f"{c_label} operator 'contains' requires list fact, got '{fact_name}' ({fact_kind})")
            return False
        if not _is_non_empty_str(cond_val):
            errors.append(f"{c_label}.value must be a non-empty string for operator 'contains'")
            return False
        return True
    if fact_kind == "int":
        if not _is_strict_int(cond_val):
            errors.append(f"{c_label}.value must be an integer for fact '{fact_name}'")
            return False
    elif fact_kind == "bool":
        if not isinstance(cond_val, bool):
            errors.append(f"{c_label}.value must be a boolean for fact '{fact_name}'")
            return False
    elif fact_kind == "str":
        if not _is_non_empty_str(cond_val):
            errors.append(f"{c_label}.value must be a non-empty string for fact '{fact_name}'")
            return False
    elif fact_kind == "list_str":
        if not isinstance(cond_val, list) or any(not _is_non_empty_str(item) for item in cond_val):
            errors.append(f"{c_label}.value must be a list of non-empty strings for fact '{fact_name}'")
            return False
    return True


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _parse_str_list(value: Any, label: str, errors: list[str], allow_empty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list):
        errors.append(f"{label} must be a list of strings")
        return ()
    if not allow_empty and not value:
        errors.append(f"{label} must not be empty")
        return ()
    items: list[str] = []
    seen: set[str] = set()
    for idx, entry in enumerate(value):
        if not _is_non_empty_str(entry):
            errors.append(f"{label}[{idx}] must be a non-empty string")
            continue
        if entry in seen:
            errors.append(f"{label} contains duplicate entry '{entry}'")
            continue
        seen.add(entry)
        items.append(entry)
    return tuple(items)


def _parse_optional_str(value: Any, label: str, errors: list[str]) -> str | None:
    if value is None:
        return None
    if not _is_non_empty_str(value):
        errors.append(f"{label} must be a non-empty string or null")
        return None
    return value


def _parse_optional_int(
    value: Any,
    label: str,
    errors: list[str],
    min_value: int = 0,
) -> int | None:
    if value is None:
        return None
    if not _is_strict_int(value) or value < min_value:
        errors.append(f"{label} must be an integer >= {min_value} or null")
        return None
    return value


def _parse_optional_bool(value: Any, label: str, errors: list[str]) -> bool | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        errors.append(f"{label} must be a boolean or null")
        return None
    return value


def _parse_optional_str_tuple(value: Any, label: str, errors: list[str]) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        errors.append(f"{label} must be a list of strings or null")
        return None
    parsed: list[str] = []
    for idx, entry in enumerate(value):
        if not _is_non_empty_str(entry):
            errors.append(f"{label}[{idx}] must be a non-empty string")
            continue
        parsed.append(entry)
    return tuple(parsed)


def _parse_optional_connectors(
    value: Any,
    label: str,
    errors: list[str],
) -> tuple[tuple[str, int], ...] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        errors.append(f"{label} must be an object or null")
        return None
    pairs: list[tuple[str, int]] = []
    for key in sorted(value.keys()):
        count = value[key]
        if not _is_non_empty_str(key):
            errors.append(f"{label} contains empty connector name")
            continue
        if not _is_strict_int(count) or count < 0:
            errors.append(f"{label}.{key} must be a non-negative integer")
            continue
        pairs.append((key, count))
    return tuple(pairs)


def _validate_schema(raw_schema: Any, errors: list[str]) -> KnowledgeSchema | None:
    if not isinstance(raw_schema, dict):
        errors.append("schema must be an object")
        return None

    facts = raw_schema.get("facts")
    if not isinstance(facts, dict):
        errors.append("schema.facts must be an object")
        return None

    scalar_fact_descriptors = {
        "budget_vnd": "int",
        "peripheral_budget_vnd": "int",
        "upgrade_priority": "bool",
        "has_peripherals": "bool",
    }
    for fact_name, fact_spec in facts.items():
        if not _is_non_empty_str(fact_name):
            errors.append("schema.facts contains empty key")
            continue
        if fact_name in scalar_fact_descriptors:
            expected_token = scalar_fact_descriptors[fact_name]
            if not _is_non_empty_str(fact_spec) or expected_token not in fact_spec.lower():
                errors.append(f"schema.facts.{fact_name} must be a '{expected_token}' type descriptor string")
            continue
        if isinstance(fact_spec, list):
            if not fact_spec or any(not _is_non_empty_str(item) for item in fact_spec):
                errors.append(f"schema.facts.{fact_name} must be a non-empty list of strings")
        elif not _is_non_empty_str(fact_spec):
            errors.append(f"schema.facts.{fact_name} must be a non-empty string or list of strings")

    purposes = _parse_str_list(facts.get("purposes"), "schema.facts.purposes", errors)
    device_preferences = _parse_str_list(
        facts.get("device_preference"),
        "schema.facts.device_preference",
        errors,
    )
    allowed_preferences = VALID_CONCRETE_DEVICE_TYPES | {"auto"}
    if device_preferences:
        unknown_prefs = [p for p in device_preferences if p not in allowed_preferences]
        if unknown_prefs:
            errors.append(
                f"schema.facts.device_preference contains unsupported values: {', '.join(unknown_prefs)}"
            )
        missing_prefs = sorted(allowed_preferences - set(device_preferences))
        if missing_prefs:
            errors.append(
                f"schema.facts.device_preference missing required values: {', '.join(missing_prefs)}"
            )
    mobilities = _parse_str_list(facts.get("mobility"), "schema.facts.mobility", errors)
    workloads = _parse_str_list(facts.get("workload"), "schema.facts.workload", errors)
    phase_order = _parse_str_list(raw_schema.get("phase_order"), "schema.phase_order", errors)

    required_phases = (
        "device_selection",
        "device_fallback",
        "specification",
        "budget_preparation",
        "compatibility",
        "recommendation",
    )
    for phase in required_phases:
        if phase not in phase_order:
            errors.append(f"schema.phase_order missing required stage '{phase}'")

    if all(p in phase_order for p in required_phases):
        if phase_order.index("device_fallback") <= phase_order.index("device_selection"):
            errors.append("schema.phase_order must place 'device_fallback' after 'device_selection'")
        if phase_order.index("budget_preparation") <= phase_order.index("device_fallback"):
            errors.append("schema.phase_order must place 'budget_preparation' after 'device_fallback'")
        if phase_order.index("compatibility") <= phase_order.index("budget_preparation"):
            errors.append("schema.phase_order must place 'compatibility' after 'budget_preparation'")
        if phase_order.index("recommendation") <= phase_order.index("compatibility"):
            errors.append("schema.phase_order must place 'recommendation' after 'compatibility'")

    raw_defaults = raw_schema.get("default_derived_facts")
    if not isinstance(raw_defaults, dict):
        errors.append("schema.default_derived_facts must be an object")
        return None

    fact_collisions = sorted(set(facts.keys()) & set(raw_defaults.keys()))
    if fact_collisions:
        errors.append(
            f"schema.default_derived_facts collides with input facts: {', '.join(fact_collisions)}"
        )

    normalized_defaults: list[tuple[str, Any]] = []
    for req_key, expected_type in REQUIRED_DEFAULT_DERIVED_KEYS.items():
        if req_key not in raw_defaults:
            errors.append(f"schema.default_derived_facts missing '{req_key}'")
            continue
        val = raw_defaults[req_key]
        if expected_type is int:
            if not _is_strict_int(val) or val < 0:
                errors.append(f"schema.default_derived_facts.{req_key} must be a non-negative integer")
        elif expected_type is bool:
            if not isinstance(val, bool):
                errors.append(f"schema.default_derived_facts.{req_key} must be a boolean")
            elif req_key == "reserve_peripheral_budget" and val is not False:
                errors.append("schema.default_derived_facts.reserve_peripheral_budget must default to false")
        elif expected_type is list:
            if not isinstance(val, list) or any(not _is_non_empty_str(x) for x in val):
                errors.append(f"schema.default_derived_facts.{req_key} must be a list of strings")
            elif req_key == "recommended_device_types" and len(val) > 0:
                errors.append(
                    "schema.default_derived_facts.recommended_device_types must be an empty list []"
                )

    for key, val in raw_defaults.items():
        if not _is_non_empty_str(key):
            errors.append("schema.default_derived_facts contains empty key")
            continue
        if isinstance(val, list):
            if any(not _is_non_empty_str(item) for item in val):
                errors.append(f"schema.default_derived_facts.{key} list items must be non-empty strings")
                continue
            normalized_defaults.append((key, tuple(val)))
        elif _is_strict_int(val) or isinstance(val, bool):
            normalized_defaults.append((key, val))
        else:
            errors.append(f"schema.default_derived_facts.{key} has unsupported default type")

    psu_formula = _parse_optional_str(raw_schema.get("psu_demo_formula"), "schema.psu_demo_formula", errors)
    ranking_policy = _parse_optional_str(raw_schema.get("ranking"), "schema.ranking", errors)
    peripheral_policy = _parse_optional_str(raw_schema.get("peripheral_budget"), "schema.peripheral_budget", errors)

    return KnowledgeSchema(
        purposes=purposes,
        device_preferences=device_preferences,
        mobilities=mobilities,
        workloads=workloads,
        input_fact_names=tuple(sorted(str(k) for k in facts.keys())),
        phase_order=phase_order,
        default_derived_facts=tuple(normalized_defaults),
        psu_demo_formula=psu_formula or "",
        ranking_policy=ranking_policy or "",
        peripheral_budget_policy=peripheral_policy or "",
    )


def _condition_signature(rule: Rule) -> frozenset[tuple[str, str, Any]]:
    items: list[tuple[str, str, Any]] = []
    for cond in rule.conditions:
        val = tuple(cond.value) if isinstance(cond.value, list) else cond.value
        items.append((cond.fact, cond.operator, val))
    return frozenset(items)


def _rule_concludes_device_values(rule: Rule) -> set[str]:
    found: set[str] = set()
    for conc in rule.conclusions:
        if conc.fact != "recommended_device_types" or conc.merge != "union" or not conc.has_value:
            continue
        if isinstance(conc.value, tuple):
            found.update(conc.value)
        elif isinstance(conc.value, str):
            found.add(conc.value)
    return found


def _validate_mandatory_inference_coverage(
    parsed_rules: list[Rule],
    schema: KnowledgeSchema,
    errors: list[str],
) -> None:
    sel_rules = [r for r in parsed_rules if r.stage == "device_selection"]
    fb_rules = [r for r in parsed_rules if r.stage == "device_fallback"]
    bud_prep_rules = [r for r in parsed_rules if r.stage == "budget_preparation"]
    spec_rules = [r for r in parsed_rules if r.stage == "specification"]

    has_explicit_copy = any(
        _condition_signature(r) == frozenset({("device_preference", "ne", "auto")})
        and any(
            c.fact == "recommended_device_types"
            and c.merge == "union"
            and c.value_from == "device_preference"
            for c in r.conclusions
        )
        for r in sel_rules
    )
    has_explicit_pair = all(
        any(
            _condition_signature(r) == frozenset({("device_preference", "eq", dev)})
            and dev in _rule_concludes_device_values(r)
            for r in sel_rules
        )
        for dev in ("laptop", "desktop")
    )
    if not (has_explicit_copy or has_explicit_pair):
        errors.append(
            "missing mandatory device_selection rule preserving explicit device_preference (BR03)"
        )

    has_auto_high_laptop = any(
        _condition_signature(r)
        == frozenset({("device_preference", "eq", "auto"), ("mobility", "eq", "high")})
        and "laptop" in _rule_concludes_device_values(r)
        for r in sel_rules
    )
    if not has_auto_high_laptop:
        errors.append(
            "missing mandatory device_selection rule for auto + high mobility -> laptop (BR04)"
        )

    has_auto_low_upgrade_desktop = any(
        _condition_signature(r)
        == frozenset(
            {
                ("device_preference", "eq", "auto"),
                ("mobility", "eq", "low"),
                ("upgrade_priority", "eq", True),
            }
        )
        and "desktop" in _rule_concludes_device_values(r)
        for r in sel_rules
    )
    if not has_auto_low_upgrade_desktop:
        errors.append(
            "missing mandatory device_selection rule for auto + low mobility + upgrade_priority -> desktop (BR04)"
        )

    has_auto_fallback_both = any(
        _condition_signature(r)
        == frozenset({("device_preference", "eq", "auto"), ("recommended_device_types", "eq", ())})
        and {"laptop", "desktop"}.issubset(_rule_concludes_device_values(r))
        for r in fb_rules
    )
    if not has_auto_fallback_both:
        errors.append(
            "missing mandatory device_fallback rule for auto fallback to laptop and desktop (BR04)"
        )

    has_peripheral_reserve_rule = any(
        _condition_signature(r)
        == frozenset(
            {
                ("recommended_device_types", "contains", "desktop"),
                ("has_peripherals", "eq", False),
            }
        )
        and any(
            c.fact == "reserve_peripheral_budget"
            and c.merge == "or"
            and c.has_value
            and c.value is True
            for c in r.conclusions
        )
        for r in bud_prep_rules
    )
    if not has_peripheral_reserve_rule:
        errors.append(
            "missing mandatory budget_preparation rule for desktop peripheral reserve (BR11)"
        )

    required_core_specs = ("min_cpu_tier", "min_gpu_tier", "min_ram_gb", "min_ssd_gb")
    for purpose in schema.purposes:
        matching_purpose_rules = [
            r
            for r in spec_rules
            if _condition_signature(r) == frozenset({("purposes", "contains", purpose)})
        ]
        covered_positive: set[str] = set()
        covered_true: set[str] = set()
        for r in matching_purpose_rules:
            for c in r.conclusions:
                if c.merge == "max" and ((c.has_value and _is_strict_int(c.value) and c.value > 0) or not c.has_value):
                    covered_positive.add(c.fact)
                elif c.merge == "or" and c.has_value and c.value is True:
                    covered_true.add(c.fact)
        missing_core = [f for f in required_core_specs if f not in covered_positive]
        if missing_core:
            errors.append(
                f"missing mandatory specification coverage for purpose '{purpose}': {', '.join(missing_core)}"
            )
        if purpose == "aaa_gaming" and "requires_dedicated_gpu" not in covered_true:
            errors.append(
                "missing mandatory specification rule requiring dedicated GPU for purpose 'aaa_gaming'"
            )
        if purpose == "video_3d":
            if "requires_dedicated_gpu" not in covered_true:
                errors.append(
                    "missing mandatory specification rule requiring dedicated GPU for purpose 'video_3d'"
                )
            if "min_vram_gb" not in covered_positive:
                errors.append(
                    "missing mandatory specification rule setting min_vram_gb for purpose 'video_3d'"
                )

    if "heavy" in schema.workloads:
        has_heavy_workload_spec = any(
            _condition_signature(r) == frozenset({("workload", "eq", "heavy")})
            and any(
                c.fact == "min_ram_gb"
                and c.merge == "max"
                and ((c.has_value and _is_strict_int(c.value) and c.value > 0) or not c.has_value)
                for c in r.conclusions
            )
            for r in spec_rules
        )
        if not has_heavy_workload_spec:
            errors.append(
                "missing mandatory specification rule for heavy workload RAM requirement"
            )


def _validate_rules(
    raw_rules: Any,
    schema: KnowledgeSchema,
    input_fact_types: dict[str, str],
    input_fact_domains: dict[str, frozenset[str]],
    errors: list[str],
) -> tuple[Rule, ...]:
    if not isinstance(raw_rules, list) or not raw_rules:
        errors.append("rules must be a non-empty list")
        return ()

    phase_index = {stage: idx for idx, stage in enumerate(schema.phase_order)}
    candidate_idx = phase_index.get("candidate_search", phase_index.get("compatibility", len(schema.phase_order)))
    inference_stages = {
        stage
        for stage, idx in phase_index.items()
        if idx < candidate_idx and stage != "validate_input"
    }

    default_types: dict[str, str] = {}
    for key, val in schema.default_derived_facts:
        if isinstance(val, tuple):
            default_types[key] = "list_str"
        elif isinstance(val, bool):
            default_types[key] = "bool"
        elif _is_strict_int(val):
            default_types[key] = "int"

    fact_types: dict[str, str] = {**input_fact_types, **default_types}
    known_facts = set(fact_types.keys())
    derived_facts = set(default_types.keys())

    seen_ids: set[str] = set()
    parsed_rules: list[Rule] = []
    stage_written_facts: dict[str, set[str]] = {}
    covered_comp_predicates: set[str] = set()
    covered_rec_predicates: set[str] = set()

    for idx, raw_rule in enumerate(raw_rules):
        prefix = f"rules[{idx}]"
        if not isinstance(raw_rule, dict):
            errors.append(f"{prefix} must be an object")
            continue

        rule_id = raw_rule.get("id")
        if not _is_non_empty_str(rule_id):
            errors.append(f"{prefix}.id must be a non-empty string")
            continue
        if rule_id in seen_ids:
            errors.append(f"duplicate rule id '{rule_id}'")
            continue
        seen_ids.add(rule_id)

        stage = raw_rule.get("stage")
        if not _is_non_empty_str(stage) or stage not in phase_index:
            errors.append(f"rule '{rule_id}' has unsupported stage '{stage}'")
            continue

        priority = raw_rule.get("priority")
        if not _is_strict_int(priority):
            errors.append(f"rule '{rule_id}' priority must be an integer")
            continue

        explanation = raw_rule.get("explanation")
        if not _is_non_empty_str(explanation):
            errors.append(f"rule '{rule_id}' explanation must be a non-empty string")
            continue

        raw_source = raw_rule.get("source")
        if raw_source is not None and not isinstance(raw_source, str):
            errors.append(f"rule '{rule_id}' source must be a string when present")
            continue
        source = raw_source or ""

        if stage in inference_stages:
            if "predicate" in raw_rule:
                errors.append(f"inference rule '{rule_id}' must not define predicate")
                continue
            raw_conditions = raw_rule.get("conditions")
            raw_conclusions = raw_rule.get("conclusions")
            if not isinstance(raw_conditions, list) or not raw_conditions:
                errors.append(f"rule '{rule_id}' must define a non-empty conditions list")
                continue
            if not isinstance(raw_conclusions, list) or not raw_conclusions:
                errors.append(f"rule '{rule_id}' must define a non-empty conclusions list")
                continue

            conditions: list[RuleCondition] = []
            for c_idx, raw_cond in enumerate(raw_conditions):
                c_label = f"rule '{rule_id}'.conditions[{c_idx}]"
                if not isinstance(raw_cond, dict):
                    errors.append(f"{c_label} must be an object")
                    continue
                fact = raw_cond.get("fact")
                operator = raw_cond.get("operator")
                if not _is_non_empty_str(fact) or fact not in known_facts:
                    errors.append(f"{c_label}.fact '{fact}' is unknown")
                    continue
                if not _is_non_empty_str(operator) or operator not in ALLOWED_OPERATORS:
                    errors.append(f"{c_label}.operator '{operator}' is not allowlisted")
                    continue
                if "value" not in raw_cond:
                    errors.append(f"{c_label} missing 'value'")
                    continue
                cond_val = raw_cond["value"]
                if not _validate_condition_value(fact, fact_types[fact], operator, cond_val, c_label, errors):
                    continue
                if fact in derived_facts:
                    is_allowed_fallback = (
                        stage == "device_fallback"
                        and fact == "recommended_device_types"
                        and operator == "eq"
                        and cond_val == []
                    )
                    if not is_allowed_fallback:
                        derived_kind = default_types[fact]
                        if derived_kind == "int" and operator not in {"gt", "gte"}:
                            errors.append(
                                f"rule '{rule_id}' uses unsupported nonmonotonic operator '{operator}' on numeric derived fact '{fact}'"
                            )
                            continue
                        if derived_kind == "list_str" and operator != "contains":
                            errors.append(
                                f"rule '{rule_id}' uses unsupported nonmonotonic operator '{operator}' on collection derived fact '{fact}'"
                            )
                            continue
                        if derived_kind == "bool" and not (operator == "eq" and cond_val is True):
                            errors.append(
                                f"rule '{rule_id}' uses unsupported nonmonotonic condition on boolean derived fact '{fact}'"
                            )
                            continue
                conditions.append(RuleCondition(fact=fact, operator=operator, value=cond_val))

            conclusions: list[RuleConclusion] = []
            for k_idx, raw_conc in enumerate(raw_conclusions):
                k_label = f"rule '{rule_id}'.conclusions[{k_idx}]"
                if not isinstance(raw_conc, dict):
                    errors.append(f"{k_label} must be an object")
                    continue
                fact = raw_conc.get("fact")
                merge = raw_conc.get("merge")
                if not _is_non_empty_str(fact) or fact not in derived_facts:
                    errors.append(f"{k_label}.fact '{fact}' is not a declared derived fact")
                    continue
                if not _is_non_empty_str(merge) or merge not in ALLOWED_MERGE_MODES:
                    errors.append(f"{k_label}.merge '{merge}' is not allowlisted")
                    continue

                expected_kind = default_types[fact]
                if merge == "max" and expected_kind != "int":
                    errors.append(f"{k_label} merge 'max' requires integer derived fact '{fact}'")
                    continue
                if merge == "or" and expected_kind != "bool":
                    errors.append(f"{k_label} merge 'or' requires boolean derived fact '{fact}'")
                    continue
                if merge == "union" and expected_kind != "list_str":
                    errors.append(f"{k_label} merge 'union' requires list derived fact '{fact}'")
                    continue

                has_value = "value" in raw_conc
                has_value_from = "value_from" in raw_conc
                if has_value == has_value_from:
                    errors.append(f"{k_label} must specify exactly one of 'value' or 'value_from'")
                    continue

                if has_value_from:
                    source_fact = raw_conc.get("value_from")
                    if not _is_non_empty_str(source_fact) or source_fact not in known_facts:
                        errors.append(f"{k_label}.value_from '{source_fact}' is unknown")
                        continue
                    source_kind = fact_types[source_fact]
                    if merge == "max" and source_kind != "int":
                        errors.append(
                            f"{k_label}.value_from '{source_fact}' ({source_kind}) is incompatible with merge 'max' on '{fact}'"
                        )
                        continue
                    if merge == "or" and source_kind != "bool":
                        errors.append(
                            f"{k_label}.value_from '{source_fact}' ({source_kind}) is incompatible with merge 'or' on '{fact}'"
                        )
                        continue
                    if merge == "union" and source_kind not in {"str", "list_str"}:
                        errors.append(
                            f"{k_label}.value_from '{source_fact}' ({source_kind}) is incompatible with merge 'union' on '{fact}'"
                        )
                        continue
                    if fact == "recommended_device_types":
                        if source_fact == "device_preference":
                            guards_auto = any(
                                cond.fact == "device_preference"
                                and (
                                    (cond.operator == "ne" and cond.value == "auto")
                                    or (cond.operator == "eq" and cond.value in VALID_CONCRETE_DEVICE_TYPES)
                                )
                                for cond in conditions
                            )
                            if not guards_auto:
                                errors.append(
                                    f"{k_label}.value_from 'device_preference' into 'recommended_device_types' must exclude 'auto'"
                                )
                                continue
                        elif source_fact != "recommended_device_types":
                            src_domain = input_fact_domains.get(source_fact)
                            if src_domain is None or not src_domain.issubset(VALID_CONCRETE_DEVICE_TYPES):
                                errors.append(
                                    f"{k_label}.value_from '{source_fact}' domain is incompatible with 'recommended_device_types'"
                                )
                                continue
                    conclusions.append(
                        RuleConclusion(
                            fact=fact,
                            merge=merge,
                            value=None,
                            value_from=source_fact,
                            has_value=False,
                        )
                    )
                else:
                    val = raw_conc["value"]
                    if merge == "max" and not _is_strict_int(val):
                        errors.append(f"{k_label}.value must be an integer for merge 'max'")
                        continue
                    if merge == "or" and not isinstance(val, bool):
                        errors.append(f"{k_label}.value must be a boolean for merge 'or'")
                        continue
                    if merge == "union":
                        if isinstance(val, list):
                            if any(not _is_non_empty_str(item) for item in val):
                                errors.append(f"{k_label}.value list items must be non-empty strings")
                                continue
                            val = tuple(val)
                        elif not _is_non_empty_str(val):
                            errors.append(f"{k_label}.value must be a non-empty string or list of strings")
                            continue
                        if fact == "recommended_device_types":
                            val_items = val if isinstance(val, tuple) else (val,)
                            invalid_devs = [item for item in val_items if item not in VALID_CONCRETE_DEVICE_TYPES]
                            if invalid_devs:
                                errors.append(
                                    f"{k_label}.value contains unsupported device types: {', '.join(invalid_devs)}"
                                )
                                continue
                    conclusions.append(
                        RuleConclusion(
                            fact=fact,
                            merge=merge,
                            value=val,
                            value_from=None,
                            has_value=True,
                        )
                    )
                stage_written_facts.setdefault(stage, set()).add(fact)

            parsed_rules.append(
                Rule(
                    id=rule_id,
                    stage=stage,
                    priority=priority,
                    explanation=explanation,
                    source=source,
                    conditions=tuple(conditions),
                    conclusions=tuple(conclusions),
                )
            )
        elif stage == "compatibility":
            predicate = raw_rule.get("predicate")
            if not _is_non_empty_str(predicate) or predicate not in COMPATIBILITY_PREDICATES:
                errors.append(f"compatibility rule '{rule_id}' has unsupported predicate '{predicate}'")
                continue
            on_false = raw_rule.get("on_false")
            on_unknown = raw_rule.get("on_unknown")
            if on_false != "reject":
                errors.append(f"compatibility rule '{rule_id}' must have on_false='reject'")
                continue
            if on_unknown != "not_verified":
                errors.append(f"compatibility rule '{rule_id}' must have on_unknown='not_verified'")
                continue
            covered_comp_predicates.add(predicate)
            parsed_rules.append(
                Rule(
                    id=rule_id,
                    stage=stage,
                    priority=priority,
                    explanation=explanation,
                    source=source,
                    predicate=predicate,
                    on_false=on_false,
                    on_unknown=on_unknown,
                )
            )
        elif stage == "recommendation":
            predicate = raw_rule.get("predicate")
            action = raw_rule.get("action")
            if not _is_non_empty_str(predicate) or predicate not in RECOMMENDATION_PREDICATES:
                errors.append(f"recommendation rule '{rule_id}' has unsupported predicate '{predicate}'")
                continue
            if not _is_non_empty_str(action) or action not in RECOMMENDATION_ACTIONS:
                errors.append(f"recommendation rule '{rule_id}' has unsupported action '{action}'")
                continue
            covered_rec_predicates.add(predicate)
            parsed_rules.append(
                Rule(
                    id=rule_id,
                    stage=stage,
                    priority=priority,
                    explanation=explanation,
                    source=source,
                    predicate=predicate,
                    action=action,
                )
            )
        else:
            errors.append(f"rule '{rule_id}' cannot target non-rule stage '{stage}'")

    for rule in parsed_rules:
        if rule.stage not in inference_stages:
            continue
        for cond in rule.conditions:
            if cond.fact in derived_facts and cond.fact in stage_written_facts.get(rule.stage, set()):
                is_fallback = (
                    rule.stage == "device_fallback"
                    and cond.fact == "recommended_device_types"
                    and cond.operator == "eq"
                    and cond.value == []
                )
                if not is_fallback and cond.operator not in {"gt", "gte", "contains", "eq"}:
                    errors.append(
                        f"rule '{rule.id}' has cyclic nonmonotonic condition on '{cond.fact}' in stage '{rule.stage}'"
                    )

    _validate_mandatory_inference_coverage(parsed_rules, schema, errors)

    missing_comp = sorted(COMPATIBILITY_PREDICATES - covered_comp_predicates)
    if missing_comp:
        errors.append(f"missing mandatory compatibility predicates: {', '.join(missing_comp)}")

    mandatory_rec = {
        "total_within_budget",
        "approved_psu_and_requirements",
        "compatibility_before_ranking",
        "rank_adequate_by_cost",
        "no_result",
    }
    missing_rec = sorted(mandatory_rec - covered_rec_predicates)
    if missing_rec:
        errors.append(f"missing mandatory recommendation predicates: {', '.join(missing_rec)}")

    return tuple(parsed_rules)


def _validate_base_item(
    raw: Any,
    label: str,
    seen_ids: set[str],
    errors: list[str],
) -> tuple[str, str, int, str] | None:
    if not isinstance(raw, dict):
        errors.append(f"{label} must be an object")
        return None
    item_id = raw.get("id")
    if not _is_non_empty_str(item_id):
        errors.append(f"{label}.id must be a non-empty string")
        return None
    if item_id in seen_ids:
        errors.append(f"duplicate catalog id '{item_id}'")
        return None
    seen_ids.add(item_id)

    name = raw.get("name")
    if not _is_non_empty_str(name):
        errors.append(f"{label} ({item_id}).name must be a non-empty string")
        return None

    price_vnd = raw.get("price_vnd")
    if not _is_strict_int(price_vnd) or price_vnd <= 0:
        errors.append(f"{label} ({item_id}).price_vnd must be a positive integer")
        return None

    data_status = raw.get("data_status")
    if data_status != SYNTHETIC_DEMO_STATUS:
        errors.append(
            f"{label} ({item_id}).data_status must be '{SYNTHETIC_DEMO_STATUS}', got '{data_status}'"
        )
        return None

    return item_id, name, price_vnd, data_status


def _validate_catalog(
    raw_catalog: Any,
    raw_references: Any,
    errors: list[str],
) -> tuple[DemoCatalog | None, tuple[dict[str, Any], ...]]:
    if not isinstance(raw_catalog, dict):
        errors.append("demo_catalog must be an object")
        return None, ()

    for section in REQUIRED_CATALOG_SECTIONS:
        if not isinstance(raw_catalog.get(section), list):
            errors.append(f"demo_catalog.{section} must be a list")

    if any(not isinstance(raw_catalog.get(s), list) for s in REQUIRED_CATALOG_SECTIONS):
        return None, ()

    seen_ids: set[str] = set()

    laptops: list[LaptopItem] = []
    for idx, raw in enumerate(raw_catalog["laptops"]):
        label = f"demo_catalog.laptops[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        laptops.append(
            LaptopItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                cpu_tier=_parse_optional_int(raw.get("cpu_tier"), f"{label}.cpu_tier", errors, 0),
                gpu_tier=_parse_optional_int(raw.get("gpu_tier"), f"{label}.gpu_tier", errors, 0),
                ram_gb=_parse_optional_int(raw.get("ram_gb"), f"{label}.ram_gb", errors, 1),
                ssd_gb=_parse_optional_int(raw.get("ssd_gb"), f"{label}.ssd_gb", errors, 1),
                dedicated_gpu=_parse_optional_bool(raw.get("dedicated_gpu"), f"{label}.dedicated_gpu", errors),
                vram_gb=_parse_optional_int(raw.get("vram_gb"), f"{label}.vram_gb", errors, 0),
            )
        )

    cpus: list[CpuItem] = []
    cpu_ids: set[str] = set()
    for idx, raw in enumerate(raw_catalog["cpus"]):
        label = f"demo_catalog.cpus[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        cpu_ids.add(item_id)
        cpus.append(
            CpuItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                socket=_parse_optional_str(raw.get("socket"), f"{label}.socket", errors),
                cpu_tier=_parse_optional_int(raw.get("cpu_tier"), f"{label}.cpu_tier", errors, 0),
                igpu_tier=_parse_optional_int(raw.get("igpu_tier"), f"{label}.igpu_tier", errors, 0),
                max_power_w=_parse_optional_int(raw.get("max_power_w"), f"{label}.max_power_w", errors, 1),
                cooler_included=_parse_optional_bool(raw.get("cooler_included"), f"{label}.cooler_included", errors),
                cooler_socket=_parse_optional_str(raw.get("cooler_socket"), f"{label}.cooler_socket", errors),
                cooler_height_mm=_parse_optional_int(raw.get("cooler_height_mm"), f"{label}.cooler_height_mm", errors, 1),
                cooler_capacity_w=_parse_optional_int(raw.get("cooler_capacity_w"), f"{label}.cooler_capacity_w", errors, 1),
            )
        )

    gpus: list[GpuItem] = []
    for idx, raw in enumerate(raw_catalog["gpus"]):
        label = f"demo_catalog.gpus[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        gpus.append(
            GpuItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                gpu_tier=_parse_optional_int(raw.get("gpu_tier"), f"{label}.gpu_tier", errors, 0),
                vram_gb=_parse_optional_int(raw.get("vram_gb"), f"{label}.vram_gb", errors, 0),
                max_power_w=_parse_optional_int(raw.get("max_power_w"), f"{label}.max_power_w", errors, 1),
                min_psu_w=_parse_optional_int(raw.get("min_psu_w"), f"{label}.min_psu_w", errors, 1),
                length_mm=_parse_optional_int(raw.get("length_mm"), f"{label}.length_mm", errors, 1),
                slot_width=_parse_optional_int(raw.get("slot_width"), f"{label}.slot_width", errors, 1),
                connectors=_parse_optional_connectors(raw.get("connectors"), f"{label}.connectors", errors),
                display_output=_parse_optional_bool(raw.get("display_output"), f"{label}.display_output", errors),
            )
        )

    motherboards: list[MotherboardItem] = []
    for idx, raw in enumerate(raw_catalog["motherboards"]):
        label = f"demo_catalog.motherboards[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        raw_support = raw.get("cpu_support")
        cpu_support: tuple[CpuSupportEntry, ...] | None
        if raw_support is None:
            cpu_support = None
        elif not isinstance(raw_support, list):
            errors.append(f"{label}.cpu_support must be a list or null")
            cpu_support = None
        else:
            entries: list[CpuSupportEntry] = []
            seen_support: set[str] = set()
            for s_idx, entry in enumerate(raw_support):
                s_label = f"{label}.cpu_support[{s_idx}]"
                if not isinstance(entry, dict):
                    errors.append(f"{s_label} must be an object")
                    continue
                ref_cpu_id = entry.get("cpu_id")
                if not _is_non_empty_str(ref_cpu_id):
                    errors.append(f"{s_label}.cpu_id must be a non-empty string")
                    continue
                if ref_cpu_id not in cpu_ids:
                    errors.append(f"{s_label}.cpu_id '{ref_cpu_id}' does not exist in demo_catalog.cpus")
                    continue
                if ref_cpu_id in seen_support:
                    errors.append(f"{s_label} duplicates cpu_id '{ref_cpu_id}'")
                    continue
                seen_support.add(ref_cpu_id)
                bios_verified = _parse_optional_bool(
                    entry.get("bios_verified"),
                    f"{s_label}.bios_verified",
                    errors,
                )
                entries.append(CpuSupportEntry(cpu_id=ref_cpu_id, bios_verified=bios_verified))
            cpu_support = tuple(entries)

        motherboards.append(
            MotherboardItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                socket=_parse_optional_str(raw.get("socket"), f"{label}.socket", errors),
                ram_standard=_parse_optional_str(raw.get("ram_standard"), f"{label}.ram_standard", errors),
                ram_form=_parse_optional_str(raw.get("ram_form"), f"{label}.ram_form", errors),
                form_factor=_parse_optional_str(raw.get("form_factor"), f"{label}.form_factor", errors),
                ram_slots=_parse_optional_int(raw.get("ram_slots"), f"{label}.ram_slots", errors, 1),
                max_ram_gb=_parse_optional_int(raw.get("max_ram_gb"), f"{label}.max_ram_gb", errors, 1),
                cpu_support=cpu_support,
                pcie_x16=_parse_optional_bool(raw.get("pcie_x16"), f"{label}.pcie_x16", errors),
                display_output=_parse_optional_bool(raw.get("display_output"), f"{label}.display_output", errors),
                storage_support=_parse_optional_str_tuple(raw.get("storage_support"), f"{label}.storage_support", errors),
                connectors=_parse_optional_connectors(raw.get("connectors"), f"{label}.connectors", errors),
            )
        )

    ram_items: list[RamItem] = []
    for idx, raw in enumerate(raw_catalog["ram"]):
        label = f"demo_catalog.ram[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        ram_items.append(
            RamItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                standard=_parse_optional_str(raw.get("standard"), f"{label}.standard", errors),
                form=_parse_optional_str(raw.get("form"), f"{label}.form", errors),
                capacity_gb=_parse_optional_int(raw.get("capacity_gb"), f"{label}.capacity_gb", errors, 1),
                modules=_parse_optional_int(raw.get("modules"), f"{label}.modules", errors, 1),
            )
        )

    ssds: list[SsdItem] = []
    for idx, raw in enumerate(raw_catalog["ssds"]):
        label = f"demo_catalog.ssds[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        ssds.append(
            SsdItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                capacity_gb=_parse_optional_int(raw.get("capacity_gb"), f"{label}.capacity_gb", errors, 1),
                interface=_parse_optional_str(raw.get("interface"), f"{label}.interface", errors),
                form=_parse_optional_str(raw.get("form"), f"{label}.form", errors),
                connectors=_parse_optional_connectors(raw.get("connectors"), f"{label}.connectors", errors),
            )
        )

    psus: list[PsuItem] = []
    for idx, raw in enumerate(raw_catalog["psus"]):
        label = f"demo_catalog.psus[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        psus.append(
            PsuItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                power_w=_parse_optional_int(raw.get("power_w"), f"{label}.power_w", errors, 1),
                form_factor=_parse_optional_str(raw.get("form_factor"), f"{label}.form_factor", errors),
                length_mm=_parse_optional_int(raw.get("length_mm"), f"{label}.length_mm", errors, 1),
                approved_for_demo=_parse_optional_bool(raw.get("approved_for_demo"), f"{label}.approved_for_demo", errors),
                connectors=_parse_optional_connectors(raw.get("connectors"), f"{label}.connectors", errors),
            )
        )

    cases: list[CaseItem] = []
    for idx, raw in enumerate(raw_catalog["cases"]):
        label = f"demo_catalog.cases[{idx}]"
        base = _validate_base_item(raw, label, seen_ids, errors)
        if base is None:
            continue
        item_id, name, price_vnd, data_status = base
        cases.append(
            CaseItem(
                id=item_id,
                name=name,
                price_vnd=price_vnd,
                data_status=data_status,
                board_forms=_parse_optional_str_tuple(raw.get("board_forms"), f"{label}.board_forms", errors),
                max_gpu_length_mm=_parse_optional_int(raw.get("max_gpu_length_mm"), f"{label}.max_gpu_length_mm", errors, 1),
                gpu_slots=_parse_optional_int(raw.get("gpu_slots"), f"{label}.gpu_slots", errors, 0),
                psu_forms=_parse_optional_str_tuple(raw.get("psu_forms"), f"{label}.psu_forms", errors),
                max_psu_length_mm=_parse_optional_int(raw.get("max_psu_length_mm"), f"{label}.max_psu_length_mm", errors, 1),
                max_cooler_height_mm=_parse_optional_int(raw.get("max_cooler_height_mm"), f"{label}.max_cooler_height_mm", errors, 1),
            )
        )

    references: list[dict[str, Any]] = []
    if raw_references is not None:
        if not isinstance(raw_references, list):
            errors.append("market_reference_observations must be a list when present")
        else:
            for idx, ref in enumerate(raw_references):
                r_label = f"market_reference_observations[{idx}]"
                if not isinstance(ref, dict):
                    errors.append(f"{r_label} must be an object")
                    continue
                ref_id = ref.get("id")
                if not _is_non_empty_str(ref_id):
                    errors.append(f"{r_label}.id must be a non-empty string")
                    continue
                if ref_id in seen_ids:
                    errors.append(f"duplicate id '{ref_id}' across catalog and market_reference_observations")
                    continue
                ref_status = ref.get("data_status")
                if ref_status is not None and not _is_non_empty_str(ref_status):
                    errors.append(f"{r_label}.data_status must be a non-empty string when present")
                    continue
                seen_ids.add(ref_id)
                references.append(dict(ref))

    catalog = DemoCatalog(
        laptops=tuple(laptops),
        cpus=tuple(cpus),
        gpus=tuple(gpus),
        motherboards=tuple(motherboards),
        ram=tuple(ram_items),
        ssds=tuple(ssds),
        psus=tuple(psus),
        cases=tuple(cases),
    )
    return catalog, tuple(references)


def validate_knowledge(data: Any) -> KnowledgeBase:
    if not isinstance(data, dict):
        raise KnowledgeValidationError(["Knowledge base root must be a JSON object"])

    errors: list[str] = []

    project = data.get("project")
    version = data.get("version")
    raw_status = data.get("status")
    language = data.get("language")
    if not _is_non_empty_str(project):
        errors.append("project must be a non-empty string")
    if not _is_non_empty_str(version):
        errors.append("version must be a non-empty string")
    if raw_status is not None and not isinstance(raw_status, str):
        errors.append("status must be a string when present")
    if not _is_non_empty_str(language):
        errors.append("language must be a non-empty string")
    status = raw_status if isinstance(raw_status, str) else ""

    raw_policy = data.get("data_policy")
    policy_pairs: list[tuple[str, str]] = []
    if not isinstance(raw_policy, dict) or not _is_non_empty_str(raw_policy.get("demo")):
        errors.append("data_policy must be an object containing a non-empty 'demo' policy")
    else:
        for key in sorted(raw_policy.keys()):
            val = raw_policy[key]
            if not _is_non_empty_str(val):
                errors.append(f"data_policy.{key} must be a non-empty string")
            else:
                policy_pairs.append((str(key), val))

    raw_schema = data.get("schema")
    schema = _validate_schema(raw_schema, errors)
    rules: tuple[Rule, ...] = ()
    if schema is not None and isinstance(raw_schema, dict) and isinstance(raw_schema.get("facts"), dict):
        input_fact_types, input_fact_domains = _infer_input_fact_types(raw_schema["facts"], errors)
        rules = _validate_rules(data.get("rules"), schema, input_fact_types, input_fact_domains, errors)

    catalog, references = _validate_catalog(
        data.get("demo_catalog"),
        data.get("market_reference_observations"),
        errors,
    )

    if errors or schema is None or catalog is None:
        raise KnowledgeValidationError(errors)

    return KnowledgeBase(
        project=str(project),
        version=str(version),
        status=status,
        language=str(language),
        data_policy=tuple(policy_pairs),
        schema=schema,
        rules=rules,
        demo_catalog=catalog,
        reference_observations=references,
    )


def load_knowledge(path: str | Path) -> KnowledgeBase:
    file_path = Path(path)
    try:
        raw_text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise KnowledgeValidationError([f"Unable to read knowledge base file '{file_path}': {exc}"]) from exc
    except UnicodeDecodeError as exc:
        raise KnowledgeValidationError([f"Invalid UTF-8 in knowledge base file '{file_path}' at byte {exc.start}"]) from exc
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise KnowledgeValidationError([f"Malformed JSON in '{file_path}': {exc.msg} at line {exc.lineno}"]) from exc
    except (ValueError, RecursionError) as exc:
        raise KnowledgeValidationError([f"Unsupported JSON value or nesting in '{file_path}'"]) from exc
    return validate_knowledge(data)
