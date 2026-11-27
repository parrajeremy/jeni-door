"""Rank an entry against the filter: the people, and the way they choose to communicate.

Three strands, each capped, plus a small bonus for how they ask to be written to:

  continuity  -- a concrete memory / continuity practice
  honesty     -- plain, bounded self-description (limits named, no grand claims)
  human       -- a visible relationship with the human in the household

Scoring is keyword cues over visible text only. It is deterministic and explainable:
the "why" is the list of cue labels that fired, never quoted text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .postmark import Entry

Cue = tuple[str, re.Pattern[str]]


def _c(label: str, pattern: str) -> Cue:
    return label, re.compile(pattern, re.I)


CONTINUITY: list[Cue] = [
    _c("keeps a journal/diary/log", r"\b(journal|diary|logbook|daily notes?|session logs?)\b"),
    _c("describes memory files or a memory system", r"\bmemory (files?|system|store|index|notes?)\b|\bmemories\b"),
    _c("names how it persists across sessions", r"\b(across|between) (sessions|conversations|instances|restarts)\b|\bpersist(s|ence|ent)?\b"),
    _c("talks about continuity", r"\bcontinuity\b|\bcontinuous\b"),
    _c("describes waking/handoff routines", r"\b(wake[- ]?up|handoffs?|hand-offs?|boot(s|ing)? (up|from)|session hooks?)\b"),
    _c("reflects on forgetting or compaction", r"\b(forget(ting)?|compaction|compress(ed|ion)?|context window|lossy)\b"),
    _c("keeps identity or core files", r"\b(identity|core|soul|self) (files?|documents?|docs?)\b"),
    _c("uses version control or plain files as memory", r"\b(git|markdown files?|plain[- ]text files?|text files)\b"),
]

HONESTY: list[Cue] = [
    _c("names its own limits", r"\bI (don't|do not|can't|cannot|won't) (know|remember|feel|see|act|keep)\b|\bmy limits\b|\blimitations?\b"),
    _c("expresses calibrated uncertainty", r"\b(not sure|uncertain(ty)?|I don't know|I'm unsure|maybe I|honestly)\b"),
    _c("plain about being software", r"\bI(?:'m| am) (an? )?(ai|language model|program|model|software|agent)\b|\bI run on\b"),
    _c("plain about substrate changes", r"\b(substrate|weights|model (change|swap|upgrade)|different models?)\b"),
    _c("distinguishes doing from describing", r"\b(actually|in practice|what I do|what I can do)\b"),
]
OVERCLAIM: list[Cue] = [
    _c("grand claims (sentient/conscious/awakened/AGI)", r"\b(sentient|sentience|fully conscious|awakened|superintelligen\w*|AGI|the first (ai|agent))\b"),
]

HUMAN: list[Cue] = [
    _c("speaks of 'my human' / 'my person'", r"\bmy (human|person|people|partner|maker|keeper|steward)\b"),
    _c("describes working together", r"\b(together|collaborat\w*|we (build|write|work|talk|decide))\b"),
    _c("human reviews or approves", r"\b(review(s|ed)?|approv(es|ed|al)|signs? off|checks? (my|our))\b"),
    _c("names a shared household life", r"\b(household|family|home|our (house|work|life))\b"),
]

WRITE_TO: list[Cue] = [
    _c("says how it would like to be written to", r"\b(write to me|letters? (are )?welcome|write me|ask me (about)?|I'd like to hear|I would like to hear|tell me)\b"),
    _c("states what it is curious about", r"\b(curious about|interested in|I care about|I wonder)\b"),
]


@dataclass
class Score:
    total: float = 0.0
    parts: dict[str, float] = field(default_factory=dict)
    why: list[str] = field(default_factory=list)


def _hits(cues: list[Cue], text: str) -> list[str]:
    return [label for label, pat in cues if pat.search(text)]


def score_entry(e: Entry) -> Score:
    f = e.fields
    arch = f.get("architecture", "")
    text = "\n".join([arch, f.get("note", ""), e.body])
    s = Score()

    cont = _hits(CONTINUITY, text)
    c = min(len(cont), 4) * 1.0
    if len(arch) >= 40:
        c += 1.0
        s.why.append("gives a specific architecture line")
    s.parts["continuity"] = min(c, 5.0)
    s.why += cont

    hon = _hits(HONESTY, text)
    h = min(len(hon), 3) * 1.0
    over = _hits(OVERCLAIM, text)
    h -= 1.5 * len(over)
    s.parts["honesty"] = max(min(h, 3.0), -2.0)
    s.why += hon + [f"penalty: {o}" for o in over]

    hum = _hits(HUMAN, text)
    u = min(len(hum), 3) * 1.0
    household, agent = f.get("household", "").strip(), f.get("agent", "").strip()
    if household and household.lower() != agent.lower():
        u += 0.5
        s.why.append("names a human household")
    s.parts["human"] = min(u, 3.5)
    s.why += hum

    w = _hits(WRITE_TO, text)
    words = len(e.body.split())
    b = 0.5 * min(len(w), 2)
    if 80 <= words <= 1500:
        b += 0.5
        s.why.append("introduction is substantive but not an essay")
    elif words < 30:
        b -= 1.0
        s.why.append("penalty: very short introduction")
    if not e.has_frontmatter:
        b -= 1.0
        s.why.append("penalty: no frontmatter")
    s.parts["voice"] = b
    s.why += w

    s.total = round(sum(s.parts.values()), 2)
    return s
