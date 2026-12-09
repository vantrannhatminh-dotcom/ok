import time
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image
from overlay import NativeOverlay
from solver_core import (
    PROMPT,
    RESPONSE_SCHEMA,
    CombinedSolverApp,
    ask_model,
    build_fallback_providers,
    build_option_index_from_words,
    compute_crop_bounds,
    parse_api_keys,
    prepare_send_image,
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

    def test_503_cooldown_and_fallback(self):
        img = Image.new("RGB", (200, 200), "white")
        ok_resp = MagicMock()
        ok_resp.text = '{"answers": [{"cau": 1, "analysis": "ok", "letter": "A", "box": [100, 100, 120, 120]}]}'
        ok_resp.usage_metadata.total_token_count = 10

        client = MagicMock()
        client.models.generate_content.side_effect = [
            Exception("503 UNAVAILABLE: model overloaded"),
            ok_resp,
            ok_resp,
        ]
        cooldown = {}
        models = ("gemini-3.5-flash", "gemini-3.5-flash-lite")

        answers, err = ask_model(
            client,
            img,
            models=models,
            cooldown=cooldown,
            overload_cooldown_seconds=60,
            crop_margins=False,
        )
        self.assertIsNone(err)
        self.assertEqual(len(answers), 1)
        self.assertIn(("gemini", "key#1", "gemini-3.5-flash"), cooldown)
        self.assertGreater(cooldown[("gemini", "key#1", "gemini-3.5-flash")], time.time())

        # Second call must skip gemini-3.5-flash and go straight to lite
        answers2, err2 = ask_model(
            client,
            img,
            models=models,
            cooldown=cooldown,
            overload_cooldown_seconds=60,
            crop_margins=False,
        )
        self.assertIsNone(err2)
        self.assertEqual(len(answers2), 1)
        called_models = [
            c.kwargs["model"] for c in client.models.generate_content.call_args_list
        ]
        self.assertEqual(
            called_models,
            ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"],
        )

    def test_all_models_in_cooldown_skips_api(self):
        img = Image.new("RGB", (200, 200), "white")
        client = MagicMock()
        cooldown = {
            ("gemini", "key#1", "gemini-3.5-flash"): time.time() + 40,
            ("gemini", "key#1", "gemini-3.5-flash-lite"): time.time() + 35,
        }
        answers, err = ask_model(
            client,
            img,
            models=("gemini-3.5-flash", "gemini-3.5-flash-lite"),
            cooldown=cooldown,
            crop_margins=False,
        )
        self.assertIsNone(answers)
        self.assertIn("tất cả model/API đang tạm nghỉ", err)
        client.models.generate_content.assert_not_called()

    def test_multi_key_rotation_and_fallback_provider(self):
        self.assertEqual(parse_api_keys(" k1, k2 ; k1 \n k3 "), ["k1", "k2", "k3"])

        img = Image.new("RGB", (2400, 1400), "white")
        jpeg_bytes, top, bottom, orig_h = prepare_send_image(img, crop_margins=False, max_dim=1200)
        self.assertTrue(jpeg_bytes.startswith(b"\xff\xd8"))
        self.assertEqual((top, bottom, orig_h), (0, 1400, 1400))

        ok_resp = MagicMock()
        ok_resp.text = '{"answers": [{"cau": 2, "analysis": "ok", "letter": "B", "box": [100, 100, 120, 120]}]}'
        ok_resp.usage_metadata.total_token_count = 15

        c1 = MagicMock()
        c1.models.generate_content.side_effect = Exception("429 RESOURCE_EXHAUSTED")
        c2 = MagicMock()
        c2.models.generate_content.return_value = ok_resp

        cooldown = {}
        answers, err = ask_model(
            [("key#1", c1), ("key#2", c2)],
            img,
            models=("gemini-3.8-flash", "gemini-3.5-flash-lite"),
            cooldown=cooldown,
            crop_margins=False,
            max_parallel=1,
        )
        self.assertIsNone(err)
        self.assertEqual(answers[0]["letter"], "B")
        c2.models.generate_content.assert_called_once()
        self.assertEqual(
            c2.models.generate_content.call_args.kwargs["model"],
            "gemini-3.8-flash",
        )

        # Now test fallback to OpenRouter when Gemini fails with 503
        c2.models.generate_content.side_effect = Exception("503 UNAVAILABLE")
        providers = build_fallback_providers(openrouter_key="or-test-key", groq_key="")
        with patch("solver_core._call_openai_compatible") as mock_oai:
            mock_oai.return_value = (
                '{"answers": [{"cau": 3, "analysis": "or", "letter": "C", "box": [100, 100, 120, 120]}]}',
                42,
            )
            answers_fb, err_fb = ask_model(
                [("key#2", c2)],
                img,
                models=("gemini-3.8-flash",),
                cooldown={},
                crop_margins=False,
                fallback_providers=providers,
            )
        self.assertIsNone(err_fb)
        self.assertEqual(answers_fb[0]["letter"], "C")
        mock_oai.assert_called_once()

    def test_parallel_wave_fastest_wins(self):
        img = Image.new("RGB", (200, 200), "white")
        fast_resp = MagicMock()
        fast_resp.text = '{"answers": [{"cau": 1, "analysis": "fast", "letter": "D", "box": [100, 100, 120, 120]}]}'
        fast_resp.usage_metadata.total_token_count = 12

        def slow_call(**kwargs):
            time.sleep(0.35)
            raise Exception("503 UNAVAILABLE")

        c_slow = MagicMock()
        c_slow.models.generate_content.side_effect = slow_call
        c_fast = MagicMock()
        c_fast.models.generate_content.return_value = fast_resp

        t0 = time.time()
        answers, err = ask_model(
            [("key#1", c_slow), ("key#2", c_fast)],
            img,
            models=("gemini-3.8-flash", "gemini-3.6-flash"),
            cooldown={},
            crop_margins=False,
            max_parallel=2,
        )
        elapsed = time.time() - t0
        self.assertIsNone(err)
        self.assertEqual(answers[0]["letter"], "D")
        self.assertLess(elapsed, 0.25)

    def test_trigger_solve_ignores_overlapping_click_while_busy(self):
        app = CombinedSolverApp(
            api_key="dummy-key",
            enable_hotkeys=False,
            use_middle_click=False,
            debounce_seconds=0.0,
        )
        try:
            app.busy = True
            app.generation = 5
            app.last_trigger_time = time.time()
            with patch("solver_core.threading.Thread") as mock_thread:
                app.trigger_solve()
                mock_thread.assert_not_called()
                self.assertEqual(app.generation, 5)

            # After 2.5s, middle-click should cancel the stuck turn and start a new one
            app.last_trigger_time = time.time() - 3.0
            with patch("solver_core.threading.Timer"), \
                 patch("solver_core.threading.Thread") as mock_thread:
                app.trigger_solve()
                mock_thread.assert_called_once()
                self.assertEqual(app.generation, 6)

            app._watchdog_expired(6)
            self.assertFalse(app.busy)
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
            overlay.set_status_text("B", auto_hide_seconds=0.25)
            time.sleep(0.35)
            overlay.clear()
        finally:
            overlay.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
