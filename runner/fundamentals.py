"""Fundamentals of the shortlisted stocks, taken from what each company filed with the SEC (EDGAR company facts, XBRL).

Used by the brief:   FA.collect(tickers, cache_path, financial={...})  ->  ({ticker: card}, notes)
Try it by hand:      SEC_EMAIL=you@example.com python3 runner/fundamentals.py AAPL NVDA JPM

Rules of this module
  - Only figures the company itself filed are shown, with the quarter they belong to and the date they were filed.
  - A figure that cannot be worked out is left empty ("—"). Nothing is estimated and nothing is scored.
  - The fourth quarter is not filed on its own: it is the full year minus the first nine months (marked q4 in the card).
  - SEC_EMAIL (the contact address the SEC requires from automated readers) goes into the request header only.
    It is never written to a file, a log line or the page. Without it the SEC answers 403 ("undeclared automated tool"),
    so nothing is requested and the brief simply has no fundamentals section.
"""
import datetime as dt
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
FORMS = ("10-Q", "10-K", "10-Q/A", "10-K/A", "10-QT", "10-KT")
SPAN = {"q": (75, 120), "h": (160, 200), "n": (245, 295), "y": (340, 385)}   # days in a quarter, half year, nine months, year
#        (a quarter is 12 to 17 weeks: some companies run three 12-week quarters and a 16-week fourth)
YEAR = (350, 380)                    # the same quarter a year earlier ends this many days before
STALE_DAYS = 200                     # a latest quarter older than this is shown as out of date
SPLIT_PCT = 25                       # share count moved more than this in a year: compare net income, not per-share earnings
SOURCE = "美國證券交易委員會 EDGAR"

TAGS = dict(                         # one idea, the several names companies file it under
    rev=["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
         "SalesRevenueNet", "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense"],
    ni=["NetIncomeLoss", "ProfitLoss"],
    eps=["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
    gp=["GrossProfit"],
    cost=["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
    op=["OperatingIncomeLoss"],
    cfo=["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    capex=["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    shares=["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"],
)
CASH = ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"]
CASH_ST = ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"]
CASH_ALL = "CashCashEquivalentsAndShortTermInvestments"
DEBT_SHORT = ["ShortTermBorrowings", "CommercialPaper"]
DEBT_SETS = [                        # ways a company states its borrowings; the largest total found is used (no double counting)
    ["DebtLongtermAndShorttermCombinedAmount"],
    ["LongTermDebt"],                                                    # includes the part due within a year
    ["LongTermDebtNoncurrent", "LongTermDebtCurrent"],
    ["LongTermDebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsCurrent"],
    ["ConvertibleNotesPayableNoncurrent", "ConvertibleNotesPayableCurrent"],
    ["ConvertibleDebtNoncurrent", "ConvertibleDebtCurrent"],
    ["LongTermNotesPayable"], ["SeniorNotes"], ["NotesPayable"],
]


# ---------- reading the filed figures ----------
def _d(s):
    return dt.date.fromisoformat(s)


def _span(s, e):
    days = (e - s).days
    return next((k for k, (lo, hi) in SPAN.items() if lo <= days <= hi), None)


def series(facts, tags, unit="USD"):
    """{(start, end): (value, date first filed)} from the first of the tags that has the period (start is None for a
    balance-sheet date). For each period the figure of the most recent filing is used: later filings restate earlier quarters
    for share splits and reclassifications, so a quarter and the same quarter a year before stay comparable."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    out = {}
    for tag in tags:
        best = {}
        for x in ((gaap.get(tag) or {}).get("units") or {}).get(unit, []):
            if x.get("form") not in FORMS or x.get("val") is None or not x.get("end"):
                continue
            k, f = (x.get("start"), x["end"]), x.get("filed", "")
            b = best.get(k)
            if b is None:
                best[k] = [x["val"], f, f]
                continue
            if f >= b[1]:
                b[0], b[1] = x["val"], f
            b[2] = min(b[2], f)
        for k, (v, _, first) in best.items():
            out.setdefault(k, (v, first))
    return {(_d(s) if s else None, _d(e)): v for (s, e), v in out.items()}


def quarters(periods, diff=True):
    """Single quarters {end: (value, date first filed, worked_out)}.
    Three-month figures are used as filed. With diff=True the rest comes from year-to-date figures that start on the same day:
    the fourth quarter (year − nine months) and cash-flow quarters (filed year-to-date only)."""
    q, cum = {}, {}
    for (s, e), (v, f) in periods.items():
        if s is None:
            continue
        k = _span(s, e)
        if k == "q":
            q[e] = (v, f, False)
        if k:
            cum.setdefault(s, {})[e] = (v, f)
    if not diff:
        return q
    lo, hi = SPAN["q"]
    for by_end in cum.values():
        ends = sorted(by_end)
        for a, b in zip(ends, ends[1:]):
            if b not in q and lo <= (b - a).days <= hi:
                q[b] = (by_end[b][0] - by_end[a][0], by_end[b][1], True)
    for (s, e), (v, f) in periods.items():                       # a year with its first three quarters filed, but no nine-month figure
        if s is None or e in q or _span(s, e) != "y":
            continue
        inside = [x for x in q if s < x < e]
        if len(inside) == 3:
            q[e] = (v - sum(q[x][0] for x in inside), f, True)
    return q


def tag_quarters(facts, tags, unit="USD"):
    """[(tag, its quarters)] for the tags the company files, in the order of the list."""
    out = [(t, quarters(series(facts, [t], unit))) for t in tags]
    return [(t, q) for t, q in out if q]


def best(tq, e, largest=False):
    """The quarters of the one tag to read the quarter ending e from. A figure and the figure it is compared with always come
    from the same tag (two tags can mean different things, and mixing them invents growth). Tags that also have the same
    quarter a year before come first; then the largest figure (revenue: the total is filed next to its parts) or list order."""
    have = [(t, q) for t, q in tq if e in q]
    have = [x for x in have if year_before(x[1], e)] or have
    if not have:
        return {}
    return (max(have, key=lambda x: x[1][e][0]) if largest else have[0])[1]


def pair(tq, e, largest=False):
    """(the quarter ending e, the same quarter a year before), both from one tag; None where not filed."""
    q = best(tq, e, largest)
    return val(q, e), val(q, year_before(q, e))


def year_before(q, e):
    """The end date, among q, of the same quarter one year earlier (52/53-week years move it by a few days)."""
    return next((x for x in q if YEAR[0] <= (e - x).days <= YEAR[1]), None)


def ttm(q, e):
    """Sum of the four quarters ending at e; None unless all four are there and follow each other."""
    total, cur = 0.0, e
    for _ in range(4):
        if cur not in q:
            return None
        total += q[cur][0]
        cur = next((x for x in q if SPAN["q"][0] <= (cur - x).days <= SPAN["q"][1]), None)
    return total


def same_span_change(periods, e):
    """% change over a year in a figure that cannot be added across quarters (the weighted share count): the quarter ending at e
    against the same quarter a year before, or the full year against the year before when that quarter was not filed on its own."""
    for kind in ("q", "y"):
        now = next((v for (s, x), (v, _) in periods.items() if s and x == e and _span(s, x) == kind), None)
        if now is None:
            continue
        for (s0, e0), (v0, _) in periods.items():
            if s0 and v0 and _span(s0, e0) == kind and YEAR[0] <= (e - e0).days <= YEAR[1]:
                return (now / v0 - 1) * 100
    return None


def at(facts, tag, e):
    """A balance-sheet figure on the date e, or None."""
    v = series(facts, [tag]).get((None, e))
    return None if v is None else v[0]


def borrowings(facts, e):
    """Total borrowings on the date e: the largest of the ways the company states them; None when none is filed."""
    short = max((at(facts, t, e) or 0) for t in DEBT_SHORT)
    totals = []
    for i, tags in enumerate(DEBT_SETS):
        vals = [at(facts, t, e) for t in tags]
        if vals[0] is None and not any(vals):
            continue
        totals.append(sum(v or 0 for v in vals) + (0 if i == 0 else short))
    return max(totals) if totals else (short or None)


def cash_and_investments(facts, e):
    cash = next((v for v in (at(facts, t, e) for t in CASH) if v is not None), None)
    st = next((v for v in (at(facts, t, e) for t in CASH_ST) if v is not None), 0)
    both = at(facts, CASH_ALL, e)
    if cash is None and both is None:
        return None
    return max((cash or 0) + st, both or 0)


# ---------- one company ----------
def pct(v, v0):
    """Growth in %; None when the earlier figure is not positive (a percentage would mislead)."""
    return None if v is None or v0 is None or v0 <= 0 else (v / v0 - 1) * 100


def val(q, e):
    return q[e][0] if e is not None and e in q else None


def parse(facts, today, financial=False):
    """The card of one company from its EDGAR company facts. financial=True: banks and insurers, where cash flow and
    borrowings do not mean what they mean elsewhere, so those lines are left out."""
    T = {k: tag_quarters(facts, tags, "USD/shares" if k == "eps" else "USD") for k, tags in TAGS.items() if k != "shares"}
    if not T["rev"]:
        return {"status": "none", "note": "沒有按季的營收數據"}
    last = max(max(q) for _, q in T["rev"])
    rev = best(T["rev"], last, largest=True)
    ends = sorted(rev)[-3:][::-1]
    sh = same_span_change(series(facts, TAGS["shares"], "shares"), last)
    per_share = bool(best(T["eps"], last)) and not (sh is not None and abs(sh) > SPLIT_PCT)
    earn = T["eps"] if per_share else T["ni"]
    r_now, r_prev = pair(T["rev"], last, largest=True)

    def margins(key):
        """The margin in the latest quarter and a year before, in %."""
        now, prev = pair(T[key], last)
        if key == "gp" and now is None:                          # no gross-profit line: revenue minus cost of revenue
            c_now, c_prev = pair(T["cost"], last)
            now, prev = (None if c_now is None else r_now - c_now), (None if c_prev is None or r_prev is None else r_prev - c_prev)
        return [None if x is None or not r or r <= 0 else x / r * 100 for x, r in ((now, r_now), (prev, r_prev))]

    d = {
        "status": "stale" if (today - last).days > STALE_DAYS else "ok", "asof": last.isoformat(), "filed": rev[last][1],
        "q4": bool(rev[last][2]), "financial": bool(financial), "per_share": per_share,
        "rev": [dict(zip(("end", "val", "prev"), (e.isoformat(),) + pair(T["rev"], e, largest=True))) for e in ends],
        "earn": [dict(zip(("end", "val", "prev"), (e.isoformat(),) + pair(earn, e))) for e in ends],
        "gm": margins("gp"), "om": margins("op"), "fcf": None, "cash": None, "debt": None, "shares_yoy": sh,
    }
    for r in d["rev"]:
        r["yoy"] = pct(r["val"], r["prev"])
    if not financial:
        cfo, capex = ttm(best(T["cfo"], last), last), ttm(best(T["capex"], last), last)
        d["fcf"] = None if cfo is None or capex is None else cfo - capex
        d["cash"], d["debt"] = cash_and_investments(facts, last), borrowings(facts, last)
    d["flags"] = flags(d, val(best(T["ni"], last), last))
    return d


def why(facts, today):
    """The filed figures behind a card, tag by tag, to check a number against the filing by hand (python fundamentals.py --why T)."""
    d = parse(facts, today)
    if not ok(d):
        return [d.get("note", "")]
    last = dt.date.fromisoformat(d["asof"])
    out = []
    for k, tags in TAGS.items():
        if k == "shares":
            continue
        for t, q in tag_quarters(facts, tags, "USD/shares" if k == "eps" else "USD"):
            ends = sorted(q)[-6:]
            out.append(f"{k:5} {t}: " + "  ".join(f"{e:%y-%m-%d}={q[e][0]:,.6g}{'*' if q[e][2] else ''}" for e in ends))
    out.append("at " + d["asof"] + ": " + "  ".join(f"{t}={at(facts, t, last):,.0f}" for t in CASH + CASH_ST + [CASH_ALL] + DEBT_SHORT
                                                     + [x for s in DEBT_SETS for x in s] if at(facts, t, last) is not None))
    return out


def flags(d, net_income):
    """Plain facts worth a second look. Not a rating."""
    out = []
    g = [r["yoy"] for r in d["rev"]]
    if g and g[0] is not None and g[0] < 0:
        out.append("營收按年倒退")
    elif len(g) == 3 and None not in g and g[0] < g[1] < g[2]:
        out.append("營收增長連續兩季放緩")
    if net_income is not None and net_income < 0:
        out.append("最新季虧損")
    if None not in d["gm"] and d["gm"][0] - d["gm"][1] <= -2:
        out.append("毛利率按年下跌")
    if d["fcf"] is not None and d["fcf"] < 0:
        out.append("自由現金流為負")
    if d["shares_yoy"] is not None and d["shares_yoy"] > 5:
        out.append(f"股數按年 {d['shares_yoy']:+.0f}%")
    return out


# ---------- wording (Traditional Chinese; the site translates it) ----------
def pct_txt(x):
    return "—" if x is None else f"{x:+.0f}%" if abs(x) >= 10 else f"{x:+.1f}%"


def swing_txt(v, v0):
    """Earnings against the same quarter a year before: a percentage when both are profits, words otherwise."""
    if v is None or v0 is None:
        return "—"
    if v0 > 0:
        return pct_txt(pct(v, v0)) if v >= 0 else "轉虧"
    if v > 0:
        return "轉盈"
    return "虧損收窄" if v > v0 else "虧損擴大" if v < v0 else "虧損持平"


def usd(x):
    if x is None:
        return "—"
    a, sign = abs(x), "−" if x < 0 else ""
    return f"{sign}${a / 1e9:,.1f}B" if a >= 1e9 else f"{sign}${a / 1e6:,.0f}M" if a >= 1e6 else f"{sign}${a:,.0f}"


def margin_txt(pair):
    now, prev = (None if x is None else round(x, 1) + 0.0 for x in pair)       # + 0.0: no "-0.0%"
    return "—" if now is None else f"{now:.1f}%" + ("" if prev is None else f"（一年前 {prev:.1f}%）")


def ok(d):
    return bool(d) and d.get("status") in ("ok", "stale")


def period_txt(d):
    return (f"季度截至 {d['asof']}，提交日 {d['filed']}" + ("；第四季由全年減首九個月得出" if d["q4"] else "")
            + ("；資料已過期" if d["status"] == "stale" else ""))


def rev_txt(d):
    return "、".join(pct_txt(r["yoy"]) for r in d["rev"])


def earn_txt(d):
    return "、".join(swing_txt(r["val"], r["prev"]) for r in d["earn"])


def earn_label(d):
    return "每股盈利按年" if d["per_share"] else "淨利按年"


def flags_txt(d):
    return "；".join(d["flags"]) if d["flags"] else "沒有"


def card_rows(d):
    """Rows for the pick card: (label, text)."""
    if not ok(d):
        return [("基本面", (d or {}).get("note") or "暫時取不到")]
    rows = [("財報期間", period_txt(d)),
            ("營收按年", f"{rev_txt(d)}（最新季在前；最新季營收 {usd(d['rev'][0]['val'])}）"),
            (earn_label(d), f"{earn_txt(d)}（最新季在前）"),
            ("利潤率", f"毛利率 {margin_txt(d['gm'])}；經營利潤率 {margin_txt(d['om'])}")]
    if not d["financial"]:
        rows.append(("現金流與借款", f"自由現金流（近四季）{usd(d['fcf'])}；現金及短期投資 {usd(d['cash'])}；借款 {usd(d['debt'])}"))
    rows.append(("股數按年", pct_txt(d["shares_yoy"])))
    rows.append(("留意", flags_txt(d)))
    return rows


TABLE_HEAD = ["代號", "財報季度", "營收按年（近三季）", "盈利按年（近三季）", "毛利率", "經營利潤率", "自由現金流（近四季）", "股數按年", "留意"]


def table_cells(ticker, d):
    """One row of the summary table, in the order of TABLE_HEAD."""
    if not ok(d):
        return [ticker, "—", (d or {}).get("note") or "暫時取不到"] + ["—"] * 5 + ["—"]
    return [ticker, d["asof"] + ("（已過期）" if d["status"] == "stale" else ""), rev_txt(d),
            earn_txt(d) + ("" if d["per_share"] else "（淨利）"), margin_txt(d["gm"]), margin_txt(d["om"]),
            "不適用" if d["financial"] else usd(d["fcf"]), pct_txt(d["shares_yoy"]), flags_txt(d)]


def one_line(d):
    """One line for the home page and the text summary; empty when there is nothing to show."""
    if not ok(d):
        return ""
    return f"營收按年 {rev_txt(d)}｜{earn_label(d)} {earn_txt(d)}｜留意：{flags_txt(d)}（季度截至 {d['asof']}）"


# ---------- fetching ----------
_gate, _last = threading.Lock(), [0.0]


def contact():
    return os.environ.get("SEC_EMAIL", "").strip()


def _headers():
    return {"User-Agent": f"premarket-brief {contact()}", "Accept-Encoding": "gzip, deflate"}


def _json(url, tries=3):
    for i in range(tries):
        with _gate:                                              # the SEC allows 10 requests a second; stay well under
            wait = _last[0] + 0.15 - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        r = requests.get(url, headers=_headers(), timeout=40)
        if r.status_code in (429, 500, 502, 503, 504) and i + 1 < tries:
            time.sleep(2 * (i + 1))
            continue
        r.raise_for_status()
        return r.json()


def ticker_map():
    return {str(x["ticker"]).upper(): int(x["cik_str"]) for x in _json(TICKERS_URL).values()}


def _why(e):
    """A short reason for the data-status list: the HTTP status when there is one, else the kind of error."""
    code = getattr(getattr(e, "response", None), "status_code", None)
    return f"HTTP {code}" if code else type(e).__name__


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def collect(tickers, cache_path=None, financial=(), today=None):
    """Cards for the tickers. A ticker fetched earlier today comes from the cache; when the SEC cannot be reached the last
    saved card is used and a note says so. Returns ({ticker: card}, notes) — the notes go to the page's data-status list."""
    if not contact():
        return {}, ["基本面摘要：數據來源未設定聯絡電郵，今次略過。"]
    today = today or dt.date.today()
    tickers = list(dict.fromkeys(t for t in tickers if t))
    cache = _load(cache_path) if cache_path else {}
    out = {t: cache[t] for t in tickers if cache.get(t, {}).get("fetched") == today.isoformat()}
    need, notes, ciks, why = [t for t in tickers if t not in out], [], {}, {}
    if need:
        try:
            ciks = ticker_map()
        except (requests.RequestException, ValueError, KeyError) as e:
            notes.append(f"基本面：取不到證交會的公司名冊（{_why(e)}）。")

    def one(t):
        if t not in ciks:
            return t, ({"status": "none", "note": "證交會名冊內沒有這個代號"} if ciks else None)
        try:
            return t, parse(_json(FACTS_URL.format(ciks[t])), today, t in financial)
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
            if _why(e) == "HTTP 404":
                return t, {"status": "none", "note": "沒有呈交可讀取的財報數據"}
            why[t] = _why(e)
            return t, None

    if need and ciks:
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(one, need))
    else:
        got = [(t, None) for t in need]
    old = []
    for t, d in got:
        if d is None and ok(cache.get(t)):
            d = dict(cache[t])
            old.append(f"{t}（{d.get('fetched', '')}）")
        elif d is None:
            d = {"status": "error", "note": "暫時取不到"}
        else:
            d["fetched"] = today.isoformat()
        out[t] = d
    if old:
        notes.append("基本面：今次取不到，沿用上次取得的數據：" + "、".join(old) + "。")
    missing = [t for t in tickers if out[t].get("status") == "error"]
    if missing:
        reasons = "、".join(sorted(set(why.get(t, "") for t in missing) - {""}))
        notes.append("基本面：暫時取不到 " + "、".join(missing) + (f"（{reasons}）" if reasons else "") + "。")
    if cache_path:
        keep = {t: d for t, d in cache.items() if d.get("fetched", "") >= (today - dt.timedelta(days=14)).isoformat()}
        keep.update({t: d for t, d in out.items() if ok(d) or d.get("status") == "none"})
        os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(keep, f, ensure_ascii=False, separators=(",", ":"))
    return out, notes


def main(argv):
    tickers = [a.upper() for a in argv if not a.startswith("--")] or ["AAPL", "MSFT", "NVDA"]
    cards, notes = collect(tickers)
    ciks = ticker_map() if "--why" in argv and cards else {}
    for t, d in cards.items():
        print(f"\n{t}")
        for k, v in card_rows(d):
            print(f"  {k}：{v}")
        if t in ciks:
            for line in why(_json(FACTS_URL.format(ciks[t])), dt.date.today()):
                print("    " + line)
    for n in notes:
        print("note:", n)


if __name__ == "__main__":
    main(sys.argv[1:])
