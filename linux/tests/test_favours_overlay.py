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
        self.overlay = GamescopeOverlay()
        self.addCleanup(self.overlay.close)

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
        self.assertEqual(self.window.put_image.call_args.args[1:5], (2575, 787, 2, 2))
        count = self.window.put_image.call_count
        self.overlay.update(self.path)
        self.assertEqual(self.window.put_image.call_count, count)
        self.display.pending_events.side_effect = [1, 0]
        self.display.next_event.return_value = SimpleNamespace(
            type=sys.modules["Xlib"].X.UnmapNotify, window=SimpleNamespace(id=42)
        )
        self.overlay.route_windows()
        self.overlay.update(self.path)
        self.window.destroy.assert_called_once()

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
        for call in self.window.put_image.call_args_list:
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
