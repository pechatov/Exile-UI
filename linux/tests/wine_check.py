"""Runs inside check-wine.sh's private mount, PID and network namespaces."""
import json
import os
import socket
import time
import shutil
import subprocess
import sys
from pathlib import Path

tmp = Path("/tmp")
ahk = "/AutoHotkeyU64.exe"
repo = Path("/src")
stage = tmp / "ahk-stage"
app = stage / "app"
integ = stage / "integration"
app.mkdir(parents=True)
shutil.copy2(repo / "Exile UI.ahk", app / "Exile UI.ahk")
shutil.copytree(repo / "modules", app / "modules")
shutil.copytree(repo / "data", app / "data")
shutil.copytree(repo / "linux/integration", integ)

env = dict(os.environ, WINEPREFIX=str(tmp / "wine"), WINEDEBUG="-all", WINEDLLOVERRIDES="mscoree,mshtml=")
sys.path.insert(0, str(integ))
from input_observer import SIZE, Ring, XState

from input_session_check import exercise
# Parse the launcher without entering its Run block.
syntax = integ / "launcher-syntax.ahk"
syntax.write_text("FileAppend, launcher OK, *\nExitApp, 0\n#Include %A_ScriptDir%\\launch.ahk\n")
parsed = subprocess.run(["wine", ahk, "/ErrorStdOut", syntax.name], cwd=integ, env=env,
                        capture_output=True, text=True, timeout=45)
if parsed.returncode or "launcher OK" not in parsed.stdout:
    sys.exit(f"Launcher parse failed: {parsed.stdout}\n{parsed.stderr}")
print("Launcher parse OK", flush=True)
exercise(integ, env, ahk)

folder = tmp / "observe"
folder.mkdir()
for name in ("ui", "wine"):
    (folder / name).write_bytes(bytes(SIZE))
env["EXILE_UI_INPUT_DIR"] = r"Z:\tmp\observe"
shutil.copy2(repo / "linux/tests/profiles.ahk", app)
(app / "profile-test.tmp").touch()
result = subprocess.run(["wine", ahk, "/ErrorStdOut", "profiles.ahk"], cwd=app, env=env,
                        capture_output=True, text=True, timeout=45)
if result.returncode or "profile tests OK" not in result.stdout:
    sys.exit(f"Profile tests failed ({result.returncode}): {result.stdout}\n{result.stderr}")
print(result.stdout)
shutil.copy2(repo / "linux/tests/interaction.ahk", integ)
(integ / "interaction-test.tmp").touch()
ui = list(Ring(folder / "ui").drain())
assert ui == [(code, 0, False, 0) for code in (28, 27, 29, 22, 27, 30, 27, 31)], ui
print("UI observation OK")

# A disposable X11 target verifies the observer's game filter and focus loss.
from Xlib import X, display, error
from Xlib.ext import shape
from PIL import Image
from favours_overlay import GamescopeOverlay

x = display.Display()
root = x.screen().root
target = root.create_window(0, 0, 100, 100, 0, X.CopyFromParent)
target.set_wm_name("Path of Exile 2")
target.set_wm_class("steam_app_2694490", "steam_app_2694490")
target.map()
target.set_input_focus(X.RevertToParent, X.CurrentTime)
x.sync()
probe = XState(True)
assert probe.sample() == (True, 0)
assert probe.window.get_attributes().your_event_mask == X.FocusChangeMask
popup = root.create_window(110, 0, 50, 50, 0, X.CopyFromParent)
popup.map()
popup.set_input_focus(X.RevertToParent, X.CurrentTime)
target.set_input_focus(X.RevertToParent, X.CurrentTime)
x.sync()
assert probe.sample() == (True, 0) and probe.interrupted
assert probe.sample() == (True, 0) and not probe.interrupted
popup.destroy()
print("Short X11 focus loss OK")

# Replace a frame on a real 32-bit X drawable without remapping or taking focus.
panels = tmp / "spool/favours/wayland"
panels.mkdir(parents=True)
frames = tmp / "spool/inventory"
frames.mkdir()
overlay = GamescopeOverlay()
overlay.watch_windows(panels)
panel = panels / "inventory.panel"
for index, color in enumerate([(255, 0, 0), (0, 255, 0)]):
    name = f"1-2_{index}.bmp"
    frame = Image.new("RGB", (300, 120), color)
    frame.putpixel((1, 0), (128, 0, 128))
    frame.save(frames / name)
    panel.write_text(f"1-2 50 60 300 120 {name}")
    overlay.update(panels.parent)
    window = overlay.window
    if not index:
        xid = window.id
    assert window.id == xid
    assert not window.shape_get_rectangles(shape.SK.Input).rectangles
    pixels = window.get_image(50, 60, 2, 1, X.ZPixmap, 0xFFFFFFFF)
    assert pixels.data == bytes(reversed(color)) + b"\xff\0\0\0\0", pixels.data
    assert x.get_input_focus().focus == target

# If AHK dies with the inventory open, the test window must get both buttons back.
ready = panels / "bag-1-2"
for _ in range(100):
    if ready.exists():
        break
    time.sleep(0.01)
assert ready.exists()
for expired in (False, True):
    if expired:
        os.utime(panel, (1, 1))
        overlay.update(panels.parent)
        assert overlay.window is None and not ready.exists()
    for button in (8, 9):
        errors = error.CatchError()
        target.grab_button(button, X.AnyModifier, False, X.ButtonPressMask, X.GrabModeAsync,
                           X.GrabModeAsync, X.NONE, X.NONE, onerror=errors)
        x.sync()
        if expired:
            assert errors.get_error() is None
            target.ungrab_button(button, X.AnyModifier)
        else:
            assert isinstance(errors.get_error(), error.BadAccess)
overlay.close()
print("Overlay pixels, focus and button release OK")

target.destroy()
x.sync()
assert probe.sample()[0] is False
x.close()
probe.display.close()

log = folder / "events.jsonl"
with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
    server.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    server.bind(str(folder / "events"))
    observer = subprocess.Popen([sys.executable, "-B", integ / "input_observer.py", folder,
                                 log, "sdr", str(server.fileno())], pass_fds=(server.fileno(),))
result = subprocess.run(["wine", ahk, "/ErrorStdOut", "interaction.ahk"], cwd=integ, env=env,
                        capture_output=True, text=True, timeout=180)
if result.returncode or "interaction tests OK" not in result.stdout:
    sys.exit(f"Interaction tests failed ({result.returncode}): {result.stdout}\n{result.stderr}")
print(result.stdout)
time.sleep(0.1)
observer.terminate()
observer.wait(timeout=2)
records = [json.loads(line) for line in log.read_text().splitlines()]
assert [r["result"] for r in records if r["command"] == "esc"] == [
    "entered", "sent", "entered", "settings", "entered", "held"]
assert any(r["source"] == "wine" and r["result"] == "restored" for r in records)
assert {"busy", "target_changed", "focus_lost", "expired"} <= {
    r["result"] for r in records if r["command"] == "copy"}
latencies = [r["delay_ms"] for r in records if r["command"] == "ctrl_c" and r["result"] == "frame_ready"]
assert len(latencies) == 1 and 0 < latencies[0] < 2700, latencies
assert not any(word in log.read_text() for word in ("Interaction test", "Focus test", "item "))
events = list(Ring(folder / "wine").drain())
assert None not in events and any(code == 14 for code, *_ in events), events
assert {mask for code, mask, *_ in events if code == 2} == {16, 32}, events
assert {focus for code, mask, focus, hook in events if code == 1} == {True, False}, events
print("Wine observation OK", flush=True)
del env["EXILE_UI_INPUT_DIR"]
shutil.copy2(repo / "linux/tests/copy-shutdown.ahk", integ)
for ctrl in ("held", "released"):
    result = subprocess.run(["wine", ahk, "/ErrorStdOut", "copy-shutdown.ahk", ctrl], cwd=integ, env=env,
                            capture_output=True, text=True, timeout=15)
    if result.returncode or "shutdown OK" not in result.stdout:
        sys.exit(f"Interrupted copy ({ctrl}) failed ({result.returncode}): {result.stdout}\n{result.stderr}")
print("Interrupted copy releases owned keys OK", flush=True)
for rel, wait in [
    ("app/Exile UI.ahk", 18),
    ("app/modules/_secondary thread.ahk", 8),
    ("integration/linux-inventory.ahk", 8),
    ("integration/watch-overlay.ahk", 8),
]:
    try:
        r = subprocess.run(
            ["wine", ahk, "/ErrorStdOut", str(stage / rel)],
            cwd=str(app),
            env=env,
            capture_output=True,
            text=True,
            timeout=wait,
        )
        if r.returncode == 2 or "Error" in r.stderr or "==>" in r.stderr:
            sys.stderr.write(f"AHK load failed for {rel} (rc={r.returncode}):\n{r.stderr}\n")
            sys.exit(1)
    except subprocess.TimeoutExpired as exc:
        err = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        if "==>" in err:
            sys.stderr.write(f"AHK load error in {rel}:\n{err}\n")
            sys.exit(1)
print("AHK load check OK")
