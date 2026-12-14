from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date

from smartpc.inference import CONCRETE_DEVICE_TYPES, infer
from smartpc.models import InferenceStep, KnowledgeBase, KnowledgeValidationError
from smartpc.upgrade_models import (
    Assessment, AssessmentRequest, Charge, CurrentComputer, Dimension, EvidenceIssue,
    Gap, GapStatus, HardwareTargets, LayoutEntry, Observation, Provenance, SourceKind,
    UpgradeOperation, UpgradePlan,
)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _identifier(value: object) -> bool:
    return _text(value) and value.casefold() not in {"unknown", "unspecified", "?", "chưa rõ"}


def _evidence_id(value: object) -> bool:
    return _text(value) and not value.casefold().startswith(("request:", "plan:", "charge:"))


def _check(condition: bool, field: str) -> None:
    if not condition:
        raise ValueError(f"Invalid upgrade request: {field}")


def _optional_quantity(value: int | None, minimum: int) -> bool:
    return value is None or (type(value) is int and value >= minimum)


def _locations(entries: tuple[LayoutEntry, ...]) -> set[str]:
    _check(isinstance(entries, tuple), "layout")
    locations: set[str] = set()
    for entry in entries:
        _check(isinstance(entry, LayoutEntry) and _identifier(entry.location)
               and _identifier(entry.part) and _optional_quantity(entry.capacity_gb, 1), "layout entry")
        _check(entry.location not in locations, "duplicate location")
        locations.add(entry.location)
    return locations


def _validate_plan(plan: UpgradePlan, subject: str) -> None:
    _check(isinstance(plan, UpgradePlan) and plan.subject == subject, "plan.subject")
    _check(isinstance(plan.operations, tuple) and bool(plan.operations), "operations")
    components: set[str] = set()
    for op in plan.operations:
        _check(isinstance(op, UpgradeOperation) and op.component in ("ram", "ssd"), "component")
        _check(op.component not in components, "duplicate operation")
        components.add(op.component)
        _check(op.action in ("add", "replace"), "action")
        _check(_optional_quantity(op.final_gb, 1), "final_gb")
        _check(isinstance(op.evidence_ids, tuple) and all(map(_text, op.evidence_ids)), "evidence_ids")
        _check(len(set(op.evidence_ids)) == len(op.evidence_ids), "duplicate evidence reference")
        retained = _locations(op.retained)
        changed = _locations(op.added) | _locations(op.removed)
        _check(retained.isdisjoint(changed), "duplicate location")
        _check(op.action != "add" or not op.removed, "add with removals")
    _check(isinstance(plan.charges, tuple), "charges")
    ids: set[str] = set()
    for charge in plan.charges:
        _check(isinstance(charge, Charge) and _text(charge.id) and _text(charge.purpose)
               and _optional_quantity(charge.amount_vnd, 0), "charge")
        _check(charge.id not in ids, "duplicate charge")
        ids.add(charge.id)
    _check(_optional_quantity(plan.declared_total_vnd, 0), "declared_total_vnd")


def _validate_request(request: AssessmentRequest, knowledge: KnowledgeBase) -> None:
    _check(isinstance(request, AssessmentRequest), "request")
    current = request.current
    _check(isinstance(current, CurrentComputer) and _text(current.subject), "current")
    _check(_text(current.device) and current.device in CONCRETE_DEVICE_TYPES, "device")
    _check(type(request.budget_vnd) is int and request.budget_vnd > 0, "budget_vnd")
    _check(isinstance(request.purposes, tuple) and bool(request.purposes)
           and all(_text(p) and p in knowledge.schema.purposes for p in request.purposes), "purposes")
    _check(len(set(request.purposes)) == len(request.purposes), "duplicate purpose")
    _check(_text(request.workload) and request.workload in knowledge.schema.workloads, "workload")
    _check(isinstance(current.observations, tuple), "observations")
    ids: set[str] = set()
    for item in current.observations:
        _check(isinstance(item, Observation) and _evidence_id(item.id)
               and isinstance(item.field, Dimension), "observation")
        _check(item.id not in ids, "duplicate observation")
        ids.add(item.id)
    if request.plan is not None:
        _validate_plan(request.plan, current.subject)


def _targets(
    request: AssessmentRequest, knowledge: KnowledgeBase,
) -> tuple[HardwareTargets, tuple[InferenceStep, ...]]:
    if set(knowledge.schema.purposes) != {
        "office", "programming", "esports", "aaa_gaming", "design_2d", "video_3d",
    } or set(knowledge.schema.workloads) != {"light", "medium", "heavy"}:
        raise KnowledgeValidationError(["Unsupported upgrade purpose or workload domain"])
    facts = {
        "device_preference": request.current.device,
        "purposes": [p for p in knowledge.schema.purposes if p in request.purposes],
        "workload": request.workload,
    }
    rules = tuple(rule for rule in knowledge.rules if rule.stage == "specification")
    target_names = {field.name for field in fields(HardwareTargets)}
    available = facts.keys() | target_names
    for rule in rules:
        inputs = {c.fact for c in rule.conditions}
        inputs.update(c.value_from for c in rule.conclusions if c.value_from is not None)
        if not inputs <= available:
            raise KnowledgeValidationError([f"{rule.id}: unavailable upgrade inputs {sorted(inputs - available)}"])
    derived, trace = infer(facts, rules, knowledge.schema)
    targets = HardwareTargets(
        derived.min_cpu_tier, derived.min_gpu_tier, derived.min_ram_gb,
        derived.min_ssd_gb, derived.requires_dedicated_gpu, derived.min_vram_gb,
    )
    if not trace or min(targets.min_cpu_tier, targets.min_gpu_tier,
                        targets.min_ram_gb, targets.min_ssd_gb) <= 0:
        raise KnowledgeValidationError(["Incomplete upgrade targets"])
    return targets, trace


def _valid_source(source: Provenance) -> bool:
    if not isinstance(source, Provenance) or not isinstance(source.kind, SourceKind):
        return False
    if source.reference is not None and not _text(source.reference):
        return False
    if source.observed_on is not None and type(source.observed_on) is not date:
        return False
    if type(source.verified) is not bool or source.kind == SourceKind.ASSUMPTION:
        return False
    if source.kind == SourceKind.REVIEWED:
        return source.verified and source.reference is not None
    return not source.verified


def _valid_value(field: Dimension, value: object) -> bool:
    if field == Dimension.DEDICATED:
        return type(value) is bool
    if type(value) is not int:
        return False
    if field == Dimension.CPU:
        return 1 <= value <= 3
    if field == Dimension.GPU:
        return 0 <= value <= 3
    return value > 0 if field == Dimension.RAM else value >= 0


@dataclass
class _Evidence:
    values: set[int | bool]
    ids: tuple[str, ...]
    issues: set[EvidenceIssue]


def _resolve(current: CurrentComputer, field: Dimension) -> _Evidence:
    unit = {
        Dimension.CPU: "tier", Dimension.GPU: "tier", Dimension.DEDICATED: "bool",
    }.get(field, "GB")
    ids: list[str] = []
    values: set[int | bool] = set()
    issues: set[EvidenceIssue] = set()
    for item in current.observations:
        if item.field != field:
            continue
        ids.append(item.id)
        errors: set[EvidenceIssue] = set()
        if item.subject != current.subject:
            errors.add(EvidenceIssue.WRONG_SUBJECT)
        if item.unit != unit:
            errors.add(EvidenceIssue.WRONG_UNIT)
        if not _valid_source(item.source):
            errors.add(EvidenceIssue.INVALID_SOURCE)
        if item.value is None:
            errors.add(EvidenceIssue.UNKNOWN)
        elif not _valid_value(field, item.value):
            errors.add(EvidenceIssue.INVALID_VALUE)
        elif not errors:
            values.add(item.value)
        issues.update(errors)
    if not ids:
        issues.add(EvidenceIssue.MISSING)
    if len(values) > 1:
        issues.add(EvidenceIssue.CONFLICT)
    return _Evidence(values, tuple(ids), issues)


def _gaps(current: CurrentComputer, targets: HardwareTargets) -> tuple[Gap, ...]:
    thresholds = {
        Dimension.CPU: targets.min_cpu_tier,
        Dimension.GPU: targets.min_gpu_tier,
        Dimension.RAM: targets.min_ram_gb,
        Dimension.SSD: targets.min_ssd_gb,
        Dimension.DEDICATED: targets.requires_dedicated_gpu,
        Dimension.VRAM: targets.min_vram_gb,
    }
    resolved = {field: _resolve(current, field) for field in Dimension}
    dedicated = resolved[Dimension.DEDICATED]
    vram = resolved[Dimension.VRAM]
    if False in dedicated.values and any(vram.values):
        dedicated.issues.add(EvidenceIssue.GRAPHICS_CONFLICT)
        vram.issues.add(EvidenceIssue.GRAPHICS_CONFLICT)
        dedicated.ids = vram.ids = dedicated.ids + vram.ids

    gaps: list[Gap] = []
    for field, target in thresholds.items():
        evidence = resolved[field]
        observed = None if evidence.issues else next(iter(evidence.values))
        deficit = None
        question = None
        if not target:
            status = GapStatus.NOT_APPLICABLE
            reason = "Không có yêu cầu cho thông số này."
        elif observed is None:
            status = GapStatus.UNKNOWN
            reason = "Chưa đủ dữ kiện nhất quán."
            question = f"Giá trị {field.value} của {current.subject} theo nguồn xác nhận là gì?"
        else:
            if field == Dimension.DEDICATED:
                meets = observed is True
            else:
                deficit = max(0, target - observed)
                meets = deficit == 0
            status = GapStatus.MEETS if meets else GapStatus.SHORTAGE
            reason = "Đạt yêu cầu." if meets else "Chưa đạt yêu cầu."
        gaps.append(Gap(field, target, observed, status, deficit, evidence.ids,
                        tuple(sorted(evidence.issues)), reason, question))
    return tuple(gaps)


def assess(request: AssessmentRequest, knowledge: KnowledgeBase) -> Assessment:
    _validate_request(request, knowledge)
    targets, trace = _targets(request, knowledge)
    return Assessment(request.current, targets, _gaps(request.current, targets), trace)
