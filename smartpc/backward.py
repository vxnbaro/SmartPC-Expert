from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from smartpc.knowledge import validate_knowledge
from smartpc.models import KnowledgeValidationError
from smartpc.prolog import DEFAULT_KB_PATH, _sources, export_knowledge, export_rules, proof_exchange
from smartpc.upgrade_models import Assessment, Dimension, GapStatus


@dataclass(frozen=True)
class Fact:
    value: bool | int | None
    evidence: tuple[str, ...] = ()


def assessment_facts(assessment: Assessment) -> tuple[dict[str, Fact], tuple[str, ...]]:
    names = {
        Dimension.CPU: "cpu_meets", Dimension.GPU: "gpu_meets",
        Dimension.RAM: "ram_meets", Dimension.SSD: "ssd_meets",
        Dimension.DEDICATED: "dedicated_meets", Dimension.VRAM: "vram_meets",
    }
    facts = {}
    inactive = []
    for gap in assessment.gaps:
        name = names[gap.field]
        if gap.status == GapStatus.NOT_APPLICABLE:
            inactive.append(name)
        else:
            value = None if gap.status == GapStatus.UNKNOWN else gap.status == GapStatus.MEETS
            facts[name] = Fact(value, gap.evidence_ids)
    return facts, tuple(inactive)


def base_digest(entry: Path = DEFAULT_KB_PATH) -> str:
    raw = export_knowledge(entry)
    validate_knowledge(raw)
    canonical = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _require(condition: bool, label: str) -> None:
    if not condition:
        raise KnowledgeValidationError([f"Invalid backward proof {label}"])


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _object(value: Any, keys: str) -> None:
    _require(isinstance(value, dict) and set(value) == set(keys.split()), keys)


def _truth(value: Any) -> bool:
    return type(value) is bool or value == "unknown"


def _matches(op: str, args: list, used: list[dict]) -> bool:
    value = used[0]["value"]
    if op == "gte":
        right = used[1]["value"]
        _require(type(value) is int and type(right) is int, "numeric operands")
        return value >= right
    if op == "predicate":
        _require(type(value) is bool, "predicate result")
        return value
    _require(op in ("selector", "eq") and type(value) is type(args[1]), "literal type")
    return value == args[1]


def _cost_comparison(used: list[dict]) -> tuple[bool | str, str]:
    budget, total, floor = (item["value"] for item in used)
    _require(all(v == "unknown" or (type(v) is int and v >= minimum)
                 for v, minimum in zip((budget, total, floor), (1, 0, 0))), "cost operands")
    if budget == "unknown":
        return "unknown", used[0]["reason"]
    if total != "unknown":
        if floor != "unknown" and floor > total:
            return "unknown", "conflicting_cost_floor"
        matched = budget >= total
        return matched, "matched" if matched else "mismatch"
    if floor != "unknown" and floor > budget:
        return False, "mismatch"
    return "unknown", used[1]["reason"]


def _validate_leaf(node: dict, term: dict, facts: dict, inactive: list[str], skipped: bool) -> None:
    _object(node, "operation arguments truth reason facts")
    op, args, used = node["operation"], node["arguments"], node["facts"]
    _require(op == term["operation"] and args == term["arguments"]
             and all(type(a) is type(b) for a, b in zip(args, term["arguments"])), "declared premise")
    if skipped or (op == "eq" and args[0] in inactive):
        _require(node["truth"] == "skipped" and used == []
                 and node["reason"] == ("selector_false" if skipped else "inactive"), "skipped leaf")
        return
    _require(op != "goal" and _truth(node["truth"]), "leaf truth")
    expected_names = term["inputs"]
    _require(isinstance(used, list) and len(used) == len(expected_names), "facts")
    unknown = None
    for name, item in zip(expected_names, used):
        _object(item, "name value reason evidence")
        expected = facts.get(name, {"value": "unknown", "evidence": []})
        reason = "missing" if name not in facts else "unresolved" if expected["value"] == "unknown" else "supplied"
        _require(item["name"] == name and item["reason"] == reason
                 and type(item["value"]) is type(expected["value"]) and item["value"] == expected["value"]
                 and item["evidence"] == expected["evidence"], "fact provenance")
        if reason != "supplied" and unknown is None:
            unknown = reason
    if op == "cost_gte":
        expected_truth, expected_reason = _cost_comparison(used)
        _require(type(node["truth"]) is type(expected_truth) and node["truth"] == expected_truth
                 and node["reason"] == expected_reason, "cost comparison result")
    elif unknown:
        _require(node["truth"] == "unknown" and node["reason"] == unknown, "unknown evidence")
    else:
        matched = _matches(op, args, used)
        _require(node["truth"] is matched and node["reason"] == ("matched" if matched else "mismatch"),
                 "comparison result")


def _validate_tree(root: dict, request: dict, rules: dict) -> None:
    remaining = request["expansions"]

    def visit(node: dict, path: list[str], goal: str) -> None:
        nonlocal remaining
        _object(node, "goal path truth reason alternatives")
        _require(node["goal"] == goal and goal in rules and node["path"] == path + [goal]
                 and _truth(node["truth"]), "goal path")
        branches = node["alternatives"]
        limit = ("cycle" if goal in path else "depth_limit" if len(path) >= request["depth"]
                 else "expansion_limit" if remaining == 0 else None)
        if limit:
            _require(node["reason"] == limit and node["truth"] == "unknown" and branches == [], "limit")
            return
        remaining -= 1
        declared = rules[goal]
        _require(node["reason"] == "alternatives" and isinstance(branches, list)
                 and len(branches) == len(declared) > 0, "branches")
        for branch, rule in zip(branches, declared):
            _object(branch, "goal rule priority source explanation_key premises truth reason")
            _require(type(branch["priority"]) is int and all(branch[k] == rule[k] for k in
                     ("goal", "rule", "priority", "source", "explanation_key")), "declared rule")
            children = branch["premises"]
            terms = rule["premises"]
            _require(isinstance(children, list) and len(children) == len(terms) > 0, "premises")
            skipped = False
            values = []
            for child, term in zip(children, terms):
                _require(isinstance(child, dict), "premise")
                if term["operation"] == "goal" and not skipped:
                    visit(child, node["path"], term["arguments"][0])
                else:
                    _validate_leaf(child, term, request["facts"], request["inactive"], skipped)
                    if child["operation"] == "selector" and child["truth"] is False:
                        skipped = True
                if child["truth"] != "skipped":
                    values.append(child["truth"])
            if values:
                _require(branch["reason"] == "conjunction" and _truth(branch["truth"])
                         and (branch["truth"] is False) == (False in values)
                         and (branch["truth"] is True) == all(v is True for v in values), "conjunction")
            else:
                _require(branch["truth"] == "skipped" and branch["reason"] == "inactive", "inactive")
        active = [b["truth"] for b in branches if b["truth"] != "skipped"]
        _require((node["truth"] is True) == (True in active)
                 and (node["truth"] is False) == (bool(active) and all(v is False for v in active)), "disjunction")

    visit(root, [], request["goal"])


def prove(
    goal: str, facts: Mapping[str, Fact], *, inactive: tuple[str, ...] = (),
    depth: int = 32, expansions: int = 256, entry: Path = DEFAULT_KB_PATH,
) -> dict[str, Any]:
    _require(_text(goal) and isinstance(facts, Mapping), "request")
    _require(type(depth) is int and 1 <= depth <= 64
             and type(expansions) is int and 1 <= expansions <= 2048, "limits")
    _require(isinstance(inactive, tuple) and all(_text(k) for k in inactive), "inactive list")
    bindings = {}
    for key, fact in facts.items():
        _require(_text(key) and isinstance(fact, Fact)
                 and (fact.value is None or type(fact.value) in (bool, int))
                 and isinstance(fact.evidence, tuple) and all(_text(e) for e in fact.evidence), "fact")
        bindings[key] = {"value": "unknown" if fact.value is None else fact.value, "evidence": list(fact.evidence)}
    request = dict(goal=goal, facts=bindings, inactive=list(inactive), depth=depth, expansions=expansions)
    try:
        sources = _sources(entry)
        digest = base_digest(entry)
        bridge = entry.with_name("proof_io.pl")
        response = proof_exchange(bridge, dict(schema_version=1, base_sha256=digest, request=request))
        manifest = export_rules(bridge)
        _require(sources == _sources(entry), "sources changed during proof")
    except OSError as exc:
        raise KnowledgeValidationError([f"Cannot read proof sources: {exc}"]) from exc
    _object(response, "schema_version rule_version base_sha256 proof")
    _require(type(response["schema_version"]) is int and response["schema_version"] == 1
             and response["rule_version"] == "1.0.0" and response["base_sha256"] == digest, "version or base")
    _object(manifest, "schema_version rule_version base_sha256 rules")
    _require(type(manifest["schema_version"]) is int and isinstance(manifest["rules"], dict)
             and all(manifest[k] == response[k] for k in ("schema_version", "rule_version", "base_sha256")),
             "rule manifest")
    _validate_tree(response["proof"], request, manifest["rules"])
    return response["proof"]
