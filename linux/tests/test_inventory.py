import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
import inventory as inv
from poe2_market import inventory as core


def gear(kind, *mods, ilvl=82, rarity="Rare"):
    lines = ["Item Class: " + kind, "Rarity: " + rarity, "Testing", "Example", "--------",
             f"Item Level: {ilvl}", "--------"]
    for tier, line in mods:
        lines.extend([f'{{ Prefix Modifier "Test" (Tier: {tier}) }}', line])
    return "\r\n".join(lines)


class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(core, "CUSTOM", Path(self.temp)))
        self.profile = inv.rules()

    def score(self, text):
        return inv.evaluate(text, self.profile)

    @patch.object(inv, "sizes", return_value={})
    def test_shop_class_sizes_without_catalog(self, _sizes):
        for kind, size in (("Tower Shields", (2, 4)), ("Crest Shields", (2, 3)),
                           ("Targes", (2, 3)), ("Traps", (2, 2)), ("Traptools", (2, 2))):
            with self.subTest(kind=kind):
                trap = kind.startswith("Trap")
                mod = "Adds 127 to 213 Fire Damage" if trap else "+42 to Spirit"
                result = self.score(gear(kind, (1, mod)))
                self.assertEqual(inv.dimensions(result), size)
                self.assertEqual(result["mods"][0]["id"], "flat_element" if trap else "spirit")
                self.assertNotEqual(result["color"], "gray")

    def test_unscored_class_uses_catalog_size(self):
        result = self.score(gear("New Equipment", (1, "Novel stat")))
        self.assertEqual(result["color"], "gray")
        with patch.object(inv, "sizes", return_value={"example": (2, 3)}):
            self.assertEqual(inv.dimensions(result), (2, 3))
        with patch.object(inv, "sizes", return_value={}):
            self.assertEqual(inv.dimensions(result), (1, 1))

    def test_shop_shield_and_trap_on_red_background(self):
        grid = inv.SHOP
        panel = Image.new("RGB", (885, 1140))
        draw = ImageDraw.Draw(panel)
        for x in grid.x:
            draw.line((x, 215, x, 1055), fill="#604020")
        for y in grid.y:
            draw.line((22, y, 862, y), fill="#604020")
        for kind, base, left, height in (("Tower Shields", "Fortress Tower Shield", 0, 4),
                                         ("Traps", "Amphora Trap", 10, 2)):
            result = self.score(gear(kind, (2, "+178 to maximum Life")).replace("Example", base))
            draw.rectangle((grid.x[left]+1, grid.y[0]+1, grid.x[left+2]-1, grid.y[height]-1),
                           fill="#600008")
            for col in (left, left+1):
                for row in range(height):
                    with self.subTest(kind=kind, col=col, row=row):
                        self.assertEqual(inv.footprint(panel, col, row, inv.dimensions(result), grid),
                                         (left, 0, 2, height))

    def test_frames_all_hover_positions(self):
        shot = Image.new("RGB", (885, 1140))
        draw = ImageDraw.Draw(shot)
        for x in inv.X:
            draw.line((x, 787, x, 1138), fill="#604020")
        for y in inv.Y:
            draw.line((20, y, 863, y), fill="#604020")
        self.assertFalse(inv.inventory_visible(shot))
        for x, y, w, h in [(1, 2, 2, 3), (10, 0, 2, 4), (6, 1, 2, 2), (3, 0, 1, 1)]:
            rect = (x, y, w, h)
            area = (inv.X[x]+1, inv.Y[y]+1, inv.X[x+w]-1, inv.Y[y+h]-1)
            draw.rectangle(area, fill="#040428")
            for i in range(x, x+w):
                for j in range(y, y+h):
                    self.assertEqual(inv.footprint(shot, i, j, (w, h)), rect)
            frame = inv.render({rect: "green"}, self.profile[0]["colors"])
            self.assertEqual(frame.getpixel((inv.X[x]-18, inv.Y[y]-785)), (72, 238, 148))
            self.assertEqual(frame.getpixel((inv.X[x]-4, inv.Y[y]-771)), inv.KEY)

    def test_diagonal_sceptre_between_daggers_below_talisman(self):
        # A dense icon above the sceptre hides more of the grid than the shaft.
        panel = Image.new("RGB", (885, 1140), "#040428")
        draw = ImageDraw.Draw(panel)
        for x in inv.X:
            draw.line((x, 787, x, 1138), fill="#604020")
        for y in inv.Y:
            draw.line((20, y, 863, y), fill="#604020")
        for col, row, count in [(8, 0, 18), (8, 1, 8), (10, 0, 7), (10, 1, 13), (9, 3, 7)]:
            x, y = inv.X[col], inv.Y[row]+6
            draw.line((x, y, x, y+3*count-1), fill="#040428")
        for col, row, count in [(7, 1, 7), (8, 1, 11), (9, 1, 16), (10, 1, 9),
                                (7, 3, 12), (7, 4, 4), (9, 3, 8), (8, 4, 3), (10, 3, 7), (10, 4, 8)]:
            x, y = inv.X[col]+6, inv.Y[row]
            draw.line((x, y, x+3*count-1, y), fill="#040428")

        sceptre = (8, 2, 2, 3)
        for col in (8, 9):
            for row in (2, 3, 4):
                self.assertEqual(inv.footprint(panel, col, row, (2, 3)), sceptre)
        neighbours = {(9, 0, 2, 2): "red", (10, 2, 1, 3): "yellow", (7, 2, 1, 3): "red"}
        frames = neighbours.copy()
        for col, row in [(9, 2), (8, 3), (9, 3), (8, 4)]:
            pos = inv.footprint(panel, col, row, (2, 3), occupied=frames)
            inv.mark_frame(frames, pos, "red")
            self.assertEqual(frames, {**neighbours, sceptre: "red"})

    def test_occupied_cells_and_stale_marks(self):
        # A featureless image gives no evidence outside the existing frames.
        panel = Image.new("RGB", (885, 1140))
        frames = {(9, 0, 2, 2): "red", (10, 2, 1, 3): "yellow"}
        self.assertEqual(inv.footprint(panel, 9, 2, (2, 3), occupied=frames), (8, 2, 2, 3))
        inv.mark_frame(frames, (8, 2, 2, 3), "red")
        inv.mark_frame(frames, (8, 2, 2, 3), "green")
        self.assertEqual(len(frames), 3)
        self.assertEqual(frames[8, 2, 2, 3], "green")
        inv.mark_frame(frames, (8, 3, 1, 1), "gray")
        self.assertEqual(frames, {(9, 0, 2, 2): "red", (10, 2, 1, 3): "yellow", (8, 3, 1, 1): "gray"})

    def merchant_shot(self):
        shot = Image.new("RGB", (1770, 1140))
        draw = ImageDraw.Draw(shot)
        self.assertFalse(inv.panels(shot))
        draw.rectangle((320, 80, 560, 110), fill="#ffe694")
        draw.point([(366, 96), (385, 99), (397, 95), (450, 95), (499, 96), (505, 97)], fill="black")
        draw.rectangle((250, 130, 340, 160), fill="#654831")
        draw.rectangle((350, 130, 520, 160), fill="#ffe694")
        self.assertEqual(list(inv.panels(shot)), ["shop"])
        draw.rectangle((1230, 80, 1420, 110), fill="#ffe694")
        draw.point([(1248, 92), (1300, 102), (1374, 96)], fill="black")
        return shot

    def test_merchant_and_inventory(self):
        shot = self.merchant_shot()
        draw = ImageDraw.Draw(shot)
        views = inv.panels(shot)
        shop, _, left = views["shop"]
        bag, _, right = views["inventory"]
        self.assertEqual(shop.descriptor(), "shop 22 215 840 840 12 12")
        self.assertEqual(bag.descriptor(), "inventory 2575 787 843 351 12 5")
        left[0, 0, 2, 2] = "green"
        self.assertFalse(right)
        right[0, 0, 2, 2] = "yellow"
        self.assertEqual(left[0, 0, 2, 2], "green")
        # Switching to Earnings keeps only the backpack active.
        draw.rectangle((250, 130, 340, 160), fill="#ffe694")
        draw.rectangle((350, 130, 520, 160), fill="#654831")
        self.assertEqual(list(inv.panels(shot)), ["inventory"])

    def test_shop_bottom_corner(self):
        grid = inv.SHOP
        image = Image.new("RGB", (885, 1140))
        draw = ImageDraw.Draw(image)
        for x in grid.x:
            draw.line((x, 215, x, 1055), fill="#604020")
        for y in grid.y:
            draw.line((22, y, 862, y), fill="#604020")
        draw.rectangle((723, 846, 861, 1054), fill="#600008")
        expected = (10, 9, 2, 3)
        for col in (10, 11):
            for row in (9, 10, 11):
                self.assertEqual(inv.footprint(image, col, row, (2, 3), grid), expected)
        frame = inv.render({expected: "green"}, self.profile[0]["colors"], grid)
        self.assertEqual(frame.size, (840, 840))
        self.assertEqual(frame.getpixel((702, 632)), (72, 238, 148))
        self.assertEqual(frame.getpixel((837, 837)), (72, 238, 148))
        self.assertEqual(frame.getpixel((770, 700)), inv.KEY)
        for col, row in ((12, 0), (0, 12), (-1, 0), (0, -1)):
            with self.assertRaises(ValueError):
                inv.footprint(image, col, row, (1, 1), grid)

    def test_rapid_shop_tabs_preserve_bag_and_ignore_late_results(self):
        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        db = inv.history(Path(self.temp) / "test.sqlite3")
        self.addCleanup(db.close)
        item = gear("Rings", (1, "+80 to maximum Life"))
        tab = Image.new("RGB", (885, 1140))
        jobs = [("open", self.merchant_shot()), ("1", "shop 0 0 0"), ("2", "inventory 0 0 0"),
                ("tab3", tab), ("tab2", tab), ("3", "shop 0 1 0"), ("4", "shop 1 0 3"),
                ("5", "inventory 1 0 0")]
        for order, (action, content) in enumerate(jobs, 1):
            path = folder / f"test_{action}.job"
            if isinstance(content, str):
                path.write_text(content + "\n" + item)
            else:
                content.save(path, format="BMP")
            os.utime(path, (order, order))

        with patch.object(inv, "history", return_value=db), patch.object(inv.time, "sleep", side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                inv.serve(spool)
        self.assertFalse((folder / "test_3.bmp").exists())
        self.assertEqual(db.execute("SELECT count(*) FROM evaluations").fetchone(), (4,))
        with Image.open(folder / "test_4.bmp") as shop, Image.open(folder / "test_5.bmp") as bag:
            self.assertEqual(shop.getpixel((2, 2)), inv.KEY)
            self.assertNotEqual(shop.getpixel((72, 2)), inv.KEY)
            self.assertNotEqual(bag.getpixel((2, 2)), inv.KEY)
            self.assertNotEqual(bag.getpixel((72, 2)), inv.KEY)
