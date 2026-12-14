"""The home page pieces added for the two daily moments: the answer line, the cards, "not tonight" and the follow-up box."""
import datetime as dt
import importlib.util
import sys
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "runner"
sys.path.insert(0, str(RUNNER))
import build_site as B  # noqa: E402
import evidence as EV  # noqa: E402

spec = importlib.util.spec_from_file_location("run_brief", RUNNER / "run_brief.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


def pick(t, side="做多", rs=90, earn="02-04", earn_td=30):
    return {"ticker": t, "name": "", "side": side, "tier": "預備", "setup": "收窄", "sector": "科技", "close": 10, "trigger": 10.5,
            "stop": 9.8, "dist": -4.8, "risk": 6.7, "earn": earn, "earn_td": earn_td, "rs": rs, "npass": 7, "nck": 8, "why": "", "fund": "", "live": False}


class RunnerParts(unittest.TestCase):
    def test_trading_days_to_results(self):
        d = dt.date(2026, 12, 14)                      # a Monday
        self.assertEqual([R.trading_days_to(x, d) for x in ("12-14", "12-18", "12-21", "01-05", "—", None, "11-30")],
                         [0, 4, 5, 16, None, None, None])   # weekdays; holidays are not removed

    def test_avoid_list_only_says_what_applies(self):
        G = {"SHORT_GATE": True, "BO_FOLLOW": 37.0, "EVENT_DAY": True}
        out = R.avoid_list(G, [pick("AAA", earn_td=3), pick("BBB", rs=70), pick("SSS", side="做空", rs=5)], [pick("CCC", earn_td=5)])
        txt = [x["text"] for x in out]
        self.assertEqual([x["src"] for x in out], ["bt", "bt", "bt", "bt", "rule"])
        self.assertIn(EV.SHORT, txt[0])
        self.assertTrue(txt[1].startswith("突破成功率只有 37%"))
        self.assertTrue(txt[2].startswith("AAA、CCC：5 個交易日內"))
        self.assertTrue(txt[3].startswith("BBB：RS 低於 80"))            # shorts are weak on purpose: not listed
        quiet = R.avoid_list({"SHORT_GATE": False, "BO_FOLLOW": 60.0}, [pick("AAA")], [])
        self.assertEqual(quiet, [])

    def test_last_session(self):
        recs = [{"group": "top", "ticker": "A", "direction": "long", "status": "TRIGGERED", "trigger_date": "2026-12-11"},
                {"group": "top", "ticker": "B", "direction": "short", "status": "INVALIDATED", "trigger_date": "2026-12-09", "exit_date": "2026-12-11"},
                {"group": "top", "ticker": "C", "direction": "long", "status": "HIT_2R", "trigger_date": "2026-12-01", "exit_date": "2026-12-11"},
                {"group": "other", "ticker": "D", "direction": "long", "status": "TRIGGERED", "trigger_date": "2026-12-11"}]
        x = R.last_session(recs, "2026-12-11")
        self.assertEqual((x["triggered"], x["invalidated"], x["target"], x["expired"]), (["A"], ["B（空）"], ["C"], []))


class PageParts(unittest.TestCase):
    def test_headline(self):
        self.assertEqual(B.headline({"n_long": 0, "n_short": 0}, "tc"), "今晚規則不開新倉")   # wording changed on purpose (watch-day reframe)
        self.assertEqual(B.headline({"n_long": 2, "n_short": 0}, "en"), "Rule demo limit today: 2 long, 0 short")

    def test_cards_flag_soon_results_and_weak_rs(self):
        html = B.cards([pick("AAA", earn_td=3, rs=70), pick("BBB", earn="—")], "tc", {"AAA", "BBB"}, watch=True)
        self.assertIn('class="warn">財報 02-04（3 個交易日後）', html)
        self.assertIn('class="warn">RS 70', html)
        self.assertNotIn("財報 —", html)
        self.assertIn("提示價", html)

    def test_scorecard_needs_enough_finished_trades(self):
        s = {"ledger": {"top": {"n": 43, "triggered": 23, "closed": 7, "avg_r": -1.19, "hit2r_rate": 0.14}, "min_sample": 10}}
        self.assertIn("暫不計平均", B.scorecard(s, "tc", "x.html"))
        self.assertNotIn("-1.19", B.scorecard(s, "tc", "x.html"))
        s["ledger"]["top"]["closed"] = 12
        self.assertIn("−1.19R", B.scorecard(s, "tc", "x.html"))
        self.assertEqual(B.scorecard({}, "tc", "x.html"), "")

    def test_avoid_section_and_old_summaries(self):
        self.assertEqual(B.avoid_section({}, "tc"), "")                  # summaries from before this change
        self.assertIn("今日除了上面的閘門", B.avoid_section({"avoid": []}, "tc"))
        html = B.avoid_section({"avoid": [{"src": "bt", "text": "x"}], "evidence_src": EV.SOURCE}, "en")
        self.assertIn(">Backtest<", html)

    def test_analytics_only_with_a_valid_token(self):
        import os
        os.environ["ANALYTICS_CF_TOKEN"] = "0123456789abcdef0123456789abcdef"
        self.assertIn("cloudflareinsights", B.analytics())
        os.environ["ANALYTICS_CF_TOKEN"] = '"><script>alert(1)</script>'
        self.assertEqual(B.analytics(), "")
        del os.environ["ANALYTICS_CF_TOKEN"]
        self.assertEqual(B.analytics(), "")

    def test_watch_day_wording_and_signup_button(self):
        import os
        s = {"trig": [], "n_long": 0, "n_short": 0}
        self.assertEqual(B.headline(s, "tc"), "今晚規則不開新倉")
        self.assertEqual(B.signup(s, "tc"), "")                            # no SIGNUP_URL: no button
        os.environ["SIGNUP_URL"] = "https://forms.gle/abc123"
        self.assertIn("加入等候名單：閘門重開通知", B.signup(s, "tc"))
        self.assertIn("daily alerts", B.signup({"trig": [], "n_long": 2, "n_short": 0}, "en"))
        os.environ["SIGNUP_URL"] = 'javascript:alert(1)'
        self.assertEqual(B.signup(s, "tc"), "")
        del os.environ["SIGNUP_URL"]

    def test_glossary_in_three_languages(self):
        for lang, word in (("tc", "試單閘門"), ("sc", "试单闸门"), ("en", "Pilot gate")):
            self.assertIn(word, B.glossary(lang))
        self.assertEqual(len(B.L["gloss"][0]), len(B.L["gloss"][1]))


if __name__ == "__main__":
    unittest.main()
