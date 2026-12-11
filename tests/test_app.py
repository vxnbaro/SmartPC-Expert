from __future__ import annotations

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
        at.number_input(key="budget_vnd").set_value(15000000)
        at.multiselect(key="purposes").set_value(["programming"])
        at.selectbox(key="device_preference").set_value("auto")
        at.selectbox(key="mobility").set_value("high")
        at.button(key="submit_btn").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        subheaders = [s.value for s in at.subheader]
        self.assertIn("Đề xuất Laptop", subheaders)
        self.assertNotIn("Đề xuất PC để bàn", subheaders)
        self.assertTrue(any("DEMO-L03" in m.value for m in at.markdown))

    def test_valid_multi_purpose_auto_shows_both_devices_and_comparison(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.number_input(key="budget_vnd").set_value(26000000)
        at.multiselect(key="purposes").set_value(["programming", "video_3d"])
        at.selectbox(key="device_preference").set_value("auto")
        at.selectbox(key="mobility").set_value("medium")
        at.button(key="submit_btn").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        subheaders = [s.value for s in at.subheader]
        self.assertIn("Đề xuất Laptop", subheaders)
        self.assertIn("Đề xuất PC để bàn", subheaders)
        self.assertTrue(any("So sánh nhanh" in m.value for m in at.markdown))

    def test_invalid_zero_budget_and_empty_purposes_show_errors(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.number_input(key="budget_vnd").set_value(0)
        at.multiselect(key="purposes").set_value([])
        at.button(key="submit_btn").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertGreaterEqual(len(at.error), 2)
        subheaders = [s.value for s in at.subheader]
        self.assertNotIn("Đề xuất Laptop", subheaders)
        self.assertNotIn("Đề xuất PC để bàn", subheaders)

    def test_desktop_without_peripherals_requires_reserve_and_accepts_zero(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.number_input(key="budget_vnd").set_value(12000000)
        at.multiselect(key="purposes").set_value(["programming"])
        at.selectbox(key="device_preference").set_value("desktop")
        at.checkbox(key="has_peripherals").set_value(False).run(timeout=15)
        at.button(key="submit_btn").click().run(timeout=15)

        self.assertFalse(at.exception)
        self.assertGreaterEqual(len(at.error), 1)
        self.assertTrue(any("dự phòng ngoại vi" in e.value for e in at.error))

        at.number_input(key="peripheral_budget_vnd").set_value(0)
        at.button(key="submit_btn").click().run(timeout=15)
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        self.assertIn("Đề xuất PC để bàn", [s.value for s in at.subheader])

    def test_no_result_state_and_stale_result_prevention(self) -> None:
        at = AppTest.from_file(APP_PATH).run(timeout=15)
        at.number_input(key="budget_vnd").set_value(15000000)
        at.multiselect(key="purposes").set_value(["office"])
        at.button(key="submit_btn").click().run(timeout=15)
        self.assertIn("Đề xuất Laptop", [s.value for s in at.subheader])

        at.number_input(key="budget_vnd").set_value(4000000).run(timeout=15)
        self.assertNotIn("Đề xuất Laptop", [s.value for s in at.subheader])
        self.assertTrue(any("Thông số đầu vào đã thay đổi" in info.value for info in at.info))

        at.multiselect(key="purposes").set_value(["video_3d"])
        at.button(key="submit_btn").click().run(timeout=15)
        self.assertFalse(at.exception)
        self.assertTrue(any("BUD06" in w.value for w in at.warning))

    def test_malformed_json_shows_safe_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_file = Path(tmp) / "broken_kb.json"
            bad_file.write_text("{broken json", encoding="utf-8")
            os.environ["SMARTPC_KB_PATH"] = str(bad_file)
            at = AppTest.from_file(APP_PATH).run(timeout=15)
            self.assertFalse(at.exception)
            self.assertGreaterEqual(len(at.error), 1)
            self.assertTrue(any("Lỗi nạp" in e.value for e in at.error))


if __name__ == "__main__":
    unittest.main()
