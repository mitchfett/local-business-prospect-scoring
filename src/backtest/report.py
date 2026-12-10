"""Aggregates only: does the fit score separate restaurants that moved to Owner from nearby ones that did not?

- AUC: the chance a random customer outscored a random control (0.5 = no better than a coin), with a bootstrap
  95% interval that resamples customer-control groups, so the interval reflects how small the sample is.
- Lift by score band: a band's share of customers divided by its share of controls. Above 1 = over-represented.
- Pre-switch ordering setup, customers vs controls: which situations people actually switched from.
Matched case-control data gives lift, not a conversion rate; the report says so.

    python -m src.backtest.report [--min-chars 400]
"""
from __future__ import annotations

import argparse
import random
import sys
from collections import Counter

from .controls import CONTROLS
from .customers import load
from .history import HISTORY

BANDS = [(0, 50), (50, 55), (55, 58), (58, 61), (61, 65), (65, 101)]


def auc(pos: list[float], neg: list[float]) -> float:
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def band(x: float) -> str:
    lo, hi = next(b for b in BANDS if b[0] <= x < b[1])
    return f"{lo}-{hi - 1}" if hi <= 100 else f"{lo}+"


def report(min_chars: int = 0, boots: int = 2000) -> str:
    hist, ctrl = load(HISTORY), load(CONTROLS)
    groups = []
    for key, v in ctrl.items():
        ps = hist[key]["pre_score"]
        if not v["controls"] or (min_chars and ps.get("low_content")):
            continue
        groups.append((ps, [c["score"] for c in v["controls"]]))
    pos = [g[0]["fit_score"] for g in groups]
    neg = [c["fit_score"] for g in groups for c in g[1]]
    if not groups:
        return "no matched groups yet"
    rng = random.Random(1)
    bs = []
    for _ in range(boots):
        smp = [groups[rng.randrange(len(groups))] for _ in groups]
        bs.append(auc([g[0]["fit_score"] for g in smp], [c["fit_score"] for g in smp for c in g[1]]))
    bs.sort()
    lines = [f"Matched groups: {len(groups)} customers, {len(neg)} controls",
             f"AUC {auc(pos, neg):.2f} (95% interval {bs[int(.025 * boots)]:.2f}-{bs[int(.975 * boots)]:.2f})",
             f"Median fit: customers {sorted(pos)[len(pos) // 2]:.1f}, controls {sorted(neg)[len(neg) // 2]:.1f}",
             "", f"{'band':8}{'customers':>11}{'controls':>10}{'lift':>7}"]
    cp, cn = Counter(band(x) for x in pos), Counter(band(x) for x in neg)
    for lo, hi in BANDS:
        b = band(lo)
        sp, sn = cp[b] / len(pos), cn[b] / len(neg)
        lines.append(f"{b:8}{cp[b]:>6} {sp:4.0%}{cn[b]:>5} {sn:4.0%}{(sp / sn if sn else float('nan')):>7.2f}")
    lines += ["", f"{'ordering before':28}{'customers':>10}{'controls':>10}"]
    op = Counter(g[0].get("ordering_setup") for g in groups)
    on = Counter(c.get("ordering_setup") for g in groups for c in g[1])
    for k in sorted(set(op) | set(on), key=lambda k: -op[k]):
        lines.append(f"{str(k):28}{op[k] / len(pos):>9.0%}{on[k] / len(neg):>10.0%}")
    lines += ["", "Case-control design: lift compares shares, it is not a conversion rate."]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m src.backtest.report", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-chars", type=int, default=0, help="drop customers whose pre-Owner page was too thin")
    print(report(ap.parse_args().min_chars))
    sys.exit(0)
