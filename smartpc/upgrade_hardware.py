from __future__ import annotations

from dataclasses import dataclass
from operator import contains, le

from .upgrade_evidence import Evidence, Predicate, Reading, validate_evidence
from .upgrade_models import Assessment, Dimension, Gap, LayoutEntry, UpgradeOperation, UpgradePlan


@dataclass(frozen=True)
class Layout:
    entries: tuple[LayoutEntry, ...] | None
    capacity_gb: int | None
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Hardware:
    ram: Layout
    ssd: Layout
    ram_ok: Predicate | None
    ssd_ok: Predicate | None
    joint: Predicate
    accessories: tuple[Reading, ...]
    migration: tuple[Reading, ...]


def _layout(book: Evidence, kind: str, gap: Gap, op: UpgradeOperation | None) -> Layout:
    inventory = book.read(kind + "_inventory")
    basis = Reading(gap.observed, gap.evidence_ids)
    ids = inventory.ids + basis.ids
    known = True

    def unresolved(reason: str):
        nonlocal known
        known = False
        book.record(kind + ".layout", None, reason, inventory, basis)

    if inventory.value is None or gap.observed is None:
        unresolved("unknown_current_layout")
    elif sum(e.capacity_gb for e in inventory.value) != gap.observed:
        unresolved("conflicting_inventory_total")
    if op is None:
        return Layout(inventory.value, gap.observed, ids)

    if not op.added or (op.action == "replace" and not op.removed):
        unresolved("missing_operation_entries")
    if any(e.capacity_gb is None for e in op.added + op.removed + op.retained):
        unresolved("missing_capacity")
    occupied = {e.location: e for e in inventory.value or ()}
    removed = {e.location for e in op.removed}
    added = {e.location for e in op.added}
    if inventory.value is not None:
        if set(op.retained + op.removed) != set(inventory.value):
            unresolved("conflicting_current_entries")
        for loc in sorted((added & occupied.keys()) - removed):
            book.record(loc + ".occupancy", False, "occupied_slot", inventory)
        for loc in sorted(removed - occupied.keys()):
            book.record(loc + ".removal", False, "empty_slot", inventory)
    if op.action == "replace" and removed and added and added != removed:
        book.record(kind + ".replacement", False, "replacement_location", inventory)
    entries = op.retained + op.added
    for entry in op.added:
        capacity = book.read("capacity", entry.location, entry.part)
        ids += capacity.ids
        if capacity.value is None:
            known = False
        elif capacity.value != entry.capacity_gb:
            known = False
            book.record(entry.location + ".capacity", None, "conflicting_part_capacity", capacity)
    if op.final_gb is None:
        unresolved("missing_final_total")
    elif all(e.capacity_gb is not None for e in entries) and sum(e.capacity_gb for e in entries) != op.final_gb:
        unresolved("conflicting_final_total")
    if known:
        book.record(kind + ".layout", True, "reconciled", inventory, basis)
    total = sum(e.capacity_gb for e in entries) if known else None
    return Layout(entries, total, ids)


def _fit(book: Evidence, entry: LayoutEntry, dimensions: tuple[str, ...]) -> None:
    loc, part = entry.location, entry.part
    for name in dimensions:
        allowed = book.read(name + "s", loc)
        proposed = book.read(name, loc, part)
        book.compare(loc + "." + name, contains, allowed, proposed)


def _ssd(book: Evidence, entry: LayoutEntry, old: LayoutEntry | None, migration: list[Reading]) -> None:
    loc, part = entry.location, entry.part
    _fit(book, entry, ("protocol", "form", "key"))
    for axis in ("length", "width", "height"):
        book.compare(loc + "." + axis, le, book.read(axis, loc, part), book.read("max_" + axis, loc))
    for field in ("mount", "data", "power"):
        book.require(field, loc, part)
    if old:
        boot = book.read("boot_drive", loc, old.part)
        required = book.read("migration_required", loc, old.part)
        if boot.value is True:
            book.require("boot_supported", loc, part)
        needs = True if True in (boot.value, required.value) else (
            None if None in (boot.value, required.value) else False)
        migration.append(Reading(needs, boot.ids + required.ids))
        if needs:
            book.require("migration_possible", loc, part)


def _operation(book: Evidence, op: UpgradeOperation, layout: Layout,
               accessories: list[Reading], migration: list[Reading]) -> None:
    book.model()
    kind = op.component
    slots = book.read(kind + "_slots")
    inventory = book.read(kind + "_inventory")
    referenced = {o.id for o in book.plan.evidence}
    if not set(op.evidence_ids) <= referenced:
        book.record(kind + ".references", None, "missing_reference", Reading(None, op.evidence_ids))
    old = {e.location: e for e in op.removed}
    if inventory.value is not None:
        for item in inventory.value:
            if kind == "ram" or item.location in old:
                removable = book.read("removable", item.location, item.part)
                if item.location in old:
                    book.compare(item.location + ".removal", bool, removable, reason="fixed_component")
    for entry in op.added:
        loc, part = entry.location, entry.part
        book.compare(loc + ".slot", lambda names: loc in names, slots, reason="unavailable_slot")
        book.require("access", loc)
        book.require("enabled", loc)
        book.require("firmware", loc, part)
        accessories.append(book.read("accessories_required", loc, part))
        capacity = book.read("capacity", loc, part)
        maximum = book.read("slot_max", loc)
        if capacity.value == entry.capacity_gb:
            book.compare(loc + ".slot_max", le, capacity, maximum)
        if kind == "ram":
            _fit(book, entry, ("generation", "form"))
        else:
            _ssd(book, entry, old.get(loc), migration)
    if kind == "ram":
        total = Reading(layout.capacity_gb, layout.evidence_ids)
        book.compare("ram.total_limit", le, total, book.read("ram_max"))
        locations = tuple(sorted(e.location for e in op.retained + op.added))
        population = book.read("population")
        if inventory.value is not None and set(op.retained + op.removed) == set(inventory.value) and op.added:
            book.compare("ram.population", lambda allowed: locations == allowed, population)
        if len(locations) > 1:
            book.require("mixing")


def _resources(book: Evidence, ram: Layout, ssd: Layout) -> None:
    reserved = book.read("reserved_resources")
    used = {name: reserved for name in reserved.value or ()}
    entries = (ram.entries or ()) + (ssd.entries or ())
    locations = {entry.location for entry in entries}
    if len(locations) != len(entries):
        book.record("joint.locations", False, "shared_location",
                    Reading(None, ram.evidence_ids + ssd.evidence_ids))
    for entry in entries:
        loc, part = entry.location, entry.part
        resources = book.read("resources", loc, part)
        for resource in resources.value or ():
            if resource in used:
                book.record(loc + "." + resource, False, "resource_conflict", used[resource], resources)
            used[resource] = resources
        book.compare(loc + ".clearance", locations.isdisjoint, book.read("excludes", loc, part),
                     reason="disabled_or_obstructed")
        required = book.read("requires", loc, part)
        if ram.capacity_gb is not None and ssd.capacity_gb is not None and ram.entries is not None and ssd.entries is not None:
            book.compare(loc + ".dependencies", locations.issuperset, required, reason="missing_dependency")


def evaluate_hardware(assessment: Assessment, plan: UpgradePlan) -> Hardware:
    validate_evidence(assessment.current, plan)
    gaps = {g.field: g for g in assessment.gaps}
    ops = {o.component: o for o in plan.operations}
    joint = Evidence(plan)
    joint.model()
    layouts = {}
    predicates = {}
    accessories, migration = [], []
    for kind, field in (("ram", Dimension.RAM), ("ssd", Dimension.SSD)):
        op = ops.get(kind)
        book = Evidence(plan)
        layout = _layout(book, kind, gaps[field], op)
        layouts[kind] = layout
        joint.checks.extend(book.checks)
        if op:
            _operation(book, op, layout, accessories, migration)
            predicates[kind] = book.result()
    _resources(joint, layouts["ram"], layouts["ssd"])
    return Hardware(layouts["ram"], layouts["ssd"], predicates.get("ram"), predicates.get("ssd"),
                    joint.result(), tuple(accessories), tuple(migration))
