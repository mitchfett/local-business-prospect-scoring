"""Facts: what a collector observed, where, and when. The brief writer may only use these.

Every fact carries a source (a URL, or a named dataset) so each line of a brief can be traced back. Facts that
come from web pages or search snippets are marked untrusted: they are shown to the writer as data, never as
instructions.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date


@dataclass
class Fact:
    label: str
    value: str
    source: str                       # URL or dataset name
    kind: str = "observed"            # observed | not_found | unknown | search
    untrusted: bool = False           # text copied from a web page or search result
    volatile: bool = False            # changes run to run (speed scores): left out of the fingerprint
    id: str = ""


@dataclass
class FactSet:
    subject: dict                     # name, domain, city...: who the brief is about
    facts: list[Fact] = field(default_factory=list)
    as_of: str = field(default_factory=lambda: date.today().isoformat())

    def add(self, label: str, value, source: str, **kw) -> Fact | None:
        value = clean(value)
        if not value:
            return None
        f = Fact(label, value, source, **kw)
        f.id = f"f{len(self.facts) + 1}"
        self.facts.append(f)
        return f

    def by_id(self) -> dict[str, Fact]:
        return {f.id: f for f in self.facts}

    def fingerprint(self) -> str:
        """Stable hash of what was observed. Same facts -> same brief, so it isn't rewritten for nothing."""
        rows = sorted((f.label, f.value, f.kind) for f in self.facts if not f.volatile)
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]

    def for_prompt(self) -> list[dict]:
        return [{"id": f.id, "label": f.label, "value": f.value, "source": f.source, "kind": f.kind,
                 **({"untrusted_web_text": True} if f.untrusted else {})} for f in self.facts]


def clean(value, limit: int = 400) -> str:
    if value is None:
        return ""
    s = re.sub(r"\s+", " ", str(value)).strip()
    return s if len(s) <= limit else s[:limit - 1] + "…"


def mentions(text: str, name: str) -> bool:
    """Does this text talk about this business? A long distinctive first word is enough ('Superbaba'); short or
    common words must appear as the name's phrase ('no bad days'), so 'no' or 'bad' alone never count."""
    from ..gtm.domains import ascii_words, distinctive
    core = distinctive(name)
    if not core:
        return False
    flat = " ".join(ascii_words(text))
    if len(core[0]) >= 5 or (len(core) == 1 and len(core[0]) >= 4):
        return re.search(rf"\b{re.escape(core[0])}\b", flat) is not None
    if len(core) == 1:
        return False
    return re.search(r"\b" + r"\s+".join(map(re.escape, core[:3])) + r"\b", flat) is not None
