import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import favours as ui
from poe2_market import favours_market as market
from poe2_market import favours_prices as prices

from poe2_market.poe2_prices import GROUPS


def document():
    rows = [
        ["Currency", "exalted", "Exalted Orb", "", "", 0, None, 1],
        ["UniqueWeapons", "1", "Shortsword", "Redbeak", "", 0, 42, 5],
        ["Ritual", "omen", "Omen", "", "", 0, None, 0.75],
        ["PrecursorTablets", "2", "Tablet", "Tablet", "Rare", 0, 25, 7],
    ]
    counts = dict.fromkeys(GROUPS, 0)
    for row in rows:
        counts[row[0]] += 1
    return {
        "version": 1,
        "stamp": int(time.time()) - 30,
        "league": "L",
        "rates": {"exalted": 1, "divine": 315, "chaos": 14},
        "counts": counts,
        "rows": rows,
    }


class PriceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.db"
        self.frame = self.path.with_suffix(".scan")
        self.frame.touch()
        for obj, k, value in [
            (prices, "PATH", self.path),
            (market, "CACHE", self.path.parent),
        ]:
            override = patch.object(obj, k, value)
            override.start()
            self.addCleanup(override.stop)
        self.doc = document()
        prices.write_snapshot(self.doc, self.path)

    def test_local_only(self):
        self.doc["stamp"] -= 7201
        prices.write_snapshot(self.doc, self.path)
        trade, pool = Mock(), Mock()
        with (
            patch.object(market, "get", side_effect=AssertionError),
            patch.object(ui, "publish"),
        ):
            m = market.Market("L", trade)
            items = [
                ui.Offer(0, 0, 1, 1, "Omen", group="Omen"),
                ui.Offer(1, 0, 1, 1, "Shortsword", "Redbeak", "Unique"),
            ]
            job = ui.PriceUpdates(self.frame, items, m, pool)
            job.step()
            self.assertEqual([o.price for o in items], [0.75, 5])
            self.assertTrue(all(o.source == "local_old" for o in items))
            pool.submit.assert_not_called()
            trade.prices.assert_not_called()

    def test_fallback_one_item(self):
        trade = Mock()
        trade.prices.return_value = [("divine", 1), ("chaos", 2), ("exalted", 30)]
        m = market.Market("L", trade)
        items = [
            ui.Offer(0, 0, 1, 1, "Omen", group="Omen"),
            ui.Offer(1, 0, 1, 1, "Ring", "Missing", "Unique"),
        ]
        with (
            patch.object(market, "get", side_effect=AssertionError),
            ui.ThreadPoolExecutor(max_workers=2) as pool,
        ):
            job = ui.PriceUpdates(self.frame, items, m, pool)
            job.step()
            self.assertEqual(list(job.jobs), [items[1].item])
            next(iter(job.jobs.values())).result(timeout=2)
            job.step()
        self.assertEqual([o.price for o in items], [0.75, 30])
        self.assertEqual([o.source for o in items], ["local", "trade"])
        trade.prices.assert_called_once()

    def test_runeshape_uses_local_prices(self):
        with patch.object(prices, "sync", return_value=False):
            prices.sync_and_export()
        exported = json.loads(self.path.with_name("runeshape-prices.json").read_text())
        self.assertEqual(exported["league"], "L")
        self.assertEqual(exported["prices"]["exalted orb"], "1.000000000")
        self.assertEqual(exported["prices"]["omen"], "0.750000000")
        module = (Path(__file__).resolve().parents[2] / "modules/rune-ninja.ahk").read_text(encoding="utf-8-sig")
        self.assertIn("LinuxRuneshapePrices(", module)
        self.assertNotIn("Economy_Update(", module)
