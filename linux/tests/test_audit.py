import contextlib
import hashlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import audit
import install


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config")))
        self.data = self.home / "exile-ui"
        self.launcher = self.home / ".local/bin/poe2-exile-ui"
        self.launcher.parent.mkdir(parents=True)
        self.active = self.data / "app/ini 2"
        self.adapter = self.data / "integration"
        self.adapter.mkdir(parents=True)
        self.root = install.ROOT
        self.binds = self.home / ".config/hypr/user/binds.lua"
        self.binds.parent.mkdir(parents=True)
        shutil.copyfile(self.root / "desktop/poe2.lua", self.binds)
        for name in ("config.ini", "hotkeys.ini"):
            install.write_ini(self.active / name, (self.root / "config/ini 2" / name).read_text())

    def test_clean_and_stale_without_writes_or_network(self):
        repo = self.root.parent
        head = audit.git(repo, "rev-parse", "HEAD").decode().strip()
        pin = audit.git(repo, "show", "HEAD:linux/market-revision").decode().strip()
        (self.data / "source-commit.txt").write_text(head)
        (self.adapter / "market-revision").write_text(pin)
        self.launcher.write_bytes(audit.git(repo, "show", "HEAD:linux/bin/poe2-exile-ui"))
        self.launcher.chmod(0o700)
        for prefix, dest in (("modules", self.data / "app/modules"), ("data", self.data / "app/data"),
                             ("linux/integration", self.adapter), ("Exile UI.ahk", self.data / "app")):
            for name in audit.tree(repo, head, prefix):
                p = dest / Path(name).name
                p.parent.mkdir(exist_ok=True, parents=True)
                p.write_bytes(audit.git(repo, "cat-file", "blob", f"{head}:{name}"))
        package = self.adapter / "poe2_market"
        package.mkdir()
        (package / "module.py").write_bytes(b"demo")
        tree = audit.tree

        def ref(repo, rev, *paths):
            if paths == ("src/poe2_market",):
                self.assertEqual(rev, pin)
                return {"src/poe2_market/module.py": hashlib.sha1(b"blob 4\0demo").hexdigest()}
            return tree(repo, rev, *paths)

        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.home.rglob("*")}

        def check(expected):
            out = io.StringIO()
            before = snapshot()
            with patch("audit.tree", side_effect=ref), contextlib.redirect_stdout(out):
                self.assertEqual(audit.run(self.root, self.data, self.launcher, repo, {}), expected, out.getvalue())
            self.assertEqual(snapshot(), before)
            return out.getvalue()

        self.assertIn("optional, absent", check(0))
        (self.data / "source-commit.txt").write_text("0" * 40)
        (self.adapter / "market-revision").write_text("private-data")
        self.launcher.write_text("private-data")
        (package / "module.py").unlink()
        (self.adapter / "linux-inventory.ahk").write_text("private-data")
        report = check(1)
        for message in ("stale", "Launcher: changed", "Market: missing", "Market revision: invalid",
                        "Integration: changed", "AHK: ok"):
            self.assertIn(message, report)
        self.assertNotIn("private-data", report)

    def test_selected_profile_customisations_are_not_leaked(self):
        install.write_ini(self.active / "profiles/selection.ini", "[profiles]\nactive=p2\n")
        profile = self.active / "profiles/p2"
        install.write_ini(profile / "hotkeys.ini", "[hotkeys]\nomni-hotkey=private-data\n")
        install.write_ini(profile / "config.ini", "[features]\nenable inventory=0\n")
        result = audit.profile(self.data / "app")
        self.assertIn("enable inventory", result)
        self.assertIn("omni-hotkey", result)
        self.assertNotIn("private-data", result)

    def test_duplicate_and_missing_binds(self):
        folder = self.binds.parents[1]
        self.assertEqual(audit.bindings(folder), "ok")
        (self.binds.parent / "poe2.lua").write_bytes(self.binds.read_bytes())
        self.assertIn("duplicate", audit.bindings(folder))
        for p in self.binds.parent.iterdir():
            p.unlink()
        self.assertIn("missing", audit.bindings(folder))

    def test_exchange_is_compared_in_memory(self):
        archive = self.home / ".local/share/exiled-exchange-2/extracted-1.0.104/resources/app.asar"
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b"changed")
        self.assertIn("missing", audit.exchange(self.root, self.home))
        original = archive.with_suffix(".asar.orig")
        original.write_bytes(b"original")
        wrapper = self.launcher.with_name("exiled-exchange-2")
        shutil.copy2(self.root / "bin/exiled-exchange-2", wrapper)
        with patch("audit.runpy.run_path", return_value={"patched_archive": lambda p: b"patched"}):
            self.assertIn("changed", audit.exchange(self.root, self.home))
            archive.write_bytes(b"patched")
            self.assertEqual(audit.exchange(self.root, self.home), "ok")
        self.assertEqual(original.read_bytes(), b"original")

    def test_cli_does_not_prepare_or_install(self):
        with patch.object(sys, "argv", ["install.py", "--audit"]), patch("audit.run", return_value=1), \
                patch("install.dependencies") as dependencies, patch("install.prepare") as prepare, \
                patch("install.activate") as activate, self.assertRaises(SystemExit) as result:
            install.main()
        self.assertEqual(result.exception.code, 1)
        for fn in (dependencies, prepare, activate):
            fn.assert_not_called()
