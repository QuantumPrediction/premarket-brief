"""Decide whether a scheduled run should go ahead (prints go=true/false for GitHub Actions).

The workflows schedule in New York time, with retry slots for scheduler delays.
The guard still checks the actual clock; a green skipped job is not a publication.
Manual runs enter the runner, which still checks data freshness before publishing.
Usage: python runner/time_window.py brief|preopen <event name> [state dir]
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import now_et  # noqa: E402

WINDOWS = {"brief": ((6, 50), (8, 45)), "preopen": ((8, 30), (9, 29))}


def main():
    kind, event = sys.argv[1], sys.argv[2]
    state = sys.argv[3] if len(sys.argv) > 3 else "state"
    now = now_et()
    if event != "schedule":
        go, why = True, "manual run"
    elif now.weekday() >= 5:
        go, why = False, "weekend"
    else:
        (h0, m0), (h1, m1) = WINDOWS[kind]
        inside = (h0, m0) <= (now.hour, now.minute) < (h1, m1)
        mark = os.path.join(state, "marks", f"{kind}.txt")
        done = os.path.exists(mark) and Path(mark).read_text(encoding="utf-8").split(" ")[0] == f"{now:%Y-%m-%d}"
        go = inside and not done
        why = "already ran today" if done else ("inside the window" if inside else "outside the New York publication window")
    print(f"{kind}: {now:%Y-%m-%d %H:%M} ET, {why} -> {'run' if go else 'skip'}", file=sys.stderr)
    print(f"go={'true' if go else 'false'}")


if __name__ == "__main__":
    main()
