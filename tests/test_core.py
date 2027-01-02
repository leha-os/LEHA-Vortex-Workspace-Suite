import hashlib
import os
import tempfile
import unittest

import vortex_core as vc


class TestVortexCore(unittest.TestCase):
    def test_windowtop_border_hides_when_lost_topmost(self) -> None:
        show, _z, lost = vc.evaluate_pin_border_state(
            is_visible=True,
            is_iconic=False,
            is_cloaked=False,
            on_current_desktop=True,
            is_topmost=False,
            layer_alpha=255,
            target_rect=(0, 28, 1200, 800),
            above_windows=[],
        )
        self.assertFalse(show)
        self.assertTrue(lost)

    def test_windowtop_border_hides_on_other_virtual_desktop(self) -> None:
        show, _z, lost = vc.evaluate_pin_border_state(
            is_visible=True,
            is_iconic=False,
            is_cloaked=False,
            on_current_desktop=False,
            is_topmost=True,
            layer_alpha=255,
            target_rect=(0, 28, 1200, 800),
            above_windows=[],
        )
        self.assertFalse(show)
        self.assertFalse(lost)

    def test_windowtop_border_anchors_below_higher_topmost_app(self) -> None:
        show, z_after, lost = vc.evaluate_pin_border_state(
            is_visible=True,
            is_iconic=False,
            is_cloaked=False,
            on_current_desktop=True,
            is_topmost=True,
            layer_alpha=255,
            target_rect=(0, 28, 1000, 800),
            above_windows=[(9001, (600, 28, 1400, 800), True)],
        )
        self.assertTrue(show)
        self.assertEqual(z_after, 9001)
        self.assertFalse(lost)

    def test_windowtop_border_hides_when_heavily_occluded_by_other_app(self) -> None:
        show, _z, lost = vc.evaluate_pin_border_state(
            is_visible=True,
            is_iconic=False,
            is_cloaked=False,
            on_current_desktop=True,
            is_topmost=True,
            layer_alpha=255,
            target_rect=(0, 28, 1200, 800),
            above_windows=[(7777, (0, 28, 1920, 1080), True)],
        )
        self.assertFalse(show)
        self.assertFalse(lost)

    def test_windowtop_border_hides_when_alpha_zero(self) -> None:
        show, _z, _lost = vc.evaluate_pin_border_state(
            is_visible=True,
            is_iconic=False,
            is_cloaked=False,
            on_current_desktop=True,
            is_topmost=True,
            layer_alpha=0,
            target_rect=(0, 28, 1200, 800),
            above_windows=[],
        )
        self.assertFalse(show)

    def test_semver_comparison(self) -> None:
        self.assertEqual(vc.parse_semver("v1.3.19"), (1, 3, 19))
        self.assertTrue(vc.is_newer_version("v1.3.19", "v1.3.20"))
        self.assertTrue(vc.is_newer_version("1.3.19", "v2.0.0"))
        self.assertFalse(vc.is_newer_version("v1.3.19", "v1.3.19"))
        self.assertFalse(vc.is_newer_version("v1.3.19", "v1.3.18"))

    def test_date_formatting_dmy(self) -> None:
        self.assertEqual(vc.format_release_date_dmy("2027-01-01T08:30:00Z"), "01/01/2027")
        self.assertEqual(vc.format_release_date_dmy("2026-12-31"), "31/12/2026")
        self.assertEqual(vc.format_release_date_dmy("01/01/2027"), "01/01/2027")

    def test_sha256_extraction_and_file_hash(self) -> None:
        fake_hash = hashlib.sha256(b"leha-vortex-test").hexdigest()
        sums = f"{fake_hash}  LEHA_Vortex_Workspace_Suite_v1.3.19_Setup.exe\n"
        self.assertEqual(vc.extract_sha256_for_filename(sums, "LEHA_Vortex_Workspace_Suite_v1.3.19_Setup.exe"), fake_hash)
        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(b"leha-vortex-test")
            tmp_path = tf.name
        try:
            self.assertEqual(vc.compute_sha256_file(tmp_path), fake_hash)
        finally:
            os.remove(tmp_path)

    def test_hotkeys_defaults_and_f9_f10_available(self) -> None:
        bindings = vc.normalized_slot_hotkeys({})
        self.assertEqual(vc.match_slot_hotkey(bindings, ord("1"), False, True, False, False), "1")
        self.assertEqual(vc.match_slot_hotkey(bindings, ord("6"), False, True, False, False), "6")
        self.assertEqual(vc.parse_hotkey("F9"), (0x78, False, False, False))
        self.assertEqual(vc.parse_hotkey("F10"), (0x79, False, False, False))
        self.assertIsNone(vc.parse_hotkey("A"))
        self.assertIsNone(vc.parse_hotkey("Win+1"))
        self.assertEqual(vc.slot_hotkey_label({}, "3"), "Alt+3")

    def test_sanitize_legacy_config_strips_removed_features(self) -> None:
        legacy = {
            "modules": {"desktop_bar": True, "quick_shell": True, "screenshot": True, "always_on_top": True, "snap_grid": True},
            "shell_use_wt": True,
            "screenshot_hotkey": "Alt+F6",
            "batch_enabled": True,
            "aot_show_border": True,
        }
        cleaned = vc.sanitize_legacy_config(legacy)
        self.assertEqual(cleaned["modules"], {"desktop_bar": True, "always_on_top": True, "snap_grid": True})
        self.assertNotIn("shell_use_wt", cleaned)
        self.assertNotIn("screenshot_hotkey", cleaned)
        self.assertNotIn("batch_enabled", cleaned)
        self.assertTrue(cleaned["aot_show_border"])

    def test_clamp_border_radius(self) -> None:
        self.assertEqual(vc.clamp_border_radius(10, 800, 600), 10)
        self.assertEqual(vc.clamp_border_radius(-5, 800, 600), 0)
        self.assertEqual(vc.clamp_border_radius(40, 800, 600), 24)
        self.assertEqual(vc.clamp_border_radius(20, 30, 30), 13)
        self.assertEqual(vc.clamp_border_radius("bad", 800, 600), 10)

    def test_point_in_rect(self) -> None:
        rect = (100, 50, 380, 320)
        self.assertTrue(vc.point_in_rect(100, 50, rect))
        self.assertTrue(vc.point_in_rect(250, 200, rect))
        self.assertFalse(vc.point_in_rect(99, 50, rect))
        self.assertFalse(vc.point_in_rect(380, 200, rect))
        self.assertFalse(vc.point_in_rect(200, 320, rect))


if __name__ == "__main__":
    unittest.main()
