"""Copy a hovered PoE item after Gamescope returns the shortcut to the game."""

import json
import subprocess
import sys
import time

from input_events import report


def host_active():
    info = json.loads(subprocess.check_output(["hyprctl", "-j", "activewindow"], timeout=0.25))
    return info.get("class") == "gamescope" and info.get("title") == "Path of Exile 2"


def copy_item(sample, send, modifiers, deadline):
    # The X11 shortcut grab lasts until physical D-up. Releasing Ctrl during
    # a synthetic chord can also clear Gamescope's entire modifier mask.
    while time.monotonic() < deadline:
        state = sample()
        if state is None:
            return False
        if state == (False, 0) and host_active() and sample() == state:
            break
        time.sleep(0.01)
    else:
        return False

    held = []
    try:
        mask = 0
        for key, bit in modifiers:
            if sample() != (False, mask) or time.monotonic() >= deadline:
                return False
            send(key, True)
            held.append(key)
            mask |= bit
            time.sleep(0.025)
        if sample() != (False, mask) or time.monotonic() >= deadline:
            return False
        send("c", True)
        held.append("c")
        time.sleep(0.045)
        return True
    finally:
        for key in reversed(held):
            send(key, False)


def copy_with_fallback(sample, send, modifiers, deadline, owner):
    previous = owner()
    if not copy_item(sample, send, modifiers, deadline):
        return False
    if len(modifiers) == 1:
        return True

    # With Favours open, inventory currency can ignore the advanced copy.
    # Wine takes ownership of CLIPBOARD when it has supplied the item.
    for _ in range(10):
        time.sleep(0.02)
        if owner() != previous or sample() != (False, 0):
            return True
    if time.monotonic() >= deadline or owner() != previous:
        return True
    report(b"retry")
    return copy_item(sample, send, modifiers[:1], deadline)


def pointer_sample(game, display, shortcut):
    # Electron can cache the last position over its own overlay. Compare
    # positions from the same Gamescope X server throughout the shortcut.
    from Xlib import X

    start = game.query_pointer()

    def sample():
        pos = game.query_pointer()
        if (display.get_input_focus().focus != game or abs(pos.root_x - start.root_x) > 24
                or abs(pos.root_y - start.root_y) > 24):
            return None
        keys = display.query_keymap()
        down = bool(keys[shortcut // 8] & (1 << (shortcut % 8)))
        return down, pos.mask & ~(X.LockMask | X.Mod2Mask)

    return sample


def main(show_mods, deadline):
    from Xlib import X, XK, display
    from Xlib.ext import xtest

    d = display.Display()
    game = d.get_input_focus().focus
    if (game in (X.NONE, X.PointerRoot) or game.get_wm_name() != "Path of Exile 2"
            or (game.get_wm_class() or ("",))[-1] != "steam_app_2694490"):
        return False

    def code(key):
        return d.keysym_to_keycode(XK.string_to_keysym(key))

    sample = pointer_sample(game, d, code("d"))

    def send(key, pressed):
        xtest.fake_input(d, X.KeyPress if pressed else X.KeyRelease, code(key))
        d.sync()

    modifiers = [("Control_R", X.ControlMask)]
    if "Alt" in show_mods:
        modifiers.append(("Alt_R", X.Mod1Mask))
    if "Shift" in show_mods:
        modifiers.append(("Shift_R", X.ShiftMask))
    clipboard = d.intern_atom("CLIPBOARD")
    return copy_with_fallback(sample, send, modifiers, deadline, lambda: d.get_selection_owner(clipboard))


if __name__ == "__main__":
    report(b"file" if sys.argv[3:] == ["file"] else b"shortcut")
    remaining = int(sys.argv[2]) / 1000 - time.time()
    if not main(sys.argv[1], time.monotonic() + remaining):
        report(b"cancel")
        sys.exit("Exchange cancelled Ctrl+D before sending C")
    report(b"sent")
