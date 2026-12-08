import datetime as dt
import sys
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
from time_window import decide


class PublicationClockTests(unittest.TestCase):
    def check(self, kind, local, event="workflow_dispatch", date="2026-12-09", done=False):
        now = dt.datetime.fromisoformat(local).replace(tzinfo=ZoneInfo("Asia/Hong_Kong"))
        return decide(kind, event, now.astimezone(ZoneInfo("America/New_York")), done, date)[0]

    def test_dated_dispatch_uses_same_gate_as_native(self):
        for kind, time in [("brief", "09:30"), ("preopen", "20:30")]:
            with self.subTest(kind=kind):
                local = f"2026-12-09T{time}"
                self.assertTrue(self.check(kind, local))
                self.assertTrue(self.check(kind, local, event="schedule", date=""))
                self.assertFalse(self.check(kind, local, done=True))
                self.assertFalse(self.check(kind, local, date="2026-12-08"))
                self.assertFalse(self.check(kind, local, date="invalid"))

    def test_closed_and_outside_windows(self):
        self.assertFalse(self.check("brief", "2026-12-09T09:29"))
        self.assertFalse(self.check("brief", "2026-12-09T11:00"))
        self.assertFalse(self.check("preopen", "2026-12-09T21:20"))
        self.assertFalse(self.check("preopen", "2026-12-25T20:30", date="2026-12-25"))
        self.assertFalse(self.check("brief", "2026-12-12T09:30", date="2026-12-12"))

    def test_manual_still_works_but_unrecognized_event_is_blocked(self):
        self.assertTrue(self.check("preopen", "2026-12-09T09:30", date=""))
        self.assertFalse(self.check("brief", "2026-12-09T09:30", event="push", date=""))
