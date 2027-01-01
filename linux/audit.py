"""Offline read-only comparison with the commits used by install.prepare."""
import configparser
import hashlib
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", repo, *args], stderr=subprocess.DEVNULL,
        env=dict(os.environ, GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1",
                 GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1"))


def tree(repo, revision, *paths):
    entries = git(repo, "ls-tree", "-rz", revision, "--", *paths)
    results = {}
    for row in entries.split(b"\0"):
        if row:
            meta, name = row.split(b"\t", 1)
            if name.startswith(b"data/") and not name.endswith(b".ahk"):
                continue
            results[name.decode()] = meta.split()[2].decode()
    if not results:
        raise ValueError("empty reference")
    return results


def compare(entries, base, prefix=""):
    missing, changed = [], []
    for name, expected in entries.items():
        path = base / name.removeprefix(prefix)
        if not path.is_file():
            missing.append(name)
            continue
        data = path.read_bytes()
        if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != expected:
            changed.append(name)
    return "; ".join(reason + " " + ", ".join(names) for reason, names in
                     (("missing", missing), ("changed", changed)) if names) or "ok"


def marker(path, expected):
    if not path.is_file():
        return "missing"
    value = path.read_bytes().strip()
    if not re.fullmatch(rb"[0-9a-f]{40}", value):
        return "invalid"
    return "ok" if value.decode() == expected else f"stale {value[:8].decode()} (expected {expected[:8]})"


def ini(path):
    # These files may contain duplicate user settings and unrelated free text.
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    cfg = configparser.RawConfigParser(strict=False, allow_no_value=True)
    cfg.read_string(text)
    return {(section.lower(), key): value for section in cfg.sections()
            for key, value in cfg.items(section)}


def profile(app):
    base = active = app / "ini 2"
    selection = base / "profiles/selection.ini"
    if selection.is_file():
        name = ini(selection).get(("profiles", "active")) or ""
        if re.fullmatch(r"p[1-9][0-9]*", name) and (base / "profiles" / name / "config.ini").is_file():
            active = base / "profiles" / name
    keys = ini(active / "hotkeys.ini")
    cfg = ini(active / "config.ini")
    changed = [key for key, value in (("omni-hotkey", "F1"), ("menu-widget alternative", "F2"))
               if (keys.get(("hotkeys", key)) or "").upper() != value]
    for key, default in (("custom-width", "3440"), ("custom-resolution", "1440")):
        if cfg.get(("settings", key)) != default:
            changed.append(key)
    for key in ("enable favours", "enable inventory"):
        if cfg.get(("features", key), "1") != "1":
            changed.append(key)
    return "custom " + ", ".join(changed) if changed else "ok"


def bindings(folder):
    # Static inspection only. Never execute the user's Lua configuration.
    files = [folder / "user/poe2.lua", folder / "user/binds.lua", folder / "hyprland.lua"]
    text = "\n".join(p.read_text() for p in files if p.is_file())
    text = re.sub(r"--\[\[.*?\]\]", "", text, flags=re.S)
    text = re.sub(r"(?m)^\s*--.*$", "", text)
    problems = []
    for key, action in (("F2", "poe2-exile-ui --settings"),
                        ("CTRL + code:40", "ee2-poe2-price")):
        blocks = re.findall(r'hl\.bind\(\s*["\']' + re.escape(key) + r'["\'](.*?)(?=hl\.bind\(|\Z)', text, re.S)
        if len(blocks) > 1:
            problems.append("duplicate " + key)
        elif not blocks or action not in blocks[0]:
            problems.append("missing " + key)
    if not re.search(r'exchange_price_key:set_enabled\([^)]*\.class\s*==\s*"gamescope"'
                     r'[^)]*\.title\s*==\s*"Path of Exile 2"', text):
        problems.append("check Ctrl+D focus guard")
    if "exile_settings_key:set_enabled(poe2_active or ee2_active)" not in text:
        problems.append("check F2 focus guard")
    return ", ".join(problems) or "ok"


def exchange(root, home):
    archive = home / ".local/share/exiled-exchange-2/extracted-1.0.104/resources/app.asar"
    wrapper = home / ".local/bin/exiled-exchange-2"
    original = archive.with_suffix(".asar.orig")
    if not any(p.exists() for p in (archive, wrapper, original)):
        return "optional, absent"
    if not original.is_file():
        return "missing app.asar.orig"
    patcher = runpy.run_path(str(root / "desktop/patch-linux-input.py"))
    if patcher["patched_archive"](original) != archive.read_bytes():
        return "changed app.asar"
    if wrapper.read_bytes() != (root / "bin/exiled-exchange-2").read_bytes() or not os.access(wrapper, os.X_OK):
        return "changed wrapper"
    return "ok"


def run(root, data, launcher, market, runtime):
    repo = root.parent
    adapter = data / "integration"
    config = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    try:
        head = git(repo, "rev-parse", "HEAD").decode().strip()
        pin = git(repo, "show", head + ":linux/market-revision").decode().strip()
        if not re.fullmatch("[0-9a-f]{40}", pin):
            raise ValueError
    except (OSError, subprocess.CalledProcessError, ValueError):
        print("Cannot read local HEAD or market-revision")
        return 2

    def check_launcher():
        if not launcher.is_file():
            return "missing"
        return ("ok" if launcher.read_bytes() == git(repo, "show", head + ":linux/bin/poe2-exile-ui")
                and os.access(launcher, os.X_OK) else "changed or not executable")

    checks = {
        "Exile UI revision": lambda: marker(data / "source-commit.txt", head),
        "Launcher": check_launcher,
        "AHK": lambda: compare(tree(repo, head, "Exile UI.ahk", "modules", "data"), data / "app"),
        "Integration": lambda: compare(tree(repo, head, "linux/integration"), adapter, "linux/integration/"),
        "Market revision": lambda: marker(adapter / "market-revision", pin),
        "Market": lambda: compare(tree(market, pin, "src/poe2_market"),
                                  adapter / "poe2_market", "src/poe2_market/"),
        "Active profile": lambda: profile(data / "app"),
        "Exchange": lambda: exchange(root, Path.home()),
        "Hyprland (files only)": lambda: bindings(config / "hypr"),
    }
    for name, digest in runtime.items():
        checks[name] = lambda n=name, d=digest: "ok" if hashlib.sha256((data / n).read_bytes()).hexdigest() == d else "changed"
    status = 0
    for label, check in checks.items():
        try:
            result = check()
        except FileNotFoundError:
            result = "missing"
        except subprocess.CalledProcessError:
            result = "unverified, local Git revision unavailable"
        except (OSError, ValueError, TypeError, KeyError, AttributeError, struct.error, configparser.Error):
            result = "unreadable or invalid"
        print(f"{label}: {result}")
        if result not in ("ok", "optional, absent") and not result.startswith("custom "):
            status = 1
    return status
