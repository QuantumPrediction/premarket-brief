"""The period logic of runner/fundamentals.py, on a small made-up company (the numbers are test data, not a real company)."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import fundamentals as FA

D = dt.date
QS = {1: ("01-01", "03-31"), 2: ("04-01", "06-30"), 3: ("07-01", "09-30"), 4: ("10-01", "12-31")}
FILED = {1: "{y}-04-30", 2: "{y}-07-30", 3: "{y}-10-30"}


def income(by_year, last_year, last_q):
    """Facts as a company files an income-statement line: each 10-Q has the quarter and the year to date, the 10-K the full year.
    by_year = {year: [q1, q2, q3, q4]}. Later filings are left out (nothing after last_year / last_q)."""
    out = []
    for y, q in by_year.items():
        for n in (1, 2, 3):
            if (y, n) > (last_year, last_q):
                continue
            filed = FILED[n].format(y=y)
            out.append({"start": f"{y}-{QS[n][0]}", "end": f"{y}-{QS[n][1]}", "val": q[n - 1], "form": "10-Q", "filed": filed})
            if n > 1:
                out.append({"start": f"{y}-01-01", "end": f"{y}-{QS[n][1]}", "val": sum(q[:n]), "form": "10-Q", "filed": filed})
        if (y, 4) <= (last_year, last_q):
            out.append({"start": f"{y}-01-01", "end": f"{y}-12-31", "val": sum(q), "form": "10-K", "filed": f"{y + 1}-02-15"})
    return out


def cash_flow(by_year, last_year, last_q):
    """A cash-flow line: filed year to date only."""
    out = []
    for y, q in by_year.items():
        for n in (1, 2, 3, 4):
            if (y, n) > (last_year, last_q):
                continue
            out.append({"start": f"{y}-01-01", "end": f"{y}-{QS[n][1]}", "val": sum(q[:n]), "form": "10-K" if n == 4 else "10-Q",
                        "filed": f"{y + 1}-02-15" if n == 4 else FILED[n].format(y=y)})
    return out


def company(last=(2026, 3), **extra):
    y, n = last
    gaap = {
        "Revenues": {"units": {"USD": income({2025: [100, 110, 120, 130], 2026: [125, 143, 162, 0]}, y, n)}},
        "NetIncomeLoss": {"units": {"USD": income({2025: [10, 11, 12, 13], 2026: [15, 17, 18, 0]}, y, n)}},
        "GrossProfit": {"units": {"USD": income({2025: [40, 44, 48, 52], 2026: [55, 63, 81, 0]}, y, n)}},
        "OperatingIncomeLoss": {"units": {"USD": income({2025: [15, 16, 18, 20], 2026: [20, 23, 27, 0]}, y, n)}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": cash_flow({2025: [20, 25, 30, 35], 2026: [30, 35, 40, 0]}, y, n)}},
        "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": cash_flow({2025: [5, 5, 5, 5], 2026: [6, 6, 6, 0]}, y, n)}},
        "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": income({2025: [10, 10, 10, 10], 2026: [10, 10, 10.2, 0]}, y, n)}},
        "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [{"end": "2026-09-30", "val": 50, "form": "10-Q", "filed": "2026-10-30"}]}},
        "LongTermDebtNoncurrent": {"units": {"USD": [{"end": "2026-09-30", "val": 90, "form": "10-Q", "filed": "2026-10-30"}]}},
        "LongTermDebtCurrent": {"units": {"USD": [{"end": "2026-09-30", "val": 10, "form": "10-Q", "filed": "2026-10-30"}]}},
        "LongTermDebt": {"units": {"USD": [{"end": "2026-09-30", "val": 100, "form": "10-Q", "filed": "2026-10-30"}]}},
    }
    gaap.update(extra)
    return {"facts": {"us-gaap": gaap}}


TODAY = D(2026, 12, 8)


class PeriodTests(unittest.TestCase):
    def test_quarters_as_filed_and_growth(self):
        d = FA.parse(company(), TODAY)
        self.assertEqual((d["status"], d["asof"], d["filed"], d["q4"]), ("ok", "2026-09-30", "2026-10-30", False))
        self.assertEqual([round(r["yoy"]) for r in d["rev"]], [35, 30, 25])
        self.assertEqual(FA.rev_txt(d), "+35%、+30%、+25%")
        self.assertEqual(FA.earn_txt(d), "+50%、+55%、+50%")          # net income 18/12, 17/11, 15/10

    def test_fourth_quarter_is_year_minus_nine_months(self):
        q = FA.quarters(FA.series(company((2025, 4)), FA.TAGS["rev"]))
        self.assertEqual(q[D(2025, 12, 31)][0], 130)
        self.assertTrue(q[D(2025, 12, 31)][2])                        # worked out, not filed on its own
        self.assertFalse(q[D(2025, 9, 30)][2])
        d = FA.parse(company((2025, 4)), D(2026, 3, 1))
        self.assertTrue(d["q4"])
        self.assertIn("第四季由全年減首九個月得出", FA.period_txt(d))

    def test_cash_flow_quarters_come_from_year_to_date(self):
        f = company()
        q = FA.quarters(FA.series(f, FA.TAGS["cfo"]))
        self.assertEqual([q[D(2026, 3, 31)][0], q[D(2026, 6, 30)][0], q[D(2026, 9, 30)][0], q[D(2025, 12, 31)][0]], [30, 35, 40, 35])
        self.assertEqual(FA.ttm(q, D(2026, 9, 30)), 140)
        self.assertEqual(FA.parse(f, TODAY)["fcf"], 140 - 23)        # capital spending 5 + 6 + 6 + 6

    def test_ttm_needs_four_quarters_in_a_row(self):
        q = FA.quarters(FA.series(company(), FA.TAGS["cfo"]))
        del q[D(2026, 3, 31)]
        self.assertIsNone(FA.ttm(q, D(2026, 9, 30)))

    def test_restated_comparative_wins(self):
        """A later filing restates last year's quarter (here: net income 12 -> 9); growth must use the restated figure."""
        ni = income({2025: [10, 11, 12, 13], 2026: [15, 17, 18, 0]}, 2026, 3)
        ni.append({"start": "2025-07-01", "end": "2025-09-30", "val": 9, "form": "10-Q", "filed": "2026-10-30"})
        d = FA.parse(company(NetIncomeLoss={"units": {"USD": ni}}), TODAY)
        self.assertEqual(FA.earn_txt(d), "+100%、+55%、+50%")

    def test_share_split_does_not_move_the_share_change(self):
        """2-for-1 split: the old 10-Q said 10 shares, the new one restates that quarter as 20 against 20.4 now."""
        sh = income({2025: [10, 10, 10, 10], 2026: [20, 20, 20.4, 0]}, 2026, 3)
        sh.append({"start": "2025-07-01", "end": "2025-09-30", "val": 20, "form": "10-Q", "filed": "2026-10-30"})
        d = FA.parse(company(WeightedAverageNumberOfDilutedSharesOutstanding={"units": {"shares": sh}}), TODAY)
        self.assertAlmostEqual(d["shares_yoy"], 2.0)

    def test_52_week_year(self):
        q = {D(2026, 9, 26): (1, "", False), D(2025, 9, 27): (1, "", False), D(2026, 6, 27): (1, "", False)}
        self.assertEqual(FA.year_before(q, D(2026, 9, 26)), D(2025, 9, 27))

    def test_total_revenue_beats_its_part(self):
        part = income({2025: [90, 99, 108, 117], 2026: [110, 126, 150, 0]}, 2026, 3)
        d = FA.parse(company(RevenueFromContractWithCustomerExcludingAssessedTax={"units": {"USD": part}}), TODAY)
        self.assertEqual(d["rev"][0]["val"], 162)

    def test_growth_never_mixes_two_tags(self):
        """Last year only under an old, wider tag; this year under the new tag, which restates last year's quarter.
        Growth must compare new with new (162 against 120), not new with the old tag's 300."""
        old = income({2025: [250, 280, 300, 320]}, 2025, 4)
        f = company(SalesRevenueNet={"units": {"USD": old}})
        d = FA.parse(f, TODAY)
        self.assertEqual([round(r["yoy"]) for r in d["rev"]], [35, 30, 25])

    def test_twelve_and_sixteen_week_quarters(self):
        """A year of three 12-week quarters and a 16-week fourth (ends 2026-08-30): cash flow is filed year to date."""
        def ytd(y0, y1, vals):
            start, ends = f"{y0}-09-01", [f"{y0}-11-23", f"{y1}-02-15", f"{y1}-05-10", f"{y1}-08-30"]
            return [{"start": start, "end": e, "val": sum(vals[:i + 1]), "form": "10-K" if i == 3 else "10-Q", "filed": e} for i, e in enumerate(ends)]
        f = {"facts": {"us-gaap": {"NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": ytd(2025, 2026, [10, 20, 30, 40])}}}}}
        q = FA.quarters(FA.series(f, FA.TAGS["cfo"]))
        self.assertEqual([q[e][0] for e in sorted(q)], [10, 20, 30, 40])
        self.assertEqual(FA.ttm(q, D(2026, 8, 30)), 100)

    def test_new_shares_are_flagged(self):
        sh = income({2025: [10, 10, 10, 10], 2026: [11, 11, 11, 0]}, 2026, 3)
        d = FA.parse(company(WeightedAverageNumberOfDilutedSharesOutstanding={"units": {"shares": sh}}), TODAY)
        self.assertIn("股數按年 +10%", d["flags"])

    def test_margins_cash_and_borrowings(self):
        d = FA.parse(company(), TODAY)
        self.assertEqual([round(x, 1) for x in d["gm"]], [50.0, 40.0])
        self.assertEqual([round(x, 1) for x in d["om"]], [16.7, 15.0])
        self.assertEqual((d["cash"], d["debt"]), (50, 100))           # 100 once: the two ways of stating it are not added up
        cur = {"units": {"USD": [{"end": "2026-09-30", "val": 30, "form": "10-Q", "filed": "2026-10-30"}]}}
        f = company(DebtCurrent=cur, ShortTermBorrowings=cur)        # all debt due within a year: 90 + 30, short-term not added again
        self.assertEqual(FA.parse(f, TODAY)["debt"], 130)            # LongTermDebt 100 + short-term 30 gives the same total
        self.assertAlmostEqual(d["shares_yoy"], 2.0)

    def test_bank_has_no_cash_flow_line(self):
        d = FA.parse(company(), TODAY, financial=True)
        self.assertEqual((d["fcf"], d["cash"], d["debt"]), (None, None, None))
        self.assertNotIn("現金流與借款", [k for k, _ in FA.card_rows(d)])
        self.assertEqual(FA.table_cells("X", d)[6], "不適用")

    def test_flags_are_facts(self):
        f = company(Revenues={"units": {"USD": income({2025: [100, 110, 120, 130], 2026: [130, 132, 110, 0]}, 2026, 3)}},
                    NetIncomeLoss={"units": {"USD": income({2025: [10, 11, 12, 13], 2026: [5, 1, -4, 0]}, 2026, 3)}},
                    GrossProfit={"units": {"USD": income({2025: [40, 44, 48, 52], 2026: [50, 50, 38, 0]}, 2026, 3)}})
        d = FA.parse(f, TODAY)
        self.assertEqual(d["flags"][:3], ["營收按年倒退", "最新季虧損", "毛利率按年下跌"])
        slow = company(Revenues={"units": {"USD": income({2025: [100, 110, 120, 130], 2026: [140, 143, 144, 0]}, 2026, 3)}})
        self.assertIn("營收增長連續兩季放緩", FA.parse(slow, TODAY)["flags"])
        self.assertEqual(FA.flags_txt(FA.parse(company(), TODAY)), "沒有")

    def test_words_for_losses(self):
        self.assertEqual([FA.swing_txt(*x) for x in ((1, -1), (-1, 1), (-1, -2), (-3, -2), (None, 1), (0.5, 1))],
                         ["轉盈", "轉虧", "虧損收窄", "虧損擴大", "—", "-50%"])

    def test_missing_and_old_data(self):
        self.assertEqual(FA.parse({"facts": {"us-gaap": {}}}, TODAY)["status"], "none")
        self.assertEqual(FA.parse({"facts": {"ifrs-full": {}}}, TODAY)["status"], "none")       # annual-only foreign filer
        d = FA.parse(company(), D(2027, 2, 15))                    # 138 days after the quarter: the next report is overdue
        self.assertEqual((d["status"], d["late"], FA.table_cells("X", d)[1]), ("ok", True, "2026-09-30（待更新）"))
        self.assertIn("較新一季的報表尚未呈交或未見於數據", FA.period_txt(d))
        self.assertFalse(FA.parse(company(), TODAY)["late"])
        d = FA.parse(company(), D(2027, 6, 1))
        self.assertEqual(d["status"], "stale")
        self.assertIn("資料已過期", FA.period_txt(d))
        bare = {"facts": {"us-gaap": {"Revenues": company()["facts"]["us-gaap"]["Revenues"]}}}
        d = FA.parse(bare, TODAY)
        self.assertEqual((FA.earn_txt(d), FA.margin_txt(d["gm"]), FA.usd(d["fcf"]), FA.pct_txt(d["shares_yoy"])), ("—、—、—", "—", "—", "—"))
        self.assertEqual(FA.margin_txt([-0.04, -5.0]), "0.0%（一年前 -5.0%）")
        self.assertTrue(FA.why(company(), TODAY))

    def test_money(self):
        self.assertEqual([FA.usd(x) for x in (1.23e10, 3.4e8, -2.5e9, 950.0, None)], ["$12.3B", "$340M", "−$2.5B", "$950", "—"])


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.real, self.calls, self.fail = FA._json, [], False
        os.environ["SEC_EMAIL"] = "someone@example.com"

        def fake(url, tries=3):
            self.calls.append(url)
            if self.fail:
                raise FA.requests.ConnectionError("down")
            return {"0": {"ticker": "ABC", "cik_str": 1}} if url == FA.TICKERS_URL else company()
        FA._json = fake

    def tearDown(self):
        FA._json = self.real
        os.environ.pop("SEC_EMAIL", None)

    def test_cache_fallback_and_secret_stays_out_of_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "fundamentals.json")
            cards, notes = FA.collect(["ABC", "NOPE"], path, today=TODAY)
            self.assertEqual((cards["ABC"]["status"], cards["NOPE"]["status"], notes), ("ok", "none", []))
            self.assertIn("someone@example.com", FA._headers()["User-Agent"])
            self.assertNotIn("someone@example.com", open(path, encoding="utf-8").read())
            n = len(self.calls)
            FA.collect(["ABC"], path, today=TODAY)                       # same day: from the cache
            self.assertEqual(len(self.calls), n)
            self.fail = True
            cards, notes = FA.collect(["ABC", "NEW"], path, today=TODAY + dt.timedelta(days=1))
            self.assertEqual((cards["ABC"]["status"], cards["ABC"]["fetched"], cards["NEW"]["status"]), ("ok", "2026-12-08", "error"))
            self.assertTrue(any("沿用上次取得的數據：ABC（2026-12-08）" in x for x in notes))
            self.assertTrue(any("暫時取不到 NEW" in x for x in notes))
            self.assertEqual(json.load(open(path, encoding="utf-8"))["ABC"]["fetched"], "2026-12-08")
            self.assertEqual(FA.card_rows(cards["NEW"]), [("基本面", "暫時取不到")])
            self.assertEqual(FA.one_line(cards["NEW"]), "")

    def test_without_a_contact_address_nothing_is_requested(self):
        os.environ.pop("SEC_EMAIL", None)
        cards, notes = FA.collect(["ABC"], today=TODAY)
        self.assertEqual((cards, len(notes), self.calls), ({}, 1, []))


if __name__ == "__main__":
    unittest.main()
