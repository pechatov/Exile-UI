"""Detect panels and draw item frames for the Wine overlay."""
from dataclasses import dataclass
from functools import lru_cache
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time

from PIL import Image, ImageDraw, ImageFont
from poe2_market import evaluate, rules
from poe2_market.inventory import DATABASE, EQUIPMENT, clean, history, main, record

try:
    from poe2_market.inventory_ml import Router
except ModuleNotFoundError as exc:
    if exc.name != "poe2_market.inventory_ml":
        raise
    Router = None  # The pinned market package may predate the optional adapter.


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


def cell_background(pixels, left, top):
    """Sample the interior, clear of frame borders and grid lines."""
    green = dark = 0
    # 11 x 11 samples in a 70-71 px cell. Even a narrow weapon with no
    # artwork in one corner still has a red, blue or green background there.
    for x in range(left+8, left+63, 5):
        for y in range(top+8, top+63, 5):
            r, g, b = pixels[x, y][:3]
            green += 25 <= g <= 85 and max(r, b) <= 15
            dark += max(r, g, b) < 25
    if green >= 8:
        return "hover"
    if dark >= 110:
        return "empty"
    return "item"


def footprint(image, col, row, size, grid=BAG, occupied=()):
    """Locate an item on the current grid or, for older clients, the opening panel."""
    w, h = size
    cols, rows = len(grid.x)-1, len(grid.y)-1
    if not (0 <= col < cols and 0 <= row < rows and 1 <= w <= 2 and 1 <= h <= 4):
        raise ValueError("Invalid inventory cell")
    candidates = [(x, y) for x in range(max(0, col-w+1), min(col, cols-w)+1)
                  for y in range(max(0, row-h+1), min(row, rows-h)+1)]
    if len(candidates) == 1:
        return *candidates[0], w, h

    pixels = image.load()
    xs, ys = grid.x, grid.y
    empty = {}
    if image.size == grid.size:
        xs = tuple(x - xs[0] for x in xs)
        ys = tuple(y - ys[0] for y in ys)

        @lru_cache(None)
        def background(i, j):
            return cell_background(pixels, xs[i], ys[j])

        # PoE tints the hovered item green. Inspect all placements containing
        # the copied cell before trusting dividers obscured by the tooltip.
        matches = []
        highlighted = set()
        for x, y in candidates:
            cells = {(i, j): background(i, j) for i in range(x, x+w) for j in range(y, y+h)}
            empty[x, y] = sum(value == "empty" for value in cells.values())
            hover = {cell for cell, value in cells.items() if value == "hover"}
            highlighted.update(hover)
            if len(hover) == w*h:
                matches.append((x, y))
        if len(matches) == 1:
            return *matches[0], w, h
        # Dense artwork can cover the tint of entire cells, even the one
        # under the cursor. Require a visible majority spanning all four
        # edges so a smaller neighbour cannot pull the frame towards it.
        if not matches and len(highlighted) > w*h // 2:
            lit_x, lit_y = zip(*highlighted)
            left, top = min(lit_x), min(lit_y)
            if (max(lit_x) - left + 1 == w and max(lit_y) - top + 1 == h
                    and empty.get((left, top)) == 0):
                return left, top, w, h
        # A previous frame at the cursor may belong to a replaced item.
        occupied = [rect for rect in occupied if not overlaps(rect, (col, row, 1, 1))]

    @lru_cache(None)
    def seam(vertical, index, segment):
        edges, spans = (xs, ys) if vertical else (ys, xs)
        if index in (0, len(edges)-1):
            return 20

        def intensity(p, q):
            # Gold has both red and green. A red or green cell tint only lifts one.
            rgb = pixels[p, q] if vertical else pixels[q, p]
            return min(rgb[0], rgb[1])

        def contrast(p):
            # A neighbouring item can hide one flank of a divider. Count each
            # side separately so alternating highlights don't form a full line.
            before = after = 0
            for q in range(spans[segment]+6, spans[segment+1]-5, 3):
                threshold = intensity(p, q) - 21
                before += intensity(p-2, q) < threshold
                after += intensity(p+2, q) < threshold
            return max(before, after)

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
        return free, -empty.get(pos, 0), -dividers, vertical + horizontal

    left, top = max(candidates, key=score)
    return left, top, w, h


@dataclass(frozen=True)
class Frame:
    color: str
    price: str = ""


def price_label(estimate):
    if estimate.get("source") != "poe.ninja":
        return ""
    # Older market revisions only returned the total in divines.
    if estimate["div"] < 1 and "ex" in estimate:
        value, currency = estimate["ex"], "ex"
    else:
        value, currency = estimate["div"], "div"
    if value < .01:
        return "<0.01 " + currency
    number = f"{value:.2f}".rstrip("0").rstrip(".") if value < 100 else f"{value:.0f}"
    return f"{number} {currency}"


@lru_cache(maxsize=8)
def price_font(size):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def draw_price(draw, area, label):
    left, _, right, bottom = area
    width = right - left - 12
    for size in range(15, 8, -1):
        font = price_font(size)
        if font.getlength(label) <= width:
            break
    center = (left + right) // 2
    half = min((right - left) // 2 - 4, int(font.getlength(label) / 2) + 4)
    draw.rectangle((center-half, bottom-23, center+half, bottom-4), fill="#120f14")
    draw.text((center, bottom-14), label, anchor="mm", font=font, fill="#fff2cf")


def mark_frame(frames, pos, color, price=""):
    # If every possible placement conflicted, discard only the stale marks.
    for other in list(frames):
        if other != pos and overlaps(pos, other):
            del frames[other]
    frames[pos] = Frame(color, price)


def remove_frame(frames, col, row):
    cell = (col, row, 1, 1)
    pos = next((rect for rect in frames if overlaps(rect, cell)), None)
    if pos is not None:
        del frames[pos]
    return pos


def render(frames, colors, grid=BAG):
    canvas = Image.new("RGB", grid.size, KEY)
    draw = ImageDraw.Draw(canvas)
    for (x, y, w, h), frame in frames.items():
        area = (grid.x[x]-grid.x[0]+1, grid.y[y]-grid.y[0]+1,
                grid.x[x+w]-grid.x[0]-2, grid.y[y+h]-grid.y[0]-2)
        draw.rectangle(area, outline="#120f14", width=5)
        draw.rectangle((area[0]+1, area[1]+1, area[2]-1, area[3]-1), outline=colors[frame.color], width=3)
        if frame.price:
            draw_price(draw, area, frame.price)
    return canvas


def publish_frame(job, grid, frames, profile):
    tmp = job.with_suffix(".tmp")
    render(frames, profile[0]["colors"], grid).save(tmp, format="BMP")
    tmp.replace(job.with_suffix(".bmp"))


def refresh_shop(views, image):
    """Replace the shop grid and its marks without touching the backpack."""
    if "shop" not in views or image.size != (885, 1140):
        raise ValueError("Unexpected shop tab")
    views["shop"] = (SHOP, image, {})


def configure_logging():
    session = logging.StreamHandler()
    session.addFilter(lambda entry: not getattr(entry, "private_item", False))
    logging.basicConfig(level=logging.INFO, handlers=[session],
                        format="%(asctime)s Inventory %(levelname)s %(message)s")
    try:
        DATABASE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        handler = RotatingFileHandler(DATABASE.with_suffix(".log"), maxBytes=5 * 1024**2,
                                      backupCount=3, encoding="utf-8")
    except OSError:
        logging.exception("Cannot open inventory log, using session log only")
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(handler)


def forward_input(stream):
    # Wine appends to this temporary file even when copying fails before a job exists.
    while line := stream.readline():
        if not line.endswith(b"\n"):
            stream.seek(-len(line), os.SEEK_CUR)
            break
        event = line.decode("utf-8", errors="replace").strip()
        logging.log(logging.ERROR if " ERROR " in event else logging.INFO, "Overlay %s", event)


def log_evaluation(ident, result, pos):
    estimate = result["estimate"]
    if estimate.get("source") == "poe.ninja":
        logging.info("Evaluation #%s job=%s panel=%s pos=%s base=%r color=%s source=poe.ninja "
                     "quantity=%s div=%s stamp=%s", ident, result["request_id"], result["panel"],
                     pos, result["base"], result["color"], result["quantity"], estimate["div"], estimate["stamp"])
        return
    ml = result.get("ml", {})
    level = logging.INFO
    if ml.get("reason") in ("invalid_item", "unavailable"):
        level = logging.ERROR
    elif ml.get("issues") or ml.get("unknown_modifiers"):
        level = logging.WARNING
    reason = estimate.get("review_reason", ml.get("reason"))
    craft = result.get("craft")
    slots = (" free_prefix={free_prefix} free_suffix={free_suffix} weak={weak} low_tier={low_tier}".format(**craft)
             if craft else "")
    logging.log(level, "Evaluation #%s job=%s panel=%s pos=%s base=%r kind=%r ilvl=%s color=%s "
                "mode=%s reason=%s score=%s threshold=%s ms=%s issues=%s unknown=%d%s",
                ident, result["request_id"], result["panel"], pos, result["base"], result["kind"],
                result["ilvl"], result["color"], ml.get("mode", "legacy"), reason,
                ml.get("score"), ml.get("threshold"), ml.get("elapsed_ms"), ml.get("issues", []),
                len(ml.get("unknown_modifiers", [])), slots)


def serve(spool):
    with (spool / "inventory.log").open("a+b") as trace:
        trace.seek(0)
        process_jobs(spool, trace)


def process_jobs(spool, trace):
    folder = spool / "inventory"
    folder.mkdir(exist_ok=True)
    db = history(DATABASE)
    active, views, shop_tab = None, {}, 0
    profile = rules()
    router = Router() if Router else None
    if router:
        router.reload()
    logging.info("Worker started, mode=%s", router.mode if router else "legacy")
    while spool.is_dir():
        forward_input(trace)
        for job in sorted(folder.glob("*.job"), key=lambda p: p.stat().st_mtime_ns):
            item_text = ident = None
            snapshot = job.with_suffix(".grid.bmp")
            try:
                session, action = job.stem.split("_", 1)
                if action == "open":
                    with Image.open(job) as src:
                        detected = panels(src.convert("RGB"))
                    if session == active and "shop" in views:
                        # A second open in this session only refreshes the backpack.
                        detected["shop"] = views["shop"]
                    else:
                        active, shop_tab = None, 0
                    views = detected
                    logging.info("Detected panels: %s job=%s", ", ".join(views) or "none", job.stem)
                    if views:
                        profile = rules()
                        if router:
                            router.reload()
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
                elif session == active and action.startswith("remove"):
                    col, row = map(int, job.read_text(encoding="ascii").split())
                    grid, _, frames = views["inventory"]
                    pos = remove_frame(frames, col, row)
                    logging.info("Frame removal job=%s cell=%s removed=%s remaining=%d",
                                 job.stem, (col, row), pos, len(frames))
                    publish_frame(job, grid, frames, profile)
                elif session == active:
                    coords, text = job.read_text(encoding="utf-8-sig").split("\n", 1)
                    item_text = clean(text)
                    name, col, row, tab = coords.split()
                    if name == "shop" and int(tab) != shop_tab:
                        logging.info("Skipped stale shop tab job=%s", job.stem)
                        continue
                    grid, image, frames = views[name]
                    result = router.evaluate(item_text, profile) if router else evaluate(item_text, profile)
                    result.update(panel=name, request_id=job.stem)
                    if snapshot.exists():
                        with Image.open(snapshot) as current:
                            if current.size != grid.size:
                                raise ValueError("Unexpected inventory grid dimensions")
                            image = current.convert("RGB")
                    pos = footprint(image, int(col), int(row), dimensions(result), grid, frames)
                    ident = record(db, item_text, result, pos)
                    log_evaluation(ident, result, pos)
                    mark_frame(frames, pos, result["color"], price_label(result["estimate"]))
                    publish_frame(job, grid, frames, profile)
            except Exception:
                logging.exception("Inventory request failed job=%s evaluation=%s", job.stem, ident)
                if item_text and ident is None:
                    logging.error("Unsaved item job=%s text=%r", job.stem, item_text,
                                  extra={"private_item": True})
            finally:
                snapshot.unlink(missing_ok=True)
                job.unlink(missing_ok=True)
        time.sleep(0.025)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        if len(sys.argv) != 3:
            sys.exit("Usage: inventory.py serve SPOOL")
        os.umask(0o077)
        configure_logging()
        try:
            serve(Path(sys.argv[2]))
        except Exception:
            logging.exception("Inventory worker stopped unexpectedly")
            sys.exit(1)
    else:
        main()
