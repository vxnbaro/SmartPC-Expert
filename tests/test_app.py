from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


class TestStreamlitApp(unittest.TestCase):
    def setUp(self) -> None:
        os.environ.pop("SMARTPC_KB_PATH", None)

    def tearDown(self) -> None:
        os.environ.pop("SMARTPC_KB_PATH", None)

    def test_initial_render_shows_disclaimer_and_no_stale_results(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        self.assertFalse(at.exception)
        self.assertTrue(any("synthetic_demo" in w.value for w in at.warning))
        self.assertEqual(len(at.error), 0)

    def test_valid_auto_high_mobility_recommends_laptops_only(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.text_input(key="budget_vnd").set_value("15000000")
        at.multiselect(key="purposes").set_value(["programming"])
        at.selectbox(key="device_preference").set_value("auto")
        at.selectbox(key="mobility").set_value("high")
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        subheaders = [s.value for s in at.subheader]
        self.assertIn("Đề xuất Laptop", subheaders)
        self.assertNotIn("Đề xuất PC để bàn", subheaders)
        self.assertTrue(any("DEMO-L03" in m.value for m in at.markdown))

    def test_valid_multi_purpose_auto_shows_both_devices_and_comparison(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.text_input(key="budget_vnd").set_value("26000000")
        at.multiselect(key="purposes").set_value(["programming", "video_3d"])
        at.selectbox(key="device_preference").set_value("auto")
        at.selectbox(key="mobility").set_value("medium")
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        subheaders = [s.value for s in at.subheader]
        self.assertIn("Đề xuất Laptop", subheaders)
        self.assertIn("Đề xuất PC để bàn", subheaders)
        self.assertTrue(any("So sánh nhanh" in m.value for m in at.markdown))

    def test_invalid_zero_budget_and_empty_purposes_show_errors(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.text_input(key="budget_vnd").set_value("0")
        at.multiselect(key="purposes").set_value([])
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertGreaterEqual(len(at.error), 2)
        subheaders = [s.value for s in at.subheader]
        self.assertNotIn("Đề xuất Laptop", subheaders)
        self.assertNotIn("Đề xuất PC để bàn", subheaders)

    def test_desktop_without_peripherals_requires_reserve_and_accepts_zero(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.text_input(key="budget_vnd").set_value("12000000")
        at.multiselect(key="purposes").set_value(["programming"])
        at.selectbox(key="device_preference").set_value("desktop")
        at.checkbox(key="has_peripherals").set_value(False).run(timeout=15)
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertGreaterEqual(len(at.error), 1)
        self.assertTrue(any("dự phòng ngoại vi" in e.value for e in at.error))

        at.text_input(key="peripheral_budget_vnd").set_value("0")
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        self.assertIn("Đề xuất PC để bàn", [s.value for s in at.subheader])

    def test_no_result_state_and_stale_result_prevention(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.text_input(key="budget_vnd").set_value("15000000")
        at.multiselect(key="purposes").set_value(["office"])
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertIn("Đề xuất Laptop", [s.value for s in at.subheader])

        at.text_input(key="budget_vnd").set_value("4000000").run(timeout=15)
        self.assertNotIn("Đề xuất Laptop", [s.value for s in at.subheader])
        self.assertTrue(any("Thông số đầu vào đã thay đổi" in info.value for info in at.info))

        at.multiselect(key="purposes").set_value(["video_3d"])
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertFalse(at.exception)
        self.assertTrue(any("BUD06" in w.value for w in at.warning))

    def test_bug008_to_011_strict_budget_and_reserve_validation_and_zero_stale_results(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.text_input(key="budget_vnd").set_value("12000000")
        at.multiselect(key="purposes").set_value(["office"])
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertIn("Đề xuất Laptop", [s.value for s in at.subheader])

        for bad_budget in ("15000000.7", "1e7", "", "9007199254740992"):
            at.text_input(key="budget_vnd").set_value(bad_budget).run(timeout=15)
            self.assertNotIn("Đề xuất Laptop", [s.value for s in at.subheader])
            self.assertNotIn("Đề xuất PC để bàn", [s.value for s in at.subheader])
            at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
            self.assertFalse(at.exception)
            self.assertGreaterEqual(len(at.error), 1, f"Expected error for budget={bad_budget!r}")
            self.assertNotIn("Đề xuất Laptop", [s.value for s in at.subheader])
            self.assertNotIn("Đề xuất PC để bàn", [s.value for s in at.subheader])

        at.text_input(key="budget_vnd").set_value("12000000")
        at.selectbox(key="device_preference").set_value("desktop")
        at.checkbox(key="has_peripherals").set_value(False).run(timeout=15)

        for bad_reserve in ("2e6", "2500000.5", "-500000", "9007199254740992"):
            at.text_input(key="peripheral_budget_vnd").set_value(bad_reserve)
            at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
            self.assertFalse(at.exception)
            self.assertGreaterEqual(len(at.error), 1, f"Expected error for reserve={bad_reserve!r}")
            self.assertNotIn("Đề xuất PC để bàn", [s.value for s in at.subheader])

        at.text_input(key="peripheral_budget_vnd").set_value("0")
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        self.assertIn("Đề xuất PC để bàn", [s.value for s in at.subheader])

    def test_malformed_json_shows_safe_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_file = Path(tmp) / "broken_kb.json"
            bad_file.write_text("{broken json", encoding="utf-8")
            os.environ["SMARTPC_KB_PATH"] = str(bad_file)
            at = AppTest.from_file(APP_PATH).run(timeout=15)
            self.assertFalse(at.exception)
            self.assertGreaterEqual(len(at.error), 1)
            self.assertTrue(any("Lỗi nạp" in e.value for e in at.error))

    def test_knowledge_change_and_corruption_invalidate_previous_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(APP_PATH).parent / "data" / "knowledge_base.json"
            path = Path(tmp) / "copy.json"
            path.write_bytes(source.read_bytes())
            os.environ["SMARTPC_KB_PATH"] = str(path)
            at = AppTest.from_file(APP_PATH).run(timeout=15)
            at.selectbox(key="device_preference").set_value("laptop")
            at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
            self.assertTrue(at.session_state["last_result"].ok)
            self.assertFalse(at.session_state["consultation_requested"])
            data = json.loads(source.read_text(encoding="utf-8"))
            data["demo_catalog"]["laptops"][0]["price_vnd"] = 8000000
            path.write_text(json.dumps(data), encoding="utf-8")
            at.run(timeout=15)
            self.assertFalse(at.exception)
            self.assertIsNone(at.session_state["last_result"])
            at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
            self.assertTrue(at.session_state["last_result"].ok)
            self.assertEqual(at.session_state["last_result"].device_results[0].items[0].total_price_vnd, 8000000)
            for payload in (b"\xff\xfe", b'{"bad":' + b"9" * 4400 + b"}"):
                path.write_bytes(payload)
                at.run(timeout=15)
                self.assertFalse(at.exception)
                self.assertTrue(at.error)
                self.assertIsNone(at.session_state["last_result"])
                path.write_bytes(source.read_bytes())
                at.run(timeout=15)
                self.assertIsNone(at.session_state["last_result"])
                at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
                self.assertTrue(at.session_state["last_result"].ok)


    def test_bug012_streamlit_config_disables_usage_telemetry(self) -> None:
        import tomllib

        config_path = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"
        self.assertTrue(config_path.is_file())
        parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))
        self.assertIs(parsed.get("browser", {}).get("gatherUsageStats"), False)


    def test_bug013_014_long_input_and_signed_zero_recover_without_stale_results(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertTrue(at.session_state["last_result"].ok)
        for raw in ("9" * 4400, "0" * 4400):
            at.text_input(key="budget_vnd").set_value(raw)
            at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
            self.assertFalse(at.exception)
            self.assertTrue(at.error)
            self.assertFalse(at.session_state["last_result"].ok)
            self.assertEqual(at.session_state["last_result"].device_results, ())
        at.text_input(key="budget_vnd").set_value("15000000")
        at.selectbox(key="device_preference").set_value("desktop")
        at.checkbox(key="has_peripherals").set_value(False).run(timeout=15)
        for raw in ("9" * 4400, "-00", "-000"):
            at.text_input(key="peripheral_budget_vnd").set_value(raw)
            at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
            self.assertFalse(at.exception)
            self.assertTrue(at.error)
            self.assertFalse(at.session_state["last_result"].ok)
            self.assertEqual(at.session_state["last_result"].device_results, ())
        at.text_input(key="peripheral_budget_vnd").set_value("0")
        at.button(key="FormSubmitter:consultation_submit-Tư vấn cấu hình").click().run(timeout=15)
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        self.assertTrue(at.session_state["last_result"].ok)
        self.assertEqual(at.session_state["last_result"].effective_peripheral_reserve_vnd, 0)


if __name__ == "__main__":
    unittest.main()
