"""Current community scheduling rules; retired command contracts are excluded."""

import unittest
from datetime import datetime, timezone

from community.module.signin import next_midnight


class LegacyRuleTests(unittest.TestCase):
    def test_next_midnight_returns_datetime(self):
        for hour, day in ((15, 13), (16, 14), (23, 14)):
            with self.subTest(hour=hour):
                now = datetime(2026, 12, 13, hour, 0, tzinfo=timezone.utc)
                due = next_midnight(now)
                self.assertIsInstance(due, datetime)
                self.assertEqual(due, datetime(2026, 12, day, 16, tzinfo=timezone.utc))
