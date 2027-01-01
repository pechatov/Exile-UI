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
# Keep the verified runtime for the optional isolated Wine tests.
python3 -B - "$tmp/build/data" "$repo" <<'PYEND'
import sys
from pathlib import Path
import install

install.dependencies()
stage = Path(sys.argv[1])
stage.parent.mkdir()
install.prepare(stage, sys.argv[2])
PYEND

if command -v wine >/dev/null && command -v bwrap >/dev/null && command -v Xvfb >/dev/null; then
  ./check-wine.sh "$tmp/build/data/autohotkey/AutoHotkeyU64.exe"
elif [[ ${CI:-} == true ]]; then
  echo 'Wine, bubblewrap and Xvfb required in CI' >&2
  exit 1
else
  echo 'Skipping isolated AHK tests (requires wine, bwrap, Xvfb)' >&2
fi
