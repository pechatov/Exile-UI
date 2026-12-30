"""Route Wine tool windows and draw click-through overlays in Gamescope."""

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from inventory_buttons import BagButtons

COLOR_KEY = (128, 0, 128)
SIZE = (1410, 703)
ORIGIN = (849, 356)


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
        self.dirty = False
        self.buttons = None

    def watch_windows(self, folder=None):
        from Xlib import X

        self.folder = folder
        root = self.display.screen().root
        root.change_attributes(event_mask=X.SubstructureNotifyMask)
        self.steam_game = self.display.intern_atom("STEAM_GAME")
        self.win_pid = self.display.intern_atom("_NET_WM_PID")
        self.exstyle = self.display.intern_atom("_WINE_HWND_EXSTYLE")
        self.pending = {w.id: w for w in root.query_tree().children}

    def route_windows(self):
        from Xlib import X, Xatom, error

        # Wine finishes painting the picture and setting its shape after mapping.
        pending, self.pending = self.pending, {}
        while self.display.pending_events():
            event = self.display.next_event()
            if event.type == X.MapNotify:
                self.pending[event.window.id] = event.window
            elif event.type in (X.UnmapNotify, X.DestroyNotify):
                xid = event.window.id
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
                # Gamescope only paints popups from another PID if they belong
                # to the same Steam game. Never mark the hidden script host.
                attrs = window.get_attributes()
                if not attrs.override_redirect or attrs.map_state != X.IsViewable:
                    continue
                if (window.get_wm_class() or ("",))[-1] != "steam_app_2694490":
                    continue
                style = window.get_full_property(self.exstyle, Xatom.CARDINAL)
                pid = window.get_full_property(self.win_pid, Xatom.CARDINAL)
                if not style or not (style.value[0] & 0x80) or not pid:
                    continue
                if not Path(f"/proc/{pid.value[0]}/comm").read_text().startswith("AutoHotkey"):
                    continue
                geo = window.get_geometry()
                if geo.width <= 1 or geo.height <= 1 or geo.x >= 3440 or geo.y >= 1440:
                    continue
                title = window.get_wm_name() or ""
                if " - AutoHotkey v" in title:
                    continue
                # AHK replaces these windows whenever their content changes.
                # Copy only named, click-through windows, once per mapping.
                bag = BagButtons.parse(title, window.id, self.folder)
                if (bag or title in ("linux-inventory.ahk", "Exile UI: Stash prices")) and style.value[0] & 0x20:
                    if bag:
                        if self.buttons:
                            self.buttons.close()
                        self.buttons = bag
                        bag.start()
                    window.delete_property(self.steam_game)
                    layer = shaped_layer(window, (geo.width, geo.height))
                    self.layers[window.id] = ((geo.x, geo.y), layer)
                    self.dirty = True
                    continue
                window.change_property(self.steam_game, Xatom.CARDINAL, 32, [2694490])
            except (error.BadWindow, error.BadDrawable, error.BadMatch, OSError):
                continue
        self.display.flush()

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
        self.gc = self.window.create_gc()
        self.window.map()

    def draw(self, layers):
        if self.window is None:
            self.show()
        else:
            self.window.clear_area()
        for origin, image in layers:
            self.put(origin, image)
        self.display.flush()

    def put(self, origin, image):
        from Xlib import X

        x, y = origin
        # Keep each PutImage request below the X server's limit (in 4-byte units).
        rows = (self.display.display.info.max_request_length - 6) // image.width
        for top in range(0, image.height, rows):
            strip = image.crop((0, top, image.width, min(top + rows, image.height)))
            self.window.put_image(
                self.gc, x, y + top, *strip.size, X.ZPixmap, 32, 0, strip.tobytes("raw", "BGRA")
            )

    def hide(self):
        if self.window is None:
            return
        from Xlib import Xatom

        # Unmapping alone can leave Gamescope displaying the last submitted frame.
        self.window.change_property(self.opacity, Xatom.CARDINAL, 32, [0])
        self.gc.free()
        self.window.destroy()
        self.display.sync()
        self.window = self.current = None

    def update(self, folder):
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
