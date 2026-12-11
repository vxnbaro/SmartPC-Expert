from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from smartpc.knowledge import load_knowledge, validate_knowledge
from smartpc.models import KnowledgeValidationError

DATA_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge_base.json"


class TestKnowledgeBase(unittest.TestCase):
    def setUp(self) -> None:
        self.raw_data = json.loads(DATA_KB_PATH.read_text(encoding="utf-8"))

    def test_load_baseline_knowledge_base(self) -> None:
        kb = load_knowledge(DATA_KB_PATH)
        self.assertEqual(kb.project, "SmartPC Expert")
        self.assertEqual(len(kb.rules), 35)
        total_demo = (
            len(kb.demo_catalog.laptops)
            + len(kb.demo_catalog.cpus)
            + len(kb.demo_catalog.gpus)
            + len(kb.demo_catalog.motherboards)
            + len(kb.demo_catalog.ram)
            + len(kb.demo_catalog.ssds)
            + len(kb.demo_catalog.psus)
            + len(kb.demo_catalog.cases)
        )
        self.assertEqual(total_demo, 38)
        self.assertEqual(len(kb.reference_observations), 16)
        self.assertEqual(
            kb.schema.purposes,
            ("office", "programming", "esports", "aaa_gaming", "design_2d", "video_3d"),
        )

    def test_malformed_json_file_raises_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad.json"
            bad_path.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(KnowledgeValidationError) as ctx:
                load_knowledge(bad_path)
            self.assertTrue(any("Malformed JSON" in err for err in ctx.exception.errors))

    def test_missing_file_raises_validation_error(self) -> None:
        with self.assertRaises(KnowledgeValidationError):
            load_knowledge("data/does_not_exist_kb.json")

    def test_corrupt_encoding_and_unrepresentable_json_raise_controlled_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            for payload in (b"\xff\xfe\xfa", b'{"bad":' + b"9" * 4400 + b"}", b"[" * 10000 + b"0" + b"]" * 10000):
                with self.subTest(length=len(payload)):
                    path.write_bytes(payload)
                    with self.assertRaises(KnowledgeValidationError):
                        load_knowledge(path)
            path.write_bytes(DATA_KB_PATH.read_bytes())
            self.assertEqual(len(load_knowledge(path).rules), 35)

    def test_reject_non_object_root(self) -> None:
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge([])

    def test_reject_duplicate_rule_id(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"].append(copy.deepcopy(data["rules"][0]))
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("duplicate rule id" in err for err in ctx.exception.errors))

    def test_reject_duplicate_product_id(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["demo_catalog"]["laptops"].append(copy.deepcopy(data["demo_catalog"]["laptops"][0]))
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("duplicate catalog id" in err for err in ctx.exception.errors))

    def test_reject_unknown_cpu_reference_in_motherboard(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["demo_catalog"]["motherboards"][0]["cpu_support"].append(
            {"cpu_id": "DEMO-C999", "bios_verified": True}
        )
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("DEMO-C999" in err for err in ctx.exception.errors))

    def test_reject_unknown_operator(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"][0]["conditions"][0]["operator"] = "regex"
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("not allowlisted" in err for err in ctx.exception.errors))

    def test_reject_unknown_compatibility_predicate(self) -> None:
        data = copy.deepcopy(self.raw_data)
        for rule in data["rules"]:
            if rule["id"] == "COMP01":
                rule["predicate"] = "eval_arbitrary"
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("unsupported predicate" in err for err in ctx.exception.errors))

    def test_reject_unknown_stage(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"][0]["stage"] = "unknown_stage"
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("unsupported stage" in err for err in ctx.exception.errors))

    def test_reject_reference_status_inside_demo_catalog(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["demo_catalog"]["laptops"][0]["data_status"] = "reference_unverified_for_recommendation"
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("synthetic_demo" in err for err in ctx.exception.errors))

    def test_reject_bool_or_non_positive_price(self) -> None:
        for bad_price in (0, -500000, True, "1000000"):
            data = copy.deepcopy(self.raw_data)
            data["demo_catalog"]["cpus"][0]["price_vnd"] = bad_price
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data)

    def test_reject_nonmonotonic_derived_fact_rule_outside_fallback(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"].append(
            {
                "id": "SPEC_BAD",
                "stage": "specification",
                "priority": 40,
                "conditions": [{"fact": "min_ram_gb", "operator": "ne", "value": 32}],
                "conclusions": [{"fact": "min_ram_gb", "value": 32, "merge": "max"}],
                "explanation": "Invalid nonmonotonic test rule.",
            }
        )
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("nonmonotonic" in err for err in ctx.exception.errors))

    def test_allow_null_compatibility_datum_for_not_verified_handling(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["demo_catalog"]["cpus"][0]["socket"] = None
        data["demo_catalog"]["motherboards"][0]["cpu_support"][0]["bios_verified"] = None
        kb = validate_knowledge(data)
        self.assertIsNone(kb.demo_catalog.cpus[0].socket)
        self.assertIsNone(kb.demo_catalog.motherboards[0].cpu_support[0].bios_verified)


    def test_bug001_reject_missing_mandatory_compatibility_predicates(self) -> None:
        comp_rules = [r for r in self.raw_data["rules"] if r.get("stage") == "compatibility"]
        for target_rule in comp_rules:
            data = copy.deepcopy(self.raw_data)
            data["rules"] = [r for r in data["rules"] if r["id"] != target_rule["id"]]
            with self.assertRaises(KnowledgeValidationError) as ctx:
                validate_knowledge(data)
            self.assertTrue(
                any(target_rule["predicate"] in err for err in ctx.exception.errors),
                f"Expected missing predicate error for {target_rule['predicate']}",
            )

        data_no_comp = copy.deepcopy(self.raw_data)
        data_no_comp["rules"] = [r for r in data_no_comp["rules"] if r.get("stage") != "compatibility"]
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data_no_comp)
        self.assertTrue(any("missing mandatory compatibility predicates" in err for err in ctx.exception.errors))

    def test_bug001_reject_missing_mandatory_recommendation_predicate(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"] = [r for r in data["rules"] if r["id"] != "BUD01"]
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data)
        self.assertTrue(any("total_within_budget" in err for err in ctx.exception.errors))


    def test_bug004_unhashable_and_malformed_json_field_types_raise_validation_error(self) -> None:
        malformed_values = [["eq"], {"op": "eq"}, 123, True, None]

        for bad in malformed_values:
            data = copy.deepcopy(self.raw_data)
            data["rules"][0]["conditions"][0]["operator"] = bad
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data)

            data_merge = copy.deepcopy(self.raw_data)
            data_merge["rules"][0]["conclusions"][0]["merge"] = bad
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_merge)

            data_comp = copy.deepcopy(self.raw_data)
            for rule in data_comp["rules"]:
                if rule["id"] == "COMP01":
                    rule["predicate"] = bad
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_comp)

            data_bud_pred = copy.deepcopy(self.raw_data)
            for rule in data_bud_pred["rules"]:
                if rule["id"] == "BUD01":
                    rule["predicate"] = bad
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_bud_pred)

            data_bud_act = copy.deepcopy(self.raw_data)
            for rule in data_bud_act["rules"]:
                if rule["id"] == "BUD01":
                    rule["action"] = bad
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_bud_act)

        for bad_non_none in (["bad"], {"a": 1}, 42, True):
            data_src = copy.deepcopy(self.raw_data)
            data_src["rules"][0]["source"] = bad_non_none
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_src)

            data_status = copy.deepcopy(self.raw_data)
            data_status["status"] = bad_non_none
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_status)

            data_formula = copy.deepcopy(self.raw_data)
            data_formula["schema"]["psu_demo_formula"] = bad_non_none
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_formula)

            data_fact_spec = copy.deepcopy(self.raw_data)
            data_fact_spec["schema"]["facts"]["budget_vnd"] = bad_non_none
            with self.assertRaises(KnowledgeValidationError):
                validate_knowledge(data_fact_spec)

        data_extra_default = copy.deepcopy(self.raw_data)
        data_extra_default["schema"]["default_derived_facts"]["custom_tags"] = [1, {"nested": True}]
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge(data_extra_default)


    def test_bug002_reject_invalid_value_from_type_combinations_and_domains(self) -> None:
        bad_value_from_cases = [
            ("min_ram_gb", "max", "device_preference"),
            ("min_ram_gb", "max", "purposes"),
            ("min_ram_gb", "max", "upgrade_priority"),
            ("requires_dedicated_gpu", "or", "device_preference"),
            ("requires_dedicated_gpu", "or", "budget_vnd"),
            ("requires_dedicated_gpu", "or", "purposes"),
            ("recommended_device_types", "union", "budget_vnd"),
            ("recommended_device_types", "union", "upgrade_priority"),
            ("recommended_device_types", "union", "mobility"),
            ("recommended_device_types", "union", "purposes"),
        ]
        for dest_fact, merge_mode, src_fact in bad_value_from_cases:
            data = copy.deepcopy(self.raw_data)
            data["rules"].append(
                {
                    "id": "SPEC_BAD_VF",
                    "stage": "specification",
                    "priority": 50,
                    "conditions": [{"fact": "purposes", "operator": "contains", "value": "office"}],
                    "conclusions": [{"fact": dest_fact, "value_from": src_fact, "merge": merge_mode}],
                    "explanation": "Invalid value_from combination.",
                }
            )
            with self.assertRaises(KnowledgeValidationError, msg=f"{dest_fact}<-{src_fact} ({merge_mode})"):
                validate_knowledge(data)

        data_unguarded_auto = copy.deepcopy(self.raw_data)
        data_unguarded_auto["rules"].append(
            {
                "id": "TYPE_UNGUARDED",
                "stage": "device_selection",
                "priority": 60,
                "conditions": [{"fact": "mobility", "operator": "eq", "value": "low"}],
                "conclusions": [
                    {"fact": "recommended_device_types", "value_from": "device_preference", "merge": "union"}
                ],
                "explanation": "Copies device_preference without excluding auto.",
            }
        )
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge(data_unguarded_auto)

        data_bad_cond_val = copy.deepcopy(self.raw_data)
        data_bad_cond_val["rules"].append(
            {
                "id": "SPEC_BAD_COND",
                "stage": "specification",
                "priority": 50,
                "conditions": [{"fact": "mobility", "operator": "gt", "value": 2}],
                "conclusions": [{"fact": "min_ram_gb", "value": 16, "merge": "max"}],
                "explanation": "Numeric comparison on string fact.",
            }
        )
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge(data_bad_cond_val)

    def test_bug002_allow_valid_typed_value_from_combinations(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["rules"].extend(
            [
                {
                    "id": "SPEC_VALID_INT_VF",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "purposes", "operator": "contains", "value": "office"}],
                    "conclusions": [{"fact": "min_gpu_tier", "value_from": "min_cpu_tier", "merge": "max"}],
                    "explanation": "Valid int-to-int max value_from.",
                },
                {
                    "id": "SPEC_VALID_BOOL_VF",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "purposes", "operator": "contains", "value": "office"}],
                    "conclusions": [{"fact": "requires_dedicated_gpu", "value_from": "upgrade_priority", "merge": "or"}],
                    "explanation": "Valid bool-to-bool or value_from.",
                },
            ]
        )
        kb = validate_knowledge(data)
        self.assertEqual(len(kb.rules), 37)


    def test_bug003_reject_non_empty_default_device_types_and_schema_invariants(self) -> None:
        for bad_defaults in (["desktop"], ["laptop"], ["laptop", "desktop"], ["tablet"]):
            data = copy.deepcopy(self.raw_data)
            data["schema"]["default_derived_facts"]["recommended_device_types"] = bad_defaults
            with self.assertRaises(KnowledgeValidationError) as ctx:
                validate_knowledge(data)
            self.assertTrue(
                any("recommended_device_types" in err for err in ctx.exception.errors)
            )

        data_reserve = copy.deepcopy(self.raw_data)
        data_reserve["schema"]["default_derived_facts"]["reserve_peripheral_budget"] = True
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data_reserve)
        self.assertTrue(any("reserve_peripheral_budget" in err for err in ctx.exception.errors))

        data_pref = copy.deepcopy(self.raw_data)
        data_pref["schema"]["facts"]["device_preference"] = ["laptop", "desktop", "auto", "tablet"]
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data_pref)
        self.assertTrue(any("device_preference" in err for err in ctx.exception.errors))

        data_phase = copy.deepcopy(self.raw_data)
        data_phase["schema"]["phase_order"] = [
            "validate_input",
            "budget_preparation",
            "device_selection",
            "device_fallback",
            "specification",
            "candidate_search",
            "compatibility",
            "recommendation",
        ]
        with self.assertRaises(KnowledgeValidationError) as ctx:
            validate_knowledge(data_phase)
        self.assertTrue(any("phase_order" in err for err in ctx.exception.errors))


    def test_bug006_reject_input_and_derived_fact_name_collisions(self) -> None:
        collision_cases = [
            ("budget_vnd", 1),
            ("peripheral_budget_vnd", 0),
            ("has_peripherals", False),
            ("upgrade_priority", False),
            ("purposes", []),
        ]
        for fact_name, default_val in collision_cases:
            data = copy.deepcopy(self.raw_data)
            data["schema"]["default_derived_facts"][fact_name] = default_val
            with self.assertRaises(KnowledgeValidationError) as ctx:
                validate_knowledge(data)
            self.assertTrue(
                any("collides with input facts" in err and fact_name in err for err in ctx.exception.errors),
                f"Expected collision error for {fact_name}",
            )


    def test_bug007_reject_nonmonotonic_conditions_and_allow_monotonic_derived_conditions(self) -> None:
        nonmonotonic_conditions = [
            ("specification", {"fact": "min_ram_gb", "operator": "eq", "value": 8}),
            ("specification", {"fact": "min_ram_gb", "operator": "eq", "value": 0}),
            ("specification", {"fact": "min_ram_gb", "operator": "lt", "value": 16}),
            ("specification", {"fact": "min_ram_gb", "operator": "lte", "value": 16}),
            ("specification", {"fact": "min_ram_gb", "operator": "ne", "value": 32}),
            ("specification", {"fact": "recommended_device_types", "operator": "eq", "value": ["laptop"]}),
            ("specification", {"fact": "recommended_device_types", "operator": "eq", "value": []}),
            ("specification", {"fact": "recommended_device_types", "operator": "ne", "value": ["desktop"]}),
            ("specification", {"fact": "requires_dedicated_gpu", "operator": "eq", "value": False}),
            ("specification", {"fact": "requires_dedicated_gpu", "operator": "ne", "value": True}),
            ("device_fallback", {"fact": "min_ram_gb", "operator": "eq", "value": 0}),
        ]
        for stage, cond in nonmonotonic_conditions:
            data = copy.deepcopy(self.raw_data)
            data["rules"].append(
                {
                    "id": "RULE_NM",
                    "stage": stage,
                    "priority": 40,
                    "conditions": [cond],
                    "conclusions": [{"fact": "min_ssd_gb", "value": 512, "merge": "max"}],
                    "explanation": "Nonmonotonic derived condition.",
                }
            )
            with self.assertRaises(KnowledgeValidationError, msg=f"{stage}:{cond}") as ctx:
                validate_knowledge(data)
            self.assertTrue(any("nonmonotonic" in err for err in ctx.exception.errors))

        data_monotonic = copy.deepcopy(self.raw_data)
        data_monotonic["rules"].extend(
            [
                {
                    "id": "SPEC_MONO_INT",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "min_ram_gb", "operator": "gte", "value": 16}],
                    "conclusions": [{"fact": "min_ssd_gb", "value": 512, "merge": "max"}],
                    "explanation": "Monotonic numeric gte.",
                },
                {
                    "id": "SPEC_MONO_INT_GT",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "min_cpu_tier", "operator": "gt", "value": 2}],
                    "conclusions": [{"fact": "min_ram_gb", "value": 16, "merge": "max"}],
                    "explanation": "Monotonic numeric gt.",
                },
                {
                    "id": "SPEC_MONO_BOOL",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "requires_dedicated_gpu", "operator": "eq", "value": True}],
                    "conclusions": [{"fact": "min_ssd_gb", "value": 1000, "merge": "max"}],
                    "explanation": "Monotonic boolean eq true.",
                },
                {
                    "id": "SPEC_MONO_LIST",
                    "stage": "specification",
                    "priority": 40,
                    "conditions": [{"fact": "recommended_device_types", "operator": "contains", "value": "desktop"}],
                    "conclusions": [{"fact": "min_ssd_gb", "value": 512, "merge": "max"}],
                    "explanation": "Monotonic collection contains.",
                },
            ]
        )
        kb = validate_knowledge(data_monotonic)
        self.assertEqual(len(kb.rules), 39)


    def test_bug005_reject_missing_mandatory_type_and_spec_rules(self) -> None:
        mandatory_ids = (
            "TYPE01",
            "TYPE02",
            "TYPE03",
            "TYPE04",
            "TYPE05",
            "SPEC01",
            "SPEC02",
            "SPEC04",
            "SPEC05",
            "SPEC06",
            "SPEC07",
            "SPEC08",
            "SPEC09",
            "SPEC10",
        )
        for removed_id in mandatory_ids:
            data = copy.deepcopy(self.raw_data)
            data["rules"] = [r for r in data["rules"] if r["id"] != removed_id]
            with self.assertRaises(KnowledgeValidationError, msg=f"Removing {removed_id} must fail"):
                validate_knowledge(data)

        data_no_type = copy.deepcopy(self.raw_data)
        data_no_type["rules"] = [
            r for r in data_no_type["rules"] if r["stage"] not in {"device_selection", "device_fallback"}
        ]
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge(data_no_type)

        data_no_spec = copy.deepcopy(self.raw_data)
        data_no_spec["rules"] = [r for r in data_no_spec["rules"] if r["stage"] != "specification"]
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge(data_no_spec)

    def test_bug005_preserves_legitimate_rule_maintenance_and_custom_purposes(self) -> None:
        data = copy.deepcopy(self.raw_data)
        data["schema"]["facts"]["purposes"].append("ai_ml")
        data["rules"].append(
            {
                "id": "SPEC_AI_ML",
                "stage": "specification",
                "priority": 50,
                "conditions": [{"fact": "purposes", "operator": "contains", "value": "ai_ml"}],
                "conclusions": [
                    {"fact": "min_cpu_tier", "value": 3, "merge": "max"},
                    {"fact": "min_gpu_tier", "value": 3, "merge": "max"},
                    {"fact": "min_ram_gb", "value": 32, "merge": "max"},
                    {"fact": "min_ssd_gb", "value": 1000, "merge": "max"},
                    {"fact": "min_vram_gb", "value": 8, "merge": "max"},
                    {"fact": "requires_dedicated_gpu", "value": True, "merge": "or"},
                ],
                "explanation": "Custom AI/ML purpose rule.",
            }
        )
        for rule in data["rules"]:
            if rule["id"] == "TYPE05":
                rule["id"] = "RESERVE_CUSTOM"
        kb = validate_knowledge(data)
        self.assertIn("ai_ml", kb.schema.purposes)
        self.assertEqual(len(kb.rules), 36)

        data_unbacked_purpose = copy.deepcopy(self.raw_data)
        data_unbacked_purpose["schema"]["facts"]["purposes"].append("ai_ml")
        with self.assertRaises(KnowledgeValidationError):
            validate_knowledge(data_unbacked_purpose)


if __name__ == "__main__":
    unittest.main()
