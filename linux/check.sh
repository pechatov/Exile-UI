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
