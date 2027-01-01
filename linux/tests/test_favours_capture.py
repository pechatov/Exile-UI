import io
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

import favours_capture as capture


WINDOW = {
    "class": "gamescope",
    "title": "Path of Exile 2",
    "fullscreen": 2,
    "at": [0, 0],
    "size": [2752, 1152],
}


class FavoursCaptureTests(unittest.TestCase):
    def test_managed_renderer_never_repairs_keys(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        overlay = Mock(managed=True)
        overlay.update.side_effect = RuntimeError("stop")
        (folder / "1-4-modifiers.grab").touch()
        with patch.object(capture, "respond_modifiers") as respond:
            with self.assertRaisesRegex(RuntimeError, "stop"):
                capture.run_overlay(folder, overlay, "socket", Mock())
            respond.assert_not_called()
            overlay.restore_shift.assert_not_called()

    def test_slow_screenshot_cannot_block_modifier_requests_or_redraw(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        overlay = Mock(managed=False)
        shot = folder / "1-2-3-grid.grab"
        shot.touch()
        modifiers = folder / "1-4-modifiers.grab"
        released = threading.Event()
        started = threading.Event()

        def stalled_capture(*args):
            modifiers.touch()
            started.set()
            if not released.wait(2):
                raise AssertionError("modifier request blocked behind screenshot")

        def answer(request, display):
            self.assertTrue(started.wait(1))
            self.assertEqual(request, modifiers)
            self.assertIs(display, overlay.display)
            self.assertTrue((folder / "overlay").exists())
            request.unlink()
            shot.unlink()
            released.set()

        def stop_after_reply(*args):
            if released.is_set():
                raise RuntimeError("stop after redraw")

        overlay.update.side_effect = stop_after_reply
        with (patch.object(capture, "capture", side_effect=stalled_capture) as grab,
              patch.object(capture, "respond_modifiers", side_effect=answer),
              ThreadPoolExecutor(max_workers=1) as pool):
            with self.assertRaisesRegex(RuntimeError, "stop after redraw"):
                capture.run_overlay(folder, overlay, "socket", pool)
        grab.assert_called_once_with("socket", "grid")
        self.assertGreaterEqual(overlay.update.call_count, 2)
        overlay.close.assert_called_once()
        self.assertFalse(list(folder.iterdir()))

    def modifier_reply(self, mask, *, active=True, focused=True, expired=False, final_mask=None):
        x = SimpleNamespace(NONE=0, PointerRoot=1, LockMask=2, Mod2Mask=16)
        lib = SimpleNamespace(X=x, error=SimpleNamespace(XError=RuntimeError))
        display = Mock()
        game = display.get_input_focus.return_value.focus
        game.get_wm_name.return_value = "Path of Exile 2" if focused else "Exiled Exchange 2"
        game.get_wm_class.return_value = ("steam_app_2694490", "steam_app_2694490")
        pointer = display.screen.return_value.root.query_pointer
        pointer.return_value.mask = mask
        if final_mask is not None:
            pointer.side_effect = [SimpleNamespace(mask=m) for m in (mask, final_mask)]
        with (tempfile.TemporaryDirectory() as tmp,
              patch.dict(sys.modules, {"Xlib": lib}),
              patch.object(capture, "hyprctl", return_value=WINDOW if active else {}) as ctl):
            request = Path(tmp) / "1-42-modifiers.grab"
            if not expired:
                request.touch()
            capture.respond_modifiers(request, display)
            if mask & ~(x.LockMask | x.Mod2Mask):
                ctl.assert_not_called()
            return [p.suffix for p in Path(tmp).iterdir()]

    def test_idle_modifiers_allow_caps_and_num_lock(self):
        for mask in (0, 2, 16, 18):
            self.assertEqual(self.modifier_reply(mask), [".idle"])

    def test_held_modifier_or_mouse_button_prevents_release(self):
        for mask in (1, 4, 8, 64, 128, 256, 512, 1024, 4 | 8):
            with self.subTest(mask=mask):
                self.assertEqual(self.modifier_reply(mask | 16), [".busy"])

    def test_never_release_modifiers_in_other_windows_or_after_timeout(self):
        self.assertEqual(self.modifier_reply(0, active=False), [".busy"])
        self.assertEqual(self.modifier_reply(0, focused=False), [".busy"])
        self.assertEqual(self.modifier_reply(0, expired=True), [])

    def test_click_or_shift_during_focus_check_cancels_release(self):
        for mask in (1, 4, 256, 1024):
            self.assertEqual(self.modifier_reply(16, final_mask=16 | mask), [".busy"])

    def test_wine_does_not_start_wayland_capture(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(capture, "hyprctl") as ctl:
            self.assertIsNone(capture.host_socket())
            ctl.assert_not_called()

    def test_gamescope_uses_matching_host_socket(self):
        env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "HYPRLAND_INSTANCE_SIGNATURE": "b"}
        hosts = [{"instance": s, "wl_socket": f"wayland-{s}"} for s in "ab"]
        with (
            patch.dict(os.environ, env),
            patch.object(capture.shutil, "which", return_value="/usr/bin/grim"),
            patch.object(capture, "hyprctl", return_value=hosts),
        ):
            self.assertEqual(capture.host_socket(), "wayland-b")

    def test_only_active_fullscreen_game_is_captured(self):
        for change in [{"class": "other"}, {"title": "other"}, {"fullscreen": 0}, {"size": [1920, 1080]}]:
            with self.subTest(change=change):
                self.assertIsNone(capture.capture_area(WINDOW | change, "title"))

    def test_ahk_regions_match_worker(self):
        script = Path(capture.__file__).with_name("linux-favours.ahk").read_text()
        calls = re.findall(r'LinuxFavoursBitmap\("(\w+)", [^,]+, [^,]+, ([\d, ]+)\)', script)
        self.assertEqual(
            {name: tuple(map(int, coords.split(","))) for name, coords in calls},
            capture.REGIONS,
        )

    def test_native_pixels_at_fractional_scale_and_negative_origin(self):
        win = WINDOW | {"at": [-2752, -1152]}
        self.assertEqual(
            capture.capture_area(win, "grid"),
            ("-2076,-868 680x564", "1.25", (850, 705), (4, 1, 847, 704)),
        )
        self.assertEqual(capture.capture_area(win, "defer")[3], (0, 0, 1, 501))

    def test_inventory_shop_and_stash_rectangles(self):
        for bounds in [(2555, 0, 885, 1140), (0, 0, 885, 1140), (3424, 0, 16, 16),
                       (2875, 80, 240, 28), (250, 80, 310, 84), (0, 173, 830, 125),
                       (270, 160, 234, 30)]:
            region = "rect_" + "_".join(map(str, bounds))
            area, scale, size, (x1, y1, x2, y2) = capture.capture_area(WINDOW, region)
            self.assertEqual((x2-x1, y2-y1), bounds[2:])
            self.assertLessEqual(x2, size[0])
            self.assertLessEqual(y2, size[1])
            self.assertEqual(scale, "1.25")

    def test_capture_stays_inside_game(self):
        for region in ["rect_0_0_0_30", "rect_2_0_3440_1440", "rect_0_10_15_1440",
                       "rect_-1_0_30_40", "rect_0_0_1000_500_extra"]:
            self.assertIsNone(capture.capture_area(WINDOW, region))

    def test_hdr_title_colours_match_sdr_samples(self):
        data = io.BytesIO()
        image = Image.new("RGB", (790, 110), (23, 38, 23))
        image.putpixel((245, 24), (255, 255, 222))
        image.save(data, "PPM")
        with (
            patch.object(capture, "hyprctl", return_value=WINDOW),
            patch.object(subprocess, "check_output", side_effect=[
                data.getvalue(), b"GAMESCOPE_HDR_INPUT_GAIN = 1069361566\n",
            ]) as run,
        ):
            title = capture.capture("wayland-1", "title")
        self.assertEqual(run.call_args_list[0].kwargs["env"]["WAYLAND_DISPLAY"], "wayland-1")
        self.assertEqual(title.size, (788, 108))
        self.assertEqual(title.getpixel((245, 24)), (255, 255, 186))
        self.assertEqual(title.getpixel((0, 0)), (19, 32, 19))

    def test_expired_click_does_not_leave_a_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = Path(tmp) / "1-3-grid.grab"
            request.touch()

            def close_during_read(*args):
                request.unlink()
                return Image.new("RGB", (843, 703))

            with patch.object(capture, "capture", side_effect=close_during_read):
                capture.respond(request, "wayland-1")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_timeout_returns_empty_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = Path(tmp) / "1-1-title.grab"
            request.touch()
            with (
                patch.object(capture, "capture", side_effect=subprocess.TimeoutExpired("grim", 0.5)),
                self.assertLogs("favours_capture", level="WARNING"),
            ):
                capture.respond(request, "wayland-1")
            self.assertEqual(request.with_suffix(".bmp").read_bytes(), b"")
