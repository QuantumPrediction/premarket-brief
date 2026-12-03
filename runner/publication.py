"""Fail-closed checks for production editions; no outbound data requests."""
import datetime as dt
import math


def require_plan(plan, session, is_session):
    if not is_session(session):
        raise RuntimeError(f"{session} is not a trading session")
    prior = session - dt.timedelta(days=1)
    while not is_session(prior):
        prior -= dt.timedelta(days=1)
    if plan.get("brief_date") != session.isoformat() or plan.get("asof") != prior.isoformat():
        raise RuntimeError(
            f"Expected plan for {session} based on {prior}; "
            f"received {plan.get('brief_date')} based on {plan.get('asof')}"
        )


def session_quote(close, symbol, now, max_age_minutes=30):
    """Use only completed five-minute bars in the current 04:00–09:30 ET session."""
    if symbol not in close.columns:
        return None
    start = now.replace(hour=4, minute=0, second=0, microsecond=0)
    end = now.replace(hour=9, minute=30, second=0, microsecond=0)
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
