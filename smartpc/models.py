from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class CompatibilityStatus(str, Enum):
    COMPATIBLE = "compatible"
    INCOMPATIBLE = "incompatible"
    NOT_VERIFIED = "not_verified"


class PredicateStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    NOT_VERIFIED = "not_verified"
    NOT_APPLICABLE = "not_applicable"
    DEFERRED = "deferred"


class KnowledgeValidationError(ValueError):
    def __init__(self, errors: list[str] | tuple[str, ...]) -> None:
        self.errors: tuple[str, ...] = tuple(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class UserRequirements:
    budget_vnd: Any
    purposes: Any
    device_preference: Any
    mobility: Any
    workload: Any
    upgrade_priority: Any
    has_peripherals: Any
    peripheral_budget_vnd: Any = None


@dataclass(frozen=True)
class KnowledgeSchema:
    purposes: tuple[str, ...]
    device_preferences: tuple[str, ...]
    mobilities: tuple[str, ...]
    workloads: tuple[str, ...]
    input_fact_names: tuple[str, ...]
    phase_order: tuple[str, ...]
    default_derived_facts: tuple[tuple[str, Any], ...]
    psu_demo_formula: str
    ranking_policy: str
    peripheral_budget_policy: str

    def default_facts_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in self.default_derived_facts:
            if isinstance(value, tuple):
                result[key] = list(value)
            else:
                result[key] = value
        return result


@dataclass(frozen=True)
class RuleCondition:
    fact: str
    operator: str
    value: Any


@dataclass(frozen=True)
class RuleConclusion:
    fact: str
    merge: str
    value: Any = None
    value_from: str | None = None
    has_value: bool = False


@dataclass(frozen=True)
class Rule:
    id: str
    stage: str
    priority: int
    explanation: str
    source: str
    conditions: tuple[RuleCondition, ...] = ()
    conclusions: tuple[RuleConclusion, ...] = ()
    predicate: str | None = None
    on_false: str | None = None
    on_unknown: str | None = None
    action: str | None = None


@dataclass(frozen=True)
class LaptopItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    cpu_tier: int | None
    gpu_tier: int | None
    ram_gb: int | None
    ssd_gb: int | None
    dedicated_gpu: bool | None
    vram_gb: int | None


@dataclass(frozen=True)
class CpuItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    socket: str | None
    cpu_tier: int | None
    igpu_tier: int | None
    max_power_w: int | None
    cooler_included: bool | None
    cooler_socket: str | None
    cooler_height_mm: int | None
    cooler_capacity_w: int | None


@dataclass(frozen=True)
class GpuItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    gpu_tier: int | None
    vram_gb: int | None
    max_power_w: int | None
    min_psu_w: int | None
    length_mm: int | None
    slot_width: int | None
    connectors: tuple[tuple[str, int], ...] | None
    display_output: bool | None


@dataclass(frozen=True)
class CpuSupportEntry:
    cpu_id: str
    bios_verified: bool | None


@dataclass(frozen=True)
class MotherboardItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    socket: str | None
    ram_standard: str | None
    ram_form: str | None
    form_factor: str | None
    ram_slots: int | None
    max_ram_gb: int | None
    cpu_support: tuple[CpuSupportEntry, ...] | None
    pcie_x16: bool | None
    display_output: bool | None
    storage_support: tuple[str, ...] | None
    connectors: tuple[tuple[str, int], ...] | None


@dataclass(frozen=True)
class RamItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    standard: str | None
    form: str | None
    capacity_gb: int | None
    modules: int | None


@dataclass(frozen=True)
class SsdItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    capacity_gb: int | None
    interface: str | None
    form: str | None
    connectors: tuple[tuple[str, int], ...] | None


@dataclass(frozen=True)
class PsuItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    power_w: int | None
    form_factor: str | None
    length_mm: int | None
    approved_for_demo: bool | None
    connectors: tuple[tuple[str, int], ...] | None


@dataclass(frozen=True)
class CaseItem:
    id: str
    name: str
    price_vnd: int
    data_status: str
    board_forms: tuple[str, ...] | None
    max_gpu_length_mm: int | None
    gpu_slots: int | None
    psu_forms: tuple[str, ...] | None
    max_psu_length_mm: int | None
    max_cooler_height_mm: int | None


@dataclass(frozen=True)
class DemoCatalog:
    laptops: tuple[LaptopItem, ...]
    cpus: tuple[CpuItem, ...]
    gpus: tuple[GpuItem, ...]
    motherboards: tuple[MotherboardItem, ...]
    ram: tuple[RamItem, ...]
    ssds: tuple[SsdItem, ...]
    psus: tuple[PsuItem, ...]
    cases: tuple[CaseItem, ...]


@dataclass(frozen=True)
class KnowledgeBase:
    project: str
    version: str
    status: str
    language: str
    data_policy: tuple[tuple[str, str], ...]
    schema: KnowledgeSchema
    rules: tuple[Rule, ...]
    demo_catalog: DemoCatalog
    reference_observations: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class DerivedRequirements:
    recommended_device_types: tuple[str, ...]
    min_cpu_tier: int
    min_gpu_tier: int
    min_ram_gb: int
    min_ssd_gb: int
    min_vram_gb: int
    requires_dedicated_gpu: bool
    reserve_peripheral_budget: bool
    extra_facts: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class InferenceStep:
    rule_id: str
    stage: str
    priority: int
    explanation: str
    matched_facts: dict[str, Any]
    proposed_conclusions: tuple[dict[str, Any], ...]
    resulting_facts: dict[str, Any]
    changed: bool


@dataclass(frozen=True)
class PredicateCheck:
    rule_id: str
    predicate: str
    status: PredicateStatus
    reason: str


@dataclass(frozen=True)
class CompatibilityResult:
    status: CompatibilityStatus
    checks: tuple[PredicateCheck, ...]


@dataclass(frozen=True)
class DesktopBuild:
    cpu: CpuItem
    motherboard: MotherboardItem
    ram: RamItem
    gpu: GpuItem | None
    ssd: SsdItem
    psu: PsuItem
    case: CaseItem

    def canonical_ids(self) -> tuple[str, ...]:
        parts = [self.cpu.id]
        if self.gpu is not None:
            parts.append(self.gpu.id)
        parts.extend(
            [
                self.motherboard.id,
                self.ram.id,
                self.ssd.id,
                self.psu.id,
                self.case.id,
            ]
        )
        return tuple(parts)

    def parts_price_vnd(self) -> int:
        total = (
            self.cpu.price_vnd
            + self.motherboard.price_vnd
            + self.ram.price_vnd
            + self.ssd.price_vnd
            + self.psu.price_vnd
            + self.case.price_vnd
        )
        if self.gpu is not None:
            total += self.gpu.price_vnd
        return total


@dataclass(frozen=True)
class SearchDiagnostics:
    evaluated_candidates: int = 0
    spec_rejected: int = 0
    compatibility_rejected: int = 0
    budget_rejected: int = 0
    psu_unapproved_rejected: int = 0
    igpu_pruned_branches: int = 0
    cheapest_compatible_spec_price_vnd: int | None = None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Recommendation:
    device_type: str
    rank: int
    canonical_id: str
    canonical_key: tuple[str, ...]
    name: str
    data_status: str
    parts_price_vnd: int
    peripheral_reserve_vnd: int
    total_price_vnd: int
    remaining_budget_vnd: int
    fit_score: int
    exceeded_specs: tuple[str, ...]
    laptop: LaptopItem | None = None
    desktop_build: DesktopBuild | None = None
    compatibility: CompatibilityResult | None = None
    applied_budget_rules: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeviceRecommendations:
    device_type: str
    items: tuple[Recommendation, ...]
    diagnostics: SearchDiagnostics = field(default_factory=SearchDiagnostics)
    no_result_reason: str | None = None
    applied_budget_rules: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConsultationResult:
    ok: bool
    errors: tuple[str, ...]
    input_facts: dict[str, Any]
    derived: DerivedRequirements | None
    inference_trace: tuple[InferenceStep, ...]
    device_results: tuple[DeviceRecommendations, ...]
    data_disclaimer: str
    effective_peripheral_reserve_vnd: int = 0
