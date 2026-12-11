from __future__ import annotations

import time
import unittest
from pathlib import Path

from smartpc.knowledge import SYNTHETIC_DEMO_STATUS, load_knowledge
from smartpc.models import UserRequirements
from smartpc.service import consult

DATA_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge_base.json"


class TestConsultationService(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = load_knowledge(DATA_KB_PATH)

    def test_ac01_reject_zero_negative_bool_and_non_int_budget(self) -> None:
        for bad_budget in (0, -1000000, True, False, 15000000.5, "15000000", None):
            req = UserRequirements(
                budget_vnd=bad_budget,
                purposes=["office"],
                device_preference="auto",
                mobility="medium",
                workload="light",
                upgrade_priority=False,
                has_peripherals=True,
            )
            res = consult(req, self.kb)
            self.assertFalse(res.ok, f"Budget {bad_budget!r} must be rejected")
            self.assertTrue(res.errors)
            self.assertEqual(res.device_results, ())

    def test_ac02_reject_empty_or_unsupported_purposes(self) -> None:
        for bad_purposes in ([], (), ["unknown_purpose"], "office", None):
            req = UserRequirements(
                budget_vnd=15000000,
                purposes=bad_purposes,
                device_preference="auto",
                mobility="medium",
                workload="light",
                upgrade_priority=False,
                has_peripherals=True,
            )
            res = consult(req, self.kb)
            self.assertFalse(res.ok, f"Purposes {bad_purposes!r} must be rejected")
            self.assertTrue(res.errors)
            self.assertEqual(res.device_results, ())

    def test_ac16_desktop_without_peripherals_requires_explicit_reserve_and_applies_only_to_pc(self) -> None:
        missing_reserve = UserRequirements(
            budget_vnd=15000000,
            purposes=["programming"],
            device_preference="auto",
            mobility="medium",
            workload="medium",
            upgrade_priority=False,
            has_peripherals=False,
            peripheral_budget_vnd=None,
        )
        res_missing = consult(missing_reserve, self.kb)
        self.assertFalse(res_missing.ok)
        self.assertTrue(res_missing.errors)
        self.assertEqual(res_missing.device_results, ())

        over_budget_reserve = UserRequirements(
            budget_vnd=15000000,
            purposes=["programming"],
            device_preference="desktop",
            mobility="low",
            workload="medium",
            upgrade_priority=True,
            has_peripherals=False,
            peripheral_budget_vnd=15000001,
        )
        self.assertFalse(consult(over_budget_reserve, self.kb).ok)

        zero_reserve = UserRequirements(
            budget_vnd=12000000,
            purposes=["programming"],
            device_preference="desktop",
            mobility="low",
            workload="medium",
            upgrade_priority=True,
            has_peripherals=False,
            peripheral_budget_vnd=0,
        )
        res_zero = consult(zero_reserve, self.kb)
        self.assertTrue(res_zero.ok)
        self.assertEqual(res_zero.effective_peripheral_reserve_vnd, 0)
        self.assertGreaterEqual(len(res_zero.device_results[0].items), 1)
        self.assertEqual(res_zero.device_results[0].items[0].peripheral_reserve_vnd, 0)

        auto_both = UserRequirements(
            budget_vnd=12000000,
            purposes=["programming"],
            device_preference="auto",
            mobility="medium",
            workload="medium",
            upgrade_priority=False,
            has_peripherals=False,
            peripheral_budget_vnd=3000000,
        )
        res_both = consult(auto_both, self.kb)
        self.assertTrue(res_both.ok)
        by_type = {dr.device_type: dr for dr in res_both.device_results}
        self.assertIn("laptop", by_type)
        self.assertIn("desktop", by_type)
        for lap_rec in by_type["laptop"].items:
            self.assertEqual(lap_rec.peripheral_reserve_vnd, 0)
            self.assertEqual(lap_rec.total_price_vnd, lap_rec.parts_price_vnd)
            self.assertEqual(lap_rec.remaining_budget_vnd, 12000000 - lap_rec.total_price_vnd)
        for pc_rec in by_type["desktop"].items:
            self.assertEqual(pc_rec.peripheral_reserve_vnd, 3000000)
            self.assertEqual(pc_rec.total_price_vnd, pc_rec.parts_price_vnd + 3000000)
            self.assertEqual(pc_rec.remaining_budget_vnd, 12000000 - pc_rec.total_price_vnd)

    def test_reserve_not_required_when_auto_infers_laptop_only(self) -> None:
        req = UserRequirements(
            budget_vnd=12000000,
            purposes=["office"],
            device_preference="auto",
            mobility="high",
            workload="light",
            upgrade_priority=False,
            has_peripherals=False,
            peripheral_budget_vnd=None,
        )
        res = consult(req, self.kb)
        self.assertTrue(res.ok)
        self.assertEqual([d.device_type for d in res.device_results], ["laptop"])
        self.assertEqual(res.effective_peripheral_reserve_vnd, 0)

    def test_ac17_no_result_state_is_clear_and_does_not_relax_constraints(self) -> None:
        req = UserRequirements(
            budget_vnd=5000000,
            purposes=["video_3d"],
            device_preference="auto",
            mobility="medium",
            workload="heavy",
            upgrade_priority=False,
            has_peripherals=True,
        )
        res = consult(req, self.kb)
        self.assertTrue(res.ok)
        self.assertEqual(len(res.device_results), 2)
        for dev in res.device_results:
            self.assertEqual(dev.items, ())
            self.assertIsNotNone(dev.no_result_reason)
            assert dev.no_result_reason is not None
            self.assertIn("BUD06", dev.no_result_reason)
            self.assertIn("không tự nới lỏng", dev.no_result_reason)

    def test_ac19_and_ac20_recommendations_include_factual_trace_disclaimer_and_are_deterministic(self) -> None:
        req = UserRequirements(
            budget_vnd=26000000,
            purposes=["programming", "video_3d"],
            device_preference="auto",
            mobility="medium",
            workload="medium",
            upgrade_priority=False,
            has_peripherals=True,
        )
        res1 = consult(req, self.kb)
        res2 = consult(req, self.kb)
        self.assertTrue(res1.ok)
        self.assertEqual(res1, res2)
        self.assertIn("synthetic_demo", res1.data_disclaimer)
        trace_ids = {step.rule_id for step in res1.inference_trace}
        self.assertTrue({"TYPE04", "SPEC02", "SPEC07", "SPEC08"}.issubset(trace_ids))
        for dev in res1.device_results:
            self.assertLessEqual(len(dev.items), 3)
            self.assertGreaterEqual(len(dev.items), 1)
            for rec in dev.items:
                self.assertEqual(rec.data_status, SYNTHETIC_DEMO_STATUS)
                self.assertTrue(rec.reasons)
                self.assertTrue(any("synthetic_demo" in r for r in rec.reasons))

    def test_ac24_warm_consultation_latency_under_two_seconds(self) -> None:
        req = UserRequirements(
            budget_vnd=25000000,
            purposes=["programming", "video_3d"],
            device_preference="auto",
            mobility="medium",
            workload="heavy",
            upgrade_priority=False,
            has_peripherals=False,
            peripheral_budget_vnd=3000000,
        )
        consult(req, self.kb)
        samples_ms: list[float] = []
        for _ in range(20):
            t0 = time.perf_counter()
            res = consult(req, self.kb)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertTrue(res.ok)
            samples_ms.append(elapsed_ms)
        self.assertLess(max(samples_ms), 2000.0)


    def test_bug003_explicit_laptop_never_polluted_by_conflicting_selection_rule_end_to_end(self) -> None:
        from dataclasses import replace

        from smartpc.models import Rule, RuleConclusion, RuleCondition

        conflicting_rule = Rule(
            id="TYPE_CONFLICT",
            stage="device_selection",
            priority=65,
            explanation="Extra rule proposing desktop for low mobility.",
            source="test",
            conditions=(RuleCondition(fact="mobility", operator="eq", value="low"),),
            conclusions=(
                RuleConclusion(
                    fact="recommended_device_types",
                    merge="union",
                    value=("desktop",),
                    has_value=True,
                ),
            ),
        )
        kb_with_conflict = replace(self.kb, rules=(*self.kb.rules, conflicting_rule))
        req = UserRequirements(
            budget_vnd=15000000,
            purposes=["office"],
            device_preference="laptop",
            mobility="low",
            workload="light",
            upgrade_priority=True,
            has_peripherals=False,
            peripheral_budget_vnd=None,
        )
        res = consult(req, kb_with_conflict)
        self.assertTrue(res.ok)
        assert res.derived is not None
        self.assertEqual(res.derived.recommended_device_types, ("laptop",))
        self.assertFalse(res.derived.reserve_peripheral_budget)
        self.assertEqual([d.device_type for d in res.device_results], ["laptop"])


    def test_bug005_service_fails_closed_when_in_memory_kb_omits_type_or_spec_rules(self) -> None:
        from dataclasses import replace

        kb_no_type05 = replace(
            self.kb,
            rules=tuple(r for r in self.kb.rules if r.id != "TYPE05"),
        )
        res_no_reserve = consult(
            UserRequirements(
                budget_vnd=15000000,
                purposes=["programming"],
                device_preference="desktop",
                mobility="low",
                workload="medium",
                upgrade_priority=True,
                has_peripherals=False,
                peripheral_budget_vnd=None,
            ),
            kb_no_type05,
        )
        self.assertFalse(res_no_reserve.ok)
        self.assertEqual(res_no_reserve.device_results, ())

        res_with_reserve = consult(
            UserRequirements(
                budget_vnd=15000000,
                purposes=["programming"],
                device_preference="desktop",
                mobility="low",
                workload="medium",
                upgrade_priority=True,
                has_peripherals=False,
                peripheral_budget_vnd=3000000,
            ),
            kb_no_type05,
        )
        self.assertTrue(res_with_reserve.ok)
        self.assertEqual(res_with_reserve.effective_peripheral_reserve_vnd, 3000000)

        kb_no_device_rules = replace(
            self.kb,
            rules=tuple(r for r in self.kb.rules if r.stage not in {"device_selection", "device_fallback"}),
        )
        res_no_devices = consult(
            UserRequirements(
                budget_vnd=15000000,
                purposes=["office"],
                device_preference="auto",
                mobility="medium",
                workload="light",
                upgrade_priority=False,
                has_peripherals=True,
            ),
            kb_no_device_rules,
        )
        self.assertFalse(res_no_devices.ok)
        self.assertEqual(res_no_devices.device_results, ())

        kb_no_spec_rules = replace(
            self.kb,
            rules=tuple(r for r in self.kb.rules if r.stage != "specification"),
        )
        res_no_specs = consult(
            UserRequirements(
                budget_vnd=15000000,
                purposes=["video_3d"],
                device_preference="laptop",
                mobility="high",
                workload="heavy",
                upgrade_priority=False,
                has_peripherals=True,
            ),
            kb_no_spec_rules,
        )
        self.assertFalse(res_no_specs.ok)
        self.assertEqual(res_no_specs.device_results, ())


if __name__ == "__main__":
    unittest.main()
