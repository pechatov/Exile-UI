"""One PoE session. X11 observes gestures, the Wine adapter owns the copy chord."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import queue
import re
import select
import signal
import socket
import struct
import sys
import time

from input_events import report
from input_observer import desktop_focus
from inventory_buttons import BagButtons


def now():
    return time.monotonic_ns() // 1_000_000


def publish(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(value, encoding="ascii")
    temp.replace(path)


class DesktopEvents:
    """Catch a trip out of Gamescope and back between two activewindow probes."""
    def __init__(self):
        self.connection = None
        self.prefix = b""
        instance = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
        runtime = os.getenv("XDG_RUNTIME_DIR")
        if not instance or not runtime:
            return
        address = Path(runtime) / "hypr" / instance / ".socket2.sock"
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            stream.setblocking(False)
            stream.connect(str(address))
            self.connection = stream
        except OSError:
            stream.close()

    def changed(self):
        changed = False
        while self.connection:
            try:
                data = self.connection.recv(8192)
            except BlockingIOError:
                break
            except OSError:
                data = b""
            if not data:
                self.close()
                return True
            lines = data.split(b"\n")
            lines[0] = self.prefix + lines[0]
            # Keep only enough bytes to identify the event, never the title.
            tail = lines.pop()
            self.prefix = tail if len(tail) < 16 and b">>" not in tail else b"-"
            changed |= any(line.startswith((b"activewindow>>", b"activewindowv2>>")) for line in lines)
            if tail.startswith((b"activewindow>>", b"activewindowv2>>")):
                changed = True
        return changed

    def close(self):
        if self.connection:
            self.connection.close()
            self.connection = None


@dataclass(frozen=True)
class Grid:
    name: str
    token: str
    tab: int
    revision: int
    x: int
    y: int
    width: int
    height: int
    cols: int
    rows: int

    def cell(self, x, y):
        dx, dy = x - self.x, y - self.y
        if 0 <= dx < self.width and 0 <= dy < self.height:
            return dx * self.cols // self.width, dy * self.rows // self.height


@dataclass(frozen=True)
class State:
    tick: int
    hwnd: int
    epoch: int
    mask: int
    grids: tuple

    @classmethod
    def parse(cls, data):
        head, *lines = data.splitlines()
        tick, hwnd, epoch, mask = map(int, head.split())
        if tick < 1 or hwnd < 1 or epoch < 0 or not 0 <= mask <= 63:
            raise ValueError
        grids = {}
        for line in lines:
            name, token, *fields = line.split()
            if (name not in ("inventory", "shop") or name in grids
                    or not re.fullmatch(r"\d+-\d+", token) or len(fields) != 8):
                raise ValueError
            g = Grid(name, token, *map(int, fields))
            if (min(g.tab, g.revision, g.x, g.y) < 0 or g.x + g.width > 3440 or g.y + g.height > 1440
                    or not 1 <= g.cols <= g.width or not 1 <= g.rows <= g.height):
                raise ValueError
            grids[name] = g
        return cls(tick, hwnd, epoch, mask, tuple(grids.values()))

    def cell(self, point):
        for grid in self.grids:
            if cell := grid.cell(*point):
                return grid, *cell
        return None


@dataclass(frozen=True)
class Target:
    window: int
    generation: int
    hwnd: int
    epoch: int
    point: tuple
    cell: tuple | None

    def matches(self, window, generation, state, point):
        if not state or (self.window, self.generation, self.hwnd, self.epoch) != (
                window, generation, state.hwnd, state.epoch):
            return False
        if self.cell != state.cell(point):
            return False
        return self.cell is not None or max(abs(a-b) for a, b in zip(self.point, point)) <= 16


@dataclass
class Request:
    number: int
    action: str
    target: Target
    deadline: int
    client: socket.socket | None = None
    ui: str = ""
    offered: bool = False
    approved: bool = False
    created: int = field(default_factory=now)

    def offer(self, session, tick):
        t = self.target
        if t.cell:
            g, col, row = t.cell
            grid = g.name, g.token, g.tab, g.revision, col, row
        else:
            grid = "none", "0-0", 0, 0, 0, 0
        return " ".join(map(str, (session, self.number, self.action, tick, t.hwnd, t.epoch,
                                  t.window, t.generation, *t.point, *grid, now() - self.created)))


def price_message(connection, session, last):
    uid = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
    if uid != os.getuid():
        return
    deadline = time.monotonic() + 0.025
    data = b""
    while len(data) < 96 and not data.endswith(b"\n"):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        connection.settimeout(remaining)
        block = connection.recv(96 - len(data))
        if not block:
            return
        data += block
    match = re.fullmatch(rb"([a-f0-9]{32}) (\d{1,16}) (price|price_alt|price_shift|price_both)\n", data)
    if match and match[1].decode() == session:
        stamp = int(match[2])
        if 0 <= now() - stamp <= 250 and stamp > last:
            return stamp, match[3].decode()


class Service:
    def __init__(self, folder, hdr, session, actions):
        from Xlib import X, XK, display

        self.folder, self.hdr, self.session, self.actions = folder, hdr, session, actions
        self.display = display.Display(os.environ["DISPLAY"])
        self.X = X
        self.alt_codes = {self.display.keysym_to_keycode(k) for k in (XK.XK_Alt_L, XK.XK_Alt_R)} - {0}
        self.modifiers = self.alt_codes | {self.display.keysym_to_keycode(k) for k in (
            XK.XK_Control_L, XK.XK_Control_R, XK.XK_Shift_L, XK.XK_Shift_R)} - {0}
        self.blocked = self.modifiers | {self.display.keysym_to_keycode(k) for k in (XK.XK_d, XK.XK_c)} - {0}
        self.window = self.alt = self.state = self.pending = self.buttons = None
        self.generation = self.serial = self.last_price = 0
        self.last_state = self.next_poll = self.next_beat = 0
        self.last_stamp = None
        self.presses = queue.Queue(maxsize=1)
        self.stale = None
        self.settings = Path(os.environ["EXILE_UI_SETTINGS"])
        self.started_ns = time.time_ns()
        self.desktop = DesktopEvents()

    def refresh(self):
        path = self.folder / "state"
        try:
            with path.open("rb") as stream:
                stat = os.fstat(stream.fileno())
                stamp = stat.st_mtime_ns, stat.st_ino
                data = stream.read(513) if stamp != self.last_stamp else None
            if data is not None:
                if len(data) > 512:
                    raise ValueError
                state = State.parse(data.decode("ascii"))
                if self.state and (state.epoch, state.hwnd) != (self.state.epoch, self.state.hwnd):
                    self.invalidate()
                self.state, self.last_stamp, self.last_state = state, stamp, now()
            if now() - self.last_state > 250:
                raise ValueError
        except (OSError, ValueError) as exc:
            # A replacement in progress is distinct from Wine explicitly
            # removing the sample on loss of focus. Never extend its lifetime.
            if (isinstance(exc, FileNotFoundError) and now() - self.last_state <= 250
                    and (path.with_suffix(".part").exists() or path.exists())):
                return
            if self.state:
                report(b"state_lost")
                self.invalidate()
                self.state = None

    def invalidate(self):
        self.generation += 1
        self.cancel_alt()
        self.stale = None
        self.finish()

    def cancel_alt(self):
        if self.alt:
            report(b"alt_cancel")
            self.alt = None

    def check_alt(self):
        if self.alt:
            _, target, pressed = self.alt
            p = self.window.query_pointer()
            if (now() - pressed > 10000 or p.mask & (self.X.Button1Mask | self.X.Button2Mask | self.X.Button3Mask)
                    or not target.matches(self.window.id, self.generation, self.state, (p.win_x, p.win_y))):
                self.cancel_alt()

    def focus(self):
        from Xlib import error

        win = self.display.get_input_focus().focus
        if win == self.window:
            return
        if self.window is not None:
            self.invalidate()
            self.window.change_attributes(event_mask=0, onerror=error.CatchError(error.BadWindow))
            self.window = None
        if not hasattr(win, "get_wm_name"):
            return
        try:
            title = win.get_wm_name()
            if self.hdr:
                if title != "Path of Exile 2" or (win.get_wm_class() or ("",))[-1] != "steam_app_2694490":
                    return
            elif title not in ("Path of Exile 2", "ExileUI - Wine desktop"):
                return
            mask = self.X.FocusChangeMask
            if "alt" in self.actions:
                mask |= self.X.KeyPressMask | self.X.KeyReleaseMask | self.X.ButtonReleaseMask
            win.change_attributes(event_mask=mask, onerror=error.CatchError(error.BadWindow))
            self.display.flush()
            self.window = win
        except error.BadWindow:
            return

    def target(self, point):
        if self.window and self.state:
            return Target(self.window.id, self.generation, self.state.hwnd, self.state.epoch,
                          point, self.state.cell(point))

    def button(self, event):
        # Called on the button connection. Never wait for Wine, the compositor
        # or a screenshot while the pointer is frozen by a passive grab.
        if self.pending or not self.state or now() - self.last_state > 250:
            report(b"button_busy")
            return False
        point = (event.event_x, event.event_y)
        target = self.target(point)
        if not target or not target.cell:
            return False
        try:
            self.presses.put_nowait((now(), target, "mouse4" if event.detail == 8 else "mouse5"))
        except queue.Full:
            return False
        report(b"bag8" if event.detail == 8 else b"bag9")
        return True

    def sync_buttons(self):
        active = self.window and self.state and self.state.grids and "mouse" in self.actions
        if self.buttons and (not active or self.buttons.badge != self.window.id):
            self.buttons.close()
            self.buttons = None
        if active and not self.buttons:
            self.buttons = BagButtons(self.window.id, self.folder / "buttons", None, self.button)
            self.buttons.start()

    def events(self):
        X = self.X
        while self.display.pending_events():
            event = self.display.next_event()
            if not self.window or getattr(event, "window", None) != self.window:
                continue
            if event.type == X.FocusOut and event.mode in (X.NotifyNormal, X.NotifyWhileGrabbed):
                self.invalidate()
            elif event.type == X.ButtonRelease:
                self.cancel_alt()
            elif event.type == X.KeyPress:
                if event.detail not in self.alt_codes or self.pending:
                    self.cancel_alt()
                elif not self.alt and not (event.state & ~(X.LockMask | X.Mod2Mask)):
                    target = self.target((event.event_x, event.event_y))
                    if target and target.cell:
                        self.alt = event.detail, target, now()
                        report(b"alt_down")
            elif event.type == X.KeyRelease and self.alt and event.detail == self.alt[0]:
                _, target, pressed = self.alt
                self.alt = None
                report(b"alt_up")
                if now() - pressed <= 10000:
                    self.start("alt", target, now() + 250)

    def start(self, action, target, deadline, client=None, ui=""):
        if self.pending or not target or deadline <= now():
            if client:
                client.close()
            return
        self.cancel_alt()
        self.serial += 1
        self.pending = Request(self.serial, action, target, deadline, client, ui)

    def finish(self, result=b"", *, reason=None):
        req, self.pending = self.pending, None
        if not req:
            return
        if reason:
            report(reason)
        for name in ("offer", "check", "ok", "result"):
            (self.folder / name).unlink(missing_ok=True)
        if req.client:
            try:
                if result:
                    req.client.sendall(result)
            except OSError:
                result = b""
            finally:
                req.client.close()
            report(b"sent" if result else b"cancel")
        if req.ui:
            publish(self.folder / ("done-" + req.ui), result.decode("ascii") if result else "cancel")

    def accept(self, server):
        client, _ = server.accept()
        try:
            msg = price_message(client, self.session, self.last_price)
            if msg and self.window and "price" in self.actions:
                self.last_price, action = msg
                p = self.window.query_pointer()
                target = self.target((p.win_x, p.win_y))
                report(b"file" if self.hdr else b"shortcut")
                self.start(action, target, self.last_price + 1250, client=client)
                return
        except OSError:
            pass
        client.close()

    def inspect(self):
        path = self.folder / "inspect"
        if not path.exists():
            return
        try:
            data = path.read_bytes()
        finally:
            path.unlink(missing_ok=True)
        match = re.fullmatch(rb"(\d{1,10}-\d{1,16}) (\d{1,16}) (\d{1,10}) (\d{1,4}) (\d{1,4})", data)
        if not match or not self.state or "inspect" not in self.actions:
            return
        ticket, tick, hwnd, x, y = match.groups()
        if int(hwnd) == self.state.hwnd and -100 <= self.state.tick - int(tick) <= 200:
            self.start("inspect", self.target((int(x), int(y))), now() + 250, ui=ticket.decode())

    def settings_request(self):
        try:
            stamp = self.settings.stat().st_mtime_ns
            if stamp < self.started_ns:
                return
            self.settings.unlink()
        except OSError:
            return
        if ("settings" in self.actions and self.window and self.state and 0 <= time.time_ns() - stamp < 500_000_000
                and self.focused() and self.display.get_input_focus().focus == self.window):
            publish(self.folder / "settings", str(self.state.tick))

    def valid(self, req):
        if (not self.window or self.display.get_input_focus().focus != self.window or now() >= req.deadline
                or now() - self.last_state > 250):
            return False
        # One price message per connection. EOF also cancels outstanding work.
        if req.client and select.select([req.client], [], [], 0)[0]:
            return False
        p = self.window.query_pointer()
        return req.target.matches(self.window.id, self.generation, self.state, (p.win_x, p.win_y))

    def idle(self):
        p = self.window.query_pointer()
        if p.mask & ~(self.X.LockMask | self.X.Mod2Mask):
            return False
        keys = self.display.query_keymap()
        return not any(keys[k // 8] & (1 << (k % 8)) for k in self.blocked)

    def focused(self):
        try:
            return desktop_focus(self.hdr) and not self.desktop.changed()
        except Exception:
            return False

    def process(self):
        req = self.pending
        if not req:
            return
        if not self.valid(req):
            self.finish(reason=b"expired" if now() >= req.deadline else b"target_changed")
            return
        if not req.offered:
            if self.state.mask or not self.idle():
                return
            if not self.focused() or not self.valid(req) or not self.idle() or self.display.pending_events():
                self.finish(reason=b"not_ready")
                return
            publish(self.folder / "offer", req.offer(self.session, self.state.tick))
            req.offered = True
            return
        check, result = self.folder / "check", self.folder / "result"
        if check.exists() and not req.approved:
            value = check.read_bytes()
            check.unlink(missing_ok=True)
            if (value != str(req.number).encode() or not self.focused() or not self.valid(req)
                    or self.display.pending_events() or not self.idle()):
                self.finish(reason=b"not_confirmed")
                return
            publish(self.folder / "ok", str(req.number))
            req.approved = True
            if not req.client:
                req.deadline = now() + 850
        if result.exists():
            data = result.read_bytes()
            result.unlink(missing_ok=True)
            prefix = str(req.number).encode() + b" "
            if not data.startswith(prefix):
                return
            data = data[len(prefix):]
            if (not req.approved or len(data) > 65536 or ((req.client or req.ui) and not self.focused())
                    or not self.valid(req)):
                self.finish(reason=b"invalid_result")
            elif req.client and data == b"empty" and req.action != "price" and now() + 160 < req.deadline:
                report(b"retry")
                self.serial += 1
                req.number, req.action, req.offered, req.approved = self.serial, "price", False, False
            elif req.client:
                self.finish(data if data.startswith(b"Item Class: ") and b"\nRarity: " in data else b"")
            elif req.ui:
                self.finish(data if re.fullmatch(rb"\d+|empty", data) else b"")
            else:
                self.finish(reason=None if data == b"received" else b"wine_cancel")

    def recover(self):
        # Confirm one stable discrepancy twice. Wine validates the identical
        # six-bit mask and foreground HWND again before releasing anything.
        if (not self.hdr or "recover" not in self.actions or self.pending or not self.state or not self.state.mask
                or not self.window or not self.idle()):
            self.stale = None
            return
        identity = self.generation, self.state.hwnd, self.state.epoch, self.state.mask
        if not self.stale or self.stale[0] != identity:
            self.stale = None
            if self.focused() and self.display.get_input_focus().focus == self.window and self.idle():
                self.stale = identity, now(), self.state.tick
        elif now() - self.stale[1] >= 120 and self.state.tick != self.stale[2]:
            if (self.focused() and self.display.get_input_focus().focus == self.window
                    and self.idle() and not self.display.pending_events()):
                publish(self.folder / "release", f"{self.state.tick} {self.state.hwnd} {self.state.epoch} {self.state.mask}")
            self.stale = None

    def run(self, server):
        running = True

        def stop(*_):
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop)
        parent = os.getppid()
        while running and parent == os.getppid():
            if self.desktop.changed():
                self.invalidate()
            self.events()
            if now() >= self.next_poll:
                self.refresh()
                self.focus()
                self.check_alt()
                self.sync_buttons()
                self.inspect()
                self.settings_request()
                self.recover()
                self.next_poll = now() + 15
            if now() >= self.next_beat:
                (self.folder / "alive").touch()
                self.next_beat = now() + 200
            if not self.presses.empty():
                start, target, action = self.presses.get_nowait()
                self.start(action, target, start + 250)
            self.process()
            ready, _, _ = select.select([server, self.display], [], [], 0.005 if self.pending else 0.015)
            if server in ready:
                self.accept(server)

    def close(self):
        self.finish()
        if self.buttons:
            self.buttons.close()
        self.desktop.close()
        self.display.close()
        (self.folder / "alive").unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    service = Service(Path(sys.argv[1]), sys.argv[2] == "hdr", os.environ["EXILE_UI_SESSION"],
                      set(os.environ["EXILE_UI_ACTIONS"].split(",")))
    try:
        with socket.socket(fileno=int(sys.argv[3])) as server:
            service.run(server)
    finally:
        service.close()
