"""Route Wine tool windows and draw click-through overlays in Gamescope."""

from functools import lru_cache
import os
from pathlib import Path
import re
import time

from PIL import Image, ImageChops, ImageDraw, ImageFont

from inventory_buttons import BagButtons
from input_events import report

COLOR_KEY = (128, 0, 128)
SIZE = (1410, 703)
ORIGIN = (849, 356)
WS_EX_NOACTIVATE = 0x08000000
WS_EX_LAYERED = 0x80000
WS_EX_TRANSPARENT = 0x20
PANEL = re.compile(r"(\d+-\d+) (\d+) (\d+) (\d+) (\d+)(?: (\d+-\d+_(?:remove)?\d+\.bmp))?")


@lru_cache(maxsize=1)
def inventory_badge():
    label = "ALT / M4/5   EVALUATE"
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
    badge = Image.new("RGBA", (round(font.getlength(label)) + 18, 26), "#101318")
    ImageDraw.Draw(badge).text((9, 13), label, anchor="lm", font=font, fill="#ffce78")
    return badge


def transparent_layer(image):
    """Convert the Wine colour key to premultiplied alpha for Gamescope."""
    rgb = image.convert("RGB")
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, COLOR_KEY))
    r, g, b = diff.split()
    alpha = ImageChops.lighter(ImageChops.lighter(r, g), b).point([0] + [255] * 255)
    rgb.paste((0, 0, 0), mask=ImageChops.invert(alpha))
    rgb.putalpha(alpha)
    return rgb


def shaped_layer(window, size):
    """Restore Wine's XShape mask. Gamescope otherwise paints the holes black."""
    from Xlib import X
    from Xlib.ext import shape

    pixels = window.get_image(0, 0, *size, X.ZPixmap, 0xFFFFFFFF)
    rgb = Image.frombytes("RGB", size, pixels.data, "raw", "BGRX")
    mask = Image.new("L", size)
    draw = ImageDraw.Draw(mask)
    for r in window.shape_get_rectangles(shape.SK.Bounding).rectangles:
        draw.rectangle((r.x, r.y, r.x + r.width - 1, r.y + r.height - 1), fill=255)
    layer = Image.new("RGBA", size)
    layer.paste(rgb, mask=mask)
    return layer


class GamescopeOverlay:
    def __init__(self):
        # The SDR launcher does not require python-xlib.
        from Xlib import X, display

        self.display = display.Display()
        screen = self.display.screen()
        depth = next(d for d in screen.allowed_depths if d.depth == 32)
        self.visual = next(v.visual_id for v in depth.visuals if v.visual_class == X.TrueColor)
        self.colormap = screen.root.create_colormap(self.visual, X.AllocNone)
        self.overlay = self.display.intern_atom("GAMESCOPE_EXTERNAL_OVERLAY")
        self.opacity = self.display.intern_atom("_NET_WM_WINDOW_OPACITY")
        self.window = self.current = None
        self.layers = {}
        self.folder = None
        self.panels = {}
        self.dirty = False
        self.buttons = None
        self.managed = os.getenv("EXILE_UI_MANAGED") == "1"
        self.game = None
        self.shift_down = set()

    def watch_windows(self, folder=None):
        from Xlib import X

        self.folder = folder
        root = self.display.screen().root
        root.change_attributes(event_mask=X.SubstructureNotifyMask)
        self.steam_game = self.display.intern_atom("STEAM_GAME")
        self.win_pid = self.display.intern_atom("_NET_WM_PID")
        self.exstyle = self.display.intern_atom("_WINE_HWND_EXSTYLE")
        self.pending = {w.id: w for w in root.query_tree().children}
        self.offscreen = set()

    def watch_game(self, window):
        from Xlib import X, XK

        # Observe normal delivery to PoE only. Never grab the keyboard.
        self.shift_codes = {self.display.keysym_to_keycode(k) for k in (XK.XK_Shift_L, XK.XK_Shift_R)} - {0}
        window.change_attributes(event_mask=X.KeyPressMask | X.KeyReleaseMask | X.FocusChangeMask)
        self.game = window
        self.shift_down.clear()

    def restore_shift(self, host_active):
        """Supply a missing KeyRelease to the same Wine window that received the press."""
        if not self.shift_down:
            return
        from Xlib import X, error
        from Xlib.protocol.event import KeyRelease

        game = self.game
        try:
            if game.query_pointer().mask & X.ShiftMask:
                return
            if self.display.get_input_focus().focus != game or not host_active():
                self.shift_down.clear()
                return
            # An ordinary key-up or a new press may have arrived during the
            # focus check. Let route_windows consume those events first.
            keys = self.display.query_keymap()
            pointer = game.query_pointer()
            if self.display.get_input_focus().focus != game:
                self.shift_down.clear()
                return
            if (pointer.mask & X.ShiftMask or any(keys[k // 8] & (1 << (k % 8)) for k in self.shift_codes)
                    or self.display.pending_events()):
                return
            for code in self.shift_down:
                game.send_event(KeyRelease(
                    time=X.CurrentTime, root=pointer.root, window=game, child=X.NONE,
                    root_x=pointer.root_x, root_y=pointer.root_y, event_x=pointer.win_x, event_y=pointer.win_y,
                    state=pointer.mask | X.ShiftMask, detail=code, same_screen=1,
                ), event_mask=X.KeyReleaseMask)
            self.display.flush()
            report(b"shift")
            self.shift_down.clear()
        except (error.XError, OSError, ValueError):
            self.shift_down.clear()

    def route_windows(self):
        from Xlib import X, Xatom, Xutil, error

        # Wine finishes painting the picture and setting its shape after mapping.
        pending, self.pending = self.pending, {}
        while self.display.pending_events():
            event = self.display.next_event()
            if event.type == X.MapNotify:
                self.pending[event.window.id] = event.window
            elif event.type in (X.KeyPress, X.KeyRelease) and event.window == self.game:
                if event.detail in self.shift_codes:
                    if event.type == X.KeyPress:
                        self.shift_down.add(event.detail)
                    else:
                        self.shift_down.discard(event.detail)
            elif event.type == X.FocusOut and event.window == self.game:
                self.shift_down.clear()
            elif event.type == X.ConfigureNotify and event.window.id in self.offscreen:
                self.pending[event.window.id] = event.window
            elif event.type == X.PropertyNotify and event.atom in (self.exstyle, Xatom.WM_HINTS):
                # Wine can republish the native style while the window is visible.
                if event.window.id not in self.layers:
                    pending[event.window.id] = event.window
            elif event.type in (X.UnmapNotify, X.DestroyNotify):
                xid = event.window.id
                if event.window == self.game:
                    self.shift_down.clear()
                    self.game = None
                self.offscreen.discard(xid)
                if self.buttons and xid == self.buttons.badge:
                    self.buttons.close()
                    self.buttons = None
                pending.pop(xid, None)
                self.pending.pop(xid, None)
                if self.layers.pop(xid, None) is not None:
                    self.dirty = True
        if not pending:
            return
        for window in pending.values():
            try:
                self.offscreen.discard(window.id)
                # Gamescope only paints popups from another PID if they belong
                # to the same Steam game. Never mark the hidden script host.
                attrs = window.get_attributes()
                if attrs.map_state != X.IsViewable:
                    continue
                if (window.get_wm_class() or ("",))[-1] != "steam_app_2694490":
                    continue
                if not attrs.override_redirect:
                    if not self.managed and window.get_wm_name() == "Path of Exile 2":
                        self.watch_game(window)
                    continue
                style = window.get_full_property(self.exstyle, Xatom.CARDINAL)
                pid = window.get_full_property(self.win_pid, Xatom.CARDINAL)
                if not style or not (style.value[0] & 0x80) or not pid:
                    continue
                if not Path(f"/proc/{pid.value[0]}/comm").read_text().startswith("AutoHotkey"):
                    continue
                geo = window.get_geometry()
                if geo.width <= 1 or geo.height <= 1 or geo.x >= 3440 or geo.y >= 1440:
                    self.offscreen.add(window.id)
                    continue
                title = window.get_wm_name() or ""
                if " - AutoHotkey v" in title:
                    continue
                # AHK replaces these windows whenever their content changes.
                # Copy only named, click-through windows, once per mapping.
                bag = BagButtons.parse(title, window.id, self.folder)
                if (bag or title in ("linux-inventory.ahk", "Exile UI: Stash prices")) and style.value[0] & WS_EX_TRANSPARENT:
                    if bag and not self.managed:
                        if self.buttons:
                            self.buttons.close()
                        self.buttons = bag
                        bag.start()
                    window.delete_property(self.steam_game)
                    layer = shaped_layer(window, (geo.width, geo.height))
                    self.layers[window.id] = ((geo.x, geo.y), layer)
                    self.dirty = True
                    continue
                # Wine handles F1/F2 input internally and declines X11 focus
                # even without NOACTIVATE. Mark these popups as decorations
                # before STEAM_GAME makes them eligible for Gamescope focus.
                # This X11 hint leaves the HWND and its mouse handling intact.
                window.change_attributes(event_mask=X.PropertyChangeMask)
                hints = window.get_wm_hints()
                declines_focus = hints and hints.flags & Xutil.InputHint and not hints.input
                if style.value[0] & WS_EX_NOACTIVATE or declines_focus:
                    decoration = style.value[0] | WS_EX_LAYERED | WS_EX_TRANSPARENT
                    if style.value[0] != decoration:
                        window.change_property(self.exstyle, Xatom.CARDINAL, 32, [decoration])
                game = window.get_full_property(self.steam_game, Xatom.CARDINAL)
                if not game or game.value[0] != 2694490:
                    window.change_property(self.steam_game, Xatom.CARDINAL, 32, [2694490])
            except (error.BadWindow, error.BadDrawable, error.BadMatch, OSError):
                continue
        self.display.flush()

    def remove_panel(self, key):
        if self.panels.pop(key, None) is None:
            return
        self.layers.pop((key, "badge"), None)
        self.layers.pop((key, "frame"), None)
        if key == "inventory" and self.buttons:
            self.buttons.close()
            self.buttons = None
        self.dirty = True

    def sync_panel(self, key):
        # No Wine window is mapped for the badge or a new item frame. AHK
        # touches the descriptor every 500 ms while the panel is active.
        path = self.folder / (key + ".panel")
        try:
            stat = path.stat()
            if time.time() - stat.st_mtime > 2 or stat.st_size > 128:
                return self.remove_panel(key)
            description = path.read_text(encoding="ascii")
        except (OSError, UnicodeError):
            return self.remove_panel(key)
        previous = self.panels.get(key)
        if previous and previous[0] == description:
            return
        match = PANEL.fullmatch(description)
        if not match:
            return self.remove_panel(key)
        header, frame = match[1], match[6]
        x, y, w, h = map(int, match.groups()[1:5])
        if not w or not h or x + w > 3440 or y + h > 1440:
            return self.remove_panel(key)
        identity = (header, x, y, w, h)
        if previous and previous[1] != identity:
            self.remove_panel(key)
        if frame:
            bitmap = self.folder.parent.parent / "inventory" / frame
            try:
                with Image.open(bitmap, formats=["BMP"]) as image:
                    if image.size != (w, h):
                        return self.remove_panel(key)
                    layer = transparent_layer(image)
            except OSError:
                # The producer may already have replaced this frame. Keep the
                # last complete image until its successor is available.
                return
            self.layers[key, "frame"] = ((x, y), layer)
        else:
            self.layers.pop((key, "frame"), None)
        if key not in self.panels:
            self.layers[key, "badge"] = ((x + w - 210, y + h + 17), inventory_badge())
            if key == "inventory" and not self.managed:
                if self.buttons:
                    self.buttons.close()
                self.buttons = BagButtons(header, self.folder / ("bag-" + header), (x, y, x + w, y + h))
                self.buttons.start()
        self.panels[key] = (description, identity)
        self.dirty = True

    def show(self):
        from Xlib import X, Xatom
        from Xlib.ext import shape

        screen = self.display.screen()
        root = screen.root
        self.window = root.create_window(
            0, 0, screen.width_in_pixels, screen.height_in_pixels, 0, 32, X.InputOutput,
            self.visual, background_pixel=0, border_pixel=0, colormap=self.colormap,
            override_redirect=True,
        )
        self.window.set_wm_name("Exile UI overlays")
        self.window.change_property(self.overlay, Xatom.CARDINAL, 32, [1])
        self.window.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
        self.gc = self.window.create_gc(foreground=0, graphics_exposures=False)
        self.size = screen.width_in_pixels, screen.height_in_pixels
        self.buffer = self.window.create_pixmap(*self.size, 32)
        self.window.map()

    def draw(self, layers):
        if self.window is None:
            self.show()
        # Upload strips off screen. Gamescope only sees the complete frame.
        self.buffer.fill_rectangle(self.gc, 0, 0, *self.size)
        for origin, image in layers:
            self.put(origin, image)
        self.window.copy_area(self.gc, self.buffer, 0, 0, *self.size, 0, 0)
        self.display.flush()

    def put(self, origin, image):
        from Xlib import X

        x, y = origin
        # Keep each PutImage request below the X server's limit (in 4-byte units).
        rows = (self.display.display.info.max_request_length - 6) // image.width
        for top in range(0, image.height, rows):
            strip = image.crop((0, top, image.width, min(top + rows, image.height)))
            self.buffer.put_image(
                self.gc, x, y + top, *strip.size, X.ZPixmap, 32, 0, strip.tobytes("raw", "BGRA")
            )

    def hide(self):
        if self.window is None:
            return
        from Xlib import Xatom

        # Unmapping alone can leave Gamescope displaying the last submitted frame.
        self.window.change_property(self.opacity, Xatom.CARDINAL, 32, [0])
        self.buffer.free()
        self.gc.free()
        self.window.destroy()
        self.display.sync()
        self.window = self.current = None

    def update(self, folder):
        if self.folder:
            self.sync_panel("inventory")
            self.sync_panel("shop")
        scan = next(folder.glob("*.scan"), None)
        if not scan:
            if not self.layers:
                self.hide()
            elif self.dirty or self.current or self.window is None:
                self.draw(self.layers.values())
                self.current = None
            self.dirty = False
            return
        if self.current and self.current[0] != scan:
            self.hide()
        view = scan.with_suffix(".view.bmp")
        try:
            stat = view.stat()
            version = (scan, stat.st_ino, stat.st_mtime_ns)
            if version == self.current:
                return
            with Image.open(view) as image:
                if image.size != SIZE:
                    return
                layer = transparent_layer(image)
        except FileNotFoundError:
            return
        if not scan.exists():
            self.hide()
            return
        self.draw([(ORIGIN, layer)])
        self.current = version

    def close(self):
        if self.buttons:
            self.buttons.close()
        self.hide()
        self.display.close()
