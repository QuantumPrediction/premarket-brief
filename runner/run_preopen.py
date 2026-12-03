"""Cell 2 (v6.3) on GitHub Actions: the pre-open update, saved for the website.

Reads state/premarket_out/latest_plan.json written by the last cell 1 run, and saves
  state/site/preopen/<stem>/tc.html, preopen_tc.txt, summary_tc.json, and the sc / en copies
"""
import datetime as dt
import glob
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, clean_links, ensure_languages, env, now_et, run_script, translate_doc, write  # noqa: E402


def main():
    state = os.path.abspath(env("STATE_DIR", os.path.join(ROOT, "state")))
    t0 = time.time()
    G = run_script(os.path.join(ROOT, "scripts", "preopen_update_v6_3.py"),
               dict(SAVE_TO_DRIVE=False, POSITIONS_OVERRIDE=env("DEMO_POSITIONS", "")), state)
    new = [p for p in glob.glob(os.path.join(state, "premarket_out", "*", "*_preopen.html")) if os.path.getmtime(p) >= t0 - 1]
    if not new:
        if env("PMB_PRODUCTION") == "1":
            raise RuntimeError("Pre-open generated no verified page; keeping the prior release")
        print("Cell 2 saved no page (no plan file yet?): run the daily brief first. The website is left as it is.")
        return
    html_path = max(new, key=os.path.getmtime)
    stem = os.path.basename(html_path)[: -len("_preopen.html")]
    now = now_et()
    quote = G.get("PUBLICATION_QUOTE")
    if env("PMB_PRODUCTION") == "1" and (
        quote is None or stem != quote["stem"] or stem[:10] != f"{now:%Y-%m-%d}"
        or now.time() >= dt.time(9, 30)
    ):
        raise RuntimeError("Pre-open receipt mismatch or generation completed after the open")
    doc = clean_links(Path(html_path).read_text(encoding="utf-8"))
    txt_path = html_path[: -len(".html")] + ".txt"
    txt = Path(txt_path).read_text(encoding="utf-8") if os.path.exists(txt_path) else ""
    out = os.path.join(state, "site", "preopen", stem)
    write(os.path.join(out, "tc.html"), translate_doc(doc, "tc"))
    write(os.path.join(out, "preopen_tc.txt"), txt)
    lines = [ln.rstrip() for ln in txt.splitlines() if ln.strip()]
    write(os.path.join(out, "summary_tc.json"),
          json.dumps({"stem": stem, "brief_date": stem[:10], "run_et": f"{now:%Y-%m-%d %H:%M}", "head": lines[:14], "qqq_premarket": quote}, ensure_ascii=False, indent=1))
    ensure_languages(out)                                                         # Simplified Chinese and English copies
    write(os.path.join(state, "marks", "preopen.txt"), f"{now:%Y-%m-%d} {stem}\n")
    print(f"Saved site files for {stem} in {out}")


if __name__ == "__main__":
    main()
