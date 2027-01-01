#!/usr/bin/env bash
# Never fall back to the desktop display, shared wineserver or user prefix.
set -euo pipefail
ahk=$(realpath "${1:-${EXILE_UI_AHK:-$HOME/.local/share/exile-ui/autohotkey/AutoHotkeyU64.exe}}")
cd "$(dirname "$0")/.."
xvfb=$(command -v Xvfb)
test -x "$xvfb"
test -f "$ahk"
mounts=()
for path in /usr /bin /lib /lib64 /etc/fonts /etc/ld.so.cache /etc/alternatives /var/cache/fontconfig; do
    if [[ -e $path ]]; then mounts+=(--ro-bind "$path" "$path"); fi
done
for path in "Exile UI.ahk" modules data linux/integration linux/tests; do
    mounts+=(--ro-bind "$PWD/$path" "/src/$path")
done
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
    "${mounts[@]}" --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/home \
    --ro-bind "$ahk" /AutoHotkeyU64.exe --ro-bind "$xvfb" /Xvfb \
    --setenv PATH /usr/bin:/bin --setenv HOME /tmp/home --setenv LANG C.UTF-8 \
    --setenv DISPLAY :91 --chdir /tmp /bin/bash -ec '
        mkdir -m 1777 /tmp/.X11-unix
        touch /tmp/isolated-input-test
        /Xvfb "$DISPLAY" -screen 0 1280x720x24 -nolisten tcp -noreset -extension GLX &
        for i in {1..100}; do
            if xprop -root >/dev/null 2>&1; then exec python3 -u -B /src/linux/tests/wine_check.py; fi
            sleep .05
        done
        echo "Private X server did not start" >&2
        exit 1
    '
