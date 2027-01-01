"""Exercise the session protocol without connecting to a desktop."""
import io
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import input_observer as obs
from input_events import report


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clock = self.enterContext(patch.object(obs, "time")).monotonic
        self.clock.return_value = 10.0
        self.out = io.StringIO()
        self.trace = obs.Trace(self.out, True)

    def rows(self):
        return [json.loads(s) for s in self.out.getvalue().splitlines()]

    def focus(self):
        for src in ("gamescope", "hyprland"):
            self.trace.sample(src, True)
        self.trace.sample("x11", True, 0)
        self.trace.wine("wine", (1, 0, True, 0))

    def test_alt_match_missed_release_and_focus_return(self):
        for scenario, expected in (("normal", "ready"), ("stale", "disagree"), ("lost", "focus_lost")):
            self.focus()
            self.trace.wine("wine", (2, 16, True, 16))
            if scenario == "lost":
                self.trace.sample("gamescope", False)
                self.trace.sample("gamescope", True)
            self.clock.return_value += 0.05
            self.trace.wine("wine", (4, 16 if scenario == "stale" else 0, True, 0))
            self.assertEqual(self.rows()[-1]["prediction"], expected)
            self.assertEqual(self.rows()[-1]["delay_ms"], 50)

    def test_timeout_and_modifiers(self):
        self.focus()
        self.trace.wine("wine", (1, 32, True, 32))
        self.trace.expire()
        self.assertEqual(self.rows()[-1]["mask"], 32)
        self.clock.return_value += 0.1
        self.trace.wine("wine", (14, 0, True, 0))
        self.trace.expire()
        self.assertEqual(self.rows()[-1]["delay_ms"], 100)
        self.clock.return_value += 1
        self.trace.expire()
        self.assertEqual(self.trace.prediction(), "unknown")
        self.assertIn("unknown", self.out.getvalue())

    def test_focus_returned_between_queries_interrupts_alt(self):
        self.focus()
        self.trace.wine("wine", (2, 16, True, 16))
        self.trace.sample("x11", True, 0, interrupted=True)
        self.trace.wine("wine", (4, 0, True, 0))
        self.assertEqual(self.rows()[-1]["prediction"], "focus_lost")
        self.assertEqual([r["focus"] for r in self.rows() if r["source"] == "x11"], [True, False, True])
        self.trace.wine("wine", (2, 16, True, 16))
        self.trace.wine("wine", (4, 0, True, 0))
        self.assertEqual(self.rows()[-1]["prediction"], "ready")

    def test_stale_sample_or_gap_never_approves_inflight_alt(self):
        for missing in ("stale", "wine", "x11", "orphan"):
            self.focus()
            if missing != "orphan":
                self.trace.wine("wine", (2, 32, True, 32))
            if missing == "stale":
                self.trace.sample("x11", True, 0, at=self.clock.return_value - 0.3)
            elif missing == "wine":
                self.trace.wine("wine", None)
            elif missing == "x11":
                self.trace.sample("x11", None)
            self.focus()
            self.trace.wine("wine", (4, 0, True, 0))
            self.assertEqual(self.rows()[-1]["prediction"], "unknown", missing)

    def test_ui_gap_does_not_erase_wine_request(self):
        self.focus()
        self.trace.wine("wine", (2, 16, True, 16))
        self.trace.wine("ui", None)
        self.trace.wine("wine", (4, 0, True, 0))
        self.assertEqual(self.rows()[-1]["prediction"], "ready")

    def test_only_keyboard_focus_and_no_title_logging(self):
        secret = "private-window-title"
        self.assertFalse(obs.gamescope_focus(
            "Global input focus window: 0x6 (Path of Exile 2) appID=2694490\n"
            f"Global keyboard focus window: 0x7 ({secret}) appID=0"))
        self.assertTrue(obs.gamescope_focus("Global keyboard focus window: 0xAF (Path of Exile 2) appID=0"))
        self.assertTrue(obs.gamescope_focus("[gamescope] Global keyboard focus window: 0xAF (Path of Exile 2)"))
        self.assertIsNone(obs.gamescope_focus("Global focus window: 0x6 (Path of Exile 2) appID=0"))
        with patch.object(obs, "probe", return_value=json.dumps({"class": "gamescope", "title": secret})):
            self.trace.sample("hyprland", obs.desktop_focus(True))
        self.assertNotIn(secret, self.out.getvalue())

    def test_unknown_uid_invalid_payload_and_truncation(self):
        server = Mock()
        for uid, msg, flags in [(os.getuid()+1, b"file", 0), (os.getuid(), b"secret", 0),
                                (os.getuid(), b"file", socket.MSG_TRUNC)]:
            server.recvmsg.return_value = (msg, [(socket.SOL_SOCKET, socket.SCM_CREDENTIALS,
                                                obs.CRED.pack(100, uid, 1))], flags, "")
            self.assertIsNone(obs.receive(server))

    def test_gamescope_server_reply_only_after_request(self):
        log = self.folder / "gamescope.log"
        log.write_text("Global keyboard focus window: 0x3 (Path of Exile 2) appID=123\n")
        with patch.object(obs, "probe", return_value=""):
            self.assertIsNone(obs.read_gamescope(log))
            def append(*args):
                with log.open("a") as out:
                    out.write("[gamescope] [\x1b[0;34mInfo\x1b[0m]  \x1b[0;37mfocus:\x1b[0m "
                              "Global keyboard focus window: 0x5 (Exiled Exchange 2) appID=2\n")
            obs.time.sleep.side_effect = append
            self.assertIs(obs.read_gamescope(log), False)
        with patch.object(obs, "probe", return_value="Global keyboard focus window: none"):
            self.assertIs(obs.read_gamescope(log), False)

    def test_ring_overflow_invalid_records_and_reload(self):
        path = self.folder / "wine"
        data = bytearray(obs.SIZE)
        struct.pack_into("<I", data, 0, 257)
        for i in range(2, 258):
            struct.pack_into("<IBBBB", data, 4 + ((i - 1) % 256) * 8, i, 255 if i == 3 else 1, 1, 1, 1)
        path.write_bytes(data)
        reader = obs.Ring(path)
        records = list(reader.drain())
        self.assertEqual(records.count(None), 2)
        self.assertEqual(records[-1], (1, 1, True, 1))
        self.assertFalse(list(reader.drain()))
        reader.data.close()

    def test_frame_time_does_not_change_wine_state(self):
        self.focus()
        path = self.folder / "wine"
        data = bytearray(obs.SIZE)
        struct.pack_into("<IIBHB", data, 0, 1, 1, 40, 432, 0)
        path.write_bytes(data)
        reader = obs.Ring(path)
        self.addCleanup(reader.data.close)
        for event in reader.drain():
            self.trace.wine("wine", event)
        self.assertEqual(self.rows()[-1], {"source": "wine", "command": "alt", "result": "frame_ready",
                                           "delay_ms": 432, "ms": 0})
        self.assertEqual(self.trace.prediction(), "ready")

    def test_summary_counts_only_wine_frames_and_never_echoes_trace_data(self):
        for ms in range(1, 21):
            self.trace.emit("wine", "alt", "released")
            self.trace.emit("wine", "alt", "frame_ready", delay_ms=ms)
        self.trace.emit("wine", "alt", "copy", delay_ms=4000)
        self.trace.emit("wine", "mouse5", "copy")
        self.trace.emit("wine", "copy", "expired")
        self.trace.emit("exchange", "ctrl_d", "file")
        self.trace.emit("exchange", "ctrl_d", "sent", delay_ms=92)
        self.trace.emit("service", "copy", "not_confirmed")
        self.trace.emit("ui", "state", "gap")
        self.trace.emit("other", "private", "private")
        path = self.folder / "trace"
        path.write_text(self.out.getvalue() + '{"truncated":')
        script = Path(obs.__file__).parents[1] / "diagnostics/input_summary.py"
        result = subprocess.check_output([sys.executable, "-B", script, path], text=True)
        self.assertEqual(result.splitlines(), [
            "alt  starts=20  frames=20  p95=19 ms",
            "mouse5  starts=1  frames=0  p95=n/a",
            "ctrl_d  starts=1  replies=1  p95=92 ms",
            "copy  expired=1", "copy  service_not_confirmed=1", "gaps=2"])

    def test_repeated_ctrl_d_sources_and_fallback(self):
        for event in (b"file", b"shortcut", b"retry", b"sent"):
            self.trace.native(*obs.NATIVE[event])
            self.clock.return_value += 0.01
        self.assertEqual(self.rows()[1]["interval_ms"], 10)
        self.assertEqual([r["result"] for r in self.rows()], ["file", "shortcut", "retry", "sent"])

    def test_stopped_dead_and_saturated_listener(self):
        address = str(self.folder / "events")
        self.enterContext(patch.dict(os.environ, EXILE_UI_INPUT_SOCKET=address))
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            server.bind(address)
            server.settimeout(0.5)
            report(b"bag9")
            self.assertEqual(obs.receive(server), ("bag", "mouse5", "accepted"))
            for _ in range(100):
                report(b"bag8")
        report(b"bag8")

    def test_isolated_process_no_display_or_desktop(self):
        # Only the inherited datagram FD and temporary files are available.
        address = str(self.folder / "events")
        output = self.folder / "log"
        for name in ("wine", "ui"):
            (self.folder / name).write_bytes(bytes(obs.SIZE))
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            server.bind(address)
            child = subprocess.Popen([sys.executable, "-B", obs.__file__, str(self.folder), str(output),
                                      "hdr", str(server.fileno())], env={"PATH": "/nonexistent"},
                                     pass_fds=(server.fileno(),))
        try:
            with patch.dict(os.environ, EXILE_UI_INPUT_SOCKET=address):
                report(b"secret")
                report(b"file")
                for _ in range(150):
                    if output.exists() and '"result":"file"' in output.read_text():
                        break
                    time.sleep(0.01)
                self.assertNotIn("secret", output.read_text())
                self.assertIn('"result":"file"', output.read_text())
                self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                child.send_signal(signal.SIGSTOP)
                for _ in range(100):
                    report(b"shortcut")
        finally:
            child.kill()
            child.wait()
