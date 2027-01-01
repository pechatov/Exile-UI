"""Private Xvfb only. Exercise the actual service, Wine and a disposable edit."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from Xlib import display, error, X, XK
from Xlib.ext import xtest


def wait_for(check, timeout=3):
    for _ in range(timeout * 100):
        if check():
            return
        time.sleep(.01)
    raise AssertionError("input condition timed out")


def exercise(integ, env, ahk):
    assert os.environ["DISPLAY"] == ":91" and Path("/tmp/isolated-input-test").is_file()
    session = "ab" * 16
    base = integ / "control-test"
    folder = base / "control"
    folder.mkdir(parents=True)
    (integ / "input-test.tmp").touch()
    shutil.copy2(Path(__file__).with_name("input-session.ahk"), integ)
    stub = base / "hyprctl"
    stub.write_text("""#!/bin/sh
echo '{"title":"Path of Exile 2","class":"gamescope","fullscreen":2}'
""")
    stub.chmod(0o700)
    address = str(base / "commands")
    log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    log.bind(str(base / "events"))
    log.setblocking(False)
    config = dict(env, EXILE_UI_SESSION=session, EXILE_UI_ACTIONS="alt,mouse,price,inspect,settings",
                  EXILE_UI_INPUT_SOCKET=str(base / "events"),
                  EXILE_UI_SETTINGS=str(base / "settings"), PATH=str(base) + ":" + env["PATH"])
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(address)
        server.listen(4)
        agent = subprocess.Popen([sys.executable, "-B", integ / "input_service.py", folder, "sdr",
                                  str(server.fileno())], env=config, pass_fds=(server.fileno(),))
    adapter = subprocess.Popen(["wine", ahk, "/ErrorStdOut", "input-session.ahk"], cwd=integ, env=config,
                               stdout=subprocess.PIPE, text=True)
    d = display.Display()
    try:
        wait_for((folder / "state").exists, timeout=20)
        # Xvfb has no WM to promote Wine's foreground window from PointerRoot.
        root = d.screen().root
        game = next(w for w in root.query_tree().children if w.get_wm_name() == "Path of Exile 2")
        game.set_input_focus(X.RevertToParent, X.CurrentTime)
        d.sync()
        wait_for((folder / "buttons").exists)
        win = d.get_input_focus().focus
        assert win.get_wm_name() == "Path of Exile 2"
        win.warp_pointer(115, 110)
        d.sync()
        stamp = (folder / "buttons").stat().st_ino
        cycles = 100
        for number, name in enumerate(("Alt_L", "Alt_R", 8, 9) * cycles, 1):
            assert (folder / "buttons").stat().st_ino == stamp, "unexpected button re-registration"
            pointer = win.query_pointer()
            assert (pointer.win_x, pointer.win_y) == (115, 110)
            key = isinstance(name, str)
            code = d.keysym_to_keycode(getattr(XK, "XK_" + name)) if key else name
            xtest.fake_input(d, X.KeyPress if key else X.ButtonPress, code)
            d.sync()
            time.sleep(.05)
            xtest.fake_input(d, X.KeyRelease if key else X.ButtonRelease, code)
            d.sync()
            job = base / f"77-88_{number}.job"
            feedback = []
            try:
                wait_for(job.exists)
            finally:
                while True:
                    try:
                        feedback.append(log.recv(16))
                    except BlockingIOError:
                        break
            assert job.read_text().startswith("inventory 1 1 0\nItem Class: Rings")
            assert d.get_input_focus().focus == win
            if number % 100 == 0:
                print(f"Verified {number} single-copy gestures", flush=True)
            time.sleep(.05)
        assert len(list(base.glob("*.job"))) == 4 * cycles
        # A change of cell during Alt must cancel it.
        alt = d.keysym_to_keycode(XK.XK_Alt_L)
        xtest.fake_input(d, X.KeyPress, alt)
        win.warp_pointer(315, 110)
        xtest.fake_input(d, X.KeyRelease, alt)
        d.sync()
        time.sleep(.35)
        assert len(list(base.glob("*.job"))) == 4 * cycles
        # Lose and regain X11 focus between two Wine polls.
        popup = root.create_window(810, 0, 50, 50, 0, X.CopyFromParent)
        popup.map()
        xtest.fake_input(d, X.KeyPress, alt)
        popup.set_input_focus(X.RevertToParent, X.CurrentTime)
        win.set_input_focus(X.RevertToParent, X.CurrentTime)
        xtest.fake_input(d, X.KeyRelease, alt)
        popup.destroy()
        d.sync()
        time.sleep(.35)
        assert len(list(base.glob("*.job"))) == 4 * cycles
        wait_for((folder / "buttons").exists)
        # The test edit may need the ordinary retry after an advanced chord.
        for mode in ("price_alt", "price_shift", "price_both") + ("price",) * cycles:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(2)
                client.connect(address)
                client.sendall(f"{session} {time.monotonic_ns() // 1_000_000} {mode}\n".encode())
                assert client.recv(4096).startswith(b"Item Class: Rings\nRarity: Rare\nTest Item"), mode
        print("Verified standard and advanced price requests", flush=True)
        last = 0
        for i in range(cycles):
            tick, hwnd, *_ = (folder / "state").read_text().split()
            request = folder / "inspect"
            request.with_suffix(".part").write_text(f"11-{i} {tick} {hwnd} 315 110")
            request.with_suffix(".part").replace(request)
            done = folder / f"done-11-{i}"
            wait_for(done.exists)
            seq = int(done.read_text())
            assert seq > last
            last = seq
        assert len(list(base.glob("*.job"))) == 4 * cycles
        (base / "settings").touch()
        wait_for((folder / "settings").exists)
        # A crash closes the X connection even if the service cannot clean up.
        agent.kill()
        agent.wait(timeout=3)
        for button in (8, 9):
            errors = error.CatchError()
            win.grab_button(button, X.AnyModifier, False, X.ButtonPressMask, X.GrabModeAsync,
                            X.GrabModeAsync, X.NONE, X.NONE, onerror=errors)
            d.sync()
            assert errors.get_error() is None
            win.ungrab_button(button, X.AnyModifier)
        xtest.fake_input(d, X.KeyPress, alt)
        xtest.fake_input(d, X.KeyRelease, alt)
        d.sync()
        time.sleep(.3)
        assert len(list(base.glob("*.job"))) == 4 * cycles
        assert d.get_input_focus().focus == win
        (folder / "stop").touch()
        output, _ = adapter.communicate(timeout=10)
        assert adapter.returncode == 0 and "session adapter OK" in output, output
        print("Session Alt, mouse, price, inspect, settings, focus and service crash OK", flush=True)
    except Exception:
        print("Session fixture failed", agent.poll(), adapter.poll(), [p.name for p in folder.iterdir()])
        if "feedback" in locals():
            print(number, name, feedback)
            print(pointer, win.query_pointer(), stamp, (folder / "buttons").stat().st_ino)
        if (base / "inventory.log").exists():
            print((base / "inventory.log").read_text()[-550:])
        if adapter.poll() is not None:
            print(adapter.stdout.read()[:320])
        raise
    finally:
        log.close()
        d.close()
        agent.terminate()
        agent.wait(timeout=3)
        if adapter.poll() is None:
            adapter.kill()
            adapter.wait()
