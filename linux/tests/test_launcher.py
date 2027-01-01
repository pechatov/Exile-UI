"""Exercise the Steam wrapper without starting Steam, Wine or a display server."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


LAUNCHER = Path(__file__).parents[1] / "bin/poe2-exile-ui"


class LauncherTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(home), "STEAM_COMPAT_DATA_PATH": str(home),
            "LD_PRELOAD": "steam-overlay", "DISPLAY": ":99",
        }, clear=True))
        for path in (".local/share/exile-ui/app/Exile UI.ahk",
                     ".local/share/exile-ui/autohotkey/AutoHotkeyU64.exe",
                     ".local/bin/exiled-exchange-2"):
            file = home / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        self.config = home / "pfx/drive_c/users/test/Documents/My Games/Path of Exile 2/poe2_production_Config.ini"
        self.config.parent.mkdir(parents=True)
        self.config.write_text("hdr=false\n")
        self.enterContext(patch.object(sys, "argv", [str(LAUNCHER), "proton", "PathOfExileSteam.exe"]))
        self.enterContext(patch("os.dup2"))
        self.enterContext(patch("os.killpg"))
        self.enterContext(patch("signal.signal"))
        self.thread = self.enterContext(patch("threading.Thread"))
        self.enterContext(patch("shutil.which", return_value="/usr/bin/gamescope"))
        self.monitor = self.enterContext(patch("subprocess.check_output", return_value=json.dumps([
            {"name": "DP-1", "colorManagementPreset": "hdr"}
        ])))
        self.launch = self.enterContext(patch("os.execvpe", side_effect=SystemExit(0)))
        self.spawn = self.enterContext(patch("subprocess.Popen"))
        self.run = self.enterContext(patch("subprocess.run", side_effect=[Mock(returncode=1), Mock(returncode=0)]))

    def invoke(self):
        with self.assertRaises(SystemExit) as result:
            runpy.run_path(str(LAUNCHER))
        self.assertEqual(result.exception.code, 0)

    def test_hdr_starts_gamescope_once_and_keeps_preload_for_proton(self):
        self.invoke()
        program, command, env = self.launch.call_args.args
        self.assertEqual(program, "gamescope")
        self.assertIn("--hdr-enabled", command)
        self.assertNotIn("LD_PRELOAD", env)
        self.assertEqual(env["POE2_HDR_SESSION"], "1")
        os.environ.update(env)
        os.environ.pop("LD_PRELOAD")
        os.environ.update(DISPLAY=":101", GAMESCOPE_WAYLAND_DISPLAY="gamescope-test")
        self.invoke()
        self.launch.assert_called_once()
        self.monitor.assert_called_once()
        self.assertNotIn("explorer.exe", self.run.call_args.args[0])
        game = self.run.call_args.kwargs["env"]
        self.assertEqual(game["LD_PRELOAD"], "steam-overlay")
        self.assertEqual(game["DXVK_HDR"], "1")
        self.assertEqual(self.config.read_text(), "hdr=true\n")
        exchange = self.spawn.call_args.kwargs["env"]
        self.assertEqual(exchange["DISPLAY"], ":101")
        self.assertEqual(exchange["POE2_GAMESCOPE_OVERLAY"], "1")
        self.assertNotIn("LD_PRELOAD", exchange)

    def test_sdr_keeps_wine_desktop(self):
        os.environ["POE2_HDR"] = "0"
        self.config.write_text("hdr=true\n")
        self.invoke()
        self.launch.assert_not_called()
        self.assertIn("/desktop=ExileUI,3440x1440", self.run.call_args.args[0])
        self.assertEqual(self.run.call_args.kwargs["env"]["DXVK_HDR"], "0")
        self.assertEqual(self.config.read_text(), "hdr=false\n")
        self.assertNotIn("POE2_GAMESCOPE_OVERLAY", self.spawn.call_args.kwargs["env"])
        self.assertNotIn("EXILE_UI_INPUT_DIR", self.run.call_args.kwargs["env"])
        self.assertFalse(any("pass_fds" in c.kwargs for c in self.spawn.call_args_list))
        self.assertNotIn("supervise_overlay", [c.kwargs["target"].__name__ for c in self.thread.call_args_list])

    def test_overlay_restart_waits_for_stalled_process_and_drops_side_presses(self):
        os.environ.update(POE2_HDR_SESSION="1", GAMESCOPE_WAYLAND_DISPLAY="gamescope-test")
        self.invoke()
        supervise, = [c.kwargs["target"] for c in self.thread.call_args_list
                      if c.kwargs["target"].__name__ == "supervise_overlay"]
        folder = Path.home() / "favours/wayland"
        folder.mkdir(parents=True)
        stop = Mock()
        stop.wait.return_value = stop.is_set.return_value = False
        stalled = Mock(returncode=-9)
        stalled.poll.return_value = None
        stalled.wait.side_effect = [subprocess.TimeoutExpired("overlay", 1), -9]
        failed = Mock(returncode=1)
        failed.poll.return_value = 1

        def start(cmd, **kwargs):
            self.assertTrue(cmd[2].endswith("/favours_capture.py"))
            self.assertEqual(kwargs["env"]["EXILE_UI_INPUT_SOCKET"], "session-only")
            self.assertFalse((folder / "overlay").exists())
            self.assertFalse(list(folder.glob("bag-*")))
            (folder / "overlay").touch()
            (folder / "bag-2-3.press").touch()
            if self.spawn.call_count == 1:
                return stalled
            stalled.kill.assert_called_once()
            self.assertEqual(stalled.wait.call_count, 2)
            return failed

        self.spawn.reset_mock()
        self.spawn.side_effect = start
        with patch("time.monotonic", side_effect=[0, 1, 1, 5, 6]):
            supervise(stop, Mock(), str(Path.home()), {"EXILE_UI_INPUT_SOCKET": "session-only"})
        stalled.terminate.assert_called_once()
        self.assertEqual(self.spawn.call_count, 2)
        self.assertEqual(list(folder.iterdir()), [])

    def test_observer_uses_private_inner_session_only(self):
        runtime = Path.home() / "run"
        runtime.mkdir(mode=0o700)
        observer = Path.home() / ".local/share/exile-ui/integration/input_observer.py"
        observer.parent.mkdir()
        observer.touch()
        os.environ.update(POE2_INPUT_OBSERVE="1", XDG_RUNTIME_DIR=str(runtime))
        self.invoke()
        self.spawn.assert_not_called()
        os.environ.update(self.launch.call_args.args[2])
        os.environ.update(DISPLAY=":123", GAMESCOPE_WAYLAND_DISPLAY="gamescope-test")
        sessions = []

        def inspect(cmd, **kwargs):
            if str(observer) in cmd:
                rings = Path(cmd[3])
                folder, = runtime.glob("poe2-*")
                self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
                self.assertTrue((folder / "events").is_socket())
                self.assertEqual(rings.stat().st_mode & 0o777, 0o700)
                self.assertEqual((rings / "wine").stat().st_size, 2052)
                self.assertEqual((rings / "ui").stat().st_size, 2052)
                self.assertFalse(rings.is_relative_to(runtime))
                self.assertEqual(cmd[5], "hdr")
                self.assertEqual(os.environ["DISPLAY"], ":123")
                self.assertEqual(kwargs["pass_fds"], (int(cmd[6]),))
                sessions.append((folder, rings))
            return Mock()
        self.spawn.side_effect = inspect
        self.invoke()
        self.assertEqual(len(sessions), 1)
        folder, rings = sessions[0]
        self.assertFalse(folder.exists())
        self.assertFalse(rings.exists())
        game = self.run.call_args.kwargs["env"]
        self.assertEqual(game["EXILE_UI_INPUT_DIR"], game["EXILE_UI_OCR"] + r"\input")
        self.assertEqual(game["EXILE_UI_INPUT_DIR"], "Z:" + str(rings).replace("/", "\\"))
        expected = str(folder / "events")
        self.assertEqual(self.run.call_args.kwargs["env"]["EXILE_UI_INPUT_SOCKET"], expected)
        self.assertEqual(self.spawn.call_args.kwargs["env"]["EXILE_UI_INPUT_SOCKET"], expected)

    def test_single_managed_owner_and_private_session(self):
        runtime = Path.home() / "run"
        runtime.mkdir(mode=0o700)
        os.environ.update(POE2_INPUT="1", POE2_INPUT_DISABLE="mouse,inspect", POE2_HDR="0",
                          XDG_RUNTIME_DIR=str(runtime))
        services = []

        def check(cmd, **kwargs):
            if any(str(a).endswith("input_service.py") for a in cmd):
                env = kwargs["env"]
                services.append(env)
                address = Path(env["EXILE_UI_COMMANDS"])
                self.assertTrue(address.is_socket())
                self.assertEqual(address.parent.parent, runtime)
                self.assertEqual(address.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(Path(cmd[3]).stat().st_mode & 0o777, 0o700)
                self.assertEqual(kwargs["pass_fds"], (int(cmd[-1]),))
                self.assertRegex(env["EXILE_UI_SESSION"], "^[a-f0-9]{32}$")
                self.assertEqual(env["EXILE_UI_ACTIONS"], "alt,price,settings")
            return Mock()

        self.spawn.side_effect = check
        self.invoke()
        service, = services
        for env in (self.run.call_args.kwargs["env"], self.spawn.call_args.kwargs["env"]):
            self.assertEqual(env["EXILE_UI_SESSION"], service["EXILE_UI_SESSION"])
            self.assertEqual(env["EXILE_UI_MANAGED"], "1")
        self.assertEqual(list(runtime.iterdir()), [])

    def test_missing_runtime_disables_both_senders_without_stopping_game(self):
        os.environ.update(POE2_INPUT="1", POE2_HDR="0")
        self.invoke()
        for env in (self.run.call_args.kwargs["env"], self.spawn.call_args.kwargs["env"]):
            self.assertEqual(env["EXILE_UI_MANAGED"], "1")
            self.assertEqual(env["EXILE_UI_ACTIONS"], "")
            self.assertNotIn("EXILE_UI_COMMANDS", env)

    def test_stopped_heartbeat_kills_only_input_and_removes_permissions(self):
        runtime = Path.home() / "run"
        runtime.mkdir(mode=0o700)
        os.environ.update(POE2_INPUT="1", POE2_HDR="0", XDG_RUNTIME_DIR=str(runtime))
        service = Mock()
        service.poll.side_effect = [None, None, -9]
        others = Mock()

        def spawn(cmd, **kwargs):
            if any(str(a).endswith("input_service.py") for a in cmd):
                return service
            return others

        def game(cmd, **kwargs):
            if cmd[0] == "pgrep":
                return Mock(returncode=1)
            guard, = [c.kwargs["target"] for c in self.thread.call_args_list
                      if c.kwargs["target"].__name__ == "guard"]
            folder, = (Path.home() / ".local/state/exile-ui").glob("ocr-*/control")
            for name in ("alive", "buttons", "offer", "check", "ok", "release", "result"):
                (folder / name).touch()
            with patch("time.monotonic", side_effect=[0, 1, 1, 3]):
                guard()
            service.kill.assert_called_once()
            service.wait.assert_called_once()
            others.kill.assert_not_called()
            self.assertEqual(list(folder.iterdir()), [])
            return Mock(returncode=0)

        self.spawn.side_effect = spawn
        self.run.side_effect = game
        self.invoke()

    def test_missing_runtime_or_failed_observer_does_not_stop_launch(self):
        os.environ.update(POE2_INPUT_OBSERVE="1", POE2_HDR="0")
        self.invoke()
        self.assertNotIn("EXILE_UI_INPUT_DIR", self.run.call_args.kwargs["env"])
        observer = Path.home() / ".local/share/exile-ui/integration/input_observer.py"
        observer.parent.mkdir()
        observer.touch()
        os.environ["XDG_RUNTIME_DIR"] = str(Path.home())
        self.spawn.side_effect = [OSError(), Mock(), Mock()]
        self.run.side_effect = [Mock(returncode=1), Mock(returncode=0)]
        self.invoke()
        self.assertNotIn("EXILE_UI_INPUT_DIR", self.run.call_args.kwargs["env"])
        self.assertFalse(list(Path.home().glob("poe2-*")))

    def test_other_monitor_does_not_trigger_hdr(self):
        os.environ["POE2_HDR_OUTPUT"] = "HDMI-A-1"
        self.invoke()
        self.launch.assert_not_called()
        self.assertIn("explorer.exe", self.run.call_args.args[0])
