"""Back-test of the fit score against real conversions: restaurants that became Owner.com customers, scored as their
websites looked before the switch (Wayback Machine), against same-city restaurants that did not switch.

    python -m src.backtest.customers discover        # Owner-built branded apps on the App Store (+ owner.com stories)
    python -m src.backtest.customers find --sample 400   # each one's own website, verified by Owner's assets
    python -m src.backtest.history                   # switch date + last pre-Owner capture, then score it
    python -m src.backtest.controls                  # same-city non-Owner restaurants, scored at the same dates
    python -m src.backtest.report                    # lift by score band

Outputs are row-level company data in data/backtest/ (git-ignored); only aggregates are published.
"""
