from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from smartpc.inference import infer
from smartpc.knowledge import load_knowledge, validate_knowledge

DATA_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge_base.json"


class TestInferenceEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = load_knowledge(DATA_KB_PATH)
        self.raw_data = json.loads(DATA_KB_PATH.read_text(encoding="utf-8"))

    def test_ac03_auto_high_mobility_selects_laptop_only(self) -> None:
        facts = {
            "budget_vnd": 15000000,
            "purposes": ["office"],
            "device_preference": "auto",
            "mobility": "high",
            "workload": "light",
            "upgrade_priority": True,
            "has_peripherals": False,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.recommended_device_types, ("laptop",))
        self.assertFalse(derived.reserve_peripheral_budget)
        rule_ids = [step.rule_id for step in trace]
        self.assertIn("TYPE02", rule_ids)
        self.assertNotIn("TYPE04", rule_ids)
        self.assertNotIn("TYPE05", rule_ids)

    def test_ac04_auto_low_mobility_upgrade_priority_selects_desktop_only(self) -> None:
        facts = {
            "budget_vnd": 15000000,
            "purposes": ["office"],
            "device_preference": "auto",
            "mobility": "low",
            "workload": "light",
            "upgrade_priority": True,
            "has_peripherals": False,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.recommended_device_types, ("desktop",))
        self.assertTrue(derived.reserve_peripheral_budget)
        rule_ids = [step.rule_id for step in trace]
        self.assertIn("TYPE03", rule_ids)
        self.assertIn("TYPE05", rule_ids)
        self.assertNotIn("TYPE04", rule_ids)

    def test_ac05_explicit_laptop_never_overridden(self) -> None:
        facts = {
            "budget_vnd": 20000000,
            "purposes": ["programming"],
            "device_preference": "laptop",
            "mobility": "low",
            "workload": "medium",
            "upgrade_priority": True,
            "has_peripherals": False,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.recommended_device_types, ("laptop",))
        self.assertFalse(derived.reserve_peripheral_budget)
        rule_ids = [step.rule_id for step in trace]
        self.assertIn("TYPE01", rule_ids)
        self.assertNotIn("TYPE03", rule_ids)
        self.assertNotIn("TYPE04", rule_ids)

    def test_explicit_desktop_honored_and_triggers_reserve_when_no_peripherals(self) -> None:
        facts = {
            "budget_vnd": 20000000,
            "purposes": ["office"],
            "device_preference": "desktop",
            "mobility": "high",
            "workload": "light",
            "upgrade_priority": False,
            "has_peripherals": False,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.recommended_device_types, ("desktop",))
        self.assertTrue(derived.reserve_peripheral_budget)
        self.assertIn("TYPE01", [s.rule_id for s in trace])
        self.assertIn("TYPE05", [s.rule_id for s in trace])

    def test_auto_fallback_selects_both_devices(self) -> None:
        facts = {
            "budget_vnd": 18000000,
            "purposes": ["office"],
            "device_preference": "auto",
            "mobility": "medium",
            "workload": "medium",
            "upgrade_priority": False,
            "has_peripherals": False,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.recommended_device_types, ("laptop", "desktop"))
        self.assertTrue(derived.reserve_peripheral_budget)
        rule_ids = [step.rule_id for step in trace]
        self.assertIn("TYPE04", rule_ids)
        self.assertIn("TYPE05", rule_ids)

    def test_ac06_programming_and_video_3d_merge(self) -> None:
        facts = {
            "budget_vnd": 30000000,
            "purposes": ["programming", "video_3d"],
            "device_preference": "auto",
            "mobility": "medium",
            "workload": "medium",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.min_cpu_tier, 3)
        self.assertEqual(derived.min_gpu_tier, 3)
        self.assertEqual(derived.min_ram_gb, 32)
        self.assertEqual(derived.min_ssd_gb, 1000)
        self.assertEqual(derived.min_vram_gb, 8)
        self.assertTrue(derived.requires_dedicated_gpu)
        rule_ids = [step.rule_id for step in trace]
        self.assertIn("SPEC02", rule_ids)
        self.assertIn("SPEC07", rule_ids)
        self.assertIn("SPEC08", rule_ids)

    def test_all_six_purposes_match_fixture_requirements(self) -> None:
        for fixture in self.raw_data["verification"]["profile_fixtures"]:
            purpose = fixture["purpose"]
            expected = fixture["requirements"]
            facts = {
                "budget_vnd": 30000000,
                "purposes": [purpose],
                "device_preference": "auto",
                "mobility": "medium",
                "workload": "medium",
                "upgrade_priority": False,
                "has_peripherals": True,
            }
            derived, _ = infer(facts, self.kb.rules, self.kb.schema)
            self.assertEqual(derived.min_cpu_tier, expected["min_cpu_tier"], purpose)
            self.assertEqual(derived.min_gpu_tier, expected["min_gpu_tier"], purpose)
            self.assertEqual(derived.min_ram_gb, expected["min_ram_gb"], purpose)
            self.assertEqual(derived.min_ssd_gb, expected["min_ssd_gb"], purpose)
            self.assertEqual(derived.min_vram_gb, expected["min_vram_gb"], purpose)
            self.assertEqual(derived.requires_dedicated_gpu, expected["requires_dedicated_gpu"], purpose)

    def test_heavy_workload_raises_ram_to_32gb(self) -> None:
        facts = {
            "budget_vnd": 25000000,
            "purposes": ["programming"],
            "device_preference": "laptop",
            "mobility": "medium",
            "workload": "heavy",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(derived.min_ram_gb, 32)
        rule_ids = [step.rule_id for step in trace]
        self.assertIn("SPEC03", rule_ids)
        self.assertIn("SPEC09", rule_ids)

    def test_ac22_new_json_rule_works_without_code_change(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"].append(
            {
                "id": "SPEC99",
                "stage": "specification",
                "priority": 60,
                "conditions": [
                    {"fact": "purposes", "operator": "contains", "value": "design_2d"},
                    {"fact": "workload", "operator": "eq", "value": "heavy"},
                ],
                "conclusions": [
                    {"fact": "min_ssd_gb", "value": 1000, "merge": "max"},
                    {"fact": "min_vram_gb", "value": 4, "merge": "max"},
                ],
                "explanation": "Custom heavy 2D design rule.",
            }
        )
        custom_kb = validate_knowledge(data)
        facts = {
            "budget_vnd": 25000000,
            "purposes": ["design_2d"],
            "device_preference": "laptop",
            "mobility": "medium",
            "workload": "heavy",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        derived, trace = infer(facts, custom_kb.rules, custom_kb.schema)
        self.assertEqual(derived.min_ssd_gb, 1000)
        self.assertEqual(derived.min_vram_gb, 4)
        self.assertEqual(derived.min_ram_gb, 32)
        self.assertIn("SPEC99", [step.rule_id for step in trace])

    def test_ac23_repeated_matching_rules_terminate_with_merged_facts(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"].extend(
            [
                {
                    "id": "SPEC91",
                    "stage": "specification",
                    "priority": 45,
                    "conditions": [{"fact": "min_ram_gb", "operator": "gte", "value": 8}],
                    "conclusions": [{"fact": "min_ram_gb", "value": 16, "merge": "max"}],
                    "explanation": "Chain step 1.",
                },
                {
                    "id": "SPEC92",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "min_ram_gb", "operator": "gte", "value": 16}],
                    "conclusions": [{"fact": "min_ram_gb", "value": 32, "merge": "max"}],
                    "explanation": "Chain step 2.",
                },
                {
                    "id": "SPEC93",
                    "stage": "specification",
                    "priority": 35,
                    "conditions": [{"fact": "min_ram_gb", "operator": "gte", "value": 32}],
                    "conclusions": [{"fact": "min_ram_gb", "value": 32, "merge": "max"}],
                    "explanation": "Idempotent rule.",
                },
            ]
        )
        custom_kb = validate_knowledge(data)
        facts = {
            "budget_vnd": 25000000,
            "purposes": ["office"],
            "device_preference": "laptop",
            "mobility": "high",
            "workload": "light",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        derived, trace = infer(facts, custom_kb.rules, custom_kb.schema)
        self.assertEqual(derived.min_ram_gb, 32)
        rule_ids = [step.rule_id for step in trace]
        self.assertEqual(rule_ids.count("SPEC91"), 1)
        self.assertEqual(rule_ids.count("SPEC92"), 1)
        self.assertEqual(rule_ids.count("SPEC93"), 1)

    def test_missing_condition_fact_never_satisfies_ne(self) -> None:
        facts = {
            "purposes": ["office"],
            "mobility": "medium",
            "workload": "light",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        derived, trace = infer(facts, self.kb.rules, self.kb.schema)
        self.assertNotIn("TYPE01", [step.rule_id for step in trace])
        self.assertEqual(derived.recommended_device_types, ())

    def test_input_facts_are_not_mutated(self) -> None:
        facts = {
            "budget_vnd": 20000000,
            "purposes": ["office", "programming"],
            "device_preference": "auto",
            "mobility": "medium",
            "workload": "medium",
            "upgrade_priority": False,
            "has_peripherals": False,
        }
        snapshot = copy.deepcopy(facts)
        infer(facts, self.kb.rules, self.kb.schema)
        self.assertEqual(facts, snapshot)


    def test_bug002_direct_infer_rejects_mismatched_merge_types_without_type_error(self) -> None:
        from smartpc.models import Rule, RuleConclusion, RuleCondition

        bad_rules = (
            Rule(
                id="BAD_MAX",
                stage="specification",
                priority=50,
                explanation="Bad max type.",
                source="test",
                conditions=(RuleCondition(fact="purposes", operator="contains", value="office"),),
                conclusions=(RuleConclusion(fact="min_ram_gb", merge="max", value_from="device_preference", has_value=False),),
            ),
            Rule(
                id="BAD_OR",
                stage="specification",
                priority=50,
                explanation="Bad or type.",
                source="test",
                conditions=(RuleCondition(fact="purposes", operator="contains", value="office"),),
                conclusions=(RuleConclusion(fact="requires_dedicated_gpu", merge="or", value_from="device_preference", has_value=False),),
            ),
            Rule(
                id="BAD_UNION",
                stage="specification",
                priority=50,
                explanation="Bad union type.",
                source="test",
                conditions=(RuleCondition(fact="purposes", operator="contains", value="office"),),
                conclusions=(RuleConclusion(fact="recommended_device_types", merge="union", value_from="budget_vnd", has_value=False),),
            ),
        )
        facts = {
            "budget_vnd": 15000000,
            "purposes": ["office"],
            "device_preference": "laptop",
            "mobility": "high",
            "workload": "light",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        for bad_rule in bad_rules:
            with self.assertRaises(ValueError):
                infer(facts, (bad_rule,), self.kb.schema)


    def test_bug003_infer_enforces_empty_default_device_types_and_preserves_explicit_preference(self) -> None:
        from dataclasses import replace

        from smartpc.models import KnowledgeValidationError, Rule, RuleConclusion, RuleCondition

        bad_defaults = tuple(
            (k, ("desktop",) if k == "recommended_device_types" else v)
            for k, v in self.kb.schema.default_derived_facts
        )
        bad_schema = replace(self.kb.schema, default_derived_facts=bad_defaults)
        facts = {
            "budget_vnd": 20000000,
            "purposes": ["office"],
            "device_preference": "laptop",
            "mobility": "low",
            "workload": "light",
            "upgrade_priority": True,
            "has_peripherals": False,
        }
        with self.assertRaises(KnowledgeValidationError):
            infer(facts, self.kb.rules, bad_schema)

        conflicting_rule = Rule(
            id="TYPE_EXTRA_DESKTOP",
            stage="device_selection",
            priority=60,
            explanation="Conflicting rule missing auto guard.",
            source="test",
            conditions=(RuleCondition(fact="mobility", operator="eq", value="low"),),
            conclusions=(RuleConclusion(fact="recommended_device_types", merge="union", value=("desktop",), has_value=True),),
        )
        derived, _ = infer(facts, (*self.kb.rules, conflicting_rule), self.kb.schema)
        self.assertEqual(derived.recommended_device_types, ("laptop",))
        self.assertFalse(derived.reserve_peripheral_budget)


    def test_bug006_direct_infer_rejects_input_derived_collision_and_input_mutation(self) -> None:
        from dataclasses import replace

        from smartpc.models import KnowledgeValidationError, Rule, RuleConclusion, RuleCondition

        colliding_schema = replace(
            self.kb.schema,
            default_derived_facts=(*self.kb.schema.default_derived_facts, ("budget_vnd", 1)),
        )
        facts = {
            "budget_vnd": 20000000,
            "purposes": ["office"],
            "device_preference": "laptop",
            "mobility": "high",
            "workload": "light",
            "upgrade_priority": False,
            "has_peripherals": True,
        }
        with self.assertRaises(KnowledgeValidationError):
            infer(facts, self.kb.rules, colliding_schema)

        mutating_rule = Rule(
            id="MUTATE_INPUT",
            stage="specification",
            priority=50,
            explanation="Attempts to mutate input budget_vnd.",
            source="test",
            conditions=(RuleCondition(fact="purposes", operator="contains", value="office"),),
            conclusions=(RuleConclusion(fact="budget_vnd", merge="max", value=99999999, has_value=True),),
        )
        with self.assertRaises(ValueError):
            infer(facts, (*self.kb.rules, mutating_rule), self.kb.schema)
        self.assertEqual(facts["budget_vnd"], 20000000)


if __name__ == "__main__":
    unittest.main()
