import datetime as dt
import unittest

import grid_research as GR


class GridResearchTests(unittest.TestCase):
    def setUp(self):
        self.zones = [
            {"map_id": "7001", "zone_index": 1, "lo": 100.0, "hi": 102.0, "pub": dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc), "strength": "max"},
            {"map_id": "7001", "zone_index": 2, "lo": 110.0, "hi": 112.0, "pub": dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc), "strength": "normal"},
            {"map_id": "7001", "zone_index": 3, "lo": 125.0, "hi": 127.0, "pub": dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc), "strength": "mixed_normal_max"},
        ]

    def test_regularized_grid_uses_only_admin_geometry_and_is_deterministic(self):
        grids = GR.build_grids(self.zones, "2026-12-01")
        synthetic = grids["REGULARIZED_ADMIN"]
        self.assertEqual(len(synthetic), 3)
        centers = [(z["lo"] + z["hi"]) / 2 for z in synthetic]
        self.assertAlmostEqual(centers[0], 101.0)
        self.assertAlmostEqual(centers[-1], 126.0)
        self.assertAlmostEqual(centers[1] - centers[0], centers[2] - centers[1])
        self.assertEqual([z["hi"] - z["lo"] for z in synthetic], [2.0] * 3)
        self.assertTrue(all(z["synthetic"] for z in synthetic))
        self.assertEqual(grids, GR.build_grids(self.zones, "2026-12-01"))

    def test_geometry_benchmark_reports_shape_not_performance(self):
        rows = GR.benchmark_grids(GR.build_grids(self.zones, "2026-12-01"))
        self.assertEqual([r["grid_method"] for r in rows], list(GR.METHODS))
        self.assertTrue(all(r["geometry_only"] for r in rows))
        regular = rows[1]
        self.assertEqual(regular["zone_count"], 3)
        self.assertAlmostEqual(regular["median_center_gap"], 12.5)
        self.assertAlmostEqual(regular["zone_overlap_fraction"], 2 / 3, places=4)

    def test_insufficient_map_geometry_has_no_invented_grid(self):
        self.assertEqual(GR.build_grids(self.zones[:1], "2026-12-01")["REGULARIZED_ADMIN"], [])


if __name__ == "__main__":
    unittest.main()
