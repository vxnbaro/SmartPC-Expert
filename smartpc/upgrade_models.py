from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Literal

from .models import InferenceStep


class Dimension(str, Enum):
    CPU = "cpu_tier"
    GPU = "gpu_tier"
    RAM = "ram_gb"
    SSD = "ssd_gb"
    DEDICATED = "dedicated_gpu"
    VRAM = "vram_gb"


class SourceKind(str, Enum):
    USER = "user_report"
    SPECIFICATION = "documented_specification"
    REVIEWED = "independently_checked"
    ASSUMPTION = "teaching_assumption"


class EvidenceIssue(str, Enum):
    MISSING = "missing"
    UNKNOWN = "explicit_unknown"
    WRONG_UNIT = "wrong_unit"
    WRONG_SUBJECT = "wrong_subject"
    INVALID_VALUE = "invalid_value"
    INVALID_SOURCE = "invalid_source"
    CONFLICT = "conflicting_values"
    GRAPHICS_CONFLICT = "dedicated_vram_conflict"


class GapStatus(str, Enum):
    MEETS = "meets"
    SHORTAGE = "shortage"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class Provenance:
    kind: SourceKind
    reference: str | None = None
    observed_on: date | None = None
    verified: bool = False


@dataclass(frozen=True)
class Observation:
    id: str
    subject: str
    field: Dimension
    value: int | bool | None
    unit: str
    source: Provenance


@dataclass(frozen=True)
class CurrentComputer:
    device: Literal["laptop", "desktop"]
    subject: str
    observations: tuple[Observation, ...] = ()


@dataclass(frozen=True)
class LayoutEntry:
    location: str
    part: str
    capacity_gb: int | None


@dataclass(frozen=True)
class UpgradeOperation:
    component: Literal["ram", "ssd"]
    action: Literal["add", "replace"]
    final_gb: int | None
    added: tuple[LayoutEntry, ...] = ()
    retained: tuple[LayoutEntry, ...] = ()
    removed: tuple[LayoutEntry, ...] = ()
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Charge:
    id: str
    purpose: str
    amount_vnd: int | None
    includes: tuple[str, ...] = ()


@dataclass(frozen=True)
class HardwareObservation:
    id: str
    subject: str
    field: str
    value: str | int | bool | tuple[str, ...] | tuple[LayoutEntry, ...] | None
    unit: str
    source: Provenance
    location: str = ""
    part: str = ""


@dataclass(frozen=True)
class UpgradePlan:
    subject: str
    operations: tuple[UpgradeOperation, ...]
    charges: tuple[Charge, ...] = ()
    declared_total_vnd: int | None = None
    evidence: tuple[HardwareObservation, ...] = ()


@dataclass(frozen=True)
class AssessmentRequest:
    current: CurrentComputer
    purposes: tuple[str, ...]
    workload: str
    budget_vnd: int
    plan: UpgradePlan | None = None


@dataclass(frozen=True)
class HardwareTargets:
    min_cpu_tier: int
    min_gpu_tier: int
    min_ram_gb: int
    min_ssd_gb: int
    requires_dedicated_gpu: bool
    min_vram_gb: int


@dataclass(frozen=True)
class Gap:
    field: Dimension
    target: int | bool
    observed: int | bool | None
    status: GapStatus
    deficit: int | None
    evidence_ids: tuple[str, ...]
    issues: tuple[EvidenceIssue, ...]
    reason: str
    question: str | None


@dataclass(frozen=True)
class Assessment:
    current: CurrentComputer
    targets: HardwareTargets
    gaps: tuple[Gap, ...]
    inference_trace: tuple[InferenceStep, ...]
