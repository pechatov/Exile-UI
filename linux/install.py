#!/usr/bin/env python3
"""Build from a clean Exile UI commit, then switch the local installation."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "exile-ui"
LAUNCHER = Path.home() / ".local/bin/poe2-exile-ui"
MARKET_REPO = "https://github.com/pechatov/poe2-market.git"
AHK = "autohotkey/AutoHotkeyU64.exe"
AHK_VERSION = "1.1.37.02"
AHK_ARCHIVE = f"AutoHotkey_{AHK_VERSION}.zip"
AHK_RELEASE = f"https://github.com/AutoHotkey/AutoHotkey/releases/download/v{AHK_VERSION}/{AHK_ARCHIVE}"
AHK_MIRROR = f"https://www.autohotkey.com/download/1.1/{AHK_ARCHIVE}"
OCR = "tessdata/eng.traineddata"
AHK_HASH = "effdea83c6b7a1dc2ce9e9d40e91dfd59bed9fcbd580903423648b7ca97d9696"
OCR_HASH = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
ZIP_HASH = "6f3663f7cdd25063c8c8728f5d9b07813ced8780522fd1f124ba539e2854215f"


def run(*argv, **kwargs):
    return subprocess.run(argv, check=True, **kwargs)


def dependencies():
    for name in ("git", "curl", "tesseract", "xdotool", "xprop", "pgrep"):
        if not shutil.which(name):
            sys.exit(f"Missing dependency: {name}")
    if sys.version_info < (3, 12):
        sys.exit("Python 3.12+ required")
    import requests
    from PIL import ImageFont
    ImageFont.truetype("DejaVuSans-Bold.ttf", 14)


def download(url, dest):
    run("curl", "-fsSL", "--retry", "2", "--max-time", "120", "-o", dest, url)


def matches(path, digest):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


def runtime(stage):
    for name, digest in ((AHK, AHK_HASH), (OCR, OCR_HASH)):
        dest = stage / name
        dest.parent.mkdir(exist_ok=True)
        if matches(DATA / name, digest):
            shutil.copyfile(DATA / name, dest)
        elif name == AHK:
            archive = stage.parent / "ahk.zip"
            try:
                download(AHK_RELEASE, archive)
            except subprocess.CalledProcessError:
                print("AutoHotkey download from GitHub failed. Trying autohotkey.com.", file=sys.stderr)
                download(AHK_MIRROR, archive)
            if not matches(archive, ZIP_HASH):
                sys.exit("Unexpected AutoHotkey archive checksum")
            with zipfile.ZipFile(archive) as z:
                dest.write_bytes(z.read(dest.name))
        else:
            download("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata", dest)
        if not matches(dest, digest):
            sys.exit(f"Checksum mismatch: {name}")


def checkout(app, repo, revision):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        sys.exit("Expected a full Git commit SHA")
    run("git", "init", "-q", app)
    run("git", "-C", app, "fetch", "-q", "--depth=1", "--no-tags", "--", repo, revision)
    head = run("git", "-C", app, "rev-parse", "FETCH_HEAD", stdout=subprocess.PIPE, text=True)
    if head.stdout.strip() != revision:
        sys.exit("Unexpected Git revision")
    run("git", "-C", app, "-c", "core.autocrlf=false", "checkout", "-q", "--detach", revision)
    shutil.rmtree(app / ".git")
    if any(p.is_symlink() for p in app.rglob("*")):
        sys.exit("Review upstream symlinks before installing")


def check_app(app):
    # GitHub archives omit Act Decoder maps via export-ignore.
    decoder = app / "img/GUI/act-decoder"
    files = json.loads((decoder / "file-list 2.json").read_text(encoding="utf-8-sig"))
    if not files or not all((decoder / "zones 2" / key).is_file() for key in files):
        sys.exit("Incomplete Act Decoder maps")
    includes = set()
    for source in [app / "Exile UI.ahk", *(app / "modules").glob("*.ahk")]:
        code = source.read_text(encoding="utf-8-sig")
        for name in re.findall(r"(?im)^#include .*?integration[\\/](linux-[\w-]+\.ahk)", code):
            includes.add(name)
            if not (app.parent / "integration" / name).is_file():
                sys.exit(f"Missing include {name} in {source.name}")
    required = {"linux-" + name + ".ahk" for name in ("hotkeys", "ocr", "favours", "iteminfo", "stash", "craft")}
    if required - includes:
        sys.exit(f"Missing Linux hooks: {sorted(required - includes)}")


def preserve(old, app):
    for pattern in ("ini", "ini 2", "exports", "add-ons", "cheat-sheets*",
                    "img/Recognition*", "img/GUI/skill-tree*", "img/GUI/vaal street*",
                    "modules/hotkeys?custom*", "data/global/leagues*.json",
                    "data/global/?stash-ninja??prices*", "img/*.json", "img/*.jpg"):
        for source in old.glob(pattern):
            dest = app / source.relative_to(old)
            if source.is_dir():
                shutil.copytree(source, dest, dirs_exist_ok=True, symlinks=True)
            else:
                shutil.copy2(source, dest, follow_symlinks=False)


def write_ini(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-16", newline="\r\n")


GUIDE = "data/english/[leveltracker] default guide 2.json"


def guide_lines(acts):
    lines = []
    for i, act in enumerate(acts, 1):
        pages = json.dumps([page for page in act if page], ensure_ascii=False, separators=(",", ":"))
        lines.append(f'act{i}="{pages}"')
    return "\n".join(lines)


def campaign(app):
    acts = json.loads((app / GUIDE).read_text(encoding="utf-8-sig"))
    if not isinstance(acts, list) or len(acts) != 6 or not all(isinstance(a, list) and a for a in acts):
        sys.exit("Review the new campaign guide format")
    upgrade_guide(app / "ini 2/leveling guide.ini", acts)
    for profile in (app / "ini 2/profiles").glob("p*"):
        if (re.fullmatch(r"p[1-9][0-9]*", profile.name) and not profile.is_symlink()
                and (profile / "config.ini").is_file()):
            upgrade_guide(profile / "leveling guide.ini", acts)


def upgrade_guide(guide, acts):
    if not guide.exists():
        write_ini(guide, f"[Info]\ncustom=0\noptionals=1\n[Guide]\n{guide_lines(acts)}\n[progress]\npages=0\n")
        return
    # Only upgrade an exact copy of the previous bundled route. Preserve
    # character, page counter and all other sections, including unknown keys.
    previous = DATA / "app" / GUIDE
    if not previous.exists():
        return
    try:
        text = guide.read_text(encoding="utf-16")
        old = json.loads(previous.read_text(encoding="utf-8-sig"))
        route = guide_lines(old)
    except (UnicodeError, ValueError, TypeError):
        return
    if "custom=0" in text.splitlines() and f"[Guide]\n{route}\n" in text and acts != old:
        write_ini(guide, text.replace(f"[Guide]\n{route}\n", f"[Guide]\n{guide_lines(acts)}\n", 1))


def presets(app, root=ROOT):
    for source in (root / "config").glob("ini*/*.ini"):
        dest = app / source.relative_to(root / "config")
        if not dest.exists():
            write_ini(dest, source.read_text())
    campaign(app)
    sample = app / "img/Recognition (1440p)/GUI/runeshaping 2.bmp"
    if not sample.exists():
        sample.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / "config" / sample.name, sample)
    (app / "data/log.txt").touch()


def migrate_prices(old, new):
    # The original timer called the client with a LAN URL embedded in its source.
    if (old / "prices.url").is_file():
        shutil.copyfile(old / "prices.url", new / "prices.url")
    elif (old / "favours_prices.py").is_file():
        code = (old / "favours_prices.py").read_text()
        match = re.search(r'os.environ.get\("POE_PRICES_URL", "(http://[0-9.]+:30126/v1/prices)"\)', code)
        if match:
            (new / "prices.url").write_text(match[1] + "\n")


def prepare(stage, market_repo):
    app = stage / "app"
    revision = run("git", "-C", ROOT.parent, "rev-parse", "HEAD",
                   text=True, stdout=subprocess.PIPE).stdout.strip()
    checkout(app, ROOT.parent, revision)
    # Read presets, launcher, adapter and pin from the same commit as the AHK modules.
    linux = stage.parent / "linux"
    (app / "linux").rename(linux)
    shutil.rmtree(app / ".github", ignore_errors=True)
    adapter = stage / "integration"
    (linux / "integration").rename(adapter)
    check_app(app)
    pin = (linux / "market-revision").read_text().strip()
    market = stage.parent / "market"
    checkout(market, market_repo, pin)
    (market / "src/poe2_market").rename(adapter / "poe2_market")
    (adapter / "market-revision").write_text(pin + "\n")
    migrate_prices(DATA / "integration", adapter)
    run(sys.executable, "-B", "-c",
        "import inventory, favours, favours_prices, inventory_market, poe2_market; "
        "poe2_market.rules(); print('poe2-market', poe2_market.__version__)", cwd=adapter)
    preserve(DATA / "app", app)
    presets(app, linux)
    runtime(stage)
    leagues = app / "data/global/leagues 2.json"
    if not leagues.exists():
        temp = stage.parent / "leagues.json"
        try:
            download("https://raw.githubusercontent.com/Lailloken/Exile-UI/refs/heads/misc/leagues%202.json", temp)
            if json.loads(temp.read_text())["sc"]["trade"]["standard"] != "Standard":
                raise ValueError
            temp.replace(leagues)
        except (subprocess.CalledProcessError, ValueError, TypeError, KeyError):
            print("Refresh leagues in Exile UI settings.", file=sys.stderr)
    (stage / "source-commit.txt").write_text(revision + "\n")
    print(f"Prepared {revision}")


def ensure_closed():
    pattern = r"([A]utoHotkeyU64.exe.*(Exile UI|launch|watch-overlay)\.ahk|[P]athOfExile(Steam|_x64Steam)?\.exe|[/]bin/poe2-exile-ui( |$))"
    if subprocess.run(["pgrep", "-if", "-u", str(os.getuid()), pattern], stdout=subprocess.DEVNULL).returncode != 1:
        sys.exit("Close Path of Exile and Exile UI before installing, or use --check.")


def activate(stage, root=ROOT):
    ensure_closed()
    DATA.mkdir(exist_ok=True)
    LAUNCHER.parent.mkdir(parents=True, exist_ok=True)
    backup = DATA.parent / "exile-ui-backups" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup.mkdir(parents=True)
    print(f"Backup: {backup}", flush=True)
    if LAUNCHER.exists() or LAUNCHER.is_symlink():
        shutil.copy2(LAUNCHER, backup / LAUNCHER.name, follow_symlinks=False)
    swapped = []
    with tempfile.TemporaryDirectory(dir=LAUNCHER.parent) as temp:
        launcher = Path(temp) / LAUNCHER.name
        shutil.copy2(root / "bin" / LAUNCHER.name, launcher)
        try:
            for source in sorted(stage.iterdir()):
                dest = DATA / source.name
                if dest.exists() or dest.is_symlink():
                    dest.rename(backup / source.name)
                swapped.append(dest)
                source.rename(dest)
            launcher.replace(LAUNCHER)
        except BaseException:
            for dest in reversed(swapped):
                if dest.exists():
                    dest.rename(stage / dest.name)
                old = backup / dest.name
                if old.exists() or old.is_symlink():
                    old.rename(dest)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market-repo", default=MARKET_REPO, help="Git URL or local poe2-market clone")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="prepare in a temporary directory and discard")
    mode.add_argument("--audit", action="store_true", help="compare installed files offline, without changing them")
    args = parser.parse_args()
    if args.audit:
        sys.dont_write_bytecode = True
        import audit
        market = ROOT.parent.parent / "poe2-market" if args.market_repo == MARKET_REPO else Path(args.market_repo)
        sys.exit(audit.run(ROOT, DATA, LAUNCHER, market, {AHK: AHK_HASH, OCR: OCR_HASH}))
    os.umask(0o077)
    dependencies()
    if args.check:
        with tempfile.TemporaryDirectory() as temp:
            prepare(Path(temp) / "data", args.market_repo)
        return
    ensure_closed()
    DATA.parent.mkdir(parents=True, exist_ok=True)
    with (DATA.parent / ".exile-ui.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=DATA.parent) as temp:
            stage = Path(temp) / "data"
            prepare(stage, args.market_repo)
            activate(stage, stage.parent / "linux")
    print(f'Steam launch options: "{LAUNCHER}" %command%')


if __name__ == "__main__":
    main()
