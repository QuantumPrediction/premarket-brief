import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
from publication import require_plan, session_quote
import run_preopen
import time_window

ET = ZoneInfo("America/New_York")
D = dt.date(2026, 12, 3)


def when(hour, minute, day=D):
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ET)


class PublicationTests(unittest.TestCase):
    def test_previous_trading_session_not_calendar_day(self):
        holiday = dt.date(2026, 11, 26)
        require_plan({"brief_date": "2026-11-27", "asof": "2026-11-25"}, dt.date(2026, 11, 27),
                     lambda d: d.weekday() < 5 and d != holiday)

    def test_missing_stale_or_incomplete_plan_never_passes(self):
        for plan in ({}, {"brief_date": "2026-12-02", "asof": "2026-12-01"},
                     {"brief_date": "2026-12-03", "asof": "2026-12-01"},
                     {"brief_date": "2026-12-03", "asof": "2026-12-03"}):
            with self.subTest(plan=plan), self.assertRaises(RuntimeError):
                require_plan(plan, D, lambda d: d.weekday() < 5)

    def test_premarket_excludes_prior_day_old_and_unclosed_bars(self):
        idx = [when(19, 55, D - dt.timedelta(days=1)), when(4, 0), when(8, 45), when(8, 50), when(9, 30)]
        frame = pd.DataFrame({"QQQ": [600., 601., 602., 603., 604.]}, index=pd.DatetimeIndex(idx))
        self.assertEqual(session_quote(frame, "QQQ", when(8, 53)), (602., idx[2]))
        self.assertIsNone(session_quote(frame.iloc[:2], "QQQ", when(8, 53)))
        self.assertIsNone(session_quote(frame, "QQQ", when(9, 30)))
        self.assertIsNone(session_quote(frame, "SPY", when(8, 53)))
        self.assertIsNone(session_quote(frame.iloc[0:0], "QQQ", when(8, 53)))

    def test_bad_price_does_not_advance(self):
        frame = pd.DataFrame({"QQQ": [0, float("inf"), -1]}, index=[when(8, 30), when(8, 35), when(8, 40)])
        self.assertIsNone(session_quote(frame, "QQQ", when(8, 47)))

    def test_preopen_runner_requires_receipt_and_preserves_old_marker(self):
        for mode in ("missing", "unverified", "valid", "after_open"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as state:
                state = Path(state)
                mark = state / "marks/preopen.txt"
                mark.parent.mkdir()
                mark.write_text("2026-12-02 prior\n")
                stem = "2026-12-03_pre1203-0847ET"
                quote = {"symbol": "QQQ", "price": 600, "bar_start_et": when(8, 40).isoformat(),
                         "stem": stem, "interval_minutes": 5}

                def fake(*_):
                    if mode == "missing":
                        return {}
                    p = state / "premarket_out" / "2026-12" / f"{stem}_preopen.html"
                    p.parent.mkdir(parents=True)
                    p.write_text("<p>Example</p>", encoding="utf-8")
                    return {} if mode == "unverified" else {"PUBLICATION_QUOTE": quote}

                with patch.dict(os.environ, {"STATE_DIR": str(state), "PMB_PRODUCTION": "1"}), \
                        patch.object(run_preopen, "run_script", side_effect=fake), \
                        patch.object(run_preopen, "now_et", return_value=when(9, 30) if mode == "after_open" else when(8, 48)), \
                        patch.object(run_preopen, "ensure_languages"):
                    if mode == "valid":
                        run_preopen.main()
                        result = json.loads((state / "site/preopen" / stem / "summary_tc.json").read_text())
                        self.assertEqual(result["qqq_premarket"], quote)
                        self.assertEqual(mark.read_text(), f"2026-12-03 {stem}\n")
                    else:
                        with self.assertRaises(RuntimeError):
                            run_preopen.main()
                        self.assertEqual(mark.read_text(), "2026-12-02 prior\n")
                        self.assertFalse((state / "site").exists())

    def test_time_gate_accepts_retries_and_skips_when_marked(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as state:
            mark = Path(state) / "marks/preopen.txt"
            mark.parent.mkdir()
            for clock, marked, expected in ((when(6, 59), False, "false"),
                                             (when(9, 17), False, "true"),
                                             (when(9, 17), True, "false"),
                                             (when(9, 30), False, "false")):
                with self.subTest(clock=clock, marked=marked):
                    mark.write_text("2026-12-03 current\n" if marked else "2026-12-02 prior\n")
                    out = io.StringIO()
                    with patch.object(sys, "argv", ["time_window", "preopen", "schedule", state]), \
                            patch.object(time_window, "now_et", return_value=clock), contextlib.redirect_stdout(out):
                        time_window.main()
                    self.assertEqual(out.getvalue().strip(), "go=" + expected)


if __name__ == "__main__":
    unittest.main()
