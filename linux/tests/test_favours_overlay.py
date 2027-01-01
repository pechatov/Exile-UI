import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from favours_overlay import COLOR_KEY, ORIGIN, SIZE, GamescopeOverlay, shaped_layer, transparent_layer


class LayerTests(unittest.TestCase):
    def test_transparent_pixels_cannot_tint_the_game(self):
        frame = Image.new("RGB", (3, 1), COLOR_KEY)
        frame.putpixel((1, 0), (128, 0, 129))
        frame.putpixel((2, 0), (0, 0, 0))
        layer = transparent_layer(frame)
        self.assertEqual(layer.getpixel((0, 0)), (0, 0, 0, 0))
        self.assertEqual(layer.getpixel((1, 0)), (128, 0, 129, 255))
        self.assertEqual(layer.getpixel((2, 0)), (0, 0, 0, 255))


class GamescopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.scan = self.path / "1-2.scan"
        self.view = self.scan.with_suffix(".view.bmp")
        self.scan.touch()
        # No live X server or Xlib package needed for the SDR test suite.
        xlib, ext = Mock(), Mock()
        self.enterContext(patch.dict(sys.modules, {"Xlib": xlib, "Xlib.ext": ext}))
        self.display = xlib.display.Display.return_value
        self.display.intern_atom.side_effect = lambda name: name
        self.display.display.info.max_request_length = 65535
        screen = self.display.screen.return_value
        screen.width_in_pixels, screen.height_in_pixels = 3440, 1440
        visual = SimpleNamespace(visual_id=1, visual_class=xlib.X.TrueColor)
        screen.allowed_depths = [SimpleNamespace(depth=32, visuals=[visual])]
        self.create = screen.root.create_window
        self.window = self.create.return_value
        self.buffer = self.window.create_pixmap.return_value
        self.overlay = GamescopeOverlay()
        self.addCleanup(self.overlay.close)

    def tool_window(self, style=0x08000088):
        self.x = sys.modules["Xlib"].X
        sys.modules["Xlib"].Xutil.InputHint = 1
        w = Mock(id=42)
        w.get_wm_hints.return_value = None
        w.get_attributes.return_value = SimpleNamespace(override_redirect=True, map_state=self.x.IsViewable)
        w.get_wm_class.return_value = ("", "steam_app_2694490")
        w.get_wm_name.return_value = "Exile UI.ahk"
        w.get_geometry.return_value = SimpleNamespace(x=1977, y=10, width=163, height=35)
        props = {"_NET_WM_PID": 123, "_WINE_HWND_EXSTYLE": style}
        w.get_full_property.side_effect = lambda key, _: SimpleNamespace(value=[props[key]]) if key in props else None
        w.change_property.side_effect = lambda key, _, bits, data: props.update({key: data[0]})
        self.display.screen.return_value.root.query_tree.return_value.children = [w]
        self.enterContext(patch.object(Path, "read_text", return_value="AutoHotkeyU64"))
        self.overlay.watch_windows()
        return w, props

    def route(self, *events):
        self.display.pending_events.side_effect = [1] * len(events) + [0]
        self.display.next_event.side_effect = events
        self.overlay.route_windows()

    def shift_window(self):
        game, _ = self.tool_window()
        game.get_attributes.return_value.override_redirect = False
        game.get_wm_name.return_value = "Path of Exile 2"
        self.x.KeyPressMask, self.x.KeyReleaseMask, self.x.FocusChangeMask = 1, 2, 4
        self.x.ShiftMask = 1
        self.display.keysym_to_keycode.side_effect = [50, 62]
        self.display.get_input_focus.return_value.focus = game
        self.display.query_keymap.return_value = [0] * 32
        game.query_pointer.return_value.mask = 0
        self.release = Mock()
        self.enterContext(patch.dict(sys.modules, {
            "Xlib.protocol.event": SimpleNamespace(KeyRelease=self.release)
        }))
        self.route()
        self.assertEqual(self.overlay.game, game)
        return game

    def test_restore_only_the_missing_shift_release(self):
        game = self.shift_window()
        self.route(SimpleNamespace(type=self.x.KeyPress, window=game, detail=50),
                   SimpleNamespace(type=self.x.KeyPress, window=game, detail=62),
                   SimpleNamespace(type=self.x.KeyRelease, window=game, detail=62),
                   SimpleNamespace(type=self.x.KeyPress, window=game, detail=37))
        self.display.pending_events.side_effect = [0]
        self.overlay.restore_shift(lambda: True)
        self.overlay.restore_shift(lambda: True)
        game.send_event.assert_called_once_with(self.release.return_value, event_mask=self.x.KeyReleaseMask)
        self.assertEqual(self.release.call_args.kwargs["detail"], 50)
        self.assertEqual(self.release.call_args.kwargs["window"], game)

    def test_held_shift_and_queued_release_do_not_generate_extra_keyups(self):
        game = self.shift_window()
        self.route(SimpleNamespace(type=self.x.KeyPress, window=game, detail=50))
        game.query_pointer.return_value.mask = 1
        self.overlay.restore_shift(lambda: self.fail("held Shift must not poll Hyprland"))
        game.query_pointer.return_value.mask = 0
        self.display.query_keymap.return_value[6] = 1 << 2
        self.overlay.restore_shift(lambda: True)
        self.display.query_keymap.return_value[6] = 0
        self.display.pending_events.side_effect = [1]
        self.overlay.restore_shift(lambda: True)
        self.route(SimpleNamespace(type=self.x.KeyRelease, window=game, detail=50))
        self.overlay.restore_shift(lambda: True)
        game.send_event.assert_not_called()

    def test_shift_does_not_follow_focus_or_window_changes(self):
        game = self.shift_window()
        press = SimpleNamespace(type=self.x.KeyPress, window=game, detail=62)
        self.route(press)
        self.overlay.restore_shift(lambda: False)
        self.route(press)
        self.display.get_input_focus.return_value.focus = Mock()
        self.overlay.restore_shift(lambda: True)
        self.display.get_input_focus.return_value.focus = game
        self.route(press)
        self.display.get_input_focus.side_effect = [SimpleNamespace(focus=game), SimpleNamespace(focus=Mock())]
        self.overlay.restore_shift(lambda: True)
        self.assertFalse(self.overlay.shift_down)
        for event in (self.x.FocusOut, self.x.UnmapNotify):
            self.route(press, SimpleNamespace(type=event, window=game))
            self.overlay.restore_shift(lambda: True)
        game.send_event.assert_not_called()

    def test_tracker_is_a_decoration_before_gamescope_can_focus_it(self):
        w, props = self.tool_window()
        self.route()
        self.assertEqual([(c.args[0], c.args[-1]) for c in w.change_property.call_args_list],
                         [("_WINE_HWND_EXSTYLE", [0x080800A8]), ("STEAM_GAME", [2694490])])
        w.change_attributes.assert_called_with(event_mask=self.x.PropertyChangeMask)
        changed = SimpleNamespace(type=self.x.PropertyNotify, window=w, atom="_WINE_HWND_EXSTYLE")
        self.route(changed)
        self.assertEqual(w.change_property.call_count, 2)
        props["_WINE_HWND_EXSTYLE"] = 0x08000088
        self.route(changed)
        self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x080800A8)
        self.assertEqual(w.change_property.call_count, 3)

    def test_offscreen_measurement_and_remap(self):
        w, props = self.tool_window()
        w.get_geometry.return_value.x = 10000
        self.route()
        w.change_property.assert_not_called()
        w.get_geometry.return_value.x = 1977
        self.route(SimpleNamespace(type=self.x.ConfigureNotify, window=w))
        self.route()
        self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x080800A8)
        props["_WINE_HWND_EXSTYLE"] = 0x08000088
        self.route(SimpleNamespace(type=self.x.UnmapNotify, window=w),
                   SimpleNamespace(type=self.x.MapNotify, window=w))
        self.route()
        self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x080800A8)

    def test_wine_menus_decline_x11_input_without_noactivate(self):
        for style in (0x88, 0x80088):
            with self.subTest(style=style):
                w, props = self.tool_window(style)
                w.get_wm_hints.return_value = SimpleNamespace(flags=103, input=0)
                self.route()
                self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x800A8)

    def test_activatable_tool_keeps_its_keyboard_input_until_it_declines_focus(self):
        w, props = self.tool_window(0x88)
        w.get_wm_hints.return_value = SimpleNamespace(flags=103, input=1)
        self.route()
        self.assertEqual(props["STEAM_GAME"], 2694490)
        self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x88)
        change = SimpleNamespace(type=self.x.PropertyNotify, window=w, atom=sys.modules["Xlib"].Xatom.WM_HINTS)
        w.get_wm_hints.return_value = SimpleNamespace(flags=102, input=0)
        self.route(change)
        self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x88)
        w.get_wm_hints.return_value = SimpleNamespace(flags=103, input=0)
        self.route(change)
        self.assertEqual(props["_WINE_HWND_EXSTYLE"], 0x800A8)

    def test_other_process_and_exchange_are_never_restyled(self):
        w, _ = self.tool_window()
        with patch.object(Path, "read_text", return_value="PathOfExile"):
            self.route()
        w.get_wm_class.return_value = ("", "exiled-exchange-2")
        self.route(SimpleNamespace(type=self.x.MapNotify, window=w))
        self.route()
        w.change_attributes.assert_not_called()
        w.change_property.assert_not_called()

    def test_inventory_frame_stays_on_click_through_layer(self):
        w, _ = self.tool_window(0x080800A8)
        w.get_wm_name.return_value = "linux-inventory.ahk"
        with patch("favours_overlay.shaped_layer") as render:
            self.route()
            self.route(SimpleNamespace(type=self.x.PropertyNotify, window=w, atom="_WINE_HWND_EXSTYLE"))
            render.assert_called_once()
        self.assertIn(w.id, self.overlay.layers)
        w.delete_property.assert_called_once_with("STEAM_GAME")
        w.change_property.assert_not_called()

    def publish(self):
        tmp = self.path / "next.bmp"
        Image.new("RGB", SIZE, COLOR_KEY).save(tmp)
        tmp.replace(self.view)
        self.overlay.update(self.path)

    def test_inventory_shape_preserves_black_borders_and_clears_holes(self):
        source = Mock()
        source.get_image.return_value.data = bytes.fromhex("00000000 01020300 11223300")
        source.shape_get_rectangles.return_value.rectangles = [
            SimpleNamespace(x=0, y=0, width=1, height=1),
            SimpleNamespace(x=2, y=0, width=62, height=1),
        ]
        layer = shaped_layer(source, (3, 1))
        self.assertEqual(layer.getpixel((0, 0)), (0, 0, 0, 255))
        self.assertEqual(layer.getpixel((1, 0)), (0, 0, 0, 0))
        self.assertEqual(layer.getpixel((2, 0)), (51, 34, 17, 255))

    def test_inventory_restored_after_favours_and_removed_on_unmap(self):
        self.display.screen.return_value.root.query_tree.return_value.children = []
        self.overlay.watch_windows()
        self.overlay.layers[42] = ((2575, 787), Image.new("RGBA", (2, 2)))
        self.publish()
        self.scan.unlink()
        self.overlay.update(self.path)
        self.assertEqual(self.buffer.put_image.call_args.args[1:5], (2575, 787, 2, 2))
        count = self.buffer.put_image.call_count
        self.overlay.update(self.path)
        self.assertEqual(self.buffer.put_image.call_count, count)
        self.display.pending_events.side_effect = [1, 0]
        self.display.next_event.return_value = SimpleNamespace(
            type=sys.modules["Xlib"].X.UnmapNotify, window=SimpleNamespace(id=42)
        )
        self.overlay.route_windows()
        self.overlay.update(self.path)
        self.window.destroy.assert_called_once()
        self.buffer.free.assert_called_once()

    def panel_folder(self):
        folder = self.path / "favours/wayland"
        folder.mkdir(parents=True)
        (self.path / "inventory").mkdir()
        self.display.screen.return_value.root.query_tree.return_value.children = []
        self.overlay.watch_windows(folder)
        return folder

    @patch("favours_overlay.BagButtons")
    def test_native_bag_replaces_frames_without_restarting_buttons_or_mapping_windows(self, buttons):
        folder = self.panel_folder()
        panel = folder / "inventory.panel"
        header = "123-456 2575 787 843 351"
        panel.write_text(header)
        self.overlay.update(folder.parent)
        buttons.assert_called_once_with("123-456", folder / "bag-123-456", (2575, 787, 3418, 1138))
        for i, name in enumerate(("123-40_1.bmp", "123-40_remove2.bmp"), start=1):
            image = Image.new("RGB", (843, 351), COLOR_KEY)
            image.putpixel((2, 3), (i, 10, 20))
            image.save(self.path / "inventory" / name)
            panel.write_text(f"{header} {name}")
            self.overlay.update(folder.parent)
            origin, layer = self.overlay.layers["inventory", "frame"]
            self.assertEqual(origin, (2575, 787))
            self.assertEqual(layer.getpixel((2, 3)), (i, 10, 20, 255))
            self.assertEqual(layer.getpixel((0, 0)), (0, 0, 0, 0))
            panel.touch()
            self.overlay.update(folder.parent)
            self.assertEqual(self.window.copy_area.call_count, i + 1)
        self.create.assert_called_once()
        self.window.map.assert_called_once()
        self.window.set_input_focus.assert_not_called()
        self.window.clear_area.assert_not_called()
        self.window.put_image.assert_not_called()
        buttons.return_value.start.assert_called_once()
        buttons.return_value.close.assert_not_called()
        os.utime(panel, (1, 1))
        self.overlay.update(folder.parent)
        buttons.return_value.close.assert_called_once()
        self.window.destroy.assert_called_once()
        self.assertFalse(self.overlay.layers)

    def test_shop_tab_clear_and_close(self):
        folder = self.panel_folder()
        panel = folder / "shop.panel"
        header = "123-456 22 215 840 840"
        Image.new("RGB", (840, 840), COLOR_KEY).save(self.path / "inventory/123-40_1.bmp")
        panel.write_text(header + " 123-40_1.bmp")
        self.overlay.update(folder.parent)
        self.assertIn(("shop", "frame"), self.overlay.layers)
        panel.write_text(header)
        self.overlay.update(folder.parent)
        self.assertEqual(list(self.overlay.layers), [("shop", "badge")])
        self.window.destroy.assert_not_called()
        panel.unlink()
        self.overlay.update(folder.parent)
        self.window.destroy.assert_called_once()
        self.assertFalse(self.overlay.layers)

    def test_invalid_native_panel_never_arms_buttons(self):
        folder = self.panel_folder()
        with patch("favours_overlay.BagButtons") as buttons:
            for data in ("123-456 0 0 3441 5", "123-456 2 3 0 4", "123-456 2 3 10 10 ../1-2_3.bmp"):
                (folder / "inventory.panel").write_text(data)
                self.overlay.update(folder.parent)
            self.create.assert_not_called()
            buttons.assert_not_called()

    def test_backpack_buttons_follow_badge_not_replaced_item_frames(self):
        self.display.screen.return_value.root.query_tree.return_value.children = []
        self.overlay.watch_windows(self.path)
        buttons = self.overlay.buttons = Mock(badge=42)
        for xid in (43, 42):
            self.display.pending_events.side_effect = [1, 0]
            self.display.next_event.return_value = SimpleNamespace(
                type=sys.modules["Xlib"].X.UnmapNotify, window=SimpleNamespace(id=xid)
            )
            self.overlay.route_windows()
            if xid == 43:
                buttons.close.assert_not_called()
        buttons.close.assert_called_once()
        self.assertIsNone(self.overlay.buttons)

    def test_overlay_is_click_through_and_covers_complete_frame(self):
        self.publish()
        self.assertEqual(self.window.change_property.call_args.args[0], "GAMESCOPE_EXTERNAL_OVERLAY")
        self.assertEqual(self.window.shape_rectangles.call_args.args[-1], [])
        self.window.map.assert_called_once()
        x, y = ORIGIN
        self.window.copy_area.assert_called_once_with(self.overlay.gc, self.buffer, 0, 0, 3440, 1440, 0, 0)
        for call in self.buffer.put_image.call_args_list:
            _, left, top, width, height, _, depth, _, data = call.args
            self.assertEqual((left, top, width, depth), (x, y, SIZE[0], 32))
            self.assertLessEqual(len(data) + 24, 65535 * 4)
            y += height
        self.assertEqual(y, ORIGIN[1] + SIZE[1])

    def test_repaint_only_on_change_and_destroy_before_rescan(self):
        self.overlay.update(self.path)
        self.create.assert_not_called()
        self.publish()
        self.overlay.update(self.path)
        self.display.flush.assert_called_once()
        self.publish()
        self.assertEqual(self.display.flush.call_count, 2)
        self.create.assert_called_once()
        self.scan.unlink()
        new_scan = self.path / "1-3.scan"
        new_scan.touch()
        self.overlay.update(self.path)
        opacity = self.window.change_property.call_args.args
        self.assertEqual((opacity[0], opacity[-1]), ("_NET_WM_WINDOW_OPACITY", [0]))
        self.window.destroy.assert_called_once()
        self.view.rename(new_scan.with_suffix(".view.bmp"))
        self.overlay.update(self.path)
        self.assertEqual(self.create.call_count, 2)
        new_scan.unlink()
        self.overlay.update(self.path)
        self.assertEqual(self.window.destroy.call_count, 2)

    def test_close_during_conversion_cannot_reopen_the_panel(self):
        def close(frame):
            self.scan.unlink()
            return frame

        with patch("favours_overlay.transparent_layer", side_effect=close):
            self.publish()
        self.create.assert_not_called()
