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
            frame = inv.render({rect: inv.Frame("green")}, self.profile[0]["colors"])
            self.assertEqual(frame.getpixel((inv.X[x]-18, inv.Y[y]-785)), (72, 238, 148))
            self.assertEqual(frame.getpixel((inv.X[x]-4, inv.Y[y]-771)), inv.KEY)

    def test_fresh_grid_avoids_empty_row_under_diagonal_weapon(self):
        # The handle leaves the inner grid visible. The old frame extends
        # one row below the club, over two nearly black empty cells.
        image = Image.new("RGB", inv.BAG.size, "#070707")
        draw = ImageDraw.Draw(image)
        draw.rectangle((70, 0, 209, 209), fill="#000032")
        draw.line((182, 20, 82, 189), width=12, fill="#aa9977")
        draw.line((70, 70, 209, 70), fill="#604020")
        for i in (1, 2):
            for j in range(3):
                with self.subTest(col=i, row=j):
                    self.assertEqual(inv.footprint(image, i, j, (2, 3), occupied=[(1, 1, 2, 3)]),
                                     (1, 0, 2, 3))

    def test_hover_must_match_size_and_copied_cell(self):
        image = Image.new("RGB", inv.BAG.size, "#000032")
        draw = ImageDraw.Draw(image)
        # With no useful seams the green background identifies the whole item.
        draw.rectangle((140, 70, 279, 279), fill="#002a00")
        draw.rectangle((149, 82, 274, 137), fill="#888888")
        for i in (2, 3):
            for j in (1, 2, 3):
                self.assertEqual(inv.footprint(image, i, j, (2, 3)), (2, 1, 2, 3))
        # The cursor has already moved to a neighbour by capture time.
        self.assertNotEqual(inv.footprint(image, 1, 1, (2, 3)), (2, 1, 2, 3))
        # Multiple matching rectangles must fall back to the actual dividers.
        draw.rectangle((70, 0, 279, 279), fill="#002a00")
        draw.rectangle((140, 70, 280, 280), outline="#604020")
        self.assertEqual(inv.footprint(image, 2, 1, (2, 3)), (2, 1, 2, 3))

    def test_armour_under_tooltip_with_one_obscured_cell(self):
        # Dastard Armour has two single-cell items above it. Its artwork
        # hides the green background in the middle cell on the right.
        image = Image.new("RGB", inv.BAG.size, "#00002a")
        draw = ImageDraw.Draw(image)
        draw.rectangle((70, 140, 209, 350), fill="#002a00")
        draw.rectangle((140, 210, 209, 279), fill="#71513d")
        draw.rectangle((0, 0, 380, 137), fill="#101018")
        draw.rectangle((70, 70, 210, 281), outline="#604020")
        expected = (1, 2, 2, 3)
        for previous in ((), [(1, 1, 2, 3)], [expected]):
            for col in (1, 2):
                for row in (2, 3, 4):
                    with self.subTest(col=col, row=row, previous=previous):
                        self.assertEqual(inv.footprint(image, col, row, (2, 3), occupied=previous), expected)

    def test_partial_hover_requires_matching_bounds_and_no_empty_cells(self):
        image = Image.new("RGB", inv.BAG.size, "#00002a")
        draw = ImageDraw.Draw(image)
        draw.rectangle((70, 70, 210, 281), outline="#604020")
        # The pointer moved to a 2x2 neighbour, or the bottom row has a
        # stray green patch beside a clearly empty cell.
        draw.rectangle((72, 142, 208, 278), fill="#002a00")
        self.assertEqual(inv.footprint(image, 2, 2, (2, 3)), (1, 1, 2, 3))
        draw.rectangle((72, 283, 138, 349), fill="#002a00")
        draw.rectangle((142, 283, 208, 349), fill="#000000")
        self.assertEqual(inv.footprint(image, 2, 2, (2, 3)), (1, 1, 2, 3))

    def test_replacement_uses_its_own_capture_and_retains_other_frames(self):
        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        db = inv.history(Path(self.temp) / "test.sqlite3")
        self.addCleanup(db.close)
        opening = self.merchant_shot()
        draw = ImageDraw.Draw(opening)
        draw.rectangle((885+inv.X[1], inv.Y[1], 885+inv.X[3], inv.Y[4]), outline="#604020")
        _, old, _ = inv.panels(opening)["inventory"]
        self.assertEqual(inv.footprint(old, 2, 1, (2, 3)), (1, 1, 2, 3))
        opening.save(folder / "test_open.job", format="BMP")
        os.utime(folder / "test_open.job", (1, 1))
        ring = gear("Rings", (1, "+80 to maximum Life"))
        mace = gear("One Hand Maces", (1, "Adds 127 to 213 Fire Damage"))
        (folder / "test_1.job").write_text("inventory 10 0 0\n" + ring)
        os.utime(folder / "test_1.job", (2, 2))
        for n, top in ((2, 1), (3, 0)):
            current = Image.new("RGB", inv.BAG.size)
            ImageDraw.Draw(current).rectangle((70, 70*top, 209, 70*top+209), fill="#000032")
            current.save(folder / f"test_{n}.grid.bmp")
            job = folder / f"test_{n}.job"
            job.write_text("inventory 2 1 0\n" + mace)
            os.utime(job, (n+1, n+1))
        (folder / "stale_4.grid.bmp").write_bytes(b"unused")
        (folder / "stale_4.job").write_text("inventory 2 1 0\n" + mace)
        with (patch.object(inv, "history", return_value=db), patch.object(inv, "Router", None),
              patch.object(inv.time, "sleep", side_effect=StopIteration), self.assertRaises(StopIteration)):
            inv.serve(spool)
        positions = [json.loads(p) for p, in db.execute("SELECT position FROM evaluations ORDER BY id")]
        self.assertEqual(positions, [[10, 0, 1, 1], [1, 1, 2, 3], [1, 0, 2, 3]])
        self.assertFalse(list(folder.glob("*.grid.bmp")))
        with Image.open(folder / "test_3.bmp") as frame:
            self.assertNotEqual(frame.getpixel((72, 2)), inv.KEY)
            self.assertEqual(frame.getpixel((72, 249)), inv.KEY)
            self.assertNotEqual(frame.getpixel((704, 2)), inv.KEY)

    def test_raiment_next_to_staff_on_tinted_cells(self):
        # Flowing Raiment beside Chiming Staff. The divider's red component
        # (60) nearly matches the background of the unusable staff (61).
        x, y = inv.X, inv.Y
        armour, staff = (1, 2, 2, 3), (3, 0, 1, 4)
        for tint in ("#3d0505", "#052b05", "#04042a"):
            panel = Image.new("RGB", (885, 1140), "#04042a")
            draw = ImageDraw.Draw(panel)
            draw.rectangle((x[3], y[0], x[4], y[4]), fill=tint)
            for a in x:
                draw.line((a, y[0], a, y[-1]), fill="#3c2e32")
            for b in y:
                draw.line((x[0], b, x[-1], b), fill="#3f3134")
            if tint == "#3d0505":
                draw.line((x[4], y[0], x[4], y[4]), fill="#562f1b")
                for b in y[:4]:
                    draw.line((x[3]+1, b, x[4]-1, b), fill="#56311d")
            # The narrow chest, sockets and shaft leave parts of the internal grid visible.
            draw.rectangle((x[2]-14, y[2]+16, x[2]+14, y[4]+25), fill="#735331")
            draw.rectangle((x[1]+30, y[4]-15, x[3]-30, y[4]+15), fill="#735331")
            draw.rectangle((x[3]+20, y[0]+10, x[4]-20, y[4]-28), fill="#735331")
            for covered in (False, True):
                if covered:
                    draw.rectangle((x[3]+1, y[0], x[3]+4, y[4]), fill="#b3b9c4")
                for left, top, w, h in (armour, staff):
                    for col in range(left, left+w):
                        for row in range(top, top+h):
                            with self.subTest(tint=tint, covered=covered, col=col, row=row):
                                self.assertEqual(inv.footprint(panel, col, row, (w, h)), (left, top, w, h))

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
        neighbours = {(9, 0, 2, 2): inv.Frame("red"), (10, 2, 1, 3): inv.Frame("yellow"), (7, 2, 1, 3): inv.Frame("red")}
        frames = neighbours.copy()
        for col, row in [(9, 2), (8, 3), (9, 3), (8, 4)]:
            pos = inv.footprint(panel, col, row, (2, 3), occupied=frames)
            inv.mark_frame(frames, pos, "red")
            self.assertEqual(frames, {**neighbours, sceptre: inv.Frame("red")})

    def test_occupied_cells_and_stale_marks(self):
        # A featureless image gives no evidence outside the existing frames.
        panel = Image.new("RGB", (885, 1140))
        frames = {(9, 0, 2, 2): inv.Frame("red"), (10, 2, 1, 3): inv.Frame("yellow")}
        self.assertEqual(inv.footprint(panel, 9, 2, (2, 3), occupied=frames), (8, 2, 2, 3))
        inv.mark_frame(frames, (8, 2, 2, 3), "red")
        inv.mark_frame(frames, (8, 2, 2, 3), "green")
        self.assertEqual(len(frames), 3)
        self.assertEqual(frames[8, 2, 2, 3], inv.Frame("green"))
        inv.mark_frame(frames, (8, 3, 1, 1), "gray")
        self.assertEqual(frames, {(9, 0, 2, 2): inv.Frame("red"), (10, 2, 1, 3): inv.Frame("yellow"), (8, 3, 1, 1): inv.Frame("gray")})

    def test_remove_large_frame_from_any_cell(self):
        for col in range(4, 6):
            for row in range(4):
                frames = {(4, 0, 2, 4): inv.Frame("red"), (6, 0, 1, 1): inv.Frame("green"), (4, 4, 2, 1): inv.Frame("gray")}
                self.assertEqual(inv.remove_frame(frames, col, row), (4, 0, 2, 4))
                self.assertIsNone(inv.remove_frame(frames, col, row))
                self.assertEqual(frames, {(6, 0, 1, 1): inv.Frame("green"), (4, 4, 2, 1): inv.Frame("gray")})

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
        left[0, 0, 2, 2] = inv.Frame("green")
        self.assertFalse(right)
        right[0, 0, 2, 2] = inv.Frame("yellow")
        self.assertEqual(left[0, 0, 2, 2], inv.Frame("green"))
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
        frame = inv.render({expected: inv.Frame("green")}, self.profile[0]["colors"], grid)
        self.assertEqual(frame.size, (840, 840))
        self.assertEqual(frame.getpixel((702, 632)), (72, 238, 148))
        self.assertEqual(frame.getpixel((837, 837)), (72, 238, 148))
        self.assertEqual(frame.getpixel((770, 700)), inv.KEY)
        for col, row in ((12, 0), (0, 12), (-1, 0), (0, -1)):
            with self.assertRaises(ValueError):
                inv.footprint(image, col, row, (1, 1), grid)

    def test_price_labels(self):
        for div, ex, label in [(0.00001, .003, "<0.01 ex"), (.125, 37.5, "37.5 ex"),
                               (1, 300, "1 div"), (12.3456, 3703.68, "12.35 div")]:
            self.assertEqual(inv.price_label(dict(source="poe.ninja", div=div, ex=ex)), label)
        self.assertEqual(inv.price_label(dict(source="poe.ninja", div=.5)), "0.5 div")
        self.assertEqual(inv.price_label(dict(source="POE2FUN", div=5)), "")
        self.assertEqual(inv.price_label({}), "")

    def test_price_on_one_cell_survives_redraw_and_clears_with_frame(self):
        frames = {}
        pos = (0, 0, 1, 1)
        colors = self.profile[0]["colors"]
        for grid in (inv.BAG, inv.SHOP):
            inv.mark_frame(frames, pos, "purple", "2051.31 div")
            inv.mark_frame(frames, (1, 0, 1, 1), "red")
            image = inv.render(frames, colors, grid)
            self.assertEqual(image.getpixel((35, 25)), inv.KEY)
            self.assertGreater(image.crop((6, 45, 63, 63)).getextrema()[0][1], 200)
            self.assertEqual(image.crop((76, 45, 133, 63)).getcolors(), [(57*18, inv.KEY)])
            inv.mark_frame(frames, pos, "green")
            self.assertEqual(inv.render(frames, colors, grid).getpixel((35, 55)), inv.KEY)
            inv.remove_frame(frames, 0, 0)
            self.assertNotIn(pos, frames)

    def test_worker_publishes_stack_total_and_removes_price(self):
        from poe2_market import favours_prices
        from test_price_updates import document

        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        prices = Path(self.temp) / "prices.db"
        snapshot = document()
        snapshot["league"] = self.profile[0]["league"]
        favours_prices.write_snapshot(snapshot, prices)
        db = inv.history(Path(self.temp) / "history.db")
        self.addCleanup(db.close)
        self.merchant_shot().save(folder / "test_open.job", format="BMP")
        os.utime(folder / "test_open.job", (1, 1))
        text = "Item Class: Stackable Currency\nRarity: Currency\nExalted Orb\n--------\nStack Size: 3/20"
        for order, (action, payload) in enumerate([("1", "inventory 0 0 0\n" + text),
                                                  ("remove2", "0 0")], 2):
            path = folder / f"test_{action}.job"
            path.write_text(payload)
            os.utime(path, (order, order))
        with (patch.object(core.market, "PATH", prices), patch.object(inv, "history", return_value=db),
              patch.object(inv.time, "sleep", side_effect=StopIteration), self.assertLogs(level="INFO") as logs,
              self.assertRaises(StopIteration)):
            inv.serve(spool)
        details = json.loads(db.execute("SELECT details FROM evaluations").fetchone()[0])
        self.assertAlmostEqual(details["estimate"]["div"], 3 / 315)
        self.assertIn("source=poe.ninja quantity=3", "\n".join(logs.output))
        with Image.open(folder / "test_1.bmp") as frame, Image.open(folder / "test_remove2.bmp") as cleared:
            self.assertGreater(frame.crop((6, 45, 63, 63)).getextrema()[0][1], 200)
            self.assertEqual(cleared.getpixel((35, 55)), inv.KEY)

    def test_model_frame_and_metadata(self):
        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        db = inv.history(Path(self.temp) / "test.sqlite3")
        self.addCleanup(db.close)
        self.merchant_shot().save(folder / "test_open.job", format="BMP")
        text = gear("Rings", (1, "+80 to maximum Life"))
        (folder / "test_1.job").write_text("inventory 0 0 0\n" + text)
        os.utime(folder / "test_open.job", (1, 1))
        result = self.score(text)
        result.update(color="green", ml={"score": .55, "threshold": .18})
        with (patch.object(inv, "Router") as router, patch.object(inv, "history", return_value=db),
              patch.object(inv.time, "sleep", side_effect=StopIteration)):
            router.return_value.evaluate.return_value = result
            with self.assertLogs(level="INFO") as logs, self.assertRaises(StopIteration):
                inv.serve(spool)
            router.return_value.evaluate.assert_called_once()
            self.assertEqual(router.return_value.reload.call_count, 2)
        data, raw = db.execute("SELECT details, item_text FROM evaluations").fetchone()
        details = json.loads(data)
        self.assertEqual(raw, core.clean(text))
        self.assertEqual(details["request_id"], "test_1")
        self.assertIn("Evaluation #1 job=test_1", logs.output[-1])
        self.assertIn("score=0.55 threshold=0.18", logs.output[-1])
        self.assertEqual(details["ml"], result["ml"])
        with Image.open(folder / "test_1.bmp") as frame:
            self.assertEqual(frame.getpixel((2, 2)), (72, 238, 148))

    def test_craft_frame_without_price_and_log_reason(self):
        result = self.score(gear("Boots", (1, "35% increased Movement Speed")))
        result.update(panel="inventory", request_id="test_2", color="blue", divine_range=None,
                      craft=dict(free_prefix=1, free_suffix=1, weak=["requirements"], low_tier=[]),
                      estimate=dict(review=True, review_reason="craft"), ml=dict(mode="catboost", reason="model"))
        pos = (0, 0, 2, 2)
        frames = {}
        inv.mark_frame(frames, pos, result["color"], inv.price_label(result["estimate"]))
        for grid in (inv.BAG, inv.SHOP):
            image = inv.render(frames, {"blue": "#42caff"}, grid)
            self.assertEqual(image.getpixel((2, 2)), (66, 202, 255))
            self.assertEqual(image.getpixel((65, 125)), inv.KEY)
        with self.assertLogs(level="INFO") as logs:
            inv.log_evaluation(2, result, pos)
        self.assertIn("color=blue mode=catboost reason=craft", logs.output[0])
        self.assertIn("free_prefix=1 free_suffix=1 weak=['requirements'] low_tier=[]", logs.output[0])

    def test_overlay_log_handles_partial_writes(self):
        trace = Path(self.temp) / "inventory.log"
        with trace.open("a+b") as stream, self.assertLogs(level="INFO") as logs:
            trace.write_bytes(b"20261226 LAlt\r\n20261226 ERROR no new")
            inv.forward_input(stream)
            with trace.open("ab") as writer:
                writer.write(b" item inventory 1,2\r\n")
            inv.forward_input(stream)
            inv.forward_input(stream)
        self.assertEqual([r.levelname for r in logs.records], ["INFO", "ERROR"])
        self.assertIn("no new item inventory 1,2", logs.output[1])

    def test_failed_jobs_keep_only_clean_item_text_and_worker_continues(self):
        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        db = inv.history(Path(self.temp) / "test.sqlite3")
        self.addCleanup(db.close)
        self.merchant_shot().save(folder / "test_open.job", format="BMP")
        os.utime(folder / "test_open.job", (1, 1))
        item = gear("Rings", (1, "+80 to maximum Life"))
        for i, text in enumerate(["unrelated clipboard", item + "\nNote: private note", item], 2):
            job = folder / f"test_{i}.job"
            job.write_text("inventory 0 0 0\n" + text)
            os.utime(job, (i, i))
        with (patch.object(inv, "Router") as router, patch.object(inv, "history", return_value=db),
              patch.object(inv.time, "sleep", side_effect=StopIteration),
              self.assertLogs(level="INFO") as logs, self.assertRaises(StopIteration)):
            router.return_value.evaluate.side_effect = [ValueError("failed scoring"), self.score(item)]
            inv.serve(spool)
        log = "\n".join(logs.output)
        self.assertNotIn("unrelated clipboard", log)
        self.assertNotIn("private note", log)
        self.assertIn("failed scoring", log)
        self.assertIn("Unsaved item job=test_3 text='Item Class: Rings", log)
        self.assertIn("Evaluation #1 job=test_4", log)
        self.assertTrue((folder / "test_4.bmp").exists())

    def test_ctrl_click_keeps_other_frames_and_scanning(self):
        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        db = inv.history(Path(self.temp) / "test.sqlite3")
        self.addCleanup(db.close)
        item = gear("Rings", (1, "+80 to maximum Life"))
        jobs = [("open", self.merchant_shot()), ("1", "inventory 0 0 0\n" + item),
                ("2", "inventory 1 0 0\n" + item), ("3", "shop 0 0 0\n" + item),
                ("remove4", "0 0"), ("remove5", "0 0"), ("6", "inventory 2 0 0\n" + item),
                ("7", "shop 1 0 0\n" + item)]
        for order, (action, content) in enumerate(jobs, 1):
            path = folder / f"test_{action}.job"
            if isinstance(content, str):
                path.write_text(content)
            else:
                content.save(path, format="BMP")
            os.utime(path, (order, order))
        with (patch.object(inv, "history", return_value=db), patch.object(inv, "Router") as router,
              patch.object(inv.time, "sleep", side_effect=StopIteration), self.assertRaises(StopIteration)):
            router.return_value.evaluate.side_effect = lambda text, profile: self.score(text)
            inv.serve(spool)
        self.assertEqual(router.return_value.evaluate.call_count, 5)
        self.assertEqual(db.execute("SELECT count(*) FROM evaluations").fetchone(), (5,))
        for action in ("remove4", "remove5", "6"):
            with Image.open(folder / f"test_{action}.bmp") as frame:
                self.assertEqual(frame.getpixel((2, 2)), inv.KEY)
                self.assertNotEqual(frame.getpixel((72, 2)), inv.KEY)
                if action == "6":
                    self.assertNotEqual(frame.getpixel((142, 2)), inv.KEY)
        with Image.open(folder / "test_7.bmp") as shop:
            self.assertNotEqual(shop.getpixel((2, 2)), inv.KEY)
            self.assertNotEqual(shop.getpixel((72, 2)), inv.KEY)

    def test_late_bag_keeps_shop_marks_and_tab(self):
        spool = Path(self.temp) / "spool"
        folder = spool / "inventory"
        folder.mkdir(parents=True)
        db = inv.history(Path(self.temp) / "test.sqlite3")
        self.addCleanup(db.close)
        item = gear("Rings", (1, "+80 to maximum Life"))
        shop = self.merchant_shot()
        ImageDraw.Draw(shop).rectangle((885, 0, 1769, 1139), fill="black")
        shop.save(folder / "test_open.job", format="BMP")
        shop.crop((0, 0, 885, 1140)).save(folder / "test_tab1.job", format="BMP")
        (folder / "test_1.job").write_text("shop 0 0 1\n" + item)
        for order, action in enumerate(("open", "tab1", "1"), 1):
            os.utime(folder / f"test_{action}.job", (order, order))

        def reopen():
            self.assertEqual((folder / "test_open.ready").read_text(), inv.SHOP.descriptor())
            self.merchant_shot().save(folder / "test_open.job", format="BMP")
            os.utime(folder / "test_open.job", (4, 4))
            (folder / "test_2.job").write_text("shop 1 0 1\n" + item)
            (folder / "test_3.job").write_text("inventory 0 0 1\n" + item)
            yield

        with (patch.object(inv, "history", return_value=db), patch.object(inv, "Router", None),
              patch.object(inv.time, "sleep", side_effect=reopen()), self.assertRaises(StopIteration)):
            inv.serve(spool)
        with Image.open(folder / "test_2.bmp") as frame:
            self.assertNotEqual(frame.getpixel((2, 2)), inv.KEY)
            self.assertNotEqual(frame.getpixel((72, 2)), inv.KEY)
        self.assertTrue((folder / "test_3.bmp").exists())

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
