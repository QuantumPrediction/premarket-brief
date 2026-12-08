"""Decide whether a scheduled run should go ahead (prints go=true/false for GitHub Actions).

Native schedules and dated dispatches must land inside the Hong Kong publication window.
A green skipped job is not a publication. Manual runs enter the runner, which still checks data freshness.
Usage: python runner/time_window.py brief|preopen <event name> [state dir]
Without a state dir only the clock is checked (no download needed); with it, an edition already published today is skipped.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HK, now_et  # noqa: E402

from publication import hk_session, is_session
from sessions import phase

WINDOWS = {"brief": ((9, 30), (11, 0)), "preopen": ((20, 30), (21, 20))}


def decide(kind, event, now, done, scheduled_date=""):
    """(go, reason) for a run of `kind` at New York time `now`; `done` says today's edition is already published."""
    if event == "workflow_dispatch" and not scheduled_date:
        return True, "manual run"
    if event not in {"schedule", "workflow_dispatch"}:
        return False, "unsupported trigger"
    local = now.astimezone(HK)
    target = hk_session(now)
    if scheduled_date and scheduled_date != target.isoformat():
        return False, "dated trigger does not match today in Hong Kong"
    if not is_session(target):
        return False, "not a US trading session"
    if kind == "preopen" and not (now.date() == target and phase(now) == "pre"):
        return False, "not in the US pre-market session"
    (h0, m0), (h1, m1) = WINDOWS[kind]
    if not (h0, m0) <= (local.hour, local.minute) < (h1, m1):
        return False, "outside the Hong Kong publication window"
    return (False, "already ran today") if done else (True, "inside the window")


def main():
    kind, event = sys.argv[1], sys.argv[2]
    now = now_et()
    done = False
    if len(sys.argv) > 3:
        mark = os.path.join(sys.argv[3], "marks", f"{kind}.txt")
        done = os.path.exists(mark) and Path(mark).read_text(encoding="utf-8").split(" ")[0] == hk_session(now).isoformat()
    go, why = decide(kind, event, now, done, os.environ.get("PMB_SCHEDULED_DATE", ""))
    print(f"{kind}: {now.astimezone(HK):%Y-%m-%d %H:%M} HKT ({now:%H:%M} ET), {why} -> {'run' if go else 'skip'}", file=sys.stderr)
    print(f"go={'true' if go else 'false'}")


if __name__ == "__main__":
    main()
