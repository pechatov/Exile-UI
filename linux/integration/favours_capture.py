"""Read Favours regions from Hyprland when Gamescope bypasses Wine's framebuffer."""

import io
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import time
from fractions import Fraction

from PIL import Image

from favours_overlay import GamescopeOverlay, ORIGIN

log = logging.getLogger(__name__)
REGIONS = {
    "title": (920, 180, 788, 108),
    "footer": (1090, 1070, 336, 4),
    "defer": (1695, 440, 1, 501),
    "grid": (*ORIGIN, 843, 703),
}


def hyprctl(command):
    return json.loads(subprocess.check_output(["hyprctl", "-j", command], timeout=0.5))


def host_socket():
    instance = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if not instance or not os.getenv("GAMESCOPE_WAYLAND_DISPLAY"):
        return None
    if not shutil.which("grim"):
        log.warning("Favours capture in Gamescope requires grim")
        return None
    for entry in hyprctl("instances"):
        if entry["instance"] == instance:
            return entry["wl_socket"]
    return None


def game_rect(region):
    if region in REGIONS:
        return REGIONS[region]
    match = re.fullmatch(r"rect_(\d{1,4})_(\d{1,4})_(\d{1,4})_(\d{1,4})", region)
    if match:
        x, y, w, h = map(int, match.groups())
        if w and h and x + w <= 3440 and y + h <= 1440:
            return x, y, w, h
    return None


def game_active(window):
    return (
        window.get("class") == "gamescope"
        and window.get("title") == "Path of Exile 2"
        and bool(window.get("fullscreen"))
    )


def capture_area(window, region):
    if not game_active(window):
        return None
    width, height = window["size"]
    if width <= 0 or height <= 0 or width * 1440 != height * 3440:
        return None
    ox, oy = window["at"]
    rect = game_rect(region)
    if not rect:
        return None
    x, y, w, h = rect
    # Align both edges to whole logical pixels to avoid resampling thin borders.
    scale = Fraction(3440, width)
    p, q = scale.numerator, scale.denominator
    left, top = x // p, y // p
    cols, rows = (x + w + p - 1) // p - left, (y + h + p - 1) // p - top
    area = f"{ox + left * q},{oy + top * q} {cols * q}x{rows * q}"
    dx, dy = x % p, y % p
    return area, str(float(scale)), (cols * p, rows * p), (dx, dy, dx + w, dy + h)


def hdr_gain():
    # Gamescope stores a float as an X11 CARDINAL. The reference colours are SDR.
    raw = subprocess.check_output(
        ["xprop", "-root", "-notype", "GAMESCOPE_HDR_INPUT_GAIN"], timeout=0.5
    )
    if b"=" not in raw:
        return 1.0
    return struct.unpack("=f", struct.pack("=I", int(raw.split(b"=")[1])))[0]


def capture(socket, region):
    target = capture_area(hyprctl("activewindow"), region)
    if not target:
        return None
    area, scale, size, crop = target
    data = subprocess.check_output(
        ["grim", "-g", area, "-s", scale, "-t", "ppm", "-"],
        env=dict(os.environ, WAYLAND_DISPLAY=socket),
        timeout=0.5,
    )
    with Image.open(io.BytesIO(data)) as shot:
        if shot.size != size:
            return None
        image = shot.crop(crop)
    gain = hdr_gain()
    if 0 < gain <= 8 and gain != 1:
        # Undo the display gain on the copy only. Keep clipped highlights white.
        factor = gain ** (-1 / 2.2)
        image = image.point(lambda v: round(v * factor) if v < 255 else 255)
    return image


def respond(request, socket):
    region = request.stem.rsplit("-", 1)[-1]
    if not game_rect(region):
        return
    output = request.with_suffix(".bmp")
    if output.exists():
        return
    tmp = request.with_suffix(".tmp")
    try:
        image = capture(socket, region)
        if image is None:
            tmp.write_bytes(b"")
        else:
            image.save(tmp, "BMP")
    except (OSError, ValueError, subprocess.SubprocessError):
        log.warning("Failed to capture Favours %s", region, exc_info=True)
        tmp.write_bytes(b"")
    tmp.replace(output)
    if not request.exists():
        output.unlink(missing_ok=True)


def game_focused():
    try:
        return game_active(hyprctl("activewindow"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def respond_modifiers(request, display):
    """Check for released modifiers in the focused Gamescope session."""
    from Xlib import X, error

    idle = False
    try:
        # Holding Shift in combat should not launch hyprctl every timer tick.
        root = display.screen().root
        ignored = X.LockMask | X.Mod2Mask
        if not (root.query_pointer().mask & ~ignored) and game_focused():
            game = display.get_input_focus().focus
            if (game not in (X.NONE, X.PointerRoot) and game.get_wm_name() == "Path of Exile 2"
                    and (game.get_wm_class() or ("",))[-1] == "steam_app_2694490"):
                # Recheck after the subprocess in case a press arrived meanwhile.
                idle = not (root.query_pointer().mask & ~ignored)
    except (OSError, ValueError, subprocess.SubprocessError, error.XError):
        pass
    try:
        request.replace(request.with_suffix(".idle" if idle else ".busy"))
    except FileNotFoundError:
        pass  # The request expired or the inventory closed.


def serve_capture(spool):
    try:
        socket = host_socket()
    except (OSError, ValueError, subprocess.SubprocessError):
        log.warning("Cannot find the Hyprland display for Favours", exc_info=True)
        return
    if not socket:
        return
    folder = spool / "favours" / "wayland"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = folder / "overlay"
    overlay = None
    try:
        try:
            overlay = GamescopeOverlay()
            overlay.watch_windows(folder)
            marker.touch()
        except Exception:
            log.exception("Cannot open Gamescope overlay, falling back to Wine")
        while folder.is_dir():
            # Remove old labels before serving a new F4 capture.
            if overlay:
                try:
                    overlay.route_windows()
                    overlay.restore_shift(game_focused)
                    overlay.update(folder.parent)
                except Exception:
                    log.exception("Gamescope overlay failed, falling back to Wine")
                    marker.unlink(missing_ok=True)
                    overlay.close()
                    overlay = None
            for request in folder.glob("*.grab"):
                if overlay and request.name.endswith("-modifiers.grab"):
                    respond_modifiers(request, overlay.display)
                else:
                    respond(request, socket)
            time.sleep(0.025)
    finally:
        marker.unlink(missing_ok=True)
        if overlay:
            overlay.close()
