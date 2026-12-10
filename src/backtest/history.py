"""For each verified Owner customer: when it moved to Owner, and its fit score on the last capture before that.

A pre-Owner capture is scored only when it is at most MAX_GAP_DAYS before the first Owner capture, so the score
describes the restaurant around the time it bought. Resumable: customers already in history.json are skipped.

    python -m src.backtest.history
"""
from __future__ import annotations

import sys

from .customers import CUSTOMERS, OUT, load, save
from .wayback import Archive, days, score_past

HISTORY = OUT / "history.json"
MAX_GAP_DAYS = 365


def run() -> dict:
    cust, hist = load(CUSTOMERS), load(HISTORY)
    todo = [(k, c) for k, c in cust.items() if c.get("domain") and k not in hist]
    arc = Archive()
    for n, (k, c) in enumerate(todo, 1):
        d = c["domain"]
        try:
            h = arc.switch(d)
            if h.get("last_pre_owner"):
                h["gap_days"] = days(h["last_pre_owner"], h["first_owner"])
                if h["gap_days"] <= MAX_GAP_DAYS:
                    h["pre_score"] = score_past(d, h["last_pre_owner"], h["first_owner"])
                else:
                    h["note"] = f"last pre-Owner capture {h['gap_days']} days before the switch"
        except Exception as e:                       # the archive is flaky; record and move on, re-run retries
            print(f"  {d}: {type(e).__name__} {str(e)[:120]}")
            continue
        hist[k] = {"domain": d, **h}
        ps = h.get("pre_score") or {}
        print(f'{n:4}/{len(todo)} {d:34} pre={h.get("last_pre_owner", "-"):9} owner={h.get("first_owner", "-"):9} '
              f'fit={ps.get("fit_score", "-")} {ps.get("ordering_setup", "")} {h.get("note", "")}', flush=True)
        if n % 10 == 0:
            save(HISTORY, hist)
    save(HISTORY, hist)
    return hist


if __name__ == "__main__":
    run()
    sys.exit(0)
