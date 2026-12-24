"""Detect panels and draw item frames for the Wine overlay."""
from dataclasses import dataclass
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
import sys
import time

from PIL import Image, ImageDraw
from poe2_market import evaluate, rules
from poe2_market.inventory import DATABASE, EQUIPMENT, history, main, record


# Panel-local grid edges measured at 3440 x 1440.
@dataclass(frozen=True)
class Grid:
    name: str
    offset: int
    x: tuple
    y: tuple

    @property
    def size(self):
        return self.x[-1] - self.x[0], self.y[-1] - self.y[0]

    def descriptor(self):
        return " ".join(map(str, (self.name, self.offset + self.x[0], self.y[0],
                                  *self.size, len(self.x)-1, len(self.y)-1)))


X = [20, 90, 160, 230, 301, 371, 441, 511, 582, 652, 722, 792, 863]
Y = [787, 857, 927, 997, 1068, 1138]
BAG = Grid("inventory", 2555, tuple(X), tuple(Y))
SHOP = Grid("shop", 0, tuple(range(22, 863, 70)), tuple(range(215, 1056, 70)))
KEY = (128, 0, 128)


def inventory_visible(image):
    # Test distinct dark letters, gilded header and tabs, all from the same frame.
    if image.size != (885, 1140):
        return False
    gold = [(355,88), (438,96), (462,96), (471,95), (522,90), (377,98), (394,101), (520,95)]
    dark = [(363,92), (415,102), (489,96)]
    return (sum(min(image.getpixel(p)[:2]) >= 190 for p in gold) >= 6
            and sum(max(image.getpixel(p)[:3]) < 65 for p in dark) >= 2)


def shop_visible(image):
    """Match Merchant lettering and the active Shop tab, excluding Earnings."""
    if image.size != (885, 1140):
        return False
    gold = [(333,91), (356,96), (408,91), (438,89), (457,96), (492,96), (534,94), (553,94)]
    ink = [(366,96), (385,99), (397,95), (450,95), (499,96), (505,97)]
    shop_tab = [(257,139), (265,157), (324,139), (330,153)]
    earnings_tab = [(360,133), (385,158), (415,135), (511,136)]
    return (sum(min(image.getpixel(p)[:2]) > 190 for p in gold) >= 6
            and sum(max(image.getpixel(p)[:3]) < 65 for p in ink) >= 5
            and sum(55 < image.getpixel(p)[0] < 145 for p in shop_tab) >= 3
            and sum(image.getpixel(p)[0] > 155 for p in earnings_tab) >= 3)


def panels(shot):
    # Wine sends the two edges of one capture, omitting the middle of the screen.
    if shot.size != (1770, 1140):
        return {}
    images = {}
    for grid, x, check in ((SHOP, 0, shop_visible), (BAG, 885, inventory_visible)):
        panel = shot.crop((x, 0, x + 885, 1140))
        if check(panel):
            images[grid.name] = (grid, panel, {})
    return images


@lru_cache(maxsize=1)
def sizes():
    path = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "exile-ui/favours/base_items.json"
    try:
        return {v["name"].lower(): (v["inventory_width"], v["inventory_height"])
                for v in json.loads(path.read_text()).values()
                if v.get("release_state") == "released" and v.get("name")
                and 1 <= v["inventory_width"] <= 2 and 1 <= v["inventory_height"] <= 4}
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return {}


def dimensions(result):
    kind = result["kind"]
    # Even items without scoring rules can occupy multiple cells.
    size = sizes().get(result["base"].lower())
    if size:
        return size
    if kind not in EQUIPMENT or kind in {"rings", "amulets"}:
        return 1, 1
    if kind in {"gloves", "boots", "helmets", "bucklers", "claws", "talismans", "traps", "traptools"}:
        return 2, 2
    if kind in {"crossbows", "bows", "quarterstaves", "tower shields"} or kind.startswith("two hand"):
        return 2, 4
    if kind in {"spears", "staves"}:
        return 1, 4
    if kind in {"wands", "daggers"}:
        return 1, 3
    if kind == "belts":
        return 2, 1
    return 2, 3


def overlaps(first, second):
    x, y, w, h = first
    a, b, width, height = second
    return x < a + width and a < x + w and y < b + height and b < y + h


def footprint(image, col, row, size, grid=BAG, occupied=()):
    """Prefer free cells and avoid crossing intact grid lines."""
    w, h = size
    cols, rows = len(grid.x)-1, len(grid.y)-1
    if not (0 <= col < cols and 0 <= row < rows and 1 <= w <= 2 and 1 <= h <= 4):
        raise ValueError("Invalid inventory cell")
    pixels = image.load()

    @lru_cache(None)
    def seam(vertical, index, segment):
        edges, spans = (grid.x, grid.y) if vertical else (grid.y, grid.x)
        if index in (0, len(edges)-1):
            return 20

        def intensity(p, q):
            # Green retains contrast against the red background of unusable gear.
            channel = 1 if grid == SHOP else 0
            return pixels[p, q][channel] if vertical else pixels[q, p][channel]

        def contrast(p):
            return sum(intensity(p, q) > max(intensity(p-2, q), intensity(p+2, q)) + 21
                       for q in range(spans[segment]+6, spans[segment+1]-5, 3))
        return max(contrast(edges[index]+d) for d in (-1, 0, 1))

    def score(pos):
        x, y = pos
        vertical = sum(seam(True, i, j) * (1 if i in (x, x+w) else -1)
                       for i in range(x, x+w+1) for j in range(y, y+h))
        horizontal = sum(seam(False, j, i) * (1 if j in (y, y+h) else -1)
                         for i in range(x, x+w) for j in range(y, y+h+1))
        # A thin diagonal weapon may leave most of an inner seam visible.
        # A full line across the entire rectangle usually separates two items.
        intact = 18  # At least 18 of the 20 sampled pixels per cell edge.
        dividers = sum(all(seam(True, i, j) >= intact for j in range(y, y+h))
                       for i in range(x+1, x+w))
        dividers += sum(all(seam(False, j, i) >= intact for i in range(x, x+w))
                        for j in range(y+1, y+h))
        rect = (x, y, w, h)
        free = all(other == rect or not overlaps(rect, other) for other in occupied)
        return free, -dividers, vertical + horizontal

    candidates = [(x, y) for x in range(max(0, col-w+1), min(col, cols-w)+1)
                  for y in range(max(0, row-h+1), min(row, rows-h)+1)]
    left, top = max(candidates, key=score)
    return left, top, w, h


def mark_frame(frames, pos, color):
    # If every possible placement conflicted, discard only the stale marks.
    for other in list(frames):
        if other != pos and overlaps(pos, other):
            del frames[other]
    frames[pos] = color


def render(frames, colors, grid=BAG):
    canvas = Image.new("RGB", grid.size, KEY)
    draw = ImageDraw.Draw(canvas)
    for (x, y, w, h), color in frames.items():
        area = (grid.x[x]-grid.x[0]+1, grid.y[y]-grid.y[0]+1,
                grid.x[x+w]-grid.x[0]-2, grid.y[y+h]-grid.y[0]-2)
        draw.rectangle(area, outline="#120f14", width=5)
        draw.rectangle((area[0]+1, area[1]+1, area[2]-1, area[3]-1), outline=colors[color], width=3)
    return canvas


def refresh_shop(views, image):
    """Replace the shop grid and its marks without touching the backpack."""
    if "shop" not in views or image.size != (885, 1140):
        raise ValueError("Unexpected shop tab")
    views["shop"] = (SHOP, image, {})


def serve(spool):
    folder = spool / "inventory"
    folder.mkdir(exist_ok=True)
    db = history(DATABASE)
    active, views, shop_tab = None, {}, 0
    profile = rules()
    while spool.is_dir():
        for job in sorted(folder.glob("*.job"), key=lambda p: p.stat().st_mtime_ns):
            try:
                session, action = job.stem.split("_", 1)
                if action == "open":
                    active, views, shop_tab = None, {}, 0
                    with Image.open(job) as src:
                        shot = src.convert("RGB")
                    views = panels(shot)
                    del shot
                    logging.info("Detected panels: %s", ", ".join(views) or "none")
                    if views:
                        profile = rules()
                        active = session
                        ready = "\n".join(grid.descriptor() for grid, _, _ in views.values())
                        job.with_suffix(".tmp").write_text(ready, encoding="ascii")
                        job.with_suffix(".tmp").replace(job.with_suffix(".ready"))
                elif action == "close":
                    if active == session:
                        active, views = None, {}
                elif session == active and action.startswith("tab"):
                    tab = int(action[3:])
                    if tab > shop_tab:
                        with Image.open(job) as src:
                            refresh_shop(views, src.convert("RGB"))
                        shop_tab = tab
                        logging.info("Refreshed shop tab %s", tab)
                elif session == active:
                    coords, text = job.read_text(encoding="utf-8-sig").split("\n", 1)
                    name, col, row, tab = coords.split()
                    if name == "shop" and int(tab) != shop_tab:
                        continue
                    grid, image, frames = views[name]
                    result = evaluate(text, profile)
                    result["panel"] = name
                    pos = footprint(image, int(col), int(row), dimensions(result), grid, frames)
                    ident = record(db, text, result, pos)
                    logging.info("Evaluation #%s in %s: %s %s at %s", ident, name, result["color"], result["score"], pos)
                    mark_frame(frames, pos, result["color"])
                    render(frames, profile[0]["colors"], grid).save(job.with_suffix(".tmp"), format="BMP")
                    job.with_suffix(".tmp").replace(job.with_suffix(".bmp"))
            except Exception:
                logging.exception("Inventory request failed")
            finally:
                job.unlink(missing_ok=True)
        time.sleep(0.025)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        if len(sys.argv) != 3:
            sys.exit("Usage: inventory.py serve SPOOL")
        os.umask(0o077)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s Inventory %(message)s")
        serve(Path(sys.argv[2]))
    else:
        main()
