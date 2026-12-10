import ast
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
from publication import check_local_plan, hk_session, is_session, prior_session, require_plan, session_quote, wait_for_close
import run_preopen
import time_window

ET = ZoneInfo("America/New_York")
D = dt.date(2026, 12, 3)


def when(hour, minute, day=D):
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ET)


class WaitForCloseTests(unittest.TestCase):
    PRIOR = dt.date(2026, 12, 9)

    def poll(self, bars, attempts=3):
        bars, naps = iter(bars), []
        got = wait_for_close(lambda: next(bars), self.PRIOR, attempts=attempts, pause=150, sleep=naps.append)
        return got, naps

    def test_prior_session_skips_weekends_and_holidays(self):
        self.assertEqual(prior_session(dt.date(2026, 12, 10), is_session), self.PRIOR)
        self.assertEqual(prior_session(dt.date(2026, 12, 7), is_session), dt.date(2026, 12, 4))
        self.assertEqual(prior_session(dt.date(2026, 11, 27), is_session), dt.date(2026, 11, 25))

    def test_fresh_data_passes_without_waiting(self):
        self.assertEqual(self.poll([self.PRIOR]), (self.PRIOR, []))

    def test_late_close_is_waited_for(self):
        # 2026-12-10: at 20:33 ET the source still ended at 12-08, so the brief was built for the wrong day.
        self.assertEqual(self.poll([dt.date(2026, 12, 8), None, self.PRIOR]), (self.PRIOR, [150, 150]))

    def test_close_that_never_arrives_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "still ends at 2026-12-08"):
            self.poll([dt.date(2026, 12, 8)] * 3)


class PublicationTests(unittest.TestCase):
    def test_preopen_event_cutoff_is_schedule_not_release_confirmation(self):
        path = Path(__file__).resolve().parents[1] / "scripts" / "preopen_update_v6_3.py"
        node = next(n for n in ast.parse(path.read_text(encoding="utf-8")).body
                    if isinstance(n, ast.FunctionDef) and n.name == "preopen_event_note")
        env = {"pd": pd, "ET": ET, "HKT": ZoneInfo("Asia/Hong_Kong")}
        exec(compile(ast.Module(body=[node], type_ignores=[]), path, "exec"), env)
        note = env["preopen_event_note"]
        payload = lambda stamp, kind: {"event_day": True, "timeline": [
            {"et": stamp, "what": "★★★ Payrolls", "kind": kind}]}
        cases = [
            (when(8, 24), when(8, 30).isoformat(), "數據", "預定時間未到"),
            (when(8, 30), when(8, 30).isoformat(), "數據", "未核實"),
            (when(8, 45), when(10, 0).isoformat(), "數據", "規則數量減半"),
            (when(8, 45), when(10, 0, D - dt.timedelta(days=1)).isoformat(), "數據", "未核實"),
            (when(8, 24), when(8, 30).isoformat(), "系統", "未核實"),
            (when(8, 24), "08:30", "數據", "未核實"),
        ]
        for now, stamp, kind, expected in cases:
            with self.subTest(now=now, stamp=stamp, kind=kind):
                message = note(payload(stamp, kind), now, when(9, 30), when(16, 0))
                self.assertIn(expected, message)
                self.assertNotIn("已公佈", message)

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

    def test_hong_kong_slots_in_summer_winter_and_monday(self):
        import contextlib
        import io

        hong_kong = ZoneInfo("Asia/Hong_Kong")
        def hk(day, hour, minute):
            return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=hong_kong)

        summer = dt.date(2026, 7, 20)
        winter = dt.date(2026, 12, 7)
        holiday = dt.date(2026, 11, 26)
        cases = [
            ("brief", hk(summer, 9, 30), False, True, 21),
            ("brief", hk(winter, 9, 30), False, True, 20),
            ("brief", hk(winter, 9, 29), False, False, 20),
            ("brief", hk(winter, 10, 5), True, False, 21),
            ("brief", hk(holiday, 9, 30), False, False, 20),
            ("preopen", hk(summer, 20, 30), False, True, 8),
            ("preopen", hk(winter, 20, 30), False, True, 7),
            ("preopen", hk(winter, 20, 29), False, False, 7),
            ("preopen", hk(winter, 21, 5), False, True, 8),
            ("preopen", hk(summer, 21, 5), True, False, 9),
            ("preopen", hk(summer, 21, 30), False, False, 9),
            ("preopen", hk(holiday, 20, 30), False, False, 7),
        ]
        with tempfile.TemporaryDirectory() as state:
            for kind, clock, marked, expected, ny_hour in cases:
                with self.subTest(kind=kind, clock=clock, marked=marked):
                    et_clock = clock.astimezone(ET)
                    self.assertEqual(et_clock.hour, ny_hour)
                    self.assertEqual(hk_session(et_clock), clock.date())
                    mark = Path(state) / f"marks/{kind}.txt"
                    mark.parent.mkdir(exist_ok=True)
                    mark.write_text(f"{clock.date() if marked else dt.date(2026, 1, 1)} receipt\n")
                    out = io.StringIO()
                    with patch.object(sys, "argv", ["time_window", kind, "schedule", state]), \
                            patch.object(time_window, "now_et", return_value=et_clock), contextlib.redirect_stdout(out):
                        time_window.main()
                    self.assertEqual(out.getvalue().strip(), "go=" + str(expected).lower())

    def test_evening_fallback_only_when_current_completed_brief_missing(self):
        now = when(7, 30)
        with tempfile.TemporaryDirectory() as state:
            root = Path(state)
            plan_path = root / "premarket_out" / "latest_plan.json"
            summary = root / "site/briefs/current/summary_tc.json"
            plan_path.parent.mkdir()
            with self.assertRaises(OSError):
                check_local_plan(state, now)
            plan = {"brief_date": "2026-12-03", "asof": "2026-12-02", "run_id": "current"}
            plan_path.write_text(json.dumps(plan))
            with self.assertRaises(OSError):
                check_local_plan(state, now)
            summary.parent.mkdir(parents=True)
            summary.write_text(json.dumps({**plan, "asof": "2026-12-01"}))
            with self.assertRaises(RuntimeError):
                check_local_plan(state, now)
            summary.write_text(json.dumps(plan))
            check_local_plan(state, now)


if __name__ == "__main__":
    unittest.main()
