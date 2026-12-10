"""Re-score the backtest with candidate ordering values (config/scoring_v2_candidate.yaml) and test them out of time.

No archive fetches: only the ordering_gap sub-score changes, and every stored record keeps the inputs it needs
(ordering setup, platform, delivery apps). The new fit is the stored v1 fit plus the ordering term's change:
    fit_v2 = fit_v1 + 100 * w_digital_gap * w_ordering_gap * (value_v2 - value_v1)
Everything else in the score (retention, locations, ownership, takeout) is untouched.

The candidate values were chosen from customers who switched before split_date (train). This prints v1 and v2
on train and on test; only the test numbers are evidence that v2 generalises.

    python -m src.backtest.reweight [--min-chars 3000]
"""
from __future__ import annotations

import argparse
import random
import sys

from ..common.config import load_yaml
from ..scoring import score as model
from .controls import CONTROLS
from .customers import load
from .history import HISTORY

V1 = model.CFG["digital_gap"]["ordering_gap"]
SCALE = 100 * model.CFG["weights"]["digital_gap"] * model.CFG["digital_gap"]["parts"]["ordering_gap"]
POS = model.CFG["digital_gap"]["pos_native_platforms"]


def ordering_key(rec: dict) -> str:
    """The ordering_gap row v1 used for this record (same rules as scoring.score.ordering_gap)."""
    setup = rec.get("ordering_setup") or "not_observable"
    if setup == "direct_online_ordering":
        pos = any(p in POS for p in (rec.get("ordering_platform") or "").split(";"))
        return ("pos_native" if pos else "standalone") + ("_with_marketplaces" if rec.get("delivery_apps") else "")
    return setup if setup in V1 else "unclear"


def rescore(rec: dict, values: dict) -> float:
    k = ordering_key(rec)
    return rec["fit_score"] + SCALE * (values[k] - V1[k])


def groups(min_chars: int) -> list[tuple[str, dict, list[dict]]]:
    hist, ctrl = load(HISTORY), load(CONTROLS)
    out = []
    for key, v in ctrl.items():
        ps = hist[key]["pre_score"]
        if v["controls"] and not (min_chars and ps.get("low_content")):
            out.append((hist[key]["first_owner"], ps, [c["score"] for c in v["controls"]]))
    return out


def fast_auc(pos: list[float], neg: list[float]) -> float:
    """Same as report.auc, via sorting (the bootstrap runs it thousands of times)."""
    from bisect import bisect_left, bisect_right
    neg = sorted(neg)
    return sum(bisect_left(neg, p) + 0.5 * (bisect_right(neg, p) - bisect_left(neg, p)) for p in pos) / (len(pos) * len(neg))


def evaluate(gs, values) -> tuple[float, str]:
    pos = sorted(rescore(g[1], values) for g in gs)
    neg = sorted(rescore(c, values) for g in gs for c in g[2])
    top = neg[int(.75 * len(neg))]                    # controls' 75th percentile (scores tie, so >25% sit at or above)
    share_p, share_n = sum(p >= top for p in pos) / len(pos), sum(n >= top for n in neg) / len(neg)
    a = fast_auc(pos, neg)
    return a, (f"AUC {a:.2f}   at/above controls' p75 ({top:.1f}): {share_p:.0%} of customers vs {share_n:.0%} "
               f"of controls, lift {share_p / share_n:.2f}x")


def delta(gs, v1, v2, boots: int = 2000) -> str:
    """v2 AUC minus v1 AUC, paired bootstrap over customer-control groups."""
    rng = random.Random(1)
    out = []
    for _ in range(boots):
        s = [gs[rng.randrange(len(gs))] for _ in gs]
        out.append(fast_auc([rescore(g[1], v2) for g in s], [rescore(c, v2) for g in s for c in g[2]])
                   - fast_auc([rescore(g[1], v1) for g in s], [rescore(c, v1) for g in s for c in g[2]]))
    out.sort()
    return f"v2 - v1 AUC 95% interval {out[int(.025 * boots)]:+.3f} to {out[int(.975 * boots)]:+.3f}, " \
           f"v2 better in {sum(d > 0 for d in out) / boots:.0%} of resamples"


def main(min_chars: int) -> str:
    cand = load_yaml("scoring_v2_candidate")
    v2, split = cand["ordering_gap"], cand["split_date"]
    gs = groups(min_chars)
    train = [g for g in gs if g[0] < split]
    test = [g for g in gs if g[0] >= split]
    lines = [f"Split at {split}: train {len(train)} customers / {sum(len(g[2]) for g in train)} controls, "
             f"test {len(test)} / {sum(len(g[2]) for g in test)}" + (f"  (min-chars {min_chars})" if min_chars else "")]
    for name, part in (("train", train), ("test ", test), ("all  ", gs)):
        a1, t1 = evaluate(part, V1)
        a2, t2 = evaluate(part, v2)
        lines += [f"{name} v1  {t1}", f"{name} v2  {t2}", f"       {delta(part, V1, v2)}"]
    lines.append("Lift = customers' share at or above the controls' 75th percentile / the controls' share. "
                 "Case-control lift, not a conversion rate.")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m src.backtest.reweight", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-chars", type=int, default=0, help="drop customers whose pre-Owner page was too thin")
    print(main(ap.parse_args().min_chars))
    sys.exit(0)
