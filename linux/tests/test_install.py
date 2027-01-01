import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

import install


class RestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.launcher = self.root / "bin/poe2-exile-ui"
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.enterContext(patch.object(install, "DATA", self.data))
        self.enterContext(patch.object(install, "LAUNCHER", self.launcher))

    def test_presets_and_upgrade(self):
        app = self.data / "app"
        default = app / "data/english/[leveltracker] default guide 2.json"
        default.parent.mkdir(parents=True)
        default.write_text(json.dumps([[["step"]] for _ in range(6)]))
        install.presets(app)
        self.assertIn("act6=", (app / "ini 2/leveling guide.ini").read_text("utf-16"))
        self.assertIn("limit 3 cur=3", (app / "ini 2/stash-ninja.ini").read_text("utf-16"))
        hotkeys = Path("ini 2/hotkeys.ini")
        install.write_ini(app / hotkeys, "[hotkeys]\nomni-hotkey=F9\n")
        profiles = Path("ini 2/profiles")
        install.write_ini(app / profiles / "selection.ini", "[profiles]\nactive=p1\n")
        install.write_ini(app / profiles / "p1/config.ini", "[features]\nenable map tracker=0\n")
        install.write_ini(app / profiles / "p1/map tracker.ini", "[settings]\nx-coordinate=52\n")
        (app / "exports").mkdir()
        (app / "exports/custom.txt").write_text("keep")
        (app / "obsolete.ahk").touch()
        (self.stage / install.GUIDE).parent.mkdir(parents=True)
        (self.stage / install.GUIDE).write_bytes(default.read_bytes())
        install.preserve(app, self.stage)
        install.presets(self.stage)
        self.assertEqual((app / hotkeys).read_bytes(), (self.stage / hotkeys).read_bytes())
        for path in ("selection.ini", "p1/config.ini", "p1/map tracker.ini"):
            self.assertEqual((app / profiles / path).read_bytes(), (self.stage / profiles / path).read_bytes())
        self.assertTrue((self.stage / "exports/custom.txt").exists())
        self.assertFalse((self.stage / "obsolete.ahk").exists())

    def test_six_act_upgrade_preserves_progress_and_custom_routes(self):
        old = [[["old"]] for _ in range(7)]
        new = [[["new"]] for _ in range(6)]
        for app, acts in ((self.data / "app", old), (self.stage, new)):
            path = app / install.GUIDE
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(acts))
        guide = self.stage / "ini 2/leveling guide.ini"
        original = f"[Info]\ncustom=0\ncharacter=Test\n[Guide]\n{install.guide_lines(old)}\n[progress]\npages=11\n"
        for text in (original.replace("custom=0", "custom=1"), original.replace("old", "mine")):
            install.write_ini(guide, text)
            install.campaign(self.stage)
            self.assertEqual(guide.read_text("utf-16"), text)
        install.write_ini(guide, original)
        profile = self.stage / "ini 2/profiles/p1"
        install.write_ini(profile / "config.ini", "[ui profile]\nname=Campaign\n")
        install.write_ini(profile / guide.name, original.replace("pages=11", "pages=4"))
        install.campaign(self.stage)
        self.assertEqual(guide.read_text("utf-16"), original.replace(install.guide_lines(old), install.guide_lines(new)))
        self.assertEqual((profile / guide.name).read_text("utf-16"),
                         guide.read_text("utf-16").replace("pages=11", "pages=4"))

    def test_incomplete_guide_aborts(self):
        path = self.stage / install.GUIDE
        path.parent.mkdir(parents=True)
        path.write_text("[]")
        with self.assertRaises(SystemExit):
            install.campaign(self.stage)

    def test_reject_invalid_market_pin_before_fetch(self):
        with patch("install.run") as run, self.assertRaises(SystemExit):
            install.checkout(self.stage, "example", "main")
        run.assert_not_called()

    def test_ahk_download_failure_retries_mirror_and_checks_archive(self):
        archive = self.root / "ahk.zip"

        def download(url, dest):
            if url == install.AHK_RELEASE:
                raise subprocess.CalledProcessError(22, "curl")
            dest.write_bytes(b"invalid mirror download")

        with patch("install.download", side_effect=download) as fetch, patch("sys.stderr"):
            with self.assertRaisesRegex(SystemExit, "AutoHotkey archive checksum"):
                install.runtime(self.stage)
        self.assertEqual(fetch.call_args_list, [
            call(install.AHK_RELEASE, archive),
            call(install.AHK_MIRROR, archive),
        ])

    def test_ahk_bad_release_checksum_stops_before_extraction(self):
        with patch("install.download", side_effect=lambda url, dest: dest.write_bytes(b"invalid")) as fetch:
            with self.assertRaisesRegex(SystemExit, "AutoHotkey archive checksum"):
                install.runtime(self.stage)
        fetch.assert_called_once_with(install.AHK_RELEASE, self.root / "ahk.zip")

    def test_price_endpoint_survives_two_updates(self):
        self.data.mkdir()
        url = "http://127.0.0.2:30126/v1/prices"
        old = self.data / "favours_prices.py"
        old.write_text(f'URL = os.environ.get("POE_PRICES_URL", "{url}")')
        install.migrate_prices(self.data, self.stage)
        old.unlink()
        install.migrate_prices(self.stage, self.data)
        self.assertEqual((self.data / "prices.url").read_text().strip(), url)

    def test_refuse_running_game(self):
        with patch("install.subprocess.run", return_value=subprocess.CompletedProcess([], 0)):
            with self.assertRaises(SystemExit):
                install.activate(self.stage)
        self.assertFalse(self.data.exists())

    def test_rollback_when_launcher_cannot_be_installed(self):
        self.data.mkdir()
        self.launcher.parent.mkdir()
        self.launcher.write_text("old")
        (self.data / "app").mkdir()
        (self.data / "app/original").touch()
        (self.stage / "app").mkdir()
        (self.stage / "integration").mkdir()
        with patch("install.ensure_closed"), patch.object(Path, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                install.activate(self.stage)
        self.assertTrue((self.data / "app/original").exists())
        self.assertFalse((self.data / "integration").exists())
        self.assertEqual(self.launcher.read_text(), "old")

    def test_clean_install_upgrade_and_restore_full_bundle(self):
        for name in ("app", "integration", "autohotkey", "tessdata"):
            (self.stage / name).mkdir()
            (self.stage / name / "version").write_text("first")
        (self.stage / "source-commit.txt").write_text("first")
        source = self.root / "source"
        (source / "bin").mkdir(parents=True)
        binary = source / "bin" / self.launcher.name
        binary.write_text("first")
        with patch.object(install, "ensure_closed"):
            install.activate(self.stage, source)
            old = {p.relative_to(self.data): p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
            for path in old:
                (self.stage / path).parent.mkdir(exist_ok=True)
                (self.stage / path).write_text("second")
            binary.write_text("second")
            install.activate(self.stage, source)
        self.assertEqual(self.launcher.read_text(), "second")
        backup, = (self.root / "exile-ui-backups").glob("*/source-commit.txt")
        self.assertEqual((backup.parent / self.launcher.name).read_text(), "first")
        for path, expected in old.items():
            self.assertEqual((self.data / path).read_bytes(), b"second")
            self.assertEqual((backup.parent / path).read_bytes(), expected)

    def test_input_hook_safeguards(self):
        repo = Path(__file__).resolve().parents[2]
        main_ahk = (repo / "Exile UI.ahk").read_text(encoding="utf-8-sig")
        hotkeys_ahk = (repo / "modules/hotkeys.ahk").read_text(encoding="utf-8-sig")
        favours_ahk = (repo / "linux/integration/linux-favours.ahk").read_text(encoding="utf-8-sig")
        inventory_ahk = (repo / "linux/integration/linux-inventory.ahk").read_text(encoding="utf-8-sig")
        self.assertIn("#IfTimeout 100", main_ahk)
        self.assertNotIn("#InstallMouseHook", main_ahk)
        self.assertNotIn("~LButton Up::", favours_ahk)
        self.assertIn("SetTimer, LinuxWatchClick,", main_ahk)
        self.assertIn("#IfTimeout 100", inventory_ahk)
        self.assertIn('SendInput, % "{Blind}{" vars.hotkeys.tab " DOWN}"', hotkeys_ahk)
        self.assertIn("#IfWinActive ahk_group poe_window", favours_ahk)
        self.assertNotIn("#If LinuxFavoursGame()", favours_ahk)
        self.assertIn("LinuxFavoursTitleScreen(", favours_ahk)
        self.assertIn("InventoryHotkeys(0, 0, 0)", inventory_ahk)
        self.assertIn("InventoryHotkeys(0, 1,", inventory_ahk)
        self.assertNotIn("InventoryHotkeys(1, 1,", inventory_ahk)
        self.assertIn("SetTimer, InventoryWatchMouse,", inventory_ahk)
        self.assertIn('!(native && key = "inventory")', inventory_ahk)
        self.assertIn('native := managed || (g.buttons && FileExist(g.buttons))', inventory_ahk)
        self.assertIn('Hotkey, ~$LAlt, % managed ? "Off" : mode', inventory_ahk)
        self.assertIn('Hotkey, ~$RAlt, % managed ? "Off" : mode', inventory_ahk)
        self.assertIn("SetTimer, LinuxEscapeRoute, 50", hotkeys_ahk)
        self.assertIn('held && !g.held && key = "inventory"', inventory_ahk)
        self.assertIn("g.held && !held && IsObject(g.click)", inventory_ahk)
        self.assertIn("InventorySidePress(g)", inventory_ahk)
        self.assertIn("|| InventoryTabHit()", inventory_ahk)
        self.assertIn("InventoryHotkeys(over, 1,", inventory_ahk)
        # A single registered mouse hotkey makes Wine forward every movement,
        # even when the #If predicate only accepts clicks over the grid.
        bindings = inventory_ahk.split("InventoryHotkeys(mouseOn, armedOn, shopOn)\n{", 1)[1]
        mouse, keys = bindings.split("If (armedOn != aState)", 1)
        self.assertIn("mouseOn && shopOn", mouse)
        for key in ("~*LButton,", "~*LButton Up,", "*XButton1,", "*XButton2,", "~*WheelUp,", "~*WheelDown,"):
            self.assertIn("Hotkey, " + key, mouse)
            self.assertNotIn("Hotkey, " + key, keys)
        self.assertNotIn("#If session &&", inventory_ahk)
        linux_hotkeys = (repo / "linux/integration/linux-hotkeys.ahk").read_text(encoding="utf-8-sig")
        self.assertIn("LinuxPruneHotkeys()", linux_hotkeys)
        # Every literal `Hotkey, If, <expr>` in LinuxPruneHotkeys must escape commas
        # (AHK v1 Hotkey has 3 params) and match a complete `#If <expr>` (including
        # any AHK continuation lines) verbatim in modules/hotkeys.ahk.
        raw_lines = hotkeys_ahk.splitlines()
        logical_lines = []
        for raw_line in raw_lines:
            cleaned = raw_line.split(";", 1)[0].strip()
            if logical_lines and cleaned.startswith(("&&", "||", ",", ".")):
                logical_lines[-1] = logical_lines[-1] + " " + cleaned
            else:
                logical_lines.append(cleaned)
        if_lines = {line for line in logical_lines if line.startswith("#If ")}
        pruned_raw = [
            line.strip()[len("Hotkey, If, "):].strip()
            for line in (linux_hotkeys + "\n" + hotkeys_ahk).splitlines()
            if line.strip().startswith("Hotkey, If, ")
        ]
        self.assertGreaterEqual(len(pruned_raw), 40)
        pruned_set = set()
        for raw in pruned_raw:
            self.assertNotIn(",", raw.replace("`,", ""), f"Unescaped comma in Hotkey, If: {raw}")
            expr = raw.replace("`,", ",")
            self.assertIn("#If " + expr, if_lines)
            pruned_set.add("#If " + expr)
        # Every #If hotkey on combat/mouse/alt/wheel/esc keys in modules/hotkeys.ahk must be pruned.
        combat_keys = {
            "SC011", "SC01E", "SC01F", "SC020", "SC010", "SC012", "SC013",
            "SC039", "SC02A", "SC038", "SC001", "SC002", "SC003", "SC004", "SC005", "SC006",
            "LButton", "RButton", "MButton", "WheelUp", "WheelDown",
        }
        ctx = ""
        for s in logical_lines:
            if s.startswith("#If"):
                ctx = s
                continue
            if "::" in s and ctx.startswith("#If "):
                key = s.split("::", 1)[0].strip()
                base = key.lstrip("~*$!^+<>#").split()[0]
                if base in combat_keys:
                    self.assertIn(ctx, pruned_set, f"Unpruned combat #If hotkey: {key} under {ctx}")
        # Prevent Wine hook stalls and stuck keys from Critical timers or non-Blind sends.
        omni_ahk = (repo / "modules/omni-key.ahk").read_text(encoding="utf-8-sig")
        self.assertIn("LinuxKeyWait(", hotkeys_ahk)
        self.assertIn("LinuxKeyWait(", omni_ahk)
        self.assertIn("LinuxCopyItem()", omni_ahk)
        self.assertNotIn("Critical", favours_ahk)
        self.assertNotIn("Critical", inventory_ahk)
        self.assertNotIn("SendEvent, ^{c}", inventory_ahk)
        self.assertIn('OnMessage(0x8002, "InventoryTrigger")', inventory_ahk)
        # Crafting uses both mouse buttons. Only a disappearing panel ends the scan.
        self.assertIn("InventoryCheckPanels()", inventory_ahk)
        self.assertIn("InventoryPanelVisible(key, g, ox, oy)", inventory_ahk)
        self.assertNotIn("InventoryDismissKeyDown(", inventory_ahk)
        for key in ("SC011", "SC01E", "SC01F", "SC020", "RButton", "Space", "Esc"):
            self.assertNotIn("~*" + key, inventory_ahk)
        self.assertIn("+E0x08000000", inventory_ahk)
        self.assertIn("+E0x08000000", favours_ahk)
        self.assertIn("LinuxInventoryTrigger(", favours_ahk)
        launcher = (repo / "linux/bin/poe2-exile-ui").read_text(encoding="utf-8")
        self.assertIn("manage_wasd_autorepeat", launcher)
        launch_ahk = (repo / "linux/integration/launch.ahk").read_text(encoding="utf-8-sig")
        self.assertIn("WaitForSingleObject", launch_ahk)
