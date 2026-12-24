"""Build and cache the Favours recognition catalogue."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import io
import logging
import re
import time

from PIL import Image
from poe2_market.favours_market import CACHE, DAY, cached, get

log = logging.getLogger(__name__)
BASES = "https://repoe-fork.github.io/poe2/base_items.json"
UNIQUES = "https://poe2db.tw/us/Unique_item"
ART = "https://cdn.poe2db.tw/image/"


def icon_path(url):
    return CACHE / (hashlib.sha256(url.encode()).hexdigest() + ".webp")


def icon(url):
    path = icon_path(url)
    if path.is_file():
        return
    if not url.startswith((ART, "https://web.poecdn.com/gen/image/")):
        return
    try:
        content = get(url).content
        with Image.open(io.BytesIO(content)) as im:
            im.verify()
        temp = path.with_suffix(".tmp")
        temp.write_bytes(content)
        temp.replace(path)
    except (OSError, ValueError):
        pass
    finally:
        time.sleep(0.20)


def uniques():
    records = []
    for card in get(UNIQUES).text.split('<a class="UniqueItems UniqueItem"')[1:]:
        m = re.search(
            r'src="([^"]+)".*?class="uniqueName">([^<]+)</span>\s*<span class="uniqueTypeLine">([^<]+)</span>',
            card[:1400],
            re.DOTALL,
        )
        if m:
            records.append(tuple(map(html.unescape, m.groups())))
    if len(records) < 100:
        raise ValueError("unrecognised unique catalogue")
    return records


def catalogue(trade):
    bases = cached("base_items.json", 7 * DAY, lambda: get(BASES).json())
    try:
        items = cached("trade-items.json", 7 * DAY, lambda: trade.request("data/items"))
        types = {
            row["type"]
            for group in items["result"]
            for row in group["entries"]
            if "type" in row
        }
    except (ValueError, RuntimeError, OSError):
        types = None
    rows, sizes = [], {}
    for entry in bases.values():
        name = entry["name"]
        if not name or entry["release_state"] != "released" or name.startswith("["):
            continue
        w, h = entry["inventory_width"], entry["inventory_height"]
        sizes.setdefault(name, (w, h))
        art = (entry.get("visual_identity") or {}).get("dds_file")
        group = entry["item_class"]
        if (
            not art
            or (types and name not in types)
            or not (1 <= w <= 2 and 1 <= h <= 4)
        ):
            continue
        if "Skill Gem" in group or group in (
            "QuestItem",
            "HiddenItem",
            "Microtransaction",
        ):
            continue
        rows.append((ART + art.removesuffix(".dds") + ".webp", name, "", w, h, group))
    try:
        records = cached("uniques-v2.json", 7 * DAY, uniques)
    except (ValueError, OSError):
        log.warning("Unique icons unavailable")
        records = []
    for url, name, base in records:
        if base in sizes and name != "INCOMPLETE":
            rows.append((url, base, name, *sizes[base], "Unique"))
    return rows


def warm(rows):
    urls = list(dict.fromkeys(r[0] for r in rows))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(icon, urls))
