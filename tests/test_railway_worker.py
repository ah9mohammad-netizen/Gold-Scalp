import datetime as dt
import unittest

from railway_worker import next_daily_run


class DailyScheduleTests(unittest.TestCase):
    def test_before_boundary_returns_same_day_0030_utc(self):
        now = dt.datetime(2026, 12, 19, 0, 29, 59, tzinfo=dt.timezone.utc)
        self.assertEqual(next_daily_run(now), dt.datetime(2026, 12, 19, 0, 30, tzinfo=dt.timezone.utc))

    def test_at_boundary_returns_next_day(self):
        now = dt.datetime(2026, 12, 19, 0, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(next_daily_run(now), dt.datetime(2026, 12, 20, 0, 30, tzinfo=dt.timezone.utc))

    def test_naive_datetime_is_rejected(self):
        with self.assertRaises(ValueError):
            next_daily_run(dt.datetime(2026, 12, 19, 0, 30))


if __name__ == "__main__":
    unittest.main()
