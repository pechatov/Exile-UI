#!/usr/bin/env bash
# Use the same revision as the installer, independent of other Python installs.
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
repo=${1:-https://github.com/pechatov/poe2-market.git}
python3 -B - "$tmp/market" "$repo" <<'PY'
from pathlib import Path
import sys
import install

install.checkout(Path(sys.argv[1]), sys.argv[2], Path("market-revision").read_text().strip())
PY
export XDG_STATE_HOME="$tmp/state" XDG_CACHE_HOME="$tmp/cache" XDG_CONFIG_HOME="$tmp/config" XDG_DATA_HOME="$tmp/data"
PYTHONPATH="integration:$tmp/market/src" python3 -B -m unittest discover -s tests
./install.py --check --market-repo "$repo"

# Real AutoHotkey load check: /iLib alone misses Hotkey, If expression mismatches.
ahk="${EXILE_UI_AHK:-$HOME/.local/share/exile-ui/autohotkey/AutoHotkeyU64.exe}"
if command -v wine >/dev/null 2>&1 && [[ -f "$ahk" ]]; then
  python3 -B - "$tmp" "$ahk" <<'PY'
import os, shutil, subprocess, sys
from pathlib import Path

tmp = Path(sys.argv[1])
ahk = sys.argv[2]
repo = Path.cwd().parent
stage = tmp / "ahk-stage"
app = stage / "app"
integ = stage / "integration"
app.mkdir(parents=True)
shutil.copy2(repo / "Exile UI.ahk", app / "Exile UI.ahk")
shutil.copytree(repo / "modules", app / "modules")
shutil.copytree(repo / "data", app / "data")
shutil.copytree(repo / "linux/integration", integ)

env = dict(os.environ, WINEPREFIX=str(tmp / "wine"), WINEDEBUG="-all", WINEDLLOVERRIDES="mscoree,mshtml=", DISPLAY="")
shutil.copy2(repo / "linux/tests/profiles.ahk", app)
(app / "profile-test.tmp").touch()
result = subprocess.run(["wine", ahk, "/ErrorStdOut", "profiles.ahk"], cwd=app, env=env,
                        capture_output=True, text=True, timeout=45)
if result.returncode or "profile tests OK" not in result.stdout:
    sys.exit(f"Profile tests failed ({result.returncode}): {result.stdout}\n{result.stderr}")
print(result.stdout)
shutil.copy2(repo / "linux/tests/interaction.ahk", integ)
(integ / "interaction-test.tmp").touch()
result = subprocess.run(["wine", ahk, "/ErrorStdOut", "interaction.ahk"], cwd=integ, env=env,
                        capture_output=True, text=True, timeout=30)
if result.returncode or "interaction tests OK" not in result.stdout:
    sys.exit(f"Interaction tests failed ({result.returncode}): {result.stdout}\n{result.stderr}")
print(result.stdout)
for rel, wait in [
    ("app/Exile UI.ahk", 18),
    ("app/modules/_secondary thread.ahk", 8),
    ("integration/linux-inventory.ahk", 8),
    ("integration/watch-overlay.ahk", 8),
]:
    try:
        r = subprocess.run(
            ["wine", ahk, "/ErrorStdOut", str(stage / rel)],
            cwd=str(app),
            env=env,
            capture_output=True,
            text=True,
            timeout=wait,
        )
        if r.returncode == 2 or "Error" in r.stderr or "==>" in r.stderr:
            sys.stderr.write(f"AHK load failed for {rel} (rc={r.returncode}):\n{r.stderr}\n")
            sys.exit(1)
    except subprocess.TimeoutExpired as exc:
        err = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        if "==>" in err:
            sys.stderr.write(f"AHK load error in {rel}:\n{err}\n")
            sys.exit(1)
print("AHK load check OK")
PY
fi
