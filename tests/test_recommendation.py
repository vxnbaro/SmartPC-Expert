from __future__ import annotations

import itertools
import json
import unittest
from dataclasses import replace
from pathlib import Path

from smartpc.compatibility import check_compatibility
from smartpc.inference import infer
from smartpc.knowledge import SYNTHETIC_DEMO_STATUS, load_knowledge
from smartpc.models import (
    CompatibilityStatus,
    DemoCatalog,
    DerivedRequirements,
    DesktopBuild,
    Rule,
)
from smartpc.recommendation import compute_fit_score, recommend_desktops, recommend_laptops

DATA_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge_base.json"


def exhaustive_desktop_oracle(
    catalog: DemoCatalog,
    derived: DerivedRequirements,
    budget_vnd: int,
    peripheral_reserve_vnd: int,
    rules: tuple[Rule, ...],
    max_results: int = 3,
) -> tuple[int, list[tuple[int, int, tuple[str, ...]]]]:
    gpu_options = (None, *catalog.gpus)
    enumerated = 0
    valid: list[tuple[int, int, tuple[str, ...]]] = []

    for cpu, gpu, board, ram, ssd, psu, case in itertools.product(
        catalog.cpus,
        gpu_options,
        catalog.motherboards,
        catalog.ram,
        catalog.ssds,
        catalog.psus,
        catalog.cases,
    ):
        enumerated += 1
        if any(
            part.data_status != SYNTHETIC_DEMO_STATUS
            for part in (cpu, board, ram, ssd, psu, case)
        ):
            continue
        if gpu is not None and gpu.data_status != SYNTHETIC_DEMO_STATUS:
            continue
        if psu.approved_for_demo is not True:
            continue
        if cpu.cpu_tier is None or cpu.cpu_tier < derived.min_cpu_tier:
            continue
        if ram.capacity_gb is None or ram.capacity_gb < derived.min_ram_gb:
            continue
        if ssd.capacity_gb is None or ssd.capacity_gb < derived.min_ssd_gb:
            continue

        igpu_adequate = (
            not derived.requires_dedicated_gpu
            and derived.min_vram_gb == 0
            and cpu.igpu_tier is not None
            and cpu.igpu_tier > 0
            and cpu.igpu_tier >= derived.min_gpu_tier
            and board.display_output is True
        )
        if igpu_adequate and gpu is not None:
            continue

        if gpu is not None:
            if gpu.gpu_tier is None or gpu.vram_gb is None:
                continue
            eff_gpu_tier = gpu.gpu_tier
            eff_vram = gpu.vram_gb
        else:
            if derived.requires_dedicated_gpu:
                continue
            if cpu.igpu_tier is None:
                continue
            eff_gpu_tier = cpu.igpu_tier
            eff_vram = 0

        if eff_gpu_tier < derived.min_gpu_tier:
            continue
        if derived.min_vram_gb > 0 and eff_vram < derived.min_vram_gb:
            continue

        build = DesktopBuild(
            cpu=cpu,
            motherboard=board,
            ram=ram,
            gpu=gpu,
            ssd=ssd,
            psu=psu,
            case=case,
        )
        if check_compatibility(build, rules).status != CompatibilityStatus.COMPATIBLE:
            continue

        total_price = build.parts_price_vnd() + peripheral_reserve_vnd
        if total_price > budget_vnd:
            continue

        fit_score, _ = compute_fit_score(
            cpu_tier=cpu.cpu_tier,
            gpu_tier=eff_gpu_tier,
            ram_gb=ram.capacity_gb,
            ssd_gb=ssd.capacity_gb,
            vram_gb=eff_vram,
            derived=derived,
        )
        valid.append((total_price, -fit_score, build.canonical_ids()))

    valid.sort(key=lambda row: (row[0], row[1], row[2]))
    return enumerated, valid[:max_results]


class TestRecommendationEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = load_knowledge(DATA_KB_PATH)
        self.raw_data = json.loads(DATA_KB_PATH.read_text(encoding="utf-8"))

    def _derive(self, purposes: list[str], workload: str = "medium") -> DerivedRequirements:
        derived, _ = infer(
            {
                "budget_vnd": 30000000,
                "purposes": purposes,
                "device_preference": "auto",
                "mobility": "medium",
                "workload": workload,
                "upgrade_priority": False,
                "has_peripherals": True,
            },
            self.kb.rules,
            self.kb.schema,
        )
        return derived

    def test_pruned_desktop_search_matches_11520_exhaustive_oracle_across_profiles(self) -> None:
        scenarios = [
            (["office"], "light", 10000000, 0),
            (["office"], "light", 7500000, 2850000),
            (["programming"], "medium", 12000000, 0),
            (["esports"], "medium", 15000000, 2000000),
            (["aaa_gaming"], "medium", 22000000, 0),
            (["design_2d"], "medium", 10000000, 0),
            (["video_3d"], "heavy", 25000000, 3000000),
            (["programming", "video_3d"], "heavy", 20000000, 0),
            (["video_3d"], "heavy", 10000000, 0),
        ]
        for purposes, workload, budget, reserve in scenarios:
            derived = self._derive(purposes, workload)
            enumerated, expected_top = exhaustive_desktop_oracle(
                self.kb.demo_catalog,
                derived,
                budget,
                reserve,
                self.kb.rules,
            )
            self.assertEqual(enumerated, 11520)

            actual = recommend_desktops(
                self.kb.demo_catalog,
                derived,
                budget,
                reserve,
                self.kb.rules,
            )
            actual_top = [
                (item.total_price_vnd, -item.fit_score, item.canonical_key)
                for item in actual.items
            ]
            self.assertEqual(actual_top, expected_top, f"Mismatch for {purposes} budget={budget} reserve={reserve}")

    def test_cheapest_laptop_and_pc_align_with_profile_fixtures(self) -> None:
        for fixture in self.raw_data["verification"]["profile_fixtures"]:
            purpose = fixture["purpose"]
            derived = self._derive([purpose])
            laptops = recommend_laptops(self.kb.demo_catalog, derived, 50000000, self.kb.rules)
            desktops = recommend_desktops(self.kb.demo_catalog, derived, 50000000, 0, self.kb.rules)
            self.assertGreaterEqual(len(laptops.items), 1, purpose)
            self.assertGreaterEqual(len(desktops.items), 1, purpose)
            self.assertEqual(laptops.items[0].canonical_id, fixture["cheapest_demo_laptop"]["id"], purpose)
            self.assertEqual(laptops.items[0].total_price_vnd, fixture["cheapest_demo_laptop"]["price_vnd"], purpose)
            self.assertEqual(list(desktops.items[0].canonical_key), fixture["cheapest_demo_pc"]["ids"], purpose)
            self.assertEqual(desktops.items[0].total_price_vnd, fixture["cheapest_demo_pc"]["price_vnd"], purpose)

    def test_ac14_and_ac15_exact_budget_boundary_laptop_and_desktop(self) -> None:
        derived = self._derive(["office"], "light")
        exact_laptop = recommend_laptops(self.kb.demo_catalog, derived, 7500000, self.kb.rules)
        self.assertEqual([i.canonical_id for i in exact_laptop.items], ["DEMO-L01"])
        self.assertEqual(exact_laptop.items[0].remaining_budget_vnd, 0)

        under_laptop = recommend_laptops(self.kb.demo_catalog, derived, 7499999, self.kb.rules)
        self.assertEqual(under_laptop.items, ())

        exact_pc = recommend_desktops(self.kb.demo_catalog, derived, 6650000, 2000000, self.kb.rules)
        self.assertEqual(len(exact_pc.items), 1)
        self.assertEqual(exact_pc.items[0].parts_price_vnd, 4650000)
        self.assertEqual(exact_pc.items[0].peripheral_reserve_vnd, 2000000)
        self.assertEqual(exact_pc.items[0].total_price_vnd, 6650000)
        self.assertEqual(exact_pc.items[0].remaining_budget_vnd, 0)

        under_pc = recommend_desktops(self.kb.demo_catalog, derived, 6649999, 2000000, self.kb.rules)
        self.assertEqual(under_pc.items, ())
        self.assertEqual(under_pc.diagnostics.cheapest_compatible_spec_price_vnd, 4650000)

    def test_ac18_equal_price_tie_break_by_fit_score_then_id(self) -> None:
        derived = self._derive(["programming"], "medium")
        base_l = self.kb.demo_catalog.laptops[2]
        cand_a = replace(base_l, id="DEMO-LT-A", name="Tie A", price_vnd=12000000, cpu_tier=2, gpu_tier=1, ram_gb=16, ssd_gb=512)
        cand_b = replace(base_l, id="DEMO-LT-B", name="Tie B", price_vnd=12000000, cpu_tier=3, gpu_tier=2, ram_gb=32, ssd_gb=1000)
        cand_c = replace(base_l, id="DEMO-LT-C", name="Tie C", price_vnd=12000000, cpu_tier=3, gpu_tier=2, ram_gb=32, ssd_gb=1000)
        cand_d = replace(base_l, id="DEMO-LT-D", name="Tie D", price_vnd=12000000, cpu_tier=2, gpu_tier=2, ram_gb=16, ssd_gb=512)
        custom_catalog = replace(self.kb.demo_catalog, laptops=(cand_a, cand_c, cand_d, cand_b))

        res = recommend_laptops(custom_catalog, derived, 15000000, self.kb.rules)
        self.assertEqual([i.canonical_id for i in res.items], ["DEMO-LT-B", "DEMO-LT-C", "DEMO-LT-D"])
        self.assertEqual(res.items[0].fit_score, 4)
        self.assertEqual(res.items[1].fit_score, 4)
        self.assertEqual(res.items[2].fit_score, 1)

    def test_bud02_rejects_unapproved_psu(self) -> None:
        derived = self._derive(["office"], "light")
        unapproved_psus = tuple(replace(psu, approved_for_demo=False) for psu in self.kb.demo_catalog.psus)
        custom_catalog = replace(self.kb.demo_catalog, psus=unapproved_psus)
        res = recommend_desktops(custom_catalog, derived, 20000000, 0, self.kb.rules)
        self.assertEqual(res.items, ())
        self.assertEqual(res.diagnostics.psu_unapproved_rejected, 3)

    def test_bud03_avoids_unneeded_discrete_gpu_when_igpu_adequate(self) -> None:
        derived = self._derive(["esports"], "medium")
        res = recommend_desktops(self.kb.demo_catalog, derived, 30000000, 0, self.kb.rules)
        self.assertGreater(res.diagnostics.igpu_pruned_branches, 0)
        for rec in res.items:
            assert rec.desktop_build is not None
            if rec.desktop_build.cpu.id == "DEMO-C02":
                self.assertIsNone(rec.desktop_build.gpu)

    def test_ac20_determinism_and_no_reference_observations_in_results(self) -> None:
        derived = self._derive(["programming", "esports"], "medium")
        run1_l = recommend_laptops(self.kb.demo_catalog, derived, 25000000, self.kb.rules)
        run2_l = recommend_laptops(self.kb.demo_catalog, derived, 25000000, self.kb.rules)
        self.assertEqual(run1_l, run2_l)

        run1_d = recommend_desktops(self.kb.demo_catalog, derived, 25000000, 2000000, self.kb.rules)
        run2_d = recommend_desktops(self.kb.demo_catalog, derived, 25000000, 2000000, self.kb.rules)
        self.assertEqual(run1_d, run2_d)

        ref_ids = {ref["id"] for ref in self.kb.reference_observations}
        for rec in (*run1_l.items, *run1_d.items):
            self.assertEqual(rec.data_status, SYNTHETIC_DEMO_STATUS)
            for part_id in rec.canonical_key:
                self.assertNotIn(part_id, ref_ids)
                self.assertFalse(part_id.startswith("REF-"))


if __name__ == "__main__":
    unittest.main()
