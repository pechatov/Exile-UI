#!/usr/bin/env python3
"""Passive, read-only input & focus diagnostic logger for Hyprland + XWayland (:0).

Logs:
  1. Hyprland compositor focus/window/monitor/workspace events (.socket2.sock)
  2. XWayland (:0) XRecord wire events: KeyPress, KeyRelease, ButtonPress,
     ButtonRelease, FocusIn, FocusOut (with Grab/Ungrab mode & window title)
  3. Automatic anomaly markers when focus changes while keys are held or when
     press/release events are unbalanced.

Zero grabs, zero hooks, zero input modification. Safe to run alongside PoE 2.
"""
import collections
import ctypes
import datetime
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

LOG_PATH = Path(
    os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")
) / "exile-ui/diagnostics/input-trace.log"
DISPLAY_NAME = os.environ.get("DISPLAY", ":0").encode()

FOCUS_MODES = {0: "Normal", 1: "Grab", 2: "Ungrab", 3: "WhileGrabbed"}
FOCUS_DETAILS = {
    0: "Ancestor",
    1: "Virtual",
    2: "Inferior",
    3: "Nonlinear",
    4: "NonlinearVirtual",
    5: "Pointer",
    6: "PointerRoot",
    7: "None",
}

# --- ctypes declarations for libX11 + libXtst (XRecord) ---
libx11 = ctypes.CDLL("libX11.so.6")
libxtst = ctypes.CDLL("libXtst.so.6")

c_void_p = ctypes.c_void_p
c_ulong = ctypes.c_ulong
c_uint = ctypes.c_uint
c_int = ctypes.c_int
c_ubyte = ctypes.c_ubyte
c_ushort = ctypes.c_ushort
c_char_p = ctypes.c_char_p


class XRecordRange8(ctypes.Structure):
    _fields_ = [("first", c_ubyte), ("last", c_ubyte)]


class XRecordRange16(ctypes.Structure):
    _fields_ = [("first", c_ushort), ("last", c_ushort)]


class XRecordExtRange(ctypes.Structure):
    _fields_ = [("ext_major", XRecordRange8), ("ext_minor", XRecordRange16)]


class XRecordRange(ctypes.Structure):
    _fields_ = [
        ("core_requests", XRecordRange8),
        ("core_replies", XRecordRange8),
        ("ext_requests", XRecordExtRange),
        ("ext_replies", XRecordExtRange),
        ("delivered_events", XRecordRange8),
        ("device_events", XRecordRange8),
        ("errors", XRecordRange8),
        ("client_started", c_int),
        ("client_died", c_int),
    ]


class XRecordInterceptData(ctypes.Structure):
    _fields_ = [
        ("id_base", c_ulong),
        ("server_time", c_ulong),
        ("client_seq", c_ulong),
        ("category", c_int),
        ("client_swapped", c_int),
        ("data", ctypes.POINTER(c_ubyte)),
        ("data_len", c_ulong),
    ]


XRecordInterceptProc = ctypes.CFUNCTYPE(
    None, c_void_p, ctypes.POINTER(XRecordInterceptData)
)

libx11.XOpenDisplay.argtypes = [c_char_p]
libx11.XOpenDisplay.restype = c_void_p
libx11.XCloseDisplay.argtypes = [c_void_p]
libx11.XCloseDisplay.restype = c_int
libx11.XFlush.argtypes = [c_void_p]
libx11.XSync.argtypes = [c_void_p, c_int]
libx11.XFree.argtypes = [c_void_p]
libx11.XkbKeycodeToKeysym.argtypes = [c_void_p, c_ubyte, c_uint, c_uint]
libx11.XkbKeycodeToKeysym.restype = c_ulong
libx11.XKeysymToString.argtypes = [c_ulong]
libx11.XKeysymToString.restype = c_char_p
libx11.XGetInputFocus.argtypes = [
    c_void_p,
    ctypes.POINTER(c_ulong),
    ctypes.POINTER(c_int),
]
libx11.XQueryKeymap.argtypes = [c_void_p, ctypes.c_char * 32]
libx11.XFetchName.argtypes = [c_void_p, c_ulong, ctypes.POINTER(c_char_p)]
libx11.XFetchName.restype = c_int
libx11.XSetErrorHandler.argtypes = [ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)]
libx11.XInitThreads.argtypes = []
libx11.XInitThreads.restype = c_int
libx11.XInitThreads()

libxtst.XRecordQueryVersion.argtypes = [
    c_void_p,
    ctypes.POINTER(c_int),
    ctypes.POINTER(c_int),
]
libxtst.XRecordQueryVersion.restype = c_int
libxtst.XRecordAllocRange.argtypes = []
libxtst.XRecordAllocRange.restype = ctypes.POINTER(XRecordRange)
libxtst.XRecordCreateContext.argtypes = [
    c_void_p,
    c_int,
    ctypes.POINTER(c_ulong),
    c_int,
    ctypes.POINTER(ctypes.POINTER(XRecordRange)),
    c_int,
]
libxtst.XRecordCreateContext.restype = c_ulong
libxtst.XRecordEnableContext.argtypes = [
    c_void_p,
    c_ulong,
    XRecordInterceptProc,
    c_void_p,
]
libxtst.XRecordEnableContext.restype = c_int
libxtst.XRecordDisableContext.argtypes = [c_void_p, c_ulong]
libxtst.XRecordDisableContext.restype = c_int
libxtst.XRecordFreeContext.argtypes = [c_void_p, c_ulong]
libxtst.XRecordFreeContext.restype = c_int
libxtst.XRecordFreeData.argtypes = [ctypes.POINTER(XRecordInterceptData)]

# Swallow benign BadWindow errors when querying transient X11 window names.
_ERROR_HANDLER = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)(lambda d, e: 0)
libx11.XSetErrorHandler(_ERROR_HANDLER)


def ts():
    return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]


def fmt_mods(state):
    parts = []
    if state & 0x01:
        parts.append("Shift")
    if state & 0x04:
        parts.append("Ctrl")
    if state & 0x08:
        parts.append("Alt")
    if state & 0x40:
        parts.append("Super")
    if state & 0x100:
        parts.append("M1")
    if state & 0x200:
        parts.append("M2")
    if state & 0x400:
        parts.append("M3")
    return "+".join(parts) if parts else "-"


class InputLogger:
    def __init__(self, log_path: Path):
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path = log_path
        self.fp = log_path.open("a", encoding="utf-8", buffering=1)
        self.lock = threading.Lock()
        self.x11_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.stop_event = threading.Event()

        # Shared key/button state observed on X11 (:0)
        self.held_keys = {}  # keycode -> (mono_ts, x11_time, name, win)
        self.held_buttons = {}  # button -> (mono_ts, x11_time, win)
        self.pending_release = {}  # keycode -> (x11_time, mono_ts, name, state, win, rx, ry, se)
        self.repeat_counts = collections.Counter()
        self.last_hypr_active = ""
        self.last_x11_focus = 0

        # Control display for keycode lookup, window names, and XQueryKeymap
        self.ctrl_dpy = libx11.XOpenDisplay(DISPLAY_NAME)
        self.data_dpy = libx11.XOpenDisplay(DISPLAY_NAME)
        if not self.ctrl_dpy or not self.data_dpy:
            raise RuntimeError(f"Could not open X11 display {DISPLAY_NAME!r}")
        self.record_ctx = 0
        self.key_names = {}
        self.win_names = {}

    def write(self, tag, msg):
        line = f"{ts()} [{tag}] {msg}\n"
        with self.lock:
            self.fp.write(line)
            self.fp.flush()

    def key_name(self, keycode):
        name = self.key_names.get(keycode)
        if name is None:
            with self.x11_lock:
                sym = libx11.XkbKeycodeToKeysym(self.ctrl_dpy, keycode, 0, 0)
                raw = libx11.XKeysymToString(sym) if sym else None
            name = raw.decode("ascii", "replace") if raw else f"kc{keycode}"
            self.key_names[keycode] = name
        return name

    def win_name(self, wid):
        if wid == 0:
            return "0x0"
        cached = self.win_names.get(wid)
        if cached is not None:
            return cached
        ptr = c_char_p()
        name = ""
        with self.x11_lock:
            if libx11.XFetchName(self.ctrl_dpy, wid, ctypes.byref(ptr)) and ptr.value:
                name = ptr.value.decode("utf-8", "replace")
                libx11.XFree(ptr)
        label = f"{hex(wid)}({name[:24]})" if name else hex(wid)
        if name:
            self.win_names[wid] = label
        return label

    def query_x11_state(self):
        buf = (ctypes.c_char * 32)()
        foc = c_ulong(0)
        rev = c_int(0)
        with self.x11_lock:
            libx11.XQueryKeymap(self.ctrl_dpy, buf)
            libx11.XGetInputFocus(self.ctrl_dpy, ctypes.byref(foc), ctypes.byref(rev))
        down = []
        raw = bytes(buf)
        for kc in range(8, 256):
            if raw[kc >> 3] & (1 << (kc & 7)):
                down.append(self.key_name(kc))
        return down, self.win_name(foc.value)

    def held_summary(self):
        with self.state_lock:
            ks = [v[2] for v in self.held_keys.values()]
            bs = [f"Btn{b}" for b in sorted(self.held_buttons)]
        return ",".join(ks + bs) or "none"

    def flush_pending_releases(self, now_mono=None):
        if now_mono is None:
            now_mono = time.monotonic()
        to_log = []
        with self.state_lock:
            expired = [
                kc
                for kc, info in list(self.pending_release.items())
                if now_mono - info[1] >= 0.008
            ]
            for kc in expired:
                xtime, mono_t, name, state, wid, rx, ry, se = self.pending_release.pop(kc)
                reps = self.repeat_counts.pop(kc, 0)
                prev = self.held_keys.pop(kc, None)
                to_log.append((kc, mono_t, name, state, wid, rx, ry, se, reps, prev))
        for kc, mono_t, name, state, wid, rx, ry, se, reps, prev in to_log:
            dur = f"{(mono_t - prev[0]) * 1000:.0f}ms" if prev else "NO_PRESS"
            extra = f" repeats={reps}" if reps else ""
            se_tag = " SEND_EVENT" if se else ""
            self.write(
                "X11",
                f"KeyUp   {name:<12s} kc={kc:<3d} held={dur:<8s} mod={fmt_mods(state)} "
                f"win={self.win_name(wid)} pos=({rx},{ry}){extra}{se_tag}",
            )
            if prev is None:
                self.write(
                    "ANOMALY",
                    f"RELEASE_WITHOUT_PRESS key={name} kc={kc} win={self.win_name(wid)} hypr={self.last_hypr_active}",
                )

    def on_xrecord(self, _closure, data_ptr):
        data = data_ptr.contents
        try:
            if data.category != 0 or data.data_len < 8:  # XRecordFromServer == 0
                return
            raw = ctypes.string_at(data.data, data.data_len * 4)
            now = time.monotonic()
            for off in range(0, len(raw), 32):
                if off + 32 > len(raw):
                    break
                ev_byte = raw[off]
                se = bool(ev_byte & 0x80)
                ev_type = ev_byte & 0x7F
                detail = raw[off + 1]

                if ev_type in (2, 3):  # KeyPress, KeyRelease
                    xtime, _root, ev_win, _child, rx, ry, _ex, _ey, state = struct.unpack_from(
                        "<IIIIhhhhH", raw, off + 4
                    )
                    name = self.key_name(detail)
                    if ev_win != 0:
                        # Delivered KeyPress/KeyRelease (shows which X11 client window actually got it)
                        if ev_type == 3:
                            self.write(
                                "X11-DEL",
                                f"KeyUp   {name:<12s} kc={detail:<3d} xtime={xtime} mod={fmt_mods(state)} "
                                f"win={self.win_name(ev_win)} pos=({rx},{ry})",
                            )
                        continue
                    if ev_type == 3:  # KeyRelease: buffer briefly to collapse X11 auto-repeat
                        with self.state_lock:
                            self.pending_release[detail] = (
                                xtime,
                                now,
                                name,
                                state,
                                ev_win,
                                rx,
                                ry,
                                se,
                            )
                    else:  # KeyPress
                        with self.state_lock:
                            pend = self.pending_release.get(detail)
                            if pend is not None and abs(xtime - pend[0]) <= 2:
                                del self.pending_release[detail]
                                self.repeat_counts[detail] += 1
                                continue
                        if pend is not None:
                            self.flush_pending_releases(now + 1.0)
                        with self.state_lock:
                            already = self.held_keys.get(detail)
                            self.held_keys[detail] = (now, xtime, name, ev_win)
                        se_tag = " SEND_EVENT" if se else ""
                        self.write(
                            "X11",
                            f"KeyDown {name:<12s} kc={detail:<3d} mod={fmt_mods(state)} "
                            f"win={self.win_name(ev_win)} pos=({rx},{ry}){se_tag}",
                        )
                        if already is not None:
                            self.write(
                                "ANOMALY",
                                f"DOUBLE_PRESS_WITHOUT_RELEASE key={name} kc={detail} "
                                f"prev_age={(now - already[0])*1000:.0f}ms prev_win={self.win_name(already[3])} "
                                f"win={self.win_name(ev_win)} hypr={self.last_hypr_active}",
                            )
                elif ev_type in (4, 5):  # ButtonPress, ButtonRelease
                    if detail in (4, 5, 6, 7):  # skip wheel spam
                        continue
                    xtime, _root, ev_win, _child, rx, ry, _ex, _ey, state = struct.unpack_from(
                        "<IIIIhhhhH", raw, off + 4
                    )
                    se_tag = " SEND_EVENT" if se else ""
                    if ev_type == 4:
                        with self.state_lock:
                            already = self.held_buttons.get(detail)
                            self.held_buttons[detail] = (now, xtime, ev_win)
                        self.write(
                            "X11",
                            f"BtnDown Btn{detail:<9d} mod={fmt_mods(state)} "
                            f"win={self.win_name(ev_win)} pos=({rx},{ry}){se_tag}",
                        )
                        if already is not None:
                            self.write(
                                "ANOMALY",
                                f"DOUBLE_BTN_WITHOUT_RELEASE btn=Btn{detail} win={self.win_name(ev_win)}",
                            )
                    else:
                        with self.state_lock:
                            prev = self.held_buttons.pop(detail, None)
                        dur = f"{(now - prev[0]) * 1000:.0f}ms" if prev else "NO_PRESS"
                        self.write(
                            "X11",
                            f"BtnUp   Btn{detail:<9d} held={dur:<8s} mod={fmt_mods(state)} "
                            f"win={self.win_name(ev_win)} pos=({rx},{ry}){se_tag}",
                        )
                elif ev_type in (9, 10):  # FocusIn, FocusOut
                    ev_win, mode = struct.unpack_from("<IB", raw, off + 4)
                    kind = "FocusIn " if ev_type == 9 else "FocusOut"
                    m_str = FOCUS_MODES.get(mode, str(mode))
                    d_str = FOCUS_DETAILS.get(detail, str(detail))
                    held = self.held_summary()
                    self.write(
                        "X11",
                        f"{kind} win={self.win_name(ev_win)} mode={m_str} detail={d_str} held=[{held}]",
                    )
                    if ev_type == 10 and held != "none":
                        self.write(
                            "ANOMALY",
                            f"X11_FOCUS_OUT_WHILE_HELD win={self.win_name(ev_win)} mode={m_str} "
                            f"detail={d_str} held=[{held}] hypr={self.last_hypr_active}",
                        )
        finally:
            libxtst.XRecordFreeData(data_ptr)

    def run_xrecord(self):
        major, minor = c_int(0), c_int(0)
        with self.x11_lock:
            if not libxtst.XRecordQueryVersion(self.ctrl_dpy, ctypes.byref(major), ctypes.byref(minor)):
                self.write("ERROR", "XRecord extension unavailable")
                return
            rr0 = libxtst.XRecordAllocRange()
            rr0.contents.device_events.first = 2   # KeyPress
            rr0.contents.device_events.last = 5    # ButtonRelease
            rr0.contents.delivered_events.first = 9   # FocusIn
            rr0.contents.delivered_events.last = 10   # FocusOut
            rr1 = libxtst.XRecordAllocRange()
            rr1.contents.delivered_events.first = 3   # KeyRelease (delivered target window)
            rr1.contents.delivered_events.last = 3
            client_spec = c_ulong(3)  # XRecordAllClients
            ranges = (ctypes.POINTER(XRecordRange) * 2)(rr0, rr1)
            self.record_ctx = libxtst.XRecordCreateContext(
                self.ctrl_dpy, 0, ctypes.byref(client_spec), 1, ranges, 2
            )
            libx11.XFree(rr0)
            libx11.XFree(rr1)
            if not self.record_ctx:
                self.write("ERROR", "XRecordCreateContext failed")
                return
            libx11.XSync(self.ctrl_dpy, 0)
        self.write("INIT", f"XRecord active on {DISPLAY_NAME.decode()} (v{major.value}.{minor.value})")
        cb = XRecordInterceptProc(self.on_xrecord)
        self._cb_ref = cb
        libxtst.XRecordEnableContext(self.data_dpy, self.record_ctx, cb, None)

    def run_hyprland(self):
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        if not sig:
            candidates = sorted(Path(rt, "hypr").glob("*/.socket2.sock"))
            sock_path = candidates[0] if candidates else None
        else:
            sock_path = Path(rt, "hypr", sig, ".socket2.sock")
        if not sock_path or not sock_path.exists():
            self.write("WARN", "Hyprland socket2 not found")
            return
        interesting = (
            "activewindow>>",
            "focusedmon>>",
            "workspace>>",
            "openwindow>>",
            "closewindow>>",
            "fullscreen>>",
            "pin>>",
        )
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(str(sock_path))
            s.settimeout(0.5)
            self.write("INIT", f"Hyprland socket2 connected ({sock_path.name})")
            buf = ""
            while not self.stop_event.is_set():
                try:
                    chunk = s.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buf += chunk.decode("utf-8", "replace")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.startswith(interesting):
                        continue
                    if line.startswith("activewindow>>"):
                        self.last_hypr_active = line[len("activewindow>>"):]
                    held = self.held_summary()
                    self.write("HYPR", f"{line}  held=[{held}]")
                    if line.startswith(("activewindow>>", "focusedmon>>", "workspace>>")) and held != "none":
                        down_phys, xfoc = self.query_x11_state()
                        self.write(
                            "ANOMALY",
                            f"HYPR_FOCUS_CHANGE_WHILE_HELD ev={line!r} held=[{held}] "
                            f"x11_keymap=[{','.join(down_phys)}] x11_focus={xfoc}",
                        )

    def run_watchdog(self):
        warned = set()
        while not self.stop_event.is_set():
            time.sleep(0.05)
            now = time.monotonic()
            self.flush_pending_releases(now)
            with self.state_lock:
                items = list(self.held_keys.items())
            for kc, (t0, _xt, name, wid) in items:
                if now - t0 >= 4.0 and kc not in warned:
                    warned.add(kc)
                    down_phys, xfoc = self.query_x11_state()
                    self.write(
                        "ANOMALY",
                        f"LONG_HOLD key={name} kc={kc} dur={now - t0:.1f}s "
                        f"x11_keymap=[{','.join(down_phys)}] x11_focus={xfoc} hypr={self.last_hypr_active}",
                    )
            with self.state_lock:
                still_held = set(self.held_keys)
            for kc in list(warned):
                if kc not in still_held:
                    warned.discard(kc)

    def start(self):
        self.write("INIT", f"=== Input logger started (pid={os.getpid()}) ===")
        try:
            aw = subprocess.run(
                ["hyprctl", "activewindow", "-j"], capture_output=True, text=True, timeout=2
            ).stdout
            w = json.loads(aw)
            self.last_hypr_active = f"{w.get('class','')},{w.get('title','')}"
            down_phys, xfoc = self.query_x11_state()
            self.write(
                "INIT",
                f"Initial hypr={self.last_hypr_active!r} x11_focus={xfoc} x11_keymap=[{','.join(down_phys)}]",
            )
        except Exception as exc:
            self.write("WARN", f"Initial state probe failed: {exc}")

        t_hypr = threading.Thread(target=self.run_hyprland, daemon=True)
        t_wd = threading.Thread(target=self.run_watchdog, daemon=True)
        t_xrec = threading.Thread(target=self.run_xrecord, daemon=True)
        t_hypr.start()
        t_wd.start()
        t_xrec.start()

        while not self.stop_event.is_set():
            time.sleep(0.2)

    def stop(self):
        self.stop_event.set()
        if self.record_ctx and self.ctrl_dpy:
            libxtst.XRecordDisableContext(self.ctrl_dpy, self.record_ctx)
            libx11.XFlush(self.ctrl_dpy)
            libxtst.XRecordFreeContext(self.ctrl_dpy, self.record_ctx)
            self.record_ctx = 0
        self.write("INIT", "=== Input logger stopped ===")
        self.fp.close()


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else LOG_PATH
    logger = InputLogger(out)

    def handle(_sig, _frame):
        logger.stop()
        sys.exit(0)

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)
    logger.start()


if __name__ == "__main__":
    main()
