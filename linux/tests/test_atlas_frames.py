from pathlib import Path
import runpy
import unittest

frames = runpy.run_path(str(Path(__file__).parents[1] / "diagnostics/atlas_frames.py"))


class AtlasTests(unittest.TestCase):
    def test_per_frame_nearest_rank(self):
        before = ["device", "fps,frametime", *["100,10"] * 98, "50,20", "10,100"]
        after = ["frametime_ms", *["8"] * 200]
        result = frames["comparison"](before, after, 500, 500)
        self.assertIn("p99=20.000 ms", result)
        self.assertIn("change=-12.000 ms (-60.0%)", result)
        with self.assertRaises(ValueError):
            frames["comparison"](before, after, 500, 1000)

    def test_insufficient_or_invalid_samples(self):
        for rows in (["fps", "50"], ["frametime", *["10"] * 99],
                     ["frametime", "NaN"], ["frametime", "-1"]):
            with self.assertRaises(ValueError):
                frames["p99"](rows)
