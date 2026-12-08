import datetime as dt
import sys
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import sessions
import time_window

ET = ZoneInfo("America/New_York")


def at(h, m, day=dt.date(2026, 12, 8)):
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=ET)


class SessionTests(unittest.TestCase):
    def test_every_boundary(self):
        cases = {(0, 0): "night", (3, 59): "night", (4, 0): "pre", (9, 29): "pre", (9, 30): "regular", (15, 59): "regular",
                 (16, 0): "after", (19, 59): "after", (20, 0): "pause", (20, 59): "pause", (21, 0): "night", (23, 59): "night"}
        for hm, want in cases.items():
            self.assertEqual(sessions.phase(at(*hm)), want, hm)

    def test_early_close(self):
        self.assertEqual(sessions.phase(at(13, 0), close=(13, 0)), "after")
        self.assertEqual(sessions.phase(at(12, 59), close=(13, 0)), "regular")

    def test_night_window_belongs_to_next_trading_day(self):
        start, end = sessions.night_window(at(4, 0))
        self.assertEqual((start, end), (at(21, 0, dt.date(2026, 12, 7)), at(4, 0)))
        self.assertEqual(set(sessions.QUOTE_LABEL), {"pre", "regular", "after", "pause", "night"})


class ScheduleTests(unittest.TestCase):
    """A scheduled slot may arrive at any minute; only slots inside the Hong Kong window on a session day go ahead."""

    def decide(self, kind, utc, done=False):
        return time_window.decide(kind, "schedule", dt.datetime(*utc, tzinfo=dt.timezone.utc).astimezone(ET), done)[0]

    def test_brief_window(self):
        self.assertTrue(self.decide("brief", (2026, 12, 8, 1, 30)))          # 09:30 HKT Tuesday
        self.assertTrue(self.decide("brief", (2026, 12, 7, 2, 59)))          # Monday 10:59 HKT (slot queued on Sunday UTC)
        self.assertFalse(self.decide("brief", (2026, 12, 8, 3, 0)))          # 11:00 HKT
        self.assertFalse(self.decide("brief", (2026, 12, 8, 1, 30), done=True))
        self.assertFalse(self.decide("brief", (2026, 12, 6, 1, 30)))         # Sunday
        self.assertFalse(self.decide("brief", (2026, 12, 25, 1, 30)))        # Christmas

    def test_preopen_window(self):
        self.assertTrue(self.decide("preopen", (2026, 12, 8, 12, 30)))       # 20:30 HKT = 07:30 ET
        self.assertFalse(self.decide("preopen", (2026, 12, 8, 2, 28)))       # a slot 14 hours late: 21:28 ET, night session
        self.assertFalse(self.decide("preopen", (2026, 12, 8, 13, 20)))      # 21:20 HKT

    def test_manual_runs_always_go(self):
        self.assertTrue(time_window.decide("brief", "workflow_dispatch", at(15, 0), True)[0])


if __name__ == "__main__":
    unittest.main()
