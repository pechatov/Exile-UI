import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

import favours as ui


def reward(w=1, h=1, gray=False):
    art = Image.new("RGB", (round(w * ui.PITCH), round(h * ui.PITCH)))
    draw = ImageDraw.Draw(art)
    color = (98, 98, 98) if gray else (180, 110, 30)
    draw.line((13, art.height - 16, art.width - 11, 12), fill=color, width=9)
    draw.ellipse((22, 16, 38, 42), fill=color)
    return art


def in_grid(art, framed=True, gray=False):
    tile = Image.new("RGB", art.size, (0, 0, 40))
    tile = ImageChops.add(tile, art)
    if framed:
        w, h = tile.size
        draw = ImageDraw.Draw(tile)
        rim = (110, 110, 110) if gray else (245, 190, 55)
        draw.rectangle((3, 3, w - 4, h - 4), outline=rim, width=3)
        draw.ellipse((w - 25, h - 26, w - 5, h - 4), outline=rim, width=3)
    return tile


class DeferredTests(unittest.TestCase):
    def test_unframed_seal_on_adjacent_dimmed_omens(self):
        grid = Image.new("RGB", ui.GRID)
        refs = {(1, 1): []}
        names = ["Omen of Dextral Erasure", "Omen of Dextral Exaltation"]
        for x, name in enumerate(names):
            art = reward(gray=True)
            ImageDraw.Draw(art).ellipse((18 + x * 16, 28, 30 + x * 16, 40), fill="white")
            refs[1, 1].append((ui.Icon(art, 1, 1), [(name, "", "Omen")]))
            tile = in_grid(art, framed=False)
            pen = ImageDraw.Draw(tile)
            pen.ellipse((44, 44, 66, 66), fill=(25, 25, 38), outline="silver", width=2)
            pen.rectangle((50, 49, 60, 61), fill="silver")
            self.assertFalse(ui.deferred_frame(tile))
            self.assertTrue(ui.defer_seal(tile.getchannel("G")))
            grid.paste(tile, (ui.box(x, 0)[0], 0))
        offers = ui.scan(grid, refs, None, read_counts=False)
        self.assertEqual([(o.x, o.base) for o in offers], list(enumerate(names)))

    def test_single_groove_is_not_a_defer_seal(self):
        green = Image.new("L", (71, 70))
        pen = ImageDraw.Draw(green)
        pen.rectangle((46, 52, 52, 59), fill=160)
        pen.rectangle((48, 52, 50, 59), fill=20)
        self.assertFalse(ui.defer_seal(green))

    def test_framed_and_unframed_rewards(self):
        for w, h, gray in [(1, 1, False), (1, 1, True), (2, 3, False)]:
            with self.subTest(size=(w, h), gray=gray):
                art = reward(w, h, gray)
                grid = Image.new("RGB", ui.GRID)
                grid.paste(in_grid(art, gray=gray))
                grid.paste(in_grid(art, framed=False), (ui.box(w, 0)[0], 0))
                refs = {(w, h): [(ui.Icon(art, w, h), [("Reward", "", "Unique")])]}
                offers = ui.scan(grid, refs, None)
                self.assertEqual(
                    [(o.x, o.y, o.w, o.h, o.base) for o in offers],
                    [(0, 0, w, h, "Reward"), (w, 0, w, h, "Reward")],
                )

    def test_framed_sample_matches_plain_item(self):
        art = reward()
        sample, gray = ui.sample_features(in_grid(art), 1, 1)
        plain, _ = ui.sample_features(in_grid(art, framed=False), 1, 1)
        self.assertTrue(sample.framed)
        self.assertFalse(plain.framed)
        self.assertGreater(ui.similarity(plain, sample, gray), 0.985)

    def test_opaque_boots_on_red_backing(self):
        for color in [(92, 65, 30), (65, 65, 65)]:
            with self.subTest(color=color):
                art = Image.new("RGB", (141, 140))
                draw = ImageDraw.Draw(art)
                draw.polygon([(20, 10), (60, 19), (47, 104), (14, 131)], fill=color)
                draw.polygon([(67, 15), (99, 10), (128, 130), (84, 116)], fill=color)
                tile = Image.new("RGB", art.size, (61, 4, 4))
                tile.paste(art, mask=art.getchannel("G").point(lambda v: 255 if v else 0))
                grid = Image.new("RGB", ui.GRID)
                grid.paste(tile, (70, 562))
                refs = {(2, 2): [(ui.Icon(art, 2, 2), [("Boots", "Pair", "Unique")])]}
                offers = ui.scan(grid, refs, None)
                self.assertEqual(
                    [(o.x, o.y, o.w, o.h, o.name) for o in offers],
                    [(1, 8, 2, 2, "Pair")],
                )

    @patch("favours.subprocess.run")
    def test_dimmed_single_stack(self, run):
        tile = in_grid(reward(gray=True), framed=False)
        draw = ImageDraw.Draw(tile)
        draw.rectangle((10, 7, 11, 18), fill=(176, 176, 176))
        draw.point((10, 16), fill="white")
        self.assertEqual(ui.stack(tile, "."), 1)
        run.assert_not_called()

    @patch("favours.subprocess.run")
    def test_glint_beside_one_and_actual_second_digit(self, run):
        tile = in_grid(reward())
        draw = ImageDraw.Draw(tile)
        draw.rectangle((10, 7, 11, 18), fill="white")
        draw.line((15, 7, 25, 17), fill="white")
        self.assertEqual(ui.stack(tile, "."), 1)
        run.assert_not_called()
        draw.rectangle((19, 7, 20, 18), fill="white")
        run.return_value.stdout = b"11"
        self.assertEqual(ui.stack(tile, "."), 11)
        run.assert_called_once()

    @patch("favours.subprocess.run")
    def test_unframed_metallic_glints_beside_one(self, run):
        # Mirrors bright silver highlights on an unframed 1x Divine Orb that sit
        # lower than the digit cap-height and past a blank gap.
        tile = in_grid(reward(), framed=False)
        draw = ImageDraw.Draw(tile)
        draw.rectangle((9, 7, 11, 17), fill="white")
        draw.rectangle((20, 17, 22, 19), fill="white")
        draw.rectangle((29, 14, 33, 17), fill="white")
        draw.rectangle((34, 16, 38, 17), fill="white")
        self.assertEqual(ui.stack(tile, "."), 1)
        run.assert_not_called()

    def test_socketed_item_matches_catalogue_ref(self):
        art = Image.new("RGB", (141, 211))
        draw = ImageDraw.Draw(art)
        draw.rectangle((18, 12, 122, 198), fill=(110, 80, 50))
        draw.ellipse((35, 30, 105, 95), fill=(180, 130, 60))
        tile = in_grid(art, framed=False)
        tdraw = ImageDraw.Draw(tile)
        # Draw an empty equipment socket centered on the artwork (matching Icon.sockets geometry).
        tdraw.ellipse((44, 78, 96, 130), fill=(150, 135, 115))
        tdraw.ellipse((51, 85, 89, 123), fill=(15, 14, 12))
        grid = Image.new("RGB", ui.GRID)
        grid.paste(tile, (0, 0))
        refs = {(2, 3): [(ui.Icon(art, 2, 3, preserve_aspect=True), [("Coat", "Socketed", "Unique")])]}
        offers = ui.scan(grid, refs, None, read_counts=False)
        self.assertEqual(
            [(o.x, o.y, o.w, o.h, o.name) for o in offers],
            [(0, 0, 2, 3, "Socketed")],
        )

    def test_mismatched_aspect_catalogue_icon_matches_centered_tile(self):
        # Mirrors 2x3 Foci whose poe2db artwork is square (212x212) and centered in-game.
        square_art = Image.new("RGB", (212, 212), (0, 0, 0))
        draw = ImageDraw.Draw(square_art)
        draw.ellipse((24, 24, 188, 188), fill=(140, 110, 70))
        draw.rectangle((70, 50, 142, 162), fill=(210, 160, 80))
        slot = Image.new("RGB", (141, 211), (0, 0, 0))
        centered = square_art.resize((141, 141), Image.Resampling.BILINEAR)
        slot.paste(centered, (0, 35))
        grid = Image.new("RGB", ui.GRID)
        grid.paste(in_grid(slot, framed=False), (0, 0))
        refs = {(2, 3): [(ui.Icon(square_art, 2, 3, preserve_aspect=True), [("Focus", "Centered", "Unique")])]}
        offers = ui.scan(grid, refs, None, read_counts=False)
        self.assertEqual(
            [(o.x, o.y, o.w, o.h, o.name) for o in offers],
            [(0, 0, 2, 3, "Centered")],
        )
