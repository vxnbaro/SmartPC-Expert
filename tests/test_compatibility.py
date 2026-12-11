from __future__ import annotations

import itertools
import unittest
from dataclasses import replace
from pathlib import Path

from smartpc.compatibility import (
    calculate_required_psu_watts,
    check_compatibility,
    check_partial_compatibility,
)
from smartpc.knowledge import load_knowledge
from smartpc.models import (
    CompatibilityStatus,
    CpuSupportEntry,
    DesktopBuild,
    PredicateStatus,
)

DATA_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge_base.json"


class TestCompatibilityPredicates(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = load_knowledge(DATA_KB_PATH)
        cat = self.kb.demo_catalog
        self.cpus = {c.id: c for c in cat.cpus}
        self.gpus = {g.id: g for g in cat.gpus}
        self.boards = {m.id: m for m in cat.motherboards}
        self.rams = {r.id: r for r in cat.ram}
        self.ssds = {s.id: s for s in cat.ssds}
        self.psus = {p.id: p for p in cat.psus}
        self.cases = {k.id: k for k in cat.cases}

    def _valid_igpu_build(self) -> DesktopBuild:
        return DesktopBuild(
            cpu=self.cpus["DEMO-C01"],
            motherboard=self.boards["DEMO-M01"],
            ram=self.rams["DEMO-R01"],
            gpu=None,
            ssd=self.ssds["DEMO-S01"],
            psu=self.psus["DEMO-P01"],
            case=self.cases["DEMO-K01"],
        )

    def _valid_dgpu_build(self) -> DesktopBuild:
        return DesktopBuild(
            cpu=self.cpus["DEMO-C03"],
            motherboard=self.boards["DEMO-M03"],
            ram=self.rams["DEMO-R05"],
            gpu=self.gpus["DEMO-G02"],
            ssd=self.ssds["DEMO-S03"],
            psu=self.psus["DEMO-P02"],
            case=self.cases["DEMO-K02"],
        )

    def _check_by_id(self, result, rule_id: str):
        return next(c for c in result.checks if c.rule_id == rule_id)

    def test_valid_igpu_build_passes_with_explicit_not_applicable_gpu_checks(self) -> None:
        res = check_compatibility(self._valid_igpu_build(), self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.COMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP06").status, PredicateStatus.NOT_APPLICABLE)
        self.assertEqual(self._check_by_id(res, "COMP10").status, PredicateStatus.NOT_APPLICABLE)
        self.assertEqual(self._check_by_id(res, "COMP12").status, PredicateStatus.PASS)

    def test_valid_discrete_gpu_build_passes_all_14_checks(self) -> None:
        res = check_compatibility(self._valid_dgpu_build(), self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.COMPATIBLE)
        self.assertEqual(len(res.checks), 14)
        self.assertTrue(all(c.status == PredicateStatus.PASS for c in res.checks))

    def test_ac07_comp01_socket_mismatch_fails(self) -> None:
        build = replace(self._valid_igpu_build(), motherboard=self.boards["DEMO-M03"])
        res = check_compatibility(build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP01").status, PredicateStatus.FAIL)

    def test_ac09_comp02_cpu_not_supported_or_bios_unverified(self) -> None:
        board_no_cpu = replace(self.boards["DEMO-M01"], cpu_support=())
        res_unsupported = check_compatibility(
            replace(self._valid_igpu_build(), motherboard=board_no_cpu),
            self.kb.rules,
        )
        self.assertEqual(res_unsupported.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res_unsupported, "COMP02").status, PredicateStatus.FAIL)

        board_unverified_bios = replace(
            self.boards["DEMO-M01"],
            cpu_support=(CpuSupportEntry(cpu_id="DEMO-C01", bios_verified=False),),
        )
        res_unverified = check_compatibility(
            replace(self._valid_igpu_build(), motherboard=board_unverified_bios),
            self.kb.rules,
        )
        self.assertEqual(res_unverified.status, CompatibilityStatus.NOT_VERIFIED)
        self.assertEqual(self._check_by_id(res_unverified, "COMP02").status, PredicateStatus.NOT_VERIFIED)

    def test_ac08_comp03_ddr4_ram_with_ddr5_board_fails(self) -> None:
        build = replace(self._valid_dgpu_build(), ram=self.rams["DEMO-R02"])
        res = check_compatibility(build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP03").status, PredicateStatus.FAIL)

    def test_comp04_ram_slot_count_and_comp05_capacity_limit(self) -> None:
        four_sticks = replace(self.rams["DEMO-R02"], modules=4)
        res_slots = check_compatibility(
            replace(self._valid_igpu_build(), ram=four_sticks),
            self.kb.rules,
        )
        self.assertEqual(res_slots.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res_slots, "COMP04").status, PredicateStatus.FAIL)

        huge_ram = replace(self.rams["DEMO-R02"], capacity_gb=128)
        res_cap = check_compatibility(
            replace(self._valid_igpu_build(), ram=huge_ram),
            self.kb.rules,
        )
        self.assertEqual(res_cap.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res_cap, "COMP05").status, PredicateStatus.FAIL)

    def test_comp06_gpu_pcie_slot_required_for_discrete_gpu(self) -> None:
        board_no_pcie = replace(self.boards["DEMO-M03"], pcie_x16=False)
        res = check_compatibility(
            replace(self._valid_dgpu_build(), motherboard=board_no_pcie),
            self.kb.rules,
        )
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP06").status, PredicateStatus.FAIL)

    def test_ac10_comp07_psu_power_formula_and_boundary(self) -> None:
        self.assertEqual(calculate_required_psu_watts(65, 0, 0), 182)
        self.assertEqual(calculate_required_psu_watts(110, 220, 650), 650)
        self.assertEqual(calculate_required_psu_watts(250, 300, 650), 788)

        build = replace(self._valid_dgpu_build(), gpu=self.gpus["DEMO-G03"], case=self.cases["DEMO-K03"])
        exact_psu = replace(self.psus["DEMO-P02"], power_w=650)
        self.assertEqual(
            self._check_by_id(check_compatibility(replace(build, psu=exact_psu), self.kb.rules), "COMP07").status,
            PredicateStatus.PASS,
        )
        under_psu = replace(self.psus["DEMO-P02"], power_w=649)
        res_under = check_compatibility(replace(build, psu=under_psu), self.kb.rules)
        self.assertEqual(res_under.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res_under, "COMP07").status, PredicateStatus.FAIL)

    def test_ac10_comp08_psu_connectors_combined_across_parts(self) -> None:
        build = replace(
            self._valid_dgpu_build(),
            gpu=self.gpus["DEMO-G03"],
            ssd=self.ssds["DEMO-S04"],
            case=self.cases["DEMO-K03"],
            psu=replace(
                self.psus["DEMO-P02"],
                connectors=(("atx24", 1), ("eps8", 1), ("pcie8", 1), ("sata_power", 0)),
            ),
        )
        res = check_compatibility(build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        check = self._check_by_id(res, "COMP08")
        self.assertEqual(check.status, PredicateStatus.FAIL)
        self.assertIn("pcie8", check.reason)
        self.assertIn("sata_power", check.reason)

    def test_comp09_case_board_form(self) -> None:
        build = replace(self._valid_igpu_build(), motherboard=self.boards["DEMO-M02"])
        res = check_compatibility(build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP09").status, PredicateStatus.FAIL)

    def test_ac11_comp10_gpu_length_and_slot_clearance(self) -> None:
        long_build = replace(
            self._valid_dgpu_build(),
            gpu=self.gpus["DEMO-G03"],
            case=self.cases["DEMO-K02"],
        )
        res_len = check_compatibility(long_build, self.kb.rules)
        self.assertEqual(res_len.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res_len, "COMP10").status, PredicateStatus.FAIL)

        narrow_case = replace(self.cases["DEMO-K03"], gpu_slots=2)
        res_slots = check_compatibility(
            replace(long_build, case=narrow_case),
            self.kb.rules,
        )
        self.assertEqual(res_slots.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res_slots, "COMP10").status, PredicateStatus.FAIL)

    def test_comp11_board_ssd_support(self) -> None:
        board_nvme_only = replace(self.boards["DEMO-M01"], storage_support=("NVMe:M2-2280",))
        build = replace(self._valid_igpu_build(), motherboard=board_nvme_only, ssd=self.ssds["DEMO-S04"])
        res = check_compatibility(build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP11").status, PredicateStatus.FAIL)

    def test_comp12_graphics_display_igpu_zero_fails_without_gpu(self) -> None:
        no_igpu_build = DesktopBuild(
            cpu=self.cpus["DEMO-C04"],
            motherboard=self.boards["DEMO-M03"],
            ram=self.rams["DEMO-R04"],
            gpu=None,
            ssd=self.ssds["DEMO-S01"],
            psu=self.psus["DEMO-P01"],
            case=self.cases["DEMO-K01"],
        )
        res = check_compatibility(no_igpu_build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP12").status, PredicateStatus.FAIL)

        board_no_display = replace(self.boards["DEMO-M01"], display_output=False)
        res_board = check_compatibility(
            replace(self._valid_igpu_build(), motherboard=board_no_display),
            self.kb.rules,
        )
        self.assertEqual(self._check_by_id(res_board, "COMP12").status, PredicateStatus.FAIL)

    def test_comp13_case_psu_form_and_length(self) -> None:
        build = replace(self._valid_igpu_build(), psu=self.psus["DEMO-P03"])
        res = check_compatibility(build, self.kb.rules)
        self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(self._check_by_id(res, "COMP13").status, PredicateStatus.FAIL)

    def test_ac12_comp14_cooler_missing_inadequate_socket_or_height(self) -> None:
        base = self._valid_igpu_build()
        for bad_cpu in (
            replace(base.cpu, cooler_included=False),
            replace(base.cpu, cooler_socket="AM5"),
            replace(base.cpu, cooler_capacity_w=60),
            replace(base.cpu, cooler_height_mm=131),
        ):
            res = check_compatibility(replace(base, cpu=bad_cpu), self.kb.rules)
            self.assertEqual(res.status, CompatibilityStatus.INCOMPATIBLE)
            self.assertEqual(self._check_by_id(res, "COMP14").status, PredicateStatus.FAIL)

    def test_ac13_missing_mandatory_datum_returns_not_verified(self) -> None:
        base = self._valid_dgpu_build()
        missing_cases = [
            replace(base, cpu=replace(base.cpu, socket=None)),
            replace(base, motherboard=replace(base.motherboard, cpu_support=None)),
            replace(base, ram=replace(base.ram, standard=None)),
            replace(base, gpu=replace(base.gpu, length_mm=None)),
            replace(base, psu=replace(base.psu, connectors=None)),
            replace(base, case=replace(base.case, max_cooler_height_mm=None)),
        ]
        for incomplete in missing_cases:
            res = check_compatibility(incomplete, self.kb.rules)
            self.assertEqual(res.status, CompatibilityStatus.NOT_VERIFIED)
            self.assertNotEqual(res.status, CompatibilityStatus.COMPATIBLE)

    def test_partial_evaluation_distinguishes_deferred_from_unknown(self) -> None:
        partial_ok = check_partial_compatibility(
            cpu=self.cpus["DEMO-C01"],
            motherboard=self.boards["DEMO-M01"],
            rules=self.kb.rules,
        )
        self.assertEqual(partial_ok.status, CompatibilityStatus.COMPATIBLE)
        self.assertEqual(self._check_by_id(partial_ok, "COMP01").status, PredicateStatus.PASS)
        self.assertEqual(self._check_by_id(partial_ok, "COMP09").status, PredicateStatus.DEFERRED)

        partial_unknown = check_partial_compatibility(
            cpu=replace(self.cpus["DEMO-C01"], socket=None),
            motherboard=self.boards["DEMO-M01"],
            rules=self.kb.rules,
        )
        self.assertEqual(partial_unknown.status, CompatibilityStatus.NOT_VERIFIED)
        self.assertEqual(self._check_by_id(partial_unknown, "COMP01").status, PredicateStatus.NOT_VERIFIED)

    def test_baseline_catalog_raw_enumeration_counts_match_offline_evidence(self) -> None:
        cat = self.kb.demo_catalog
        gpu_options = (None, *cat.gpus)
        total = 0
        compatible = 0
        for cpu, gpu, board, ram, ssd, psu, case in itertools.product(
            cat.cpus, gpu_options, cat.motherboards, cat.ram, cat.ssds, cat.psus, cat.cases
        ):
            total += 1
            build = DesktopBuild(
                cpu=cpu,
                motherboard=board,
                ram=ram,
                gpu=gpu,
                ssd=ssd,
                psu=psu,
                case=case,
            )
            if check_compatibility(build, self.kb.rules).status == CompatibilityStatus.COMPATIBLE:
                compatible += 1
        self.assertEqual(total, 11520)
        self.assertEqual(compatible, 1488)


    def test_bug001_missing_mandatory_comp_predicates_fail_closed(self) -> None:
        mismatched_build = DesktopBuild(
            cpu=self.cpus["DEMO-C01"],
            motherboard=self.boards["DEMO-M03"],
            ram=self.rams["DEMO-R04"],
            gpu=None,
            ssd=self.ssds["DEMO-S01"],
            psu=self.psus["DEMO-P01"],
            case=self.cases["DEMO-K01"],
        )
        rules_without_socket_bios = tuple(
            r for r in self.kb.rules if r.predicate not in {"cpu_board_socket", "cpu_board_support_bios"}
        )
        res_mismatched = check_compatibility(mismatched_build, rules_without_socket_bios)
        self.assertEqual(res_mismatched.status, CompatibilityStatus.NOT_VERIFIED)
        self.assertNotEqual(res_mismatched.status, CompatibilityStatus.COMPATIBLE)
        missing_checks = {
            c.predicate: c.status
            for c in res_mismatched.checks
            if c.predicate in {"cpu_board_socket", "cpu_board_support_bios"}
        }
        self.assertEqual(missing_checks["cpu_board_socket"], PredicateStatus.NOT_VERIFIED)
        self.assertEqual(missing_checks["cpu_board_support_bios"], PredicateStatus.NOT_VERIFIED)

        res_empty = check_compatibility(self._valid_igpu_build(), ())
        self.assertEqual(res_empty.status, CompatibilityStatus.NOT_VERIFIED)
        self.assertEqual(len(res_empty.checks), 14)

        res_partial = check_partial_compatibility(
            cpu=self.cpus["DEMO-C01"],
            motherboard=self.boards["DEMO-M01"],
            rules=rules_without_socket_bios,
        )
        self.assertEqual(res_partial.status, CompatibilityStatus.NOT_VERIFIED)

        from smartpc.inference import infer
        from smartpc.recommendation import recommend_desktops

        derived, _ = infer(
            {
                "budget_vnd": 20000000,
                "purposes": ["office"],
                "device_preference": "desktop",
                "mobility": "low",
                "workload": "light",
                "upgrade_priority": True,
                "has_peripherals": True,
            },
            self.kb.rules,
            self.kb.schema,
        )
        rec_res = recommend_desktops(
            self.kb.demo_catalog,
            derived,
            20000000,
            0,
            rules_without_socket_bios,
        )
        self.assertEqual(rec_res.items, ())

    def test_bug001_invalid_comp_rule_policy_raises_value_error(self) -> None:
        bad_rule = replace(
            next(r for r in self.kb.rules if r.id == "COMP01"),
            on_unknown="pass",
        )
        bad_rules = tuple(bad_rule if r.id == "COMP01" else r for r in self.kb.rules)
        with self.assertRaises(ValueError):
            check_compatibility(self._valid_igpu_build(), bad_rules)


if __name__ == "__main__":
    unittest.main()
