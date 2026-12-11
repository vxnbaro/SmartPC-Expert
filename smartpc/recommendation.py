from __future__ import annotations

from collections.abc import Sequence

from smartpc.compatibility import check_compatibility, check_partial_compatibility
from smartpc.knowledge import SYNTHETIC_DEMO_STATUS
from smartpc.models import (
    CompatibilityResult,
    CompatibilityStatus,
    DemoCatalog,
    DerivedRequirements,
    DesktopBuild,
    DeviceRecommendations,
    GpuItem,
    LaptopItem,
    Recommendation,
    Rule,
    SearchDiagnostics,
)


def _budget_rule_ids_by_predicate(rules: Sequence[Rule]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for rule in sorted(
        (r for r in rules if r.stage == "recommendation" and r.predicate is not None),
        key=lambda r: (-r.priority, r.id),
    ):
        assert rule.predicate is not None
        mapping.setdefault(rule.predicate, rule.id)
    return mapping


def compute_fit_score(
    *,
    cpu_tier: int,
    gpu_tier: int,
    ram_gb: int,
    ssd_gb: int,
    vram_gb: int,
    derived: DerivedRequirements,
) -> tuple[int, tuple[str, ...]]:
    exceeded: list[str] = []
    if derived.min_cpu_tier > 0 and cpu_tier > derived.min_cpu_tier:
        exceeded.append(f"CPU tier {cpu_tier} > {derived.min_cpu_tier}")
    if derived.min_gpu_tier > 0 and gpu_tier > derived.min_gpu_tier:
        exceeded.append(f"GPU tier {gpu_tier} > {derived.min_gpu_tier}")
    if derived.min_ram_gb > 0 and ram_gb > derived.min_ram_gb:
        exceeded.append(f"RAM {ram_gb} GB > {derived.min_ram_gb} GB")
    if derived.min_ssd_gb > 0 and ssd_gb > derived.min_ssd_gb:
        exceeded.append(f"SSD {ssd_gb} GB > {derived.min_ssd_gb} GB")
    if derived.min_vram_gb > 0 and vram_gb > derived.min_vram_gb:
        exceeded.append(f"VRAM {vram_gb} GB > {derived.min_vram_gb} GB")
    return len(exceeded), tuple(exceeded)


def _laptop_meets_specs(laptop: LaptopItem, derived: DerivedRequirements) -> bool:
    if laptop.data_status != SYNTHETIC_DEMO_STATUS:
        return False
    if (
        laptop.cpu_tier is None
        or laptop.gpu_tier is None
        or laptop.ram_gb is None
        or laptop.ssd_gb is None
        or laptop.dedicated_gpu is None
        or laptop.vram_gb is None
    ):
        return False
    if laptop.cpu_tier < derived.min_cpu_tier:
        return False
    if laptop.gpu_tier < derived.min_gpu_tier:
        return False
    if laptop.ram_gb < derived.min_ram_gb:
        return False
    if laptop.ssd_gb < derived.min_ssd_gb:
        return False
    if derived.requires_dedicated_gpu and not laptop.dedicated_gpu:
        return False
    if derived.min_vram_gb > 0 and laptop.vram_gb < derived.min_vram_gb:
        return False
    return True


def recommend_laptops(
    catalog: DemoCatalog,
    derived: DerivedRequirements,
    budget_vnd: int,
    rules: Sequence[Rule],
    max_results: int = 3,
) -> DeviceRecommendations:
    bud_map = _budget_rule_ids_by_predicate(rules)
    evaluated = 0
    spec_rejected = 0
    budget_rejected = 0
    cheapest_spec_price: int | None = None
    eligible: list[tuple[int, int, str, LaptopItem, tuple[str, ...]]] = []

    for laptop in catalog.laptops:
        evaluated += 1
        if not _laptop_meets_specs(laptop, derived):
            spec_rejected += 1
            continue
        if cheapest_spec_price is None or laptop.price_vnd < cheapest_spec_price:
            cheapest_spec_price = laptop.price_vnd
        if laptop.price_vnd > budget_vnd:
            budget_rejected += 1
            continue
        assert laptop.cpu_tier is not None
        assert laptop.gpu_tier is not None
        assert laptop.ram_gb is not None
        assert laptop.ssd_gb is not None
        assert laptop.vram_gb is not None
        fit_score, exceeded = compute_fit_score(
            cpu_tier=laptop.cpu_tier,
            gpu_tier=laptop.gpu_tier,
            ram_gb=laptop.ram_gb,
            ssd_gb=laptop.ssd_gb,
            vram_gb=laptop.vram_gb,
            derived=derived,
        )
        eligible.append((laptop.price_vnd, -fit_score, laptop.id, laptop, exceeded))

    eligible.sort(key=lambda item: (item[0], item[1], item[2]))

    applied_base: list[str] = []
    for pred in ("total_within_budget", "rank_adequate_by_cost"):
        if pred in bud_map:
            applied_base.append(bud_map[pred])

    recs: list[Recommendation] = []
    seen_ids: set[str] = set()
    for price_vnd, neg_fit, item_id, laptop, exceeded in eligible:
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        recs.append(
            Recommendation(
                device_type="laptop",
                rank=len(recs) + 1,
                canonical_id=laptop.id,
                canonical_key=(laptop.id,),
                name=laptop.name,
                data_status=laptop.data_status,
                parts_price_vnd=price_vnd,
                peripheral_reserve_vnd=0,
                total_price_vnd=price_vnd,
                remaining_budget_vnd=budget_vnd - price_vnd,
                fit_score=-neg_fit,
                exceeded_specs=exceeded,
                laptop=laptop,
                desktop_build=None,
                compatibility=None,
                applied_budget_rules=tuple(applied_base),
                reasons=(),
            )
        )
        if len(recs) >= max_results:
            break

    diagnostics = SearchDiagnostics(
        evaluated_candidates=evaluated,
        spec_rejected=spec_rejected,
        compatibility_rejected=0,
        budget_rejected=budget_rejected,
        psu_unapproved_rejected=0,
        igpu_pruned_branches=0,
        cheapest_compatible_spec_price_vnd=cheapest_spec_price,
    )

    device_rules = list(applied_base)
    if not recs and "no_result" in bud_map:
        device_rules.append(bud_map["no_result"])

    return DeviceRecommendations(
        device_type="laptop",
        items=tuple(recs),
        diagnostics=diagnostics,
        no_result_reason=None,
        applied_budget_rules=tuple(device_rules),
    )


def _search_desktop_candidates(
    catalog: DemoCatalog,
    derived: DerivedRequirements,
    max_parts_budget: int | None,
    rules: Sequence[Rule],
    prune_unneeded_dgpu: bool,
    find_cheapest_only: bool = False,
) -> tuple[list[tuple[DesktopBuild, CompatibilityResult, bool]], SearchDiagnostics]:
    eligible_cpus = sorted(
        (
            cpu
            for cpu in catalog.cpus
            if cpu.data_status == SYNTHETIC_DEMO_STATUS
            and cpu.cpu_tier is not None
            and cpu.cpu_tier >= derived.min_cpu_tier
        ),
        key=lambda c: (c.price_vnd, c.id),
    )
    boards = sorted(
        (b for b in catalog.motherboards if b.data_status == SYNTHETIC_DEMO_STATUS),
        key=lambda b: (b.price_vnd, b.id),
    )
    eligible_rams = sorted(
        (
            ram
            for ram in catalog.ram
            if ram.data_status == SYNTHETIC_DEMO_STATUS
            and ram.capacity_gb is not None
            and ram.capacity_gb >= derived.min_ram_gb
        ),
        key=lambda r: (r.price_vnd, r.id),
    )
    eligible_gpus = sorted(
        (
            gpu
            for gpu in catalog.gpus
            if gpu.data_status == SYNTHETIC_DEMO_STATUS
            and gpu.gpu_tier is not None
            and gpu.vram_gb is not None
            and gpu.gpu_tier >= derived.min_gpu_tier
            and gpu.vram_gb >= derived.min_vram_gb
        ),
        key=lambda g: (g.price_vnd, g.id),
    )
    eligible_ssds = sorted(
        (
            ssd
            for ssd in catalog.ssds
            if ssd.data_status == SYNTHETIC_DEMO_STATUS
            and ssd.capacity_gb is not None
            and ssd.capacity_gb >= derived.min_ssd_gb
        ),
        key=lambda s: (s.price_vnd, s.id),
    )
    cases = sorted(
        (case for case in catalog.cases if case.data_status == SYNTHETIC_DEMO_STATUS),
        key=lambda k: (k.price_vnd, k.id),
    )
    approved_psus = sorted(
        (
            psu
            for psu in catalog.psus
            if psu.data_status == SYNTHETIC_DEMO_STATUS and psu.approved_for_demo is True
        ),
        key=lambda p: (p.price_vnd, p.id),
    )

    spec_rejected = (
        (len(catalog.cpus) - len(eligible_cpus))
        + (len(catalog.ram) - len(eligible_rams))
        + (len(catalog.ssds) - len(eligible_ssds))
    )
    psu_unapproved_rejected = sum(
        1 for psu in catalog.psus if psu.data_status == SYNTHETIC_DEMO_STATUS and psu.approved_for_demo is not True
    )

    if not (eligible_cpus and boards and eligible_rams and eligible_ssds and cases and approved_psus):
        return [], SearchDiagnostics(
            evaluated_candidates=0,
            spec_rejected=spec_rejected,
            compatibility_rejected=0,
            budget_rejected=0,
            psu_unapproved_rejected=psu_unapproved_rejected,
            igpu_pruned_branches=0,
            cheapest_compatible_spec_price_vnd=None,
        )

    gpu_mandatory = derived.requires_dedicated_gpu or derived.min_vram_gb > 0
    if gpu_mandatory and not eligible_gpus:
        return [], SearchDiagnostics(
            evaluated_candidates=0,
            spec_rejected=spec_rejected + len(catalog.gpus),
            compatibility_rejected=0,
            budget_rejected=0,
            psu_unapproved_rejected=psu_unapproved_rejected,
            igpu_pruned_branches=0,
            cheapest_compatible_spec_price_vnd=None,
        )

    min_board_p = boards[0].price_vnd
    min_ram_p = eligible_rams[0].price_vnd
    min_ssd_p = eligible_ssds[0].price_vnd
    min_case_p = cases[0].price_vnd
    min_psu_p = approved_psus[0].price_vnd
    min_gpu_p = eligible_gpus[0].price_vnd if eligible_gpus else None
    global_min_gpu_lb = (min_gpu_p or 0) if gpu_mandatory else 0

    evaluated = 0
    compat_rejected = 0
    budget_rejected = 0
    igpu_pruned = 0
    cheapest_price: int | None = None
    results: list[tuple[DesktopBuild, CompatibilityResult, bool]] = []

    def current_limit() -> int | None:
        if find_cheapest_only:
            return cheapest_price
        return max_parts_budget

    for cpu in eligible_cpus:
        limit = current_limit()
        lb_after_cpu = min_board_p + min_ram_p + global_min_gpu_lb + min_ssd_p + min_case_p + min_psu_p
        if limit is not None and cpu.price_vnd + lb_after_cpu > limit:
            budget_rejected += 1
            break

        cpu_partial = check_partial_compatibility(cpu=cpu, rules=rules)
        if cpu_partial.status != CompatibilityStatus.COMPATIBLE:
            compat_rejected += 1
            continue

        for board in boards:
            limit = current_limit()
            cost_cm = cpu.price_vnd + board.price_vnd
            igpu_adequate = (
                not gpu_mandatory
                and cpu.igpu_tier is not None
                and cpu.igpu_tier > 0
                and cpu.igpu_tier >= derived.min_gpu_tier
                and board.display_output is True
            )
            if not igpu_adequate and min_gpu_p is None:
                spec_rejected += 1
                continue
            pair_gpu_lb = 0 if igpu_adequate else (min_gpu_p or 0)
            lb_after_board = min_ram_p + pair_gpu_lb + min_ssd_p + min_case_p + min_psu_p
            if limit is not None and cost_cm + lb_after_board > limit:
                budget_rejected += 1
                break

            board_partial = check_partial_compatibility(cpu=cpu, motherboard=board, rules=rules)
            if board_partial.status != CompatibilityStatus.COMPATIBLE:
                compat_rejected += 1
                continue

            for ram in eligible_rams:
                limit = current_limit()
                cost_cmr = cost_cm + ram.price_vnd
                lb_after_ram = pair_gpu_lb + min_ssd_p + min_case_p + min_psu_p
                if limit is not None and cost_cmr + lb_after_ram > limit:
                    budget_rejected += 1
                    break

                ram_partial = check_partial_compatibility(
                    cpu=cpu,
                    motherboard=board,
                    ram=ram,
                    rules=rules,
                )
                if ram_partial.status != CompatibilityStatus.COMPATIBLE:
                    compat_rejected += 1
                    continue

                used_igpu_prune = False
                gpu_choices: list[GpuItem | None]
                if igpu_adequate:
                    if prune_unneeded_dgpu:
                        gpu_choices = [None]
                        igpu_pruned += len(eligible_gpus)
                        used_igpu_prune = len(eligible_gpus) > 0
                    else:
                        gpu_choices = [None, *eligible_gpus]
                else:
                    gpu_choices = list(eligible_gpus)

                for gpu in gpu_choices:
                    limit = current_limit()
                    gpu_price = gpu.price_vnd if gpu is not None else 0
                    cost_cmrg = cost_cmr + gpu_price
                    lb_after_gpu = min_ssd_p + min_case_p + min_psu_p
                    if limit is not None and cost_cmrg + lb_after_gpu > limit:
                        budget_rejected += 1
                        if gpu is not None:
                            break
                        continue

                    gpu_partial = check_partial_compatibility(
                        cpu=cpu,
                        motherboard=board,
                        ram=ram,
                        gpu=gpu,
                        gpu_decided=True,
                        rules=rules,
                    )
                    if gpu_partial.status != CompatibilityStatus.COMPATIBLE:
                        compat_rejected += 1
                        continue

                    for ssd in eligible_ssds:
                        limit = current_limit()
                        cost_cmrgs = cost_cmrg + ssd.price_vnd
                        lb_after_ssd = min_case_p + min_psu_p
                        if limit is not None and cost_cmrgs + lb_after_ssd > limit:
                            budget_rejected += 1
                            break

                        ssd_partial = check_partial_compatibility(
                            cpu=cpu,
                            motherboard=board,
                            ram=ram,
                            gpu=gpu,
                            gpu_decided=True,
                            ssd=ssd,
                            rules=rules,
                        )
                        if ssd_partial.status != CompatibilityStatus.COMPATIBLE:
                            compat_rejected += 1
                            continue

                        for case in cases:
                            limit = current_limit()
                            cost_cmrgsk = cost_cmrgs + case.price_vnd
                            if limit is not None and cost_cmrgsk + min_psu_p > limit:
                                budget_rejected += 1
                                break

                            case_partial = check_partial_compatibility(
                                cpu=cpu,
                                motherboard=board,
                                ram=ram,
                                gpu=gpu,
                                gpu_decided=True,
                                ssd=ssd,
                                case=case,
                                rules=rules,
                            )
                            if case_partial.status != CompatibilityStatus.COMPATIBLE:
                                compat_rejected += 1
                                continue

                            for psu in approved_psus:
                                limit = current_limit()
                                parts_total = cost_cmrgsk + psu.price_vnd
                                if limit is not None and parts_total > limit:
                                    budget_rejected += 1
                                    break

                                evaluated += 1
                                build = DesktopBuild(
                                    cpu=cpu,
                                    motherboard=board,
                                    ram=ram,
                                    gpu=gpu,
                                    ssd=ssd,
                                    psu=psu,
                                    case=case,
                                )
                                full_comp = check_compatibility(build, rules)
                                if full_comp.status != CompatibilityStatus.COMPATIBLE:
                                    compat_rejected += 1
                                    continue

                                if cheapest_price is None or parts_total < cheapest_price:
                                    cheapest_price = parts_total
                                results.append((build, full_comp, used_igpu_prune))

    diagnostics = SearchDiagnostics(
        evaluated_candidates=evaluated,
        spec_rejected=spec_rejected,
        compatibility_rejected=compat_rejected,
        budget_rejected=budget_rejected,
        psu_unapproved_rejected=psu_unapproved_rejected,
        igpu_pruned_branches=igpu_pruned,
        cheapest_compatible_spec_price_vnd=cheapest_price,
    )
    return results, diagnostics


def recommend_desktops(
    catalog: DemoCatalog,
    derived: DerivedRequirements,
    budget_vnd: int,
    peripheral_reserve_vnd: int,
    rules: Sequence[Rule],
    max_results: int = 3,
) -> DeviceRecommendations:
    bud_map = _budget_rule_ids_by_predicate(rules)
    prune_unneeded_dgpu = "avoid_unneeded_discrete_gpu" in bud_map
    max_parts_budget = budget_vnd - peripheral_reserve_vnd

    if max_parts_budget <= 0:
        _, unbounded_diag = _search_desktop_candidates(
            catalog=catalog,
            derived=derived,
            max_parts_budget=None,
            rules=rules,
            prune_unneeded_dgpu=prune_unneeded_dgpu,
            find_cheapest_only=True,
        )
        applied_no_res = [
            bud_map[pred]
            for pred in ("total_within_budget", "no_result")
            if pred in bud_map
        ]
        return DeviceRecommendations(
            device_type="desktop",
            items=(),
            diagnostics=SearchDiagnostics(
                evaluated_candidates=0,
                spec_rejected=unbounded_diag.spec_rejected,
                compatibility_rejected=unbounded_diag.compatibility_rejected,
                budget_rejected=1,
                psu_unapproved_rejected=unbounded_diag.psu_unapproved_rejected,
                igpu_pruned_branches=unbounded_diag.igpu_pruned_branches,
                cheapest_compatible_spec_price_vnd=unbounded_diag.cheapest_compatible_spec_price_vnd,
            ),
            no_result_reason=None,
            applied_budget_rules=tuple(applied_no_res),
        )

    candidates, diagnostics = _search_desktop_candidates(
        catalog=catalog,
        derived=derived,
        max_parts_budget=max_parts_budget,
        rules=rules,
        prune_unneeded_dgpu=prune_unneeded_dgpu,
        find_cheapest_only=False,
    )

    if not candidates:
        _, unbounded_diag = _search_desktop_candidates(
            catalog=catalog,
            derived=derived,
            max_parts_budget=None,
            rules=rules,
            prune_unneeded_dgpu=prune_unneeded_dgpu,
            find_cheapest_only=True,
        )
        diagnostics = SearchDiagnostics(
            evaluated_candidates=diagnostics.evaluated_candidates,
            spec_rejected=diagnostics.spec_rejected,
            compatibility_rejected=diagnostics.compatibility_rejected,
            budget_rejected=diagnostics.budget_rejected,
            psu_unapproved_rejected=diagnostics.psu_unapproved_rejected,
            igpu_pruned_branches=diagnostics.igpu_pruned_branches,
            cheapest_compatible_spec_price_vnd=unbounded_diag.cheapest_compatible_spec_price_vnd,
        )

    ranked: list[
        tuple[int, int, tuple[str, ...], DesktopBuild, CompatibilityResult, tuple[str, ...], bool]
    ] = []
    for build, comp_result, used_igpu_prune in candidates:
        parts_price = build.parts_price_vnd()
        total_price = parts_price + peripheral_reserve_vnd
        if total_price > budget_vnd:
            continue
        assert build.cpu.cpu_tier is not None
        assert build.ram.capacity_gb is not None
        assert build.ssd.capacity_gb is not None
        if build.gpu is not None:
            assert build.gpu.gpu_tier is not None
            assert build.gpu.vram_gb is not None
            eff_gpu_tier = build.gpu.gpu_tier
            eff_vram_gb = build.gpu.vram_gb
        else:
            assert build.cpu.igpu_tier is not None
            eff_gpu_tier = build.cpu.igpu_tier
            eff_vram_gb = 0
        fit_score, exceeded = compute_fit_score(
            cpu_tier=build.cpu.cpu_tier,
            gpu_tier=eff_gpu_tier,
            ram_gb=build.ram.capacity_gb,
            ssd_gb=build.ssd.capacity_gb,
            vram_gb=eff_vram_gb,
            derived=derived,
        )
        ranked.append(
            (
                total_price,
                -fit_score,
                build.canonical_ids(),
                build,
                comp_result,
                exceeded,
                used_igpu_prune,
            )
        )

    ranked.sort(key=lambda entry: (entry[0], entry[1], entry[2]))

    base_rules = [
        bud_map[pred]
        for pred in (
            "total_within_budget",
            "approved_psu_and_requirements",
            "compatibility_before_ranking",
            "rank_adequate_by_cost",
        )
        if pred in bud_map
    ]

    recs: list[Recommendation] = []
    seen_keys: set[tuple[str, ...]] = set()
    for total_price, neg_fit, key, build, comp_result, exceeded, used_igpu_prune in ranked:
        if key in seen_keys:
            continue
        seen_keys.add(key)
        item_rules = list(base_rules)
        if used_igpu_prune and "avoid_unneeded_discrete_gpu" in bud_map:
            item_rules.append(bud_map["avoid_unneeded_discrete_gpu"])
        gpu_label = build.gpu.name if build.gpu is not None else "iGPU tích hợp"
        recs.append(
            Recommendation(
                device_type="desktop",
                rank=len(recs) + 1,
                canonical_id=" + ".join(key),
                canonical_key=key,
                name=f"PC {build.cpu.name} / {gpu_label} / {build.ram.capacity_gb}GB / {build.ssd.capacity_gb}GB",
                data_status=SYNTHETIC_DEMO_STATUS,
                parts_price_vnd=build.parts_price_vnd(),
                peripheral_reserve_vnd=peripheral_reserve_vnd,
                total_price_vnd=total_price,
                remaining_budget_vnd=budget_vnd - total_price,
                fit_score=-neg_fit,
                exceeded_specs=exceeded,
                laptop=None,
                desktop_build=build,
                compatibility=comp_result,
                applied_budget_rules=tuple(item_rules),
                reasons=(),
            )
        )
        if len(recs) >= max_results:
            break

    device_rules = list(base_rules)
    if diagnostics.igpu_pruned_branches > 0 and "avoid_unneeded_discrete_gpu" in bud_map:
        device_rules.append(bud_map["avoid_unneeded_discrete_gpu"])
    if not recs and "no_result" in bud_map:
        device_rules.append(bud_map["no_result"])

    return DeviceRecommendations(
        device_type="desktop",
        items=tuple(recs),
        diagnostics=diagnostics,
        no_result_reason=None,
        applied_budget_rules=tuple(device_rules),
    )
