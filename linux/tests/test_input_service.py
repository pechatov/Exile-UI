"""Protocol tests. No X server, Wine or active user session is needed."""
from dataclasses import replace
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from input_service import DesktopEvents, Service, State, price_message, publish


SESSION = "ab" * 16
PANEL = "inventory 1-2 0 7 100 200 600 250 12 5"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("input_service.now", return_value=500))
        self.enterContext(patch("input_service.report"))
        s = self.service = Service.__new__(Service)
        s.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        s.session, s.actions, s.hdr = SESSION, {"inspect", "recover", "price"}, True
        s.display, s.window = Mock(), Mock(id=7)
        s.display.get_input_focus.return_value.focus = s.window
        s.display.pending_events.return_value = 0
        self.pointer = s.window.query_pointer.return_value = SimpleNamespace(win_x=101, win_y=201, mask=0)
        s.X = SimpleNamespace(LockMask=2, Mod2Mask=16)
        s.blocked = {37, 64}
        s.display.query_keymap.return_value = bytearray(32)
        s.focused = Mock(return_value=True)
        s.state = s.pending = s.last_stamp = s.alt = s.stale = None
        s.serial = s.generation = s.last_state = 0
        publish(s.folder / "state", "11 42 5 0\n" + PANEL)
        s.refresh()
        self.target = s.target((101, 201))

    def pair(self):
        return tuple(self.enterContext(sock) for sock in socket.socketpair())

    def test_fast_host_focus_roundtrip_and_disconnect(self):
        desktop = DesktopEvents.__new__(DesktopEvents)
        desktop.connection, peer = self.pair()
        desktop.connection.setblocking(False)
        desktop.prefix = b""
        peer.sendall(b"windowtitle>>private\nactivewin")
        self.assertFalse(desktop.changed())
        peer.sendall(b"dowv2>>1234\nactivewindow>>app,private")
        self.assertTrue(desktop.changed())
        self.assertNotIn(b"private", desktop.prefix)
        peer.sendall(b" title\n")
        self.assertFalse(desktop.changed())
        peer.close()
        self.assertTrue(desktop.changed())

    def test_move_away_and_back_during_alt_does_not_rearm(self):
        s = self.service
        s.X = SimpleNamespace(Button1Mask=256, Button2Mask=512, Button3Mask=1024)
        for x, mask in ((161, 8), (101, 256)):
            s.alt = (64, self.target, 450)
            self.pointer.win_x, self.pointer.mask = x, mask
            s.check_alt()
            self.pointer.win_x, self.pointer.mask = 101, 8
            s.check_alt()
            self.assertIsNone(s.alt)

    def test_price_allowlist_deadline_uid_and_replay(self):
        for msg, valid in [
            (SESSION + " 300 price_alt\n", True), (SESSION + " 500 price_both\n", True),
            (SESSION + " 499 price_shift\n", True), (SESSION + " 501 price\n", False),
            (SESSION + " 249 price\n", False), (SESSION + " 350 key c\n", False),
            (SESSION + " 350 price\nmore\n", False), (SESSION + " 350 click\n", False),
            ("b" * 32 + " 350 price\n", False), ("a" * 150, False),
        ]:
            server, client = self.pair()
            client.sendall(msg.encode())
            self.assertEqual(bool(price_message(server, SESSION, 250)), valid)
        server, client = self.pair()
        client.sendall(f"{SESSION} 300 price\n".encode())
        self.assertIsNone(price_message(server, SESSION, 300))
        with patch("input_service.os.getuid", return_value=-1):
            self.assertIsNone(price_message(server, SESSION, 0))

    def test_bad_panel_or_missing_sample_disarms_buttons(self):
        s = self.service
        for line in ("bad", PANEL + "\n" + PANEL, PANEL.replace("1-2", "../"),
                     PANEL.replace("100", "3400"), PANEL.replace("12 5", "0 5")):
            with self.assertRaises(ValueError):
                State.parse("11 42 5 0\n" + line)
        s.start("alt", self.target, 850)
        s.process()
        self.assertTrue((s.folder / "offer").exists())
        self.clock.return_value = 751
        s.refresh()
        self.assertIsNone(s.state)
        self.assertIsNone(s.pending)
        self.assertFalse((s.folder / "offer").exists())

    def test_focus_tab_cell_and_reopened_panel(self):
        s = self.service
        initial = s.state
        grid, = initial.grids
        self.assertTrue(self.target.matches(7, 0, initial, (149, 249)))
        self.assertFalse(self.target.matches(7, 0, initial, (150, 249)))
        self.assertFalse(self.target.matches(8, 0, initial, (101, 201)))
        self.assertFalse(self.target.matches(7, 1, initial, (101, 201)))
        for change in (dict(hwnd=43), dict(epoch=6), dict(grids=()),
                       *(dict(grids=(replace(grid, **kw),)) for kw in
                         (dict(token="1-3"), dict(tab=1), dict(revision=8)))):
            self.assertFalse(self.target.matches(7, 0, replace(initial, **change), (101, 201)))
        free = s.target((10, 10))
        self.assertFalse(free.matches(7, 0, initial, (27, 10)))

    def test_replacing_wine_sample_keeps_buttons_until_expiry(self):
        s = self.service
        state = s.folder / "state"
        partial = state.with_suffix(".part")
        state.rename(partial)
        s.refresh()
        self.assertEqual(s.generation, 0)
        self.assertIsNotNone(s.state)
        self.clock.return_value += 251
        s.refresh()
        self.assertIsNone(s.state)
        self.assertEqual(s.generation, 1)
        publish(state, "300 42 5 0\n" + PANEL)
        s.refresh()
        partial.unlink()
        state.unlink()
        s.refresh()
        self.assertIsNone(s.state)
        self.assertEqual(s.generation, 2)

    def test_pending_invalidation_and_late_approval(self):
        s = self.service
        s.start("alt", self.target, 800)
        s.start("inspect", self.target, 800)
        s.process()
        self.assertEqual(s.pending.action, "alt")
        offer = (s.folder / "offer").read_text().split()
        self.assertEqual(offer[:8], [SESSION, "1", "alt", "11", "42", "5", "7", "0"])
        self.assertEqual(offer[10:16], ["inventory", "1-2", "0", "7", "0", "0"])
        publish(s.folder / "check", "1")
        s.display.pending_events.return_value = 1
        s.process()
        self.assertIsNone(s.pending)
        self.assertFalse((s.folder / "ok").exists())

    def test_lost_focus_or_closed_client_never_retries(self):
        s = self.service
        for failure in ("desktop", "x11", "closed", "moved"):
            server, client = self.pair()
            s.start("price_alt", self.target, 1500, client=server)
            s.pending.approved = s.pending.offered = True
            publish(s.folder / "result", f"{s.serial} empty")
            s.focused.return_value = failure != "desktop"
            s.display.get_input_focus.return_value.focus = None if failure == "x11" else s.window
            self.pointer.win_x = 201 if failure == "moved" else 101
            if failure == "closed":
                client.close()
            s.process()
            self.assertIsNone(s.pending, failure)

    def test_one_retry_for_empty_advanced_copy(self):
        s = self.service
        server, client = self.pair()
        s.start("price_both", self.target, 1500, client=server)
        for n in (1, 2):
            s.process()
            self.assertEqual(s.pending.action, "price_both" if n == 1 else "price")
            publish(s.folder / "check", str(n))
            s.process()
            self.assertEqual((s.folder / "ok").read_text(), str(n))
            publish(s.folder / "result", f"{n} empty")
            s.process()
        self.assertIsNone(s.pending)
        self.assertEqual(client.recv(1), b"")

    def test_restore_requires_two_fresh_samples_without_held_inputs(self):
        s = self.service
        release = s.folder / "release"
        s.state = replace(s.state, mask=16)
        for blocked in ("focus", "button", "alt"):
            s.focused.return_value = blocked != "focus"
            self.pointer.mask = 256 if blocked == "button" else 0
            s.display.query_keymap.return_value[8] = int(blocked == "alt")
            s.recover()
            self.assertIsNone(s.stale)
        s.display.query_keymap.return_value[8] = 0
        s.recover()
        self.clock.return_value = 625
        s.recover()
        self.assertFalse(release.exists())
        s.state = replace(s.state, tick=145)
        s.recover()
        self.assertEqual(release.read_text(), "145 42 5 16")

    def test_failed_or_stale_inspect_cannot_write_an_arbitrary_reply(self):
        s = self.service
        for message in ("../other 11 42 101 201", "11-22 11 41 101 201", "11-22 200 42 101 201"):
            publish(s.folder / "inspect", message)
            s.inspect()
            self.assertIsNone(s.pending)
        publish(s.folder / "inspect", "11-22 11 42 101 201")
        s.inspect()
        s.invalidate()
        self.assertEqual((s.folder / "done-11-22").read_text(), "cancel")
