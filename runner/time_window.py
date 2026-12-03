"""Decide whether a scheduled run should go ahead (prints go=true/false for GitHub Actions).

The workflows schedule in Hong Kong time, with retry slots for scheduler delays.
The guard still checks the actual clock; a green skipped job is not a publication.
Manual runs enter the runner, which still checks data freshness before publishing.
Usage: python runner/time_window.py brief|preopen <event name> [state dir]
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HK, now_et  # noqa: E402

from publication import hk_session, is_session

WINDOWS = {"brief": ((9, 30), (11, 0)), "preopen": ((20, 30), (21, 20))}


def main():
    kind, event = sys.argv[1], sys.argv[2]
    state = sys.argv[3] if len(sys.argv) > 3 else "state"
    now = now_et()
    local = now.astimezone(HK)
    target = hk_session(now)
    premarket = now.date() == target and (4, 0) <= (now.hour, now.minute) < (9, 30)
    if event == "push":
        mark = Path(state) / "marks" / "preopen.txt"
        already_done = mark.exists() and mark.read_text(encoding="utf-8").split(" ")[0] == target.isoformat()
        go = kind == "preopen" and target.isoformat() == "2026-12-03" and premarket and not already_done
        why = "dated one-time recovery" if go else "dated recovery expired or already generated"
    elif event != "schedule":
        go, why = True, "manual run"
    elif not is_session(target):
        go, why = False, "not a US trading session"
    elif kind == "preopen" and not premarket:
        go, why = False, "not in the US pre-market session"
    else:
        (h0, m0), (h1, m1) = WINDOWS[kind]
        inside = (h0, m0) <= (local.hour, local.minute) < (h1, m1)
        mark = os.path.join(state, "marks", f"{kind}.txt")
        done = os.path.exists(mark) and Path(mark).read_text(encoding="utf-8").split(" ")[0] == target.isoformat()
        go = inside and not done
        why = "already ran today" if done else ("inside the window" if inside else "outside the Hong Kong publication window")
    print(f"{kind}: {local:%Y-%m-%d %H:%M} HKT ({now:%H:%M} ET), {why} -> {'run' if go else 'skip'}", file=sys.stderr)
    print(f"go={'true' if go else 'false'}")


if __name__ == "__main__":
    main()
