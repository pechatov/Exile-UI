"""Passive PoE input diagnostics. No grabs, clipboard access or event injection."""
import json
import mmap
import os
from pathlib import Path
import queue
import re
import socket
import struct
import subprocess
import sys
import threading
import time

# Keep these IDs in sync with linux-observe.ahk and the AHK call sites.
WINE = {
    1: ("state", "sample"),
    2: ("alt", "down"), 3: ("alt", "released"), 4: ("alt", "copy"),
    5: ("alt", "target_changed"), 6: ("alt", "busy"), 7: ("alt", "chord"),
    8: ("mouse4", "copy"), 9: ("mouse5", "copy"), 10: ("ctrl_c", "manual"),
    11: ("copy", "cancelled"), 12: ("copy", "sent"), 13: ("copy", "timeout"),
    14: ("modifiers", "restored"), 15: ("modifiers", "idle"),
    16: ("modifiers", "busy"), 17: ("modifiers", "timeout"),
    18: ("copy", "focus_lost"), 19: ("copy", "item_received"), 20: ("copy", "busy"),
    21: ("f1", "handled"), 22: ("f2", "handled"), 24: ("f4", "handled"),
    26: ("f6", "handled"), 27: ("esc", "entered"), 28: ("i", "observed"),
    29: ("esc", "sent"), 30: ("esc", "settings"), 31: ("esc", "held"),
    32: ("copy", "target_changed"), 33: ("copy", "clipboard_changed"), 34: ("copy", "expired"),
    35: ("esc", "passthrough"),
}
FRAME = {40: "alt", 41: "mouse4", 42: "mouse5", 43: "ctrl_c"}
NATIVE = {
    b"expired": ("service", "copy", "expired"),
    b"target_changed": ("service", "copy", "target_changed"),
    b"not_ready": ("service", "copy", "not_ready"),
    b"not_confirmed": ("service", "copy", "not_confirmed"),
    b"invalid_result": ("service", "copy", "invalid_result"),
    b"wine_cancel": ("service", "copy", "cancelled"),
    b"button_busy": ("service", "copy", "busy"),
    b"state_lost": ("service", "state", "unavailable"),
    b"alt_down": ("x11", "alt", "down"), b"alt_up": ("x11", "alt", "released"),
    b"alt_cancel": ("x11", "alt", "cancelled"),
    b"bag8": ("bag", "mouse4", "accepted"), b"bag9": ("bag", "mouse5", "accepted"),
    b"shift": ("overlay", "shift", "restored"),
    b"file": ("exchange", "ctrl_d", "file"),
    b"shortcut": ("exchange", "ctrl_d", "shortcut"),
    b"sent": ("exchange", "ctrl_d", "sent"),
    b"retry": ("exchange", "ctrl_d", "retry"),
    b"cancel": ("exchange", "ctrl_d", "cancelled"),
}
SLOTS = 256
SIZE = 4 + SLOTS * 8
CRED = struct.Struct("3i")


def receive(server):
    data, ancillary, flags, _ = server.recvmsg(16, socket.CMSG_SPACE(CRED.size))
    if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
        return
    for level, kind, payload in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(payload) == CRED.size:
            if CRED.unpack(payload)[1] == os.getuid():
                return NATIVE.get(data)


class Ring:
    """Single Wine writer per mapping. A slow reader skips overwritten records."""
    def __init__(self, path):
        with path.open("rb") as f:
            self.data = mmap.mmap(f.fileno(), SIZE, access=mmap.ACCESS_READ)
        self.last = 0

    def drain(self):
        head, = struct.unpack_from("<I", self.data)
        if head < self.last or head - self.last > SLOTS:
            yield None
            self.last = max(0, head - SLOTS)
        while self.last < head:
            offset = 4 + self.last % SLOTS * 8
            seq, code, mask, focused, hook = struct.unpack_from("<IBBBB", self.data, offset)
            self.last += 1
            if seq == self.last and code in FRAME and hook == 0:
                # The frame record uses the middle two bytes for elapsed ms.
                yield code, mask | (focused << 8), None, None
            elif (seq != self.last or code not in WINE or mask > 63 or hook > 63 or focused > 1):
                yield None
            else:
                yield code, mask, bool(focused), hook


def gamescope_focus(text):
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    matches = re.findall(r"(?m)^(?:\[[^\n\]]+\][ \t]*)*(?:focus:[ \t]*)?Global keyboard focus window:[ \t]*"
                         r"(?:none|0x[0-9a-fA-F]+ \((.*)\)(?: appID=\d+)?)[ \t]*$", text)
    return matches[-1] == "Path of Exile 2" if matches else None


def read_gamescope(log):
    # Some versions print focus_info from the compositor, after the client
    # has exited. A previous request's answer must never satisfy this probe.
    try:
        offset = log.stat().st_size
    except OSError:
        offset = None
    result = gamescope_focus(probe("gamescopectl", "focus_info"))
    if result is not None or offset is None:
        return result
    with log.open("rb") as stream:
        stream.seek(offset)
        data = b""
        for _ in range(12):
            data += stream.read(65536 - len(data))
            if b"Global keyboard focus window:" in data:
                complete = data.rpartition(b"\n")[0].decode(errors="replace")
                result = gamescope_focus(complete)
                if result is not None:
                    return result
            time.sleep(0.01)
    return None


def desktop_focus(hdr):
    info = json.loads(probe("hyprctl", "-j", "activewindow"))
    if hdr:
        return info.get("class") == "gamescope" and info.get("title") == "Path of Exile 2"
    return info.get("title") in ("Path of Exile 2", "ExileUI - Wine desktop")


def probe(*args):
    return subprocess.check_output(args, timeout=0.3, stderr=subprocess.DEVNULL, text=True)


class XState:
    def __init__(self, hdr):
        from Xlib import display, XK
        self.display = display.Display(os.environ["DISPLAY"])
        self.hdr = hdr
        self.codes = [self.display.keysym_to_keycode(getattr(XK, "XK_" + name))
                      for name in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R")]
        self.window = None
        self.interrupted = False

    def sample(self):
        from Xlib import X, error

        window = self.display.get_input_focus().focus
        # A popup can take and return focus entirely between two queries.
        # Subscribe only to focus changes, never to key or pointer events.
        self.interrupted = False
        while self.display.pending_events():
            event = self.display.next_event()
            if (event.type == X.FocusOut and event.window == self.window
                    and event.mode in (X.NotifyNormal, X.NotifyWhileGrabbed)):
                self.interrupted = True
        if self.window != window:
            if self.window is not None:
                self.window.change_attributes(event_mask=0, onerror=error.CatchError(error.BadWindow))
                self.window = None
                self.interrupted = True
            if not hasattr(window, "get_wm_name"):
                return False, None
            title = window.get_wm_name()
            if self.hdr:
                active = (title == "Path of Exile 2" and
                          (window.get_wm_class() or ("",))[-1] == "steam_app_2694490")
            else:
                active = title in ("Path of Exile 2", "ExileUI - Wine desktop")
            if active:
                window.change_attributes(event_mask=X.FocusChangeMask)
                self.window = window
                if self.display.get_input_focus().focus != window:
                    return False, None
        if self.window is None or not all(self.codes):
            return self.window is not None, None
        keys = self.display.query_keymap()
        mask = sum(1 << i for i, code in enumerate(self.codes) if keys[code // 8] & (1 << (code % 8)))
        return True, mask


class Trace:
    """Compare recent samples, keeping unknown distinct from loss of focus."""
    def __init__(self, output, hdr):
        self.output = output
        self.start = time.monotonic()
        self.sources = {"hyprland": 0.8, "x11": 0.2, "wine": 0.25}
        if hdr:
            self.sources["gamescope"] = 0.8
        self.samples = {}
        self.alt_start = None
        self.alt_lost = False
        self.alt_unknown = False
        self.mismatch = None
        self.last_request = None
        self.request_time = None

    def emit(self, source, command, result, **fields):
        record = dict(ms=round((time.monotonic() - self.start) * 1000),
                      source=source, command=command, result=result, **fields)
        print(json.dumps(record, separators=(",", ":")), file=self.output, flush=True)

    def sample(self, source, focused, mask=None, hook=None, *, at=None, interrupted=False):
        now = time.monotonic()
        if at is None:
            at = now
        if interrupted and focused:
            self.sample(source, False, at=at)
        if now - at > self.sources[source]:
            focused = mask = hook = None
        state = (focused, mask, hook)
        previous = self.samples.get(source)
        self.samples[source] = (at, state)
        if not previous or previous[1] != state:
            self.emit(source, "state", "unknown" if focused is None else "sample",
                      focus=focused, mask=mask, hook=hook)
        if self.alt_start is not None:
            if focused is False:
                self.alt_lost = True
            if focused is None or (previous and at - previous[0] > self.sources[source]):
                self.alt_unknown = True

    def expire(self):
        now = time.monotonic()
        for name, max_age in self.sources.items():
            if name in self.samples and now - self.samples[name][0] > max_age:
                self.sample(name, None)
        if self.alt_start is not None and now - self.alt_start > 10:
            self.emit("observer", "alt", "incomplete")
            self.alt_start = None
            self.alt_lost = False
            self.alt_unknown = False
        masks = [self.samples.get(name, (0, (None, None)))[1][1] for name in ("wine", "x11")]
        diff = None if None in masks else masks[0] ^ masks[1]
        if self.mismatch and diff != self.mismatch[0]:
            self.emit("observer", "modifiers", "gap" if diff is None else "changed",
                      mask=self.mismatch[0], delay_ms=round((now - self.mismatch[1]) * 1000))
            self.mismatch = None
        if diff and not self.mismatch:
            self.mismatch = (diff, now)
            self.emit("observer", "modifiers", "disagree", mask=diff)

    def prediction(self, command="alt"):
        states = [self.samples.get(s, (0, (None, None, None)))[1] for s in self.sources]
        if (command == "alt" and self.alt_lost) or any(s[0] is False for s in states):
            return "focus_lost"
        if (command == "alt" and self.alt_unknown) or any(s[0] is None for s in states):
            return "unknown"
        wine, x11 = (self.samples[s][1][1] for s in ("wine", "x11"))
        if None in (wine, x11):
            return "unknown"
        if wine != x11:
            return "disagree"
        return "held" if wine else "ready"

    def wine(self, source, event):
        if event is None:
            self.emit(source, "state", "gap")
            if source == "wine":
                self.sample(source, None)
                self.alt_start = None
                self.alt_lost = False
                self.alt_unknown = True
            return
        code, mask, focused, hook = event
        if code in FRAME:
            self.emit(source, FRAME[code], "frame_ready", delay_ms=mask)
            return
        if source == "wine":
            self.sample(source, focused, mask, hook)
        if code == 1:
            return
        command, result = WINE[code]
        if code == 2:
            self.expire()
            self.alt_start = time.monotonic()
            focus = [self.samples.get(name, (0, (None,)))[1][0] for name in self.sources]
            self.alt_lost = False in focus
            self.alt_unknown = None in focus
        fields = {}
        if code in (4, 5, 6, 7, 8, 9):
            self.expire()
            if command == "alt" and self.alt_start is None:
                self.alt_unknown = True
            fields["prediction"] = self.prediction(command)
            if command == "alt":
                if self.alt_start is not None:
                    fields["delay_ms"] = round((time.monotonic() - self.alt_start) * 1000)
                self.alt_start = None
                self.alt_lost = False
                self.alt_unknown = False
        self.emit(source, command, result, **fields)

    def native(self, source, command, result):
        extra = {}
        if source == "x11" and command == "alt" and result == "cancelled":
            self.alt_start = None
        if source == "x11" and command == "alt" and result == "down":
            self.expire()
            self.alt_start = time.monotonic()
            focus = [self.samples.get(name, (0, (None,)))[1][0] for name in self.sources]
            self.alt_lost = False in focus
            self.alt_unknown = None in focus
        if command == "ctrl_d" and result in ("file", "shortcut"):
            now = time.monotonic()
            self.expire()
            extra["prediction"] = self.prediction(command)
            if self.last_request is not None:
                extra["interval_ms"] = round((now - self.last_request) * 1000)
            self.last_request = now
            self.request_time = now
        if command == "ctrl_d" and result in ("sent", "cancelled") and self.request_time is not None:
            extra["delay_ms"] = round((time.monotonic() - self.request_time) * 1000)
            self.request_time = None
        self.emit(source, command, result, **extra)


def poll(samples, source, read, period):
    # Keep Xlib and desktop IPC off the event reader. Never dump subprocess output.
    dropped = False
    while True:
        at = time.monotonic()
        try:
            focus, mask, *extra = read()
        except Exception:
            focus, mask, extra = None, None, []
        try:
            if dropped:
                samples.put_nowait((source, None, None, at, False))
            samples.put_nowait((source, focus, mask, at, bool(extra and extra[0])))
            dropped = False
        except queue.Full:
            dropped = True
        time.sleep(period if focus is not None else 1)


def observe(folder, server, output, hdr):
    trace = Trace(output, hdr)
    for source in trace.sources:
        trace.sample(source, None)
    rings = {name: Ring(folder / name) for name in ("wine", "ui")}
    samples = queue.Queue(maxsize=128)
    x = None

    def read_x():
        nonlocal x
        try:
            if x is None:
                x = XState(hdr)
            return (*x.sample(), x.interrupted)
        except Exception:
            if x is not None:
                x.display.close()
            x = None
            raise

    probes = {"x11": (read_x, 0.025), "hyprland": (lambda: (desktop_focus(hdr), None), 0.2)}
    if hdr:
        log = Path(output.name).with_name("gamescope.log")
        probes["gamescope"] = (lambda: (read_gamescope(log), None), 0.2)
    for source, (read, period) in probes.items():
        threading.Thread(target=poll, args=(samples, source, read, period), daemon=True).start()
    server.settimeout(0.01)
    runtime = os.getenv("XDG_RUNTIME_DIR")
    price = Path(runtime) / "ee2-poe2-price" if hdr and runtime else None
    price_time = None
    # Exit if the parent disappears. Never attach to a subsequent game session.
    parent = os.getppid()
    while parent != 1 and os.getppid() == parent:
        if price is not None:
            # Observe the Hyprland request even if Electron never responds.
            try:
                modified = price.stat().st_mtime_ns
                if price_time is not None and price_time != modified:
                    trace.emit("hyprland", "ctrl_d", "request")
                price_time = modified
            except OSError:
                price_time = None
        try:
            event = receive(server)
            if event:
                trace.native(*event)
        except TimeoutError:
            pass
        while not samples.empty():
            source, focus, mask, at, interrupted = samples.get_nowait()
            trace.sample(source, focus, mask, at=at, interrupted=interrupted)
        for source, ring in rings.items():
            for event in ring.drain():
                trace.wine(source, event)
        trace.expire()


def main():
    folder = Path(sys.argv[1])
    os.umask(0o077)
    with socket.socket(fileno=int(sys.argv[4])) as server:
        with open(sys.argv[2], "x", encoding="ascii") as output:
            observe(folder, server, output, sys.argv[3] == "hdr")


if __name__ == "__main__":
    main()
