from __future__ import annotations

from dataclasses import dataclass

from .upgrade import _check, _text
from .upgrade_evidence import Check
from .upgrade_hardware import Hardware
from .upgrade_models import Charge, UpgradePlan


@dataclass(frozen=True)
class InstalledCost:
    installed_vnd: int | None
    remaining_vnd: int | None
    evidence_ids: tuple[str, ...]
    issues: tuple[Check, ...]
    lower_bound_vnd: int | None
    lower_bound_evidence_ids: tuple[str, ...]


def installed_cost(plan: UpgradePlan, hardware: Hardware, budget: int) -> InstalledCost:
    _check(isinstance(plan.charges, tuple), "charges")
    required = {"installation", *(op.component for op in plan.operations)}
    allowed = required | {"accessories", "migration"}
    issues = []
    refs = []
    known_refs = []
    ids = set()
    covered = set()
    total = 0

    def problem(name: str, reason: str, sources: tuple[str, ...] = ()):
        issues.append(Check("cost." + name, None, reason, sources, f"Xác nhận chi phí {name} (VND)."))

    for charge in plan.charges:
        _check(isinstance(charge, Charge) and _text(charge.id) and _text(charge.purpose)
               and isinstance(charge.includes, tuple) and all(map(_text, charge.includes)), "charge")
        ref = ("charge:" + charge.id,)
        refs.extend(ref)
        if charge.id in ids:
            problem(charge.id, "duplicate_charge", ref)
        ids.add(charge.id)
        for purpose in (charge.purpose, *charge.includes):
            name = purpose.lower()
            if name not in allowed:
                problem(name, "unknown_charge", ref)
            if name in covered:
                problem(name, "duplicate_coverage", ref)
            covered.add(name)
        amount = charge.amount_vnd
        if amount is None:
            problem(charge.id, "missing_amount", ref)
        elif type(amount) is not int or amount < 0:
            problem(charge.id, "invalid_amount", ref)
        else:
            total += amount
            known_refs.extend(ref)
    for name, readings in (("accessories", hardware.accessories), ("migration", hardware.migration)):
        for reading in readings:
            refs.extend(reading.ids)
            if reading.value is True:
                required.add(name)
            elif reading.value is None and name not in covered:
                problem(name, "unknown_applicability", reading.ids)
    for name in sorted(required - covered):
        problem(name, "missing_charge")
    def bounded():
        return all(c.reason in {"missing_amount", "missing_charge", "unknown_applicability"} for c in issues)

    declared = plan.declared_total_vnd
    if declared is not None:
        refs.append("plan:declared_total_vnd")
        if type(declared) is not int or declared < 0:
            problem("total", "invalid_total")
        elif bounded() and (declared < total or (not issues and declared != total)):
            problem("total", "conflicting_total", tuple(refs))
    return InstalledCost(None if issues else total, None if issues else budget - total,
                         tuple(dict.fromkeys(refs)), tuple(issues), total if bounded() else None,
                         tuple(known_refs) if bounded() else ())
