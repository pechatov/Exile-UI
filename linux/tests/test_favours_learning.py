import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import favours as ui

ROWS = [("", "Gothic Quarterstaff", "The Sentry", 2, 4, "Unique")]
COPY = "3 7\nUnique\nThe Sentry\nGothic Quarterstaff\n1"


def grid(x=2, y=4, socket=False, gray=False):
    image = Image.new("RGB", ui.GRID)
    a, b, c, d = ui.box(x, y, 2, 4)
    tile = Image.new("RGB", (c - a, d - b), (4, 4, 44))
    pen = ImageDraw.Draw(tile)
    pen.line((48, 270, 90, 15), fill=(85, 85, 125), width=8)
    color = (130, 130, 170) if gray else (190, 125, 100)
    pen.ellipse((72, 5, 105, 38), fill=color)
    pen.ellipse((38, 248, 65, 277), fill=color)
    if socket:
        pen.ellipse((44, 114, 96, 166), fill=(145, 130, 110))
        pen.ellipse((51, 121, 89, 159), fill=(15, 14, 12))
    image.paste(tile, (a, b))
    return image


def slots():
    return [ui.Offer(x, y, 1, 1, source="unknown") for y in range(4, 8) for x in (2, 3)]


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        samples = patch.object(ui, "SAMPLES", Path(tmp.name))
        samples.start()
        self.addCleanup(samples.stop)

    def test_copy_from_last_slot_then_move_and_remove_socket(self):
        learned = {}
        offers = slots()
        image = grid(socket=True)
        raw, _ = ui.sample_features(image.crop(ui.box(2, 4, 2, 4)), 2, 4)
        clean, _ = ui.sample_features(grid().crop(ui.box(2, 4, 2, 4)), 2, 4)
        self.assertLess(ui.similarity(raw, clean, False), 0.97)
        self.assertIn((18, 36), raw.sockets)
        notice = ui.confirm_copy(offers, ROWS, COPY, learned, image, {})
        self.assertIn("Saved and verified", notice)
        self.assertEqual(len(offers), 1)
        for bank in (learned, ui.learned_icons(ROWS)):
            found = ui.scan(grid(0, 0), {}, None, bank)
            self.assertEqual(
                [(o.x, o.y, o.w, o.h, o.name) for o in found],
                [(0, 0, 2, 4, "The Sentry")],
            )

    def test_variants_do_not_overwrite_or_compete(self):
        for image in (grid(), grid(), grid(socket=True)):
            ui.confirm_copy(slots(), ROWS, COPY, {}, image, {})
        self.assertEqual(len(list(ui.SAMPLES.glob("*.png"))), 2)
        bank = ui.learned_icons(ROWS)
        self.assertEqual(len(bank[2, 4]), 2)
        self.assertEqual(ui.scan(grid(gray=True), {}, None, bank)[0].name, "The Sentry")

    def test_same_pixels_different_items_stay_ambiguous(self):
        rows = ROWS + [("", "Gothic Quarterstaff", "Other", 2, 4, "Unique")]
        bank = {}
        ui.confirm_copy(slots(), rows, COPY, bank, grid(), {})
        with self.assertLogs("favours", level="WARNING"):
            result = ui.confirm_copy(
                slots(), rows, COPY.replace("The Sentry", "Other"), bank, grid(), {}
            )
        self.assertIn("ambiguous", result)
        self.assertFalse(any(o.base for o in ui.scan(grid(), {}, None, bank)))

    def test_invalid_copy_or_save_error_never_reports_success(self):
        offers = slots()
        self.assertIn(
            "unclear", ui.confirm_copy(offers, ROWS, "invalid", {}, grid(), {})
        )
        self.assertEqual(len(offers), 8)
        with (
            patch.object(ui, "remember", side_effect=OSError),
            self.assertLogs("favours"),
        ):
            result = ui.confirm_copy(offers, ROWS, COPY, {}, grid(), {})
        self.assertIn("could not save", result)
        self.assertEqual(offers[0].name, "The Sentry")
        self.assertFalse(ui.learned_icons(ROWS))

    def test_copy_learns_unlisted_and_runeforged_uniques(self):
        rows = [
            ("", "Sturdy Crossbow", "", 2, 4, "Crossbow"),
            ("", "Piercing Crossbow", "", 2, 4, "Crossbow"),
        ]
        for title, base in (
            ("Gatecrasher", "Sturdy Crossbow"),
            ("Ancestral Arbalest", "Runeforged Piercing Crossbow"),
        ):
            with tempfile.TemporaryDirectory() as td:
                with patch.object(ui, "SAMPLES", Path(td)):
                    learned = {}
                    offers = slots()
                    copy = f"3 7\nUnique\n{title}\n{base}\n1"
                    notice = ui.confirm_copy(offers, rows, copy, learned, grid(), {})
                    self.assertIn("Saved and verified", notice)
                    self.assertEqual(offers[0].item, (base, title, "Unique"))
                    bank = ui.learned_icons(rows)
                    found = ui.scan(grid(0, 0), {}, None, bank)
                    self.assertEqual(
                        [(o.base, o.name) for o in found], [(base, title)]
                    )

    def test_dustbloom_with_one_obscured_cell(self):
        item = ("Studded Vest", "Dustbloom", "Unique")
        rows = [("", *item[:2], 2, 3, "Unique")]
        art = Image.new("RGB", (140, 211))
        draw = ImageDraw.Draw(art)
        draw.ellipse((9, 8, 130, 201), fill=(95, 68, 42))
        draw.rectangle((76, 74, 125, 132), fill=(210, 175, 130))
        refs = {(2, 3): [(ui.Icon(art, 2, 3), [item])]}
        clear = Image.new("RGB", ui.GRID)
        clear.paste(art, (0, ui.box(0, 1)[1]))
        covered = clear.copy()
        covered.paste((8, 8, 8), ui.box(1, 2))
        area = ui.Offer(0, 1, 2, 3).cells

        def check(found):
            self.assertEqual([(o.cells, o.item) for o in found], [(area, item)])

        check(ui.scan(covered, refs, None))
        for x, y in area:
            with self.subTest(cursor=(x, y)):
                offers = [
                    ui.Offer(i, j, 1, 1, source="unknown")
                    for i, j in area - {(1, 2)}
                ]
                neighbours = [
                    ui.Offer(0, 0, 1, 1, source="unknown"),
                    ui.Offer(1, 0, 1, 1, "Omen of Amelioration"),
                    ui.Offer(2, 2, 2, 3, "Waxed Jacket", "Gloomform"),
                    ui.Offer(0, 4, 2, 3, "Gladiator Armour", "Daresso's Defiance"),
                ]
                offers.extend(neighbours)
                copy = f"{x} {y}\nUnique\nDustbloom\nStudded Vest\n1"
                notice = ui.confirm_copy(offers, rows, copy, {}, covered, {})
                self.assertIn("Saved and verified", notice)
                self.assertEqual([o for o in offers if o in neighbours], neighbours)
                check([o for o in offers if o not in neighbours])
        learned = ui.learned_icons(rows)
        check(ui.scan(clear, {}, None, learned))
        # Comparing two different gaps would discard the entire middle row.
        clear.paste((8, 8, 8), ui.box(0, 2))
        self.assertFalse(any(o.base for o in ui.scan(clear, {}, None, learned)))
        check(ui.scan(clear, refs, None))
        clear.paste((8, 8, 8), ui.box(1, 2))
        self.assertFalse(any(o.base for o in ui.scan(clear, refs, None)))

    def test_copy_rejects_unsafe_gaps(self):
        rows = [("", "Studded Vest", "Dustbloom", 2, 3, "Unique")]
        area = ui.Offer(0, 1, 2, 3).cells
        for missing, extra, cursor in [
            ({(1, 1)}, [], "0 2"),
            ({(1, 2), (0, 2)}, [], "0 1"),
            ({(1, 2), (0, 2)}, [ui.Offer(0, 2, 1, 1, "Ring")], "0 2"),
            ({(1, 2), (0, 2)}, [ui.Offer(0, 2, 1, 1, source="ambiguous")], "1 2"),
            (
                {(1, 2)},
                [ui.Offer(2, y, 1, 1, source="unknown") for y in range(1, 4)],
                "1 2",
            ),
        ]:
            with self.subTest(missing=missing, extra=extra):
                offers = [
                    ui.Offer(x, y, 1, 1, source="unknown") for x, y in area - missing
                ] + extra
                original = offers.copy()
                copy = f"{cursor}\nUnique\nDustbloom\nStudded Vest\n1"
                self.assertIsNone(ui.identify(offers, rows, copy))
                self.assertEqual(offers, original)
