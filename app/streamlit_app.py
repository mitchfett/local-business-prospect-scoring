"""Restaurant account research: paste a restaurant's website, get evidence-checked signals, an opportunity score
and (with an Anthropic API key) a rep brief and first-touch email.

Run locally:  streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.live.analyze import analyze  # noqa: E402
from src.live.score import live_score  # noqa: E402

REPO = "https://github.com/mitchfett/local-business-prospect-scoring"
SESSION_LIMIT = 5          # lookups per visitor session
HARD_LIMIT_S = 45         # wall-clock cap on reading a site, whatever stalls
DAILY_BRIEF_LIMIT = 60     # Claude briefs per day across all visitors (protects the API budget)
# Uncle Fatih's (the Project 1 deep-dive) doesn't answer requests from Streamlit Cloud, so it isn't an example here.
EXAMPLES = {"Me-n-Ed's Pizza": "https://meneds.ca/", "Pizza Garden": "https://www.pizzagarden.ca",
            "Ong Ba": "https://ongba.ca"}
# Owner products a rep can choose to look for -> the signals that show the gap, and the name Claude sees.
FEATURES = {
    "Online ordering": (["ordering_setup", "ordering_platform", "delivery_marketplace_links"], "direct online ordering"),
    "Loyalty": (["loyalty_program"], "loyalty program"),
    "Mobile app": (["branded_app"], "branded mobile app"),
    "Email marketing": (["email_signup"], "automated email marketing"),
    "Search (SEO)": (["menu_format", "structured_data", "meta_description"], "website built for Google search"),
}
CONTEXT_SIGNALS = ["owner_customer", "location_count", "franchising", "gift_cards", "catering"]   # always shown
STATUS_BADGE = {"found": ":green-background[found]", "not_found": ":orange-background[not found]",
                "unknown": ":gray-background[unknown]"}

st.set_page_config(page_title="Restaurant Account Research", page_icon="🍕", layout="centered")


def api_key() -> str | None:
    def find(d):   # tolerate a [section] header or different capitalisation in the Secrets box
        for name, v in d.items():
            if hasattr(v, "items"):
                hit = find(v)
                if hit:
                    return hit
            elif "anthropic" in str(name).lower() and str(v).strip().startswith("sk-"):
                return str(v).strip()
        return None
    try:
        k = find(st.secrets)
    except Exception:
        k = None
    k = k or os.environ.get("ANTHROPIC_API_KEY")
    if k:
        os.environ["ANTHROPIC_API_KEY"] = k
    return k


@st.cache_resource
def daily_counter() -> dict:
    return {"day": date.today().isoformat(), "briefs": 0}


def brief_allowed() -> bool:
    c = daily_counter()
    if c["day"] != date.today().isoformat():
        c.update(day=date.today().isoformat(), briefs=0)
    return c["briefs"] < DAILY_BRIEF_LIMIT


def load_eval() -> tuple[dict | None, dict | None]:
    out = []
    for name in ("eval_live_signals.json", "eval_live_briefs.json"):
        p = ROOT / "data" / "processed" / name
        out.append(json.loads(p.read_text(encoding="utf-8")) if p.exists() else None)
    return out[0], out[1]


# ---------------------------------------------------------------------------------------------------------------
st.title("Restaurant account research")
st.write("Paste a restaurant's website. In under a minute you get what it uses to sell online, where the gaps "
         "are for an all-in-one platform like **Owner.com**, and a brief a sales rep can act on. Every finding "
         "links to the page it came from.")

st.session_state.setdefault("runs", 0)
cols = st.columns(len(EXAMPLES))
for col, (name, u) in zip(cols, EXAMPLES.items()):
    if col.button(name, use_container_width=True):
        st.session_state["url"] = u
url = st.text_input("Restaurant website", key="url", placeholder="https://www.example-restaurant.com")
st.caption("Owner products to look for")
fcols = st.columns(len(FEATURES))
chosen = [name for col, name in zip(fcols, FEATURES) if col.checkbox(name, value=True, key=f"f_{name}")]
c1, c2 = st.columns([1, 1])
with_speed = c1.checkbox("Include mobile speed test (+30 s)", value=False)
has_key = bool(api_key())
with_brief = c2.checkbox("Write rep brief and email (Claude)", value=has_key, disabled=not has_key,
                         help=None if has_key else "Needs an Anthropic API key in the app's secrets.")
if not chosen:
    st.warning("Pick at least one product to look for.")
go = st.button("Research this restaurant", type="primary", disabled=not url or not chosen)
focus = None if len(chosen) == len(FEATURES) else [FEATURES[n][1] for n in chosen]

if go:
    if st.session_state["runs"] >= SESSION_LIMIT:
        st.warning(f"This demo allows {SESSION_LIMIT} lookups per visit. Refresh later, or run it locally from the repo.")
        st.stop()
    st.session_state["runs"] += 1
    t0 = time.monotonic()
    with st.status("Researching...", expanded=True) as status:
        st.write("Reading the site (robots.txt respected, up to 7 pages)...")
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            rep, pages = pool.submit(analyze, url, with_speed).result(timeout=HARD_LIMIT_S + (35 if with_speed else 0))
        except FutureTimeout:
            status.update(label="Couldn't read this site", state="error")
            st.error("The site didn't respond to us in time. Some sites are slow or don't answer requests from "
                     "cloud servers; try again, or try another restaurant.")
            st.stop()
        finally:
            pool.shutdown(wait=False)
        if rep.status != "ok":
            status.update(label="Couldn't read this site", state="error")
            msg = {"robots_disallowed": "The site's robots.txt asks automated tools not to read it, so we didn't.",
                   "skipped_social_or_marketplace": "That's a social or delivery-app page. Paste the restaurant's own website."}
            if "Timeout" in rep.status:
                msg[rep.status] = ("The site didn't respond to us in time. Some sites are slow or don't answer "
                                   "requests from cloud servers; try again, or try another restaurant.")
            st.error(msg.get(rep.status,f"The site didn't load for us ({rep.status}). Some sites block automated "
                                         "requests; we don't work around that."))
            st.stop()
        brief = None
        if with_brief and has_key:
            if brief_allowed():
                st.write("Writing the brief with Claude and checking every quote against the pages...")
                from src.live.brief import make_brief
                try:
                    brief = make_brief(rep, pages, focus=focus)
                    daily_counter()["briefs"] += 1
                except Exception as e:
                    brief = {"error": f"Claude call failed: {type(e).__name__}"}
            else:
                st.write("Daily brief limit reached for this demo; showing signals only.")
        sc = live_score(rep, brief if brief and "error" not in brief else None)
        status.update(label=f"Done in {time.monotonic() - t0:.0f} s, {len(rep.pages)} pages read",
                      state="complete", expanded=False)

    st.header(rep.site_name or rep.final_url)
    st.caption(rep.final_url)
    if rep.signals["owner_customer"].value == "yes":
        st.info("This restaurant already uses Owner.")

    m1, m2, m3 = st.columns(3)
    m1.metric("Opportunity score", f"{sc['total']:.0f} / 100")
    m2.metric("Tier", sc["tier"].title())
    m3.metric("Evidence confidence", sc["confidence"].title())
    if sc["gate"] == "fail":
        st.warning(f"Outside Owner's target profile: {sc['gate_reason'].replace('_', ' ')}")
    with st.expander("Why this score"):
        st.write("Same model as the [Project 1 ranking](%s/blob/main/reports/01_prospect_ranking.md), weights "
                 "fixed before any scoring. Unknown inputs score neutral and lower confidence instead." % REPO)
        if focus:
            st.write("The score always uses every signal, so it stays comparable across lookups; the products "
                     "you picked change what's listed below and what the brief leads with.")
        for k, v in sc["categories"].items():
            st.write(f"- **{k.replace('_', ' ').title()}**: {v:.0f}")
        st.write("Reasons: " + "; ".join(sc["reasons"]))
        if sc["unknowns"]:
            st.write("Not observed: " + "; ".join(sc["unknowns"]))

    st.subheader("What the site shows")
    st.caption("**not found** means we didn't see it on the pages read. It may still exist.")
    shown = [k for n in chosen for k in FEATURES[n][0]] + CONTEXT_SIGNALS + ["pagespeed_mobile"]
    for s in (rep.signals[k] for k in shown if k in rep.signals):
        value = s.display or s.value
        value = "" if value in ("present", "not_found", "no", "yes") else f": {value}"
        with st.expander(f"{STATUS_BADGE[s.status]} {s.label}{value}"):
            if s.evidence:
                for e in s.evidence[:3]:
                    st.write(f"[{e['url']}]({e['url']})")
                    if e.get("detail"):
                        st.code(e["detail"], language=None, wrap_lines=True)
            else:
                st.write(f"Checked {len(rep.pages)} pages; nothing matched." if s.status != "unknown"
                         else "Couldn't be checked on this site.")

    if brief and "error" in brief:
        st.error(brief["error"])
    elif brief:
        b, chk = brief["brief"], brief["checks"]
        st.subheader("Rep brief")
        st.write(b["summary"])
        st.markdown(f"**Lead with:** {b['owner_angle']}")
        st.markdown(f"**Key facts** ({chk['points_verified']} of {chk['points_total']} quotes found word for word "
                    "on the pages):")
        for p in chk["points"]:
            mark = ":green[✓ quote verified]" if p["verified"] else ":red[✗ quote not found on page, treat as unverified]"
            st.markdown(f"- {p['point']}  \n  > \"{p['quote']}\"  \n  {mark}")
        st.markdown("**Discovery questions**")
        for q in b["discovery_questions"]:
            st.markdown(f"- {q}")
        st.subheader("First-touch email")
        st.text_input("Subject", b["email_subject"], key="subj")
        st.code(b["email_body"], language=None, wrap_lines=True)
        st.caption(f"Written by {brief['model']}. Review before sending.")
    elif not has_key:
        st.info("The rep brief and email need an Anthropic API key. Run locally with `ANTHROPIC_API_KEY` set.")

# ---------------------------------------------------------------------------------------------------------------
st.divider()
with st.expander("How it works and how well it does"):
    st.markdown(f"""
1. **Read the site politely.** Homepage plus up to 6 pages about ordering, menus, locations, rewards and catering.
   robots.txt is respected; nothing is stored.
2. **Fingerprint the technology.** Links and scripts are matched against known platforms (Toast, Square, Brygid,
   DoorDash and others), and every "Order" button is followed once to see where it really goes.
3. **Check retention and search basics.** Loyalty, email sign-up, app links, menu format and schema.org data.
4. **Score it** with the Project 1 model, unchanged.
5. **Write the brief** with Claude. Each fact must quote the page; the quote is then checked word for word in code.

Code and method: [{REPO.split('/')[-1]}]({REPO}).""")
    sig_eval, brief_eval = load_eval()
    if sig_eval:
        a = sig_eval["agreement_with_project1_labels"]
        st.markdown("**Signal accuracy** against 100+ restaurants reviewed in Project 1:")
        for k, lab in (("ordering", "Ordering setup"), ("platform", "Ordering platform"),
                       ("marketplace", "Delivery-app links"), ("loyalty", "Loyalty"), ("email", "Email sign-up")):
            if a[k]["rate"] is not None:
                st.write(f"- {lab}: {a[k]['agree']}/{a[k]['compared']} ({a[k]['rate']:.0%})")
        st.caption(sig_eval["caveat"])
    if brief_eval:
        st.markdown(f"**Brief grounding:** {brief_eval['key_points_with_verified_quote']} key facts had their quote "
                    f"found word for word; absence stated as fact in {brief_eval['absence_stated_as_fact']} of "
                    f"{brief_eval['briefs']} briefs.")
        rv = brief_eval.get("review_by_claude")
        if rv:
            st.caption(f"On a read-through (by Claude, not a human), {rv['verified_points_that_say_more_than_their_quote']} "
                       "verified facts said more than their quote, so check the quote shown under each fact.")
