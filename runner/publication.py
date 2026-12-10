"""Fail-closed checks for production editions; no outbound data requests."""
import datetime as dt
import functools
import json
import math
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from sessions import OPEN, PRE_OPEN


def prior_session(session, is_session):
    prior = session - dt.timedelta(days=1)
    while not is_session(prior):
        prior -= dt.timedelta(days=1)
    return prior


def wait_for_close(latest_bar, prior, attempts=10, pause=150, sleep=time.sleep):
    """Poll until the data source shows the prior session's daily close; fail closed if it never does.

    `latest_bar()` returns the date of the newest daily bar, or None when the source could not be read.
    """
    last = None
    for n in range(attempts):
        last = latest_bar()
        if last is not None and last >= prior:
            return last
        if n + 1 < attempts:
            print(f"Daily data ends at {last}; waiting for the {prior} close ({n + 1}/{attempts})", flush=True)
            sleep(pause)
    raise RuntimeError(f"Daily data still ends at {last}; the {prior} close never arrived")


def require_plan(plan, session, is_session):
    if not is_session(session):
        raise RuntimeError(f"{session} is not a trading session")
    prior = prior_session(session, is_session)
    if plan.get("brief_date") != session.isoformat() or plan.get("asof") != prior.isoformat():
        raise RuntimeError(
            f"Expected plan for {session} based on {prior}; "
            f"received {plan.get('brief_date')} based on {plan.get('asof')}"
        )


def session_quote(close, symbol, now, max_age_minutes=30):
    """Use only completed five-minute bars in the current pre-market session (04:00–09:30 ET)."""
    if symbol not in close.columns:
        return None
    start = now.replace(hour=PRE_OPEN[0], minute=PRE_OPEN[1], second=0, microsecond=0)
    end = now.replace(hour=OPEN[0], minute=OPEN[1], second=0, microsecond=0)
    if not start <= now < end:
        return None
    oldest = max(start, now - dt.timedelta(minutes=max_age_minutes))
    newest = now - dt.timedelta(minutes=5)
    series = close[symbol].dropna().sort_index()
    for stamp, value in reversed(list(series[(series.index >= oldest) & (series.index <= newest)].items())):
        price = float(value)
        if math.isfinite(price) and price > 0:
            return price, stamp
    return None


HK = ZoneInfo('Asia/Hong_Kong')


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1
    return dt.date(y, month, day)

def _nth_wd(y, m, wd, n):
    first = dt.date(y, m, 1)
    return first + dt.timedelta(days=(wd - first.weekday()) % 7 + 7 * (n - 1))

def _last_wd(y, m, wd):
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    return nxt - dt.timedelta(days=(nxt.weekday() - wd) % 7)

def _observed(d):
    return d - dt.timedelta(days=1) if d.weekday() == 5 else d + dt.timedelta(days=1) if d.weekday() == 6 else d

@functools.lru_cache
def nyse_holidays(y):
    hol = {}
    ny = dt.date(y, 1, 1)
    if ny.weekday() != 5:                                  # 元旦在星期六時不補假
        hol[_observed(ny)] = "元旦"
    hol[_nth_wd(y, 1, 0, 3)] = "馬丁路德金日"
    hol[_nth_wd(y, 2, 0, 3)] = "總統日"
    hol[_easter(y) - dt.timedelta(days=2)] = "耶穌受難日"
    hol[_last_wd(y, 5, 0)] = "陣亡將士紀念日"
    hol[_observed(dt.date(y, 6, 19))] = "六月節"
    hol[_observed(dt.date(y, 7, 4))] = "獨立日"
    hol[_nth_wd(y, 9, 0, 1)] = "勞動節"
    hol[_nth_wd(y, 11, 3, 4)] = "感恩節"
    hol[_observed(dt.date(y, 12, 25))] = "聖誕節"
    return hol

def hk_session(now):
    """The intended US trading date is the date shown in Hong Kong for both editions."""
    return now.astimezone(HK).date()


def is_session(day):
    return day.weekday() < 5 and day not in nyse_holidays(day.year)


def check_local_plan(state, now):
    path = Path(state) / "premarket_out" / "latest_plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    require_plan(plan, hk_session(now), is_session)
    # A valid plan on its own is not a published morning edition.
    run_id = plan.get("run_id")
    if not isinstance(run_id, str) or Path(run_id).name != run_id:
        raise RuntimeError("Morning edition has no valid run ID")
    summary = Path(state) / "site" / "briefs" / run_id / "summary_tc.json"
    saved = json.loads(summary.read_text(encoding="utf-8"))
    require_plan(saved, hk_session(now), is_session)


if __name__ == "__main__":
    import sys
    try:
        check_local_plan(sys.argv[1], dt.datetime.now(dt.timezone.utc))
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Morning edition is not ready: {error}", file=sys.stderr)
        sys.exit(1)
