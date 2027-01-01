"""Handle backpack side buttons without routing pointer motion through Wine."""

import logging
import re
import select
import threading

from input_events import report

log = logging.getLogger(__name__)


class BagButtons:
    def __init__(self, badge, path, bounds, handler=None):
        self.badge = badge
        self.ready = path
        self.press = path.with_suffix(".press")
        self.bounds = bounds
        self.handler = handler
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    @classmethod
    def parse(cls, title, badge, folder):
        match = re.fullmatch(r"Exile UI: Bag (\d+-\d+) (\d+) (\d+) (\d+) (\d+)", title)
        if not match or not folder:
            return None
        x, y, w, h = map(int, match.groups()[1:])
        if not w or not h or x + w > 3440 or y + h > 1440:
            return None
        return cls(badge, folder / ("bag-" + match[1]), (x, y, x + w, y + h))

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=0.25)

    def handle(self, connection, event):
        from Xlib import X

        if self.handler:
            accepted = False
            try:
                accepted = not self.stop.is_set() and self.handler(event)
            finally:
                connection.allow_events(X.AsyncPointer if accepted else X.ReplayPointer, event.time)
                connection.flush()
            return
        left, top, right, bottom = self.bounds
        inside = left <= event.root_x < right and top <= event.root_y < bottom
        accept = inside and not self.stop.is_set()
        # Replay outside presses to the game with their original coordinates.
        connection.allow_events(X.AsyncPointer if accept else X.ReplayPointer, event.time)
        connection.flush()
        if accept:
            tmp = self.ready.with_suffix(".tmp")
            tmp.write_text(f"{event.detail} {event.root_x} {event.root_y}")
            tmp.replace(self.press)
            report(b"bag8" if event.detail == 8 else b"bag9")

    def run(self):
        # A separate connection keeps synchronous button grabs independent of
        # screenshot latency. Only buttons 8 and 9 on the game window can match.
        from Xlib import X, display, error

        connection = None
        try:
            connection = display.Display()
            game = connection.get_input_focus().focus
            if self.handler:
                if getattr(game, "id", None) != self.badge:
                    return
            elif (not hasattr(game, "get_wm_name") or game.get_wm_name() != "Path of Exile 2"
                  or (game.get_wm_class() or ("",))[-1] != "steam_app_2694490"):
                return
            errors = error.CatchError()
            for button in (8, 9):
                game.grab_button(button, X.AnyModifier, False, X.ButtonPressMask,
                                 X.GrabModeSync, X.GrabModeAsync, X.NONE, X.NONE, onerror=errors)
            connection.sync()
            if errors.get_error():
                log.warning("Cannot reserve backpack buttons")
                return
            self.ready.touch()
            while not self.stop.is_set():
                if not connection.pending_events() and not select.select([connection], [], [], 0.05)[0]:
                    continue
                event = connection.next_event()
                if event.type == X.ButtonPress:
                    self.handle(connection, event)
        except Exception:
            log.exception("Backpack buttons unavailable")
        finally:
            if connection:
                connection.close()
            self.ready.unlink(missing_ok=True)
            self.press.unlink(missing_ok=True)
