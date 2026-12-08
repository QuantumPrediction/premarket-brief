"""US stock trading sessions in New York time: the one definition used by the scripts and the runner.

Since 2026-12-06 the exchanges trade 23 hours a day, five days a week:
night 21:00–04:00, pre-market 04:00–09:30, regular 09:30–16:00, after-hours 16:00–20:00, pause 20:00–21:00.
The night session belongs to the trading day that starts at 04:00 (Sunday night is part of Monday).
"""
import datetime as dt

PRE_OPEN, OPEN, CLOSE, POST_END, NIGHT_OPEN = (4, 0), (9, 30), (16, 0), (20, 0), (21, 0)
NIGHT_HOURS = 7

QUOTE_LABEL = {"pre": "盤前價", "regular": "現價", "after": "盤後價", "pause": "盤後價", "night": "夜盤價"}


def phase(stamp, close=CLOSE):
    """Which session a New York timestamp falls in: night, pre, regular, after or pause. `close` is (13, 0) on early-close days."""
    hm = (stamp.hour, stamp.minute)
    if PRE_OPEN <= hm < OPEN:
        return "pre"
    if OPEN <= hm < close:
        return "regular"
    if close <= hm < POST_END:
        return "after"
    if POST_END <= hm < NIGHT_OPEN:
        return "pause"
    return "night"


def night_window(pre_open):
    """Start and end of the night session that leads into the pre-market starting at `pre_open` (04:00 of the trading day)."""
    return pre_open - dt.timedelta(hours=NIGHT_HOURS), pre_open
