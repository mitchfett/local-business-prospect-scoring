"""Turn a live analysis into a rep-ready account brief and first-touch email, using Claude.

Grounding rules (enforced in code, not just the prompt):
  * Claude sees only the collected page text and the rule-based signals.
  * Every factual point must carry a quote from the pages. Quotes are checked word for word against the page
    text after the call; a point whose quote is not found is marked unverified and kept out of the email inputs.
  * "not_found" means "not seen on the pages checked". The brief must say "we couldn't find", never "they don't have".

Needs ANTHROPIC_API_KEY (or another credential the Anthropic SDK resolves).
"""
from __future__ import annotations

import json
import re
from typing import Literal

import anthropic
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from .analyze import Page, Report

MODEL = "claude-opus-5-5"
RELEVANT = re.compile(r"order|deliver|pick ?up|take-?out|location|franchis|reward|loyal|points|newsletter|subscribe|"
                      r"\bapp\b|download|catering|gift card|sign up|join|since|family|founded|open|menu|pizza|sushi|"
                      r"burger|noodle|cafe|restaurant", re.I)
MAX_DIGEST_CHARS = 12000


class Point(BaseModel):
    point: str = Field(description="One fact about the restaurant that matters for the sale, in plain words")
    quote: str = Field(description="Exact words copied from the page text that support the point (5-25 words)")
    page_url: str = Field(description="URL of the page the quote comes from")


class Brief(BaseModel):
    business_name: str
    cuisine: Literal["pizza", "chinese", "indian", "vietnamese", "mexican", "burger", "sushi", "korean", "thai",
                     "cafe_or_bakery", "bubble_tea_or_dessert", "other"]
    location_count: int | None = Field(description="Number of locations stated on the site, or null if not stated")
    location_quote: str | None = Field(description="Exact words from the page stating the locations, or null")
    ownership: Literal["independent", "franchise_system", "corporate_group", "unknown"]
    summary: str = Field(description="2-3 sentences: who they are and how they sell online today")
    key_points: list[Point] = Field(description="3-6 evidence-backed facts a rep should know")
    owner_angle: str = Field(description="The one Owner product gap to lead with, and why, in 1-2 sentences")
    discovery_questions: list[str] = Field(description="3-5 questions for the first call")
    email_subject: str
    email_body: str = Field(description="Under 120 words, plain text, signed '[Your name], Owner'")


SYSTEM = """You write account research for sales reps at Owner.com, which sells independent restaurants a website, \
direct online ordering, a branded mobile app, a loyalty program and automated email marketing in one system.

You get (1) rule-based signals checked on the restaurant's own website and (2) text from up to 7 of its pages.

Rules:
- Use only the evidence given. Do not use outside knowledge about this restaurant.
- Every key point needs a quote copied exactly from the page text, and the URL of that page.
- Each point may say only what its quote shows. Put any inference in the owner angle or a discovery question, \
not in the point. If a quote only says catering is offered, the point is "offers catering", not how it is ordered.
- A signal with status "not_found" means it was not seen on the pages checked. It may still exist. Write \
"we couldn't find a loyalty program on the site", never "they have no loyalty program".
- Status "unknown" means it could not be checked. Don't draw conclusions from it.
- If the restaurant already uses Owner, say so in the summary and do not write a sales email: put "Existing Owner \
customer - no outreach" in the subject and leave the body empty.
- The email is from an Owner rep to the owner or manager. Be specific to this restaurant, friendly and short. \
No invented compliments, statistics, prices or claims about Owner beyond the products listed above. One clear ask: \
a 15-minute call."""


def digest(pages: list[Page]) -> str:
    out = []
    for i, pg in enumerate(pages):
        soup = BeautifulSoup(pg.html, "html.parser")
        for t in soup(["script", "style", "noscript", "svg"]):
            t.decompose()
        lines = [ln for ln in soup.get_text("\n", strip=True).split("\n") if 3 < len(ln) < 300]
        keep = [ln for ln in lines if RELEVANT.search(ln)] if i else lines[:80]   # homepage: keep the top
        if keep:
            out.append(f"[page {i}] {pg.url}")
            out += [f"  {ln}" for ln in dict.fromkeys(keep)]
    return "\n".join(out)[:MAX_DIGEST_CHARS]


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"[^a-z0-9$'%]+", " ", s).strip()


def quote_found(quote: str | None, pages: list[Page]) -> bool:
    if not quote or len(_norm(quote)) < 8:
        return False
    q = _norm(quote)
    return any(q in _norm(BeautifulSoup(p.html, "html.parser").get_text(" ", strip=True)) for p in pages)


def signal_table(rep: Report) -> str:
    rows = [{"signal": s.label, "value": s.display or s.value, "status": s.status,
             "evidence": [e["detail"][:120] for e in s.evidence[:2]]} for s in rep.signals.values()]
    return json.dumps(rows, indent=1)


def focus_note(focus: list[str] | None) -> str:
    """The rep's chosen products, as an instruction. None or empty = all products, no note."""
    if not focus:
        return ""
    return (f"FOCUS\nThe rep is selling only: {', '.join(focus)}. Choose the owner angle from these, and mention "
            "only these products in the email. Key points and discovery questions may still cover anything that "
            "matters for the sale.\n\n")


def make_brief(rep: Report, pages: list[Page], client: anthropic.Anthropic | None = None,
               focus: list[str] | None = None) -> dict:
    """Returns {"brief": Brief dict, "checks": {...}, "usage": {...}} or {"error": ...}.

    focus: product names the rep wants to lead with (e.g. ["loyalty program", "mobile app"]); None = all.
    """
    client = client or anthropic.Anthropic()
    user = (f"Restaurant website: {rep.final_url}\nSite name: {rep.site_name}\n\n{focus_note(focus)}"
            f"RULE-BASED SIGNALS\n{signal_table(rep)}\n\nPAGE TEXT\n{digest(pages)}")
    resp = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium"},
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_format=Brief,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        return {"error": f"No brief produced (stop reason: {resp.stop_reason})"}
    b: Brief = resp.parsed_output
    return {"brief": b.model_dump(), "checks": verify_brief(b, pages), "model": resp.model,
            "usage": {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}}


def verify_brief(b: Brief, pages: list[Page]) -> dict:
    points = [{"point": p.point, "quote": p.quote, "page_url": p.page_url, "verified": quote_found(p.quote, pages)}
              for p in b.key_points]
    return {"points": points,
            "points_verified": sum(p["verified"] for p in points), "points_total": len(points),
            "location_quote_verified": quote_found(b.location_quote, pages) if b.location_quote else None}
