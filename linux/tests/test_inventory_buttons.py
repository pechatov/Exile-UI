import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from inventory_buttons import BagButtons


class ButtonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.bag = BagButtons.parse("Exile UI: Bag 11-254 2575 787 843 351", 90, self.folder)
        self.x = Mock()
        self.enterContext(patch.dict(sys.modules, {"Xlib": self.x}))
        self.connection = self.x.display.Display.return_value

    def press(self, button, x, y):
        event = SimpleNamespace(detail=button, root_x=x, root_y=y, time=123)
        self.bag.handle(self.connection, event)
        self.connection.flush.assert_called()

    def test_only_well_formed_badge_for_this_session(self):
        self.assertEqual(self.bag.ready, self.folder / "bag-11-254")
        for title in ("linux-inventory.ahk", "Exile UI: Bag ../file 2 3 4 5",
                      "Exile UI: Bag 1-2 3000 90 500 500", "Exile UI: Bag 1-2 20 30 0 8"):
            self.assertIsNone(BagButtons.parse(title, 90, self.folder))

    def test_only_inside_presses_go_to_evaluator(self):
        for button, x, y in [(8, 2575, 787), (9, 3417, 1137), (8, 3000, 935)]:
            self.press(button, x, y)
            self.connection.allow_events.assert_called_with(self.x.X.AsyncPointer, 123)
            self.assertEqual(self.bag.press.read_text(), f"{button} {x} {y}")
            self.bag.press.unlink()

    def test_replay_to_game_outside_grid_and_during_close(self):
        for x, y in [(2574, 787), (3000, 786), (3418, 1040), (3000, 1138), (3439, 1439)]:
            self.press(9, x, y)
            self.connection.allow_events.assert_called_with(self.x.X.ReplayPointer, 123)
        self.bag.stop.set()
        self.press(8, 3000, 935)
        self.connection.allow_events.assert_called_with(self.x.X.ReplayPointer, 123)
        self.assertFalse(self.bag.press.exists())

    def test_skip_other_window(self):
        self.connection.get_input_focus.return_value.focus.get_wm_name.return_value = "Exiled Exchange 2"
        self.bag.run()
        self.connection.get_input_focus.return_value.focus.grab_button.assert_not_called()
        self.connection.close.assert_called_once()
        self.assertFalse(self.bag.ready.exists())

    def test_conflicting_grab_releases_both_and_leaves_wine_in_charge(self):
        game = self.connection.get_input_focus.return_value.focus
        game.get_wm_name.return_value = "Path of Exile 2"
        game.get_wm_class.return_value = ("steam_app_2694490", "steam_app_2694490")
        with self.assertLogs("inventory_buttons", level="WARNING"):
            self.bag.run()
        self.assertEqual([c.args[0] for c in game.grab_button.call_args_list], [8, 9])
        self.connection.close.assert_called_once()
        self.assertFalse(self.bag.ready.exists())
