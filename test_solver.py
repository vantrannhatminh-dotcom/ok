import time
import unittest
from unittest.mock import patch

from overlay import NativeOverlay
from solver_core import (
    PROMPT,
    RESPONSE_SCHEMA,
    CombinedSolverApp,
    build_option_index_from_words,
    compute_crop_bounds,
    resolve_dot_position,
)


def make_word(text, x, y, w=30, h=18):
    return {"text": text, "x": float(x), "y": float(y), "w": float(w), "h": float(h)}


class TestOcrLayoutParser(unittest.TestCase):
    def test_one_column_vertical_options(self):
        words = [
            make_word("Câu", 100, 100),
            make_word("1:", 140, 100),
            make_word("Chủ", 180, 100),
            make_word("nghĩa", 220, 100),
            make_word("A.", 110, 140, w=20),
            make_word("Duy", 140, 140),
            make_word("vật", 180, 140),
            make_word("B.", 110, 175, w=20),
            make_word("Duy", 140, 175),
            make_word("tâm", 180, 175),
            make_word("C.", 110, 210, w=20),
            make_word("Nhị", 140, 210),
            make_word("nguyên", 180, 210),
            make_word("D.", 110, 245, w=20),
            make_word("Bất", 140, 245),
            make_word("khả", 180, 245),
        ]
        index = build_option_index_from_words(words, 1920)
        self.assertEqual(set(index.keys()), {(1, "A"), (1, "B"), (1, "C"), (1, "D")})
        self.assertEqual(index[(1, "B")]["y"], 175.0)

    def test_one_column_two_by_two_options_and_inline_guard(self):
        words = [
            make_word("Câu", 100, 100),
            make_word("2:", 140, 100),
            make_word("Chọn", 180, 100),
            make_word("A.", 225, 100, w=18),  # Inline mention (small gap from Chọn)
            make_word("đúng", 250, 100),
            make_word("A.", 110, 150, w=20),
            make_word("Phương", 140, 150),
            make_word("án", 210, 150),
            make_word("B.", 520, 150, w=20),  # 2nd option column on same row
            make_word("Phương", 550, 150),
            make_word("C.", 110, 190, w=20),
            make_word("Phương", 140, 190),
            make_word("D.", 520, 190, w=20),
            make_word("Phương", 550, 190),
        ]
        index = build_option_index_from_words(words, 1920)
        self.assertEqual(index[(2, "A")]["y"], 150.0)
        self.assertEqual(index[(2, "B")]["x"], 520.0)
        self.assertEqual(index[(2, "C")]["y"], 190.0)
        self.assertEqual(index[(2, "D")]["x"], 520.0)

    def test_azota_circular_bare_options_and_prose_guard(self):
        words = [
            make_word("Câu", 100, 25),
            make_word("3:", 140, 25),
            make_word("Vitamin", 180, 25, w=55),
            make_word("A", 240, 25, w=12),  # Normal prose spacing (5px) -> must NOT match
            make_word("giúp", 257, 25, w=35),
            # Circular bare A/B on same row, C/D on next row (gap >= 14px after circle)
            make_word("A", 110, 80, w=14), make_word("Sáng", 140, 80),
            make_word("B", 520, 80, w=14), make_word("Tối", 550, 80),
            make_word("C", 110, 120, w=14), make_word("Mắt", 140, 120),
            make_word("D", 520, 120, w=14), make_word("Da", 550, 120),
        ]
        index = build_option_index_from_words(words, 1920)
        self.assertEqual(set(index.keys()), {(3, "A"), (3, "B"), (3, "C"), (3, "D")})
        self.assertEqual(index[(3, "A")]["y"], 80.0)
        self.assertEqual(index[(3, "B")]["x"], 520.0)
        self.assertEqual(index[(3, "C")]["y"], 120.0)
        self.assertEqual(index[(3, "D")]["x"], 520.0)

    def test_two_column_questions_with_sidebar(self):
        words = [
            make_word("Câu", 80, 100), make_word("1:", 120, 100), make_word("Nội", 160, 100),
            make_word("dung", 200, 100), make_word("câu", 250, 100), make_word("một", 290, 100),
            make_word("A.", 90, 140), make_word("L1", 125, 140),
            make_word("B.", 90, 175), make_word("L2", 125, 175),
            make_word("C.", 90, 210), make_word("L3", 125, 210),
            make_word("D.", 90, 245), make_word("L4", 125, 245),
            make_word("Câu", 820, 100), make_word("2:", 860, 100), make_word("Nội", 900, 100),
            make_word("dung", 940, 100), make_word("câu", 990, 100), make_word("hai", 1030, 100),
            make_word("A.", 830, 140), make_word("R1", 865, 140),
            make_word("B.", 830, 175), make_word("R2", 865, 175),
            make_word("C.", 830, 210), make_word("R3", 865, 210),
            make_word("D.", 830, 245), make_word("R4", 865, 245),
            make_word("1", 1600, 120), make_word("2", 1640, 120),
            make_word("3", 1680, 120), make_word("4", 1720, 120),
        ]
        index = build_option_index_from_words(words, 1920)
        self.assertEqual(index[(1, "B")]["x"], 90.0)
        self.assertEqual(index[(2, "B")]["x"], 830.0)
        self.assertEqual(index[(1, "D")]["x"], 90.0)
        self.assertEqual(index[(2, "D")]["x"], 830.0)

    def test_split_punct_and_no_space_option(self):
        words = [
            make_word("12.", 100, 100), make_word("Hỏi", 140, 100),
            make_word("A", 110, 140, w=12), make_word(".", 124, 140, w=6), make_word("Một", 140, 140),
            make_word("B.Hai", 110, 180, w=50),
        ]
        index = build_option_index_from_words(words, 1920)
        self.assertIn((12, "A"), index)
        self.assertIn((12, "B"), index)

    def test_resolve_dot_position_sanity_fallback(self):
        index = {(5, "C"): make_word("C.", 100, 100, 20, 18)}
        ans_ok = {"cau": 5, "letter": "C", "box": [100, 50, 120, 70]}
        res = resolve_dot_position(ans_ok, index, 1920, 1080)
        self.assertEqual(res[5], "OCR")

        ans_drift = {"cau": 5, "letter": "C", "box": [700, 50, 720, 70]}
        res2 = resolve_dot_position(ans_drift, index, 1920, 1080)
        self.assertEqual(res2[5], "AI*")

    def test_gentle_crop_bounds_and_schema(self):
        top, bottom = compute_crop_bounds(1080, crop_margins=True)
        self.assertLessEqual(top, 24)
        self.assertEqual(bottom, 1040)
        self.assertIn("analysis", PROMPT)
        self.assertIn("BỎ QUA HOÀN TOÀN", PROMPT)
        props = RESPONSE_SCHEMA.properties["answers"].items.properties
        self.assertEqual(list(props.keys()), ["cau", "analysis", "letter", "box"])

    def test_disable_hotkeys_mode(self):
        app = CombinedSolverApp(
            api_key="dummy-key",
            enable_hotkeys=False,
            use_middle_click=False,
        )
        try:
            with patch("solver_core.keyboard.add_hotkey") as mock_hotkey, \
                 patch("solver_core.time.sleep", side_effect=KeyboardInterrupt):
                app.run()
                mock_hotkey.assert_not_called()
        finally:
            app.overlay.stop()


class TestWin32Overlay(unittest.TestCase):
    def test_overlay_lifecycle_pooling_and_topmost_timer(self):
        overlay = NativeOverlay(dot_color=(212, 212, 212), dot_size=5, status_size=5)
        try:
            overlay.set_status("busy")
            overlay.mark([(200, 200, 18), (200, 400, 18)], auto_hide_seconds=1.5)
            time.sleep(0.05)
            overlay.hide_temporarily(wait=True)
            overlay.restore_visibility()
            # Let the 800ms periodic TOPMOST timer fire at least once
            time.sleep(0.95)
            overlay.mark([(300, 300, 18)], auto_hide_seconds=0.25)
            time.sleep(0.35)
            overlay.clear()
        finally:
            overlay.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
