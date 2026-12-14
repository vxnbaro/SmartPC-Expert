from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from .backward import Fact, assessment_facts, prove
from .knowledge import DEFAULT_KB_PATH, load_knowledge
from .models import KnowledgeValidationError
from .prolog import _sources
from .upgrade import _check, assess
from .upgrade_cost import InstalledCost, installed_cost
from .upgrade_evidence import Check
from .upgrade_hardware import Hardware, evaluate_hardware
from .upgrade_models import Assessment, AssessmentRequest, Dimension, GapStatus, UpgradePlan


class Decision(StrEnum):
    CURRENT = "current_meets"
    FEASIBLE = "conditionally_feasible"
    FAILS = "submitted_plan_fails"
    INSUFFICIENT = "insufficient_evidence"


@dataclass(frozen=True)
class UpgradeResult:
    request: AssessmentRequest
    assessment: Assessment
    hardware: Hardware | None
    final: dict[Dimension, int | bool | None]
    cost: InstalledCost | None
    proofs: dict[str, dict[str, Any]]
    current_ok: bool | None
    plan_ok: bool | None
    decision: Decision
    unresolved: tuple[Check, ...]
    incompatibilities: tuple[Check, ...]
    questions: tuple[str, ...]
    limitations: tuple[str, ...]


def _plan_facts(request: AssessmentRequest, assessment: Assessment, hardware: Hardware,
                cost: InstalledCost) -> dict[str, Fact]:
    facts = {
        "submitted": Fact(True, ("request:plan",)),
        "joint": Fact(hardware.joint.truth, hardware.joint.evidence_ids),
        "budget_vnd": Fact(request.budget_vnd, ("request:budget_vnd",)),
        "installed_vnd": Fact(cost.installed_vnd, cost.evidence_ids),
        "known_cost_floor_vnd": Fact(cost.lower_bound_vnd, cost.lower_bound_evidence_ids),
    }
    for kind, predicate, layout, target in (
        ("ram", hardware.ram_ok, hardware.ram, assessment.targets.min_ram_gb),
        ("ssd", hardware.ssd_ok, hardware.ssd, assessment.targets.min_ssd_gb),
    ):
        facts[kind + "_changed"] = Fact(predicate is not None, ("plan:operations",))
        if predicate is not None:
            facts[kind + "_ok"] = Fact(predicate.truth, predicate.evidence_ids)
            value = None if layout.capacity_gb is None else layout.capacity_gb >= target
            refs = tuple(dict.fromkeys((*layout.evidence_ids, "plan:" + kind)))
            facts["final_" + kind + "_meets"] = Fact(value, refs)
    return facts


def _truth(proof: dict) -> bool | None:
    return None if proof["truth"] == "unknown" else proof["truth"]


def _decision(current: bool | None, plan: bool | None, suitable: bool | None) -> Decision:
    if current is True:
        return Decision.CURRENT
    if plan is False:
        return Decision.FAILS
    if suitable is True:
        return Decision.FEASIBLE
    return Decision.INSUFFICIENT


def _diagnostics(assessment: Assessment, hardware: Hardware | None, cost: InstalledCost | None,
                 final: dict, decision: Decision, budget: int) -> tuple:
    checks = []
    for gap in assessment.gaps:
        if gap.status == GapStatus.NOT_APPLICABLE:
            continue
        if gap.status == GapStatus.UNKNOWN:
            checks.extend(Check(gap.field.value, None, issue.value, gap.evidence_ids, gap.question)
                          for issue in gap.issues)
        elif final[gap.field] is not None and final[gap.field] < gap.target:
            refs = gap.evidence_ids
            if hardware and gap.field in (Dimension.RAM, Dimension.SSD):
                refs = (hardware.ram if gap.field == Dimension.RAM else hardware.ssd).evidence_ids
            checks.append(Check(gap.field.value, False, "remaining_shortage", refs))
    if hardware and cost:
        for predicate in (hardware.ram_ok, hardware.ssd_ok, hardware.joint):
            if predicate is not None:
                checks.extend(predicate.checks)
        checks.extend(cost.issues)
        if cost.remaining_vnd is not None and cost.remaining_vnd < 0:
            checks.append(Check("budget_vnd", False, "over_budget", cost.evidence_ids))
        elif cost.lower_bound_vnd is not None and cost.lower_bound_vnd > budget:
            checks.append(Check("budget_vnd", False, "over_budget_lower_bound",
                                ("request:budget_vnd", *cost.lower_bound_evidence_ids)))
    unresolved = tuple(dict.fromkeys(c for c in checks if c.truth is None))
    blockers = tuple(dict.fromkeys(c for c in checks if c.truth is False))
    questions = [c.question for c in unresolved + blockers if c.question]
    if hardware is None and decision == Decision.INSUFFICIENT:
        questions.append("Có phương án nâng cấp RAM hoặc SSD và chi phí lắp đặt nào cần kiểm tra?")
    return unresolved, blockers, tuple(dict.fromkeys(questions))


def assess_upgrade(request: AssessmentRequest, *, entry: Path = DEFAULT_KB_PATH) -> UpgradeResult:
    _check(isinstance(request, AssessmentRequest), "request")
    plan = request.plan
    _check(plan is None or isinstance(plan, UpgradePlan), "plan")
    structural = replace(plan, charges=(), declared_total_vnd=None) if plan else None
    sources = _sources(entry)
    assessment = assess(replace(request, plan=structural), load_knowledge(entry))
    facts, inactive = assessment_facts(assessment)
    final = {gap.field: gap.observed for gap in assessment.gaps}
    hardware = cost = None
    goals = ["current_ok", "need"]
    if plan:
        hardware = evaluate_hardware(assessment, plan)
        cost = installed_cost(plan, hardware, request.budget_vnd)
        final[Dimension.RAM] = hardware.ram.capacity_gb
        final[Dimension.SSD] = hardware.ssd.capacity_gb
        facts.update(_plan_facts(request, assessment, hardware, cost))
        goals.extend(("plan_ok", "upgrade_suitable"))
    proofs = {goal: prove(goal, facts, inactive=inactive, entry=entry) for goal in goals}
    if sources != _sources(entry):
        raise KnowledgeValidationError(["Prolog sources changed during upgrade assessment"])
    current = _truth(proofs["current_ok"])
    plan_ok = _truth(proofs["plan_ok"]) if plan else None
    suitable = _truth(proofs["upgrade_suitable"]) if plan else None
    decision = _decision(current, plan_ok, suitable)
    diagnostics = _diagnostics(assessment, hardware, cost, final, decision, request.budget_vnd)
    limits = ["Đánh giá học thuật dựa trên dữ kiện đã cung cấp, không chứng nhận phần cứng."]
    if any(g.status == GapStatus.NOT_APPLICABLE and g.observed is None and g.evidence_ids
           for g in assessment.gaps):
        limits.append("Có dữ kiện chưa xác định ở thông số không áp dụng.")
    if plan_ok is False:
        limits.append("Kết quả chỉ áp dụng cho phương án đã gửi.")
    return UpgradeResult(request, assessment, hardware, final, cost, proofs,
                         current, plan_ok, decision, *diagnostics, tuple(limits))
