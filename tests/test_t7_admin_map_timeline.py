import unittest

import admin_map as PM


class ActiveMapTimelineTests(unittest.TestCase):
    def setUp(self):
        self.posts = [
            {
                "id": 6878,
                "timestamp_utc": "2026-12-16T23:13:08+00:00",
                "url": "https://t.me/sabtenam_trade/6878",
                "text": "نقشه گنج مورخ ۲۶ آذر ۱۴۰۵ (پنجشنبه ۱۷ دسامبر)\n3793 - 3795 🔵 🔴\n3784 - 3787 🔵 🔴\n3782 - 3784",
            },
            {
                "id": 6977,
                "timestamp_utc": "2026-12-18T14:01:21+00:00",
                "url": "https://t.me/sabtenam_trade/6977",
                "text": "🗺\nنقشه گنج – ۲۷ آذر ۱۴۰۵ (جمعه ۱۸ دسامبر)\n3940 - 3938 🔵 🔴\n3918 - 3917\n3910 - 3906 🔵 🔴",
            },
        ]
        self.records, self.diagnostics = PM.build_admin_map_records(self.posts)

    def test_descending_ranges_are_map_bands_not_a_missing_map(self):
        self.assertEqual(self.diagnostics, [])
        self.assertEqual([r["map_id"] for r in self.records], ["6878", "6977"])
        dec18 = self.records[-1]
        self.assertEqual(dec18["trading_date_utc"], "2026-12-18")
        self.assertEqual(
            [(z["zone_low"], z["zone_high"]) for z in dec18["zones"]],
            [(3938, 3940), (3917, 3918), (3906, 3910)],
        )

    def test_last_map_carries_forward_until_a_newer_map_is_published(self):
        before_update = PM.select_active_maps_for_date(
            self.records, "2026-12-18", as_of_utc="2026-12-18T14:00:00Z"
        )
        self.assertEqual(before_update["status"], "ok")
        self.assertEqual(before_update["active_map_date"], "2026-12-17")
        self.assertTrue(before_update["carried_forward"])
        self.assertEqual([r["map_id"] for r in before_update["selected"]], ["6878"])

        after_update = PM.select_active_maps_for_date(
            self.records, "2026-12-18", as_of_utc="2026-12-18T14:02:00Z"
        )
        self.assertEqual(after_update["status"], "ok")
        self.assertEqual(after_update["active_map_date"], "2026-12-18")
        self.assertFalse(after_update["carried_forward"])
        self.assertEqual([r["map_id"] for r in after_update["selected"]], ["6977"])

    def test_active_map_resolver_never_uses_a_future_publication(self):
        result = PM.select_active_maps_for_date(
            self.records, "2026-12-18", as_of_utc="2026-12-18T13:59:00Z"
        )
        self.assertEqual([r["map_id"] for r in result["selected"]], ["6878"])
        self.assertTrue(all(r["map_post_time_utc"] < "2026-12-18T14:00:00Z" for r in result["selected"]))


if __name__ == "__main__":
    unittest.main()
