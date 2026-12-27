import tempfile
import unittest
from pathlib import Path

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

    def test_legacy_comma_separated_published_map_is_parsed(self):
        posts = [{
            "id": 4635,
            "timestamp_utc": "2026-10-30T00:33:03+00:00",
            "url": "https://t.me/sabtenam_trade/4635",
            "text": "نقشه گنج ۳۰اکتبر\n۴۰۲۱،۴۰۲۲\n۴۰۳۲،۴۰۳۵\n🔴\n۴۰۳۸،۴۰۴۰",
        }]
        records, diagnostics = PM.build_admin_map_records(posts)
        self.assertEqual(diagnostics, [])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["trading_date_utc"], "2026-10-30")
        self.assertEqual([(z["zone_low"], z["zone_high"]) for z in records[0]["zones"]],
                         [(4021, 4022), (4032, 4035), (4038, 4040)])
        self.assertEqual(records[0]["zones"][1]["zone_source_line"], "۴۰۳۲،۴۰۳۵")

    def test_commentary_mentioning_map_is_not_promoted_to_a_published_map(self):
        posts = [{
            "id": 5325,
            "timestamp_utc": "2026-11-12T07:36:15+00:00",
            "url": "https://t.me/sabtenam_trade/5325",
            "text": "سمت ۳۹۷۰ بای میگیریم و خطوط نقشه داریم\n4170 - 4172\n4160 - 4163\n4153 - 4155",
        }]
        records, diagnostics = PM.build_admin_map_records(posts)
        self.assertEqual(records, [])
        self.assertEqual(diagnostics, [])

    def test_html_restore_uses_authors_body_not_truncated_reply_preview(self):
        page = '''<div data-post="sabtenam_trade/5507">
        <div class="tgme_widget_message_text js-message_reply_text">نقشه گنج ۲۳ نوامبر …</div>
        <div class="tgme_widget_message_text js-message_text">3661<br/>3687<br/>از خطوط مهم برای سل هستن</div>
        <time datetime="2026-11-23T07:53:11+00:00"></time></div>'''
        parsed = PM._extract_actual_message_posts(page)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["id"], 5507)
        self.assertIn("از خطوط مهم", parsed[0]["text"])
        self.assertNotIn("نقشه گنج", parsed[0]["text"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "telegram_before_5508_test.html").write_text(page, encoding="utf-8")
            restored = PM.restore_posts_from_html([{"id": 5507, "text": "bad reply preview"}], root)
        self.assertEqual(restored[0]["text"], parsed[0]["text"])
        self.assertEqual(restored[0]["html_source"], "telegram_before_5508_test.html")

    def test_packed_repost_ranges_expand_without_losing_band_count(self):
        posts = [{
            "id": 6876,
            "timestamp_utc": "2026-12-16T15:59:29+00:00",
            "url": "https://t.me/sabtenam_trade/6876",
            "text": "نقشه گنج مورخ ۲۵ آذر ۱۴۰۵ (چهارشنبه ۱۶ دسامبر) 3848 - 3850 3844 - 3847 🔵 3839 - 3841",
        }]
        records, diagnostics = PM.build_admin_map_records(posts)
        self.assertEqual(diagnostics, [])
        self.assertEqual(len(records[0]["zones"]), 3)
        self.assertEqual([(z["zone_low"], z["zone_high"]) for z in records[0]["zones"]],
                         [(3848, 3850), (3844, 3847), (3839, 3841)])


if __name__ == "__main__":
    unittest.main()
