from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .upgrade import _check, _evidence_id, _identifier, _text, _valid_source
from .upgrade_models import CurrentComputer, EvidenceIssue, HardwareObservation, LayoutEntry, UpgradePlan


@dataclass(frozen=True)
class Check:
    name: str
    truth: bool | None
    reason: str
    evidence_ids: tuple[str, ...]
    question: str | None = None


@dataclass(frozen=True)
class Predicate:
    checks: tuple[Check, ...]

    @property
    def truth(self) -> bool | None:
        if any(c.truth is False for c in self.checks):
            return False
        if not self.checks or any(c.truth is None for c in self.checks):
            return None
        return True

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(i for c in self.checks for i in c.evidence_ids))


@dataclass(frozen=True)
class Reading:
    value: object
    ids: tuple[str, ...]


def _inventory(value: object) -> bool:
    return isinstance(value, tuple) and all(
        isinstance(e, LayoutEntry) and _identifier(e.location) and _identifier(e.part)
        and type(e.capacity_gb) is int and e.capacity_gb > 0 for e in value
    ) and len({e.location for e in value}) == len(value)


def _names(value: object) -> bool:
    return isinstance(value, tuple) and all(map(_identifier, value)) and len(set(value)) == len(value)


VALIDATORS = {
    "layout": _inventory, "names": _names, "text": _identifier,
    "bool": lambda v: type(v) is bool,
    "GB": lambda v: type(v) is int and v > 0,
    "mm": lambda v: type(v) is int and v > 0,
}

FIELDS = {
    "model": "text", "ram_inventory": "layout", "ssd_inventory": "layout",
    "ram_slots": "names", "ssd_slots": "names", "ram_max": "GB",
    "population": "names", "mixing": "bool", "reserved_resources": "names",
    "resources": "names", "excludes": "names", "requires": "names",
    "access": "bool", "enabled": "bool", "removable": "bool", "firmware": "bool",
    "slot_max": "GB", "capacity": "GB", "accessories_required": "bool",
    "generation": "text", "generations": "names", "form": "text", "forms": "names",
    "protocol": "text", "protocols": "names", "key": "text", "keys": "names",
    "length": "mm", "width": "mm", "height": "mm", "max_length": "mm",
    "max_width": "mm", "max_height": "mm", "mount": "bool", "power": "bool",
    "data": "bool", "boot_drive": "bool", "boot_supported": "bool",
    "migration_required": "bool", "migration_possible": "bool",
}


def validate_evidence(current: CurrentComputer, plan: UpgradePlan) -> None:
    ids = {o.id for o in current.observations}
    _check(isinstance(plan.evidence, tuple), "hardware evidence")
    for item in plan.evidence:
        _check(isinstance(item, HardwareObservation) and _evidence_id(item.id) and item.id not in ids
               and _text(item.field) and item.field in FIELDS
               and all(s == "" or _identifier(s) for s in (item.location, item.part)), "hardware observation")
        ids.add(item.id)


class Evidence:
    def __init__(self, plan: UpgradePlan):
        self.plan = plan
        self.checks: list[Check] = []
        self.readings: dict[tuple[str, str, str], Reading] = {}

    def record(self, name: str, truth: bool | None, reason: str, *sources: Reading) -> None:
        ids = tuple(dict.fromkeys(i for s in sources for i in s.ids))
        self.checks.append(Check(name, truth, "matched" if truth and reason != "known" else reason, ids,
                                 None if truth else f"Kiểm tra {name} trên {self.plan.subject}."))

    def compare(self, name: str, test: Callable, *sources: Reading, reason: str = "incompatible") -> None:
        values = [s.value for s in sources]
        if None not in values:
            self.record(name, test(*values), reason, *sources)

    def read(self, field: str, location: str = "", part: str = "") -> Reading:
        key = field, location, part
        if key in self.readings:
            return self.readings[key]
        rows = [o for o in self.plan.evidence if (o.field, o.location, o.part) == key]
        unit = FIELDS[field]
        issues = set()
        values = []
        for row in rows:
            if row.subject != self.plan.subject:
                issues.add(EvidenceIssue.WRONG_SUBJECT)
            if row.unit != unit:
                issues.add(EvidenceIssue.WRONG_UNIT)
            if not _valid_source(row.source):
                issues.add(EvidenceIssue.INVALID_SOURCE)
            if row.value is None:
                issues.add(EvidenceIssue.UNKNOWN)
            elif not VALIDATORS[unit](row.value):
                issues.add(EvidenceIssue.INVALID_VALUE)
            else:
                value = row.value
                if unit == "layout":
                    value = tuple(sorted(value, key=lambda e: e.location))
                elif unit == "names":
                    value = tuple(sorted(value))
                values.append(value)
        if not rows:
            issues.add(EvidenceIssue.MISSING)
        if len(set(values)) > 1:
            issues.add(EvidenceIssue.CONFLICT)
        result = Reading(None if issues else values[0], tuple(o.id for o in rows))
        name = ".".join(filter(None, (location, part, field)))
        if issues:
            for issue in sorted(issues):
                self.record(name, None, issue.value, result)
        else:
            self.record(name + ".evidence", True, "known", result)
        self.readings[key] = result
        return result

    def require(self, field: str, location: str = "", part: str = "") -> None:
        reading = self.read(field, location, part)
        self.compare(".".join(filter(None, (location, part, field))), bool, reading)

    def model(self) -> None:
        model = self.read("model")
        if model.value is not None and model.value != self.plan.subject:
            self.record("model", None, "wrong_subject", model)

    def result(self) -> Predicate:
        return Predicate(tuple(self.checks))
