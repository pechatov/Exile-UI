"""Exercise the Steam wrapper without starting Steam, Wine or a display server."""

import json
import os
from pathlib import Path
import runpy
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
        self.enterContext(patch("threading.Thread"))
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

    def test_other_monitor_does_not_trigger_hdr(self):
        os.environ["POE2_HDR_OUTPUT"] = "HDMI-A-1"
        self.invoke()
        self.launch.assert_not_called()
        self.assertIn("explorer.exe", self.run.call_args.args[0])
