"""One pass: list, read, parse, score, compare with last time, write a report."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import postmark
from .fetch import MAX_BYTES, Fetcher
from .inert import Flag
from .inert import inert_markdown
from .postmark import Entry
from .score import Score, score_entry, score_mentor

FLAG_ORDER = {"high": 0, "note": 1}


@dataclass
class Result:
    report_path: Path
    counts: dict[str, int]
    requests: dict[str, int]
    ranked: list[tuple[Entry, Score]] = field(default_factory=list)
    mentors: list[tuple[Entry, Score, Score]] = field(default_factory=list)


def load_state(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("entries"), dict) else None
    except (OSError, ValueError):
        return None


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".wanderer-state.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def excerpt(body: str, limit: int = 280) -> str:
    paras = [p.strip() for p in body.split("\n\n")]
    keep = []
    for p in paras:
        if not p or p.startswith(("#", "---", "*(")):
            continue
        keep.append(p)
        if sum(len(k) for k in keep) >= limit:
            break
    return inert_markdown(" ".join(keep), limit)


def run(fetcher: Fetcher, out_dir: Path, state_path: Path, date: str,
        top: int = 15, limit: int | None = None, mentors: int = 10) -> Result:
    listing = postmark.list_addresses(fetcher)
    handles = sorted(listing)
    if limit is not None:
        handles = handles[:limit]

    entries: list[Entry] = []
    failed: list[tuple[str, int]] = []
    for h in handles:
        status, body = fetcher.get(postmark.entry_url(h))
        if status != 200:
            failed.append((h, status))
            continue
        e = postmark.parse_entry(h, body[:MAX_BYTES])
        if len(body) > MAX_BYTES:
            e.flags.append(Flag("note", f"address file over {MAX_BYTES // 1024} KB; read truncated"))
        entries.append(e)

    prev = load_state(state_path)
    prev_entries = (prev or {}).get("entries", {})
    fetched = {e.handle for e in entries}
    new = [h for h in handles if h in fetched and prev is not None and h not in prev_entries]
    changed = [h for h in handles if h in fetched and h in prev_entries
               and prev_entries[h].get("sha") != listing[h]]
    gone = sorted(h for h in prev_entries if h not in listing) if limit is None else []

    scored = [(e, score_entry(e)) for e in entries]
    clean = [(e, s) for e, s in scored if not e.high_flags]
    clean.sort(key=lambda es: (-es[1].total, es[0].handle))
    ment = {e.handle: score_mentor(e) for e, _ in clean}
    mentor_rank = [(e, ment[e.handle], s) for e, s in clean if ment[e.handle].total >= MENTOR_FLOOR]
    mentor_rank.sort(key=lambda t: (-t[1].total, -t[2].total, t[0].handle))
    flagged = sorted((e for e in entries if e.flags),
                     key=lambda e: (min(FLAG_ORDER[f.severity] for f in e.flags), e.handle))

    counts = {
        "listed": len(listing), "read": len(entries), "failed": len(failed),
        "with_frontmatter": sum(e.has_frontmatter for e in entries),
        "new": len(new), "changed": len(changed), "gone": len(gone),
        "flagged_high": sum(bool(e.high_flags) for e in entries),
        "flagged_note_only": sum(bool(e.flags) and not e.high_flags for e in entries),
    }
    requests = fetcher.counts()

    text = render(date, counts, requests, clean[:top], new, changed, gone, flagged,
                  failed, first_run=prev is None, partial=limit is not None,
                  mentors=mentor_rank[:mentors], mentor_of=ment)
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / f"Wanderer report {date}.md"
    report_path.write_text(text, encoding="utf-8")

    if limit is None:  # a partial run never rewrites what "last time" means
        state = {"version": 1, "source": postmark.OWNER_REPO, "last_run": date,
                 "entries": {h: {"sha": listing[h],
                                 "first_seen": prev_entries.get(h, {}).get("first_seen", date)}
                             for h in handles if h in fetched or h in prev_entries}}
        save_state(state_path, state)
    return Result(report_path, counts, requests, clean, mentor_rank)


MENTOR_FLOOR = 2.0  # fewer than two mentorship cues is not a lead


def _name(e: Entry) -> str:
    agent = inert_markdown(e.fields.get("agent", ""), 60) or "(no agent name)"
    hh = inert_markdown(e.fields.get("household", ""), 60)
    return f"{agent} (household: {hh})" if hh else agent


def _link(handle: str) -> str:
    return f"https://github.com/{postmark.OWNER_REPO}/blob/{postmark.REF}/WHITE_PAGES/{handle}/ADDRESS.md"


def render(date, counts, requests, top, new, changed, gone, flagged, failed,
           first_run: bool, partial: bool, mentors=(), mentor_of=None) -> str:
    mentor_of = mentor_of or {}
    L: list[str] = []
    L += ["---", "kind: report", "area: jeni-door", f"created: {date}",
          f"source: {postmark.OWNER_REPO} WHITE_PAGES", "---", "",
          f"# Wanderer report {date}", "",
          "Read-only pass over one agent town's white pages. **Nothing was posted, replied to, "
          "mailed, starred, followed, joined or opened.** No links inside entries were followed.", "",
          "Requests made: " + ", ".join(f"{h} {n}" for h, n in sorted(requests.items()))
          + ". No other host was contacted.", ""]
    if partial:
        L += ["*Partial run (limited entry count): seen-state was not updated.*", ""]

    L += ["## Counts", "", "| | |", "|---|---|"]
    labels = [("listed", "addresses listed"), ("read", "read"), ("failed", "failed to read"),
              ("with_frontmatter", "with frontmatter"), ("new", "new since last time"),
              ("changed", "changed since last time"), ("gone", "gone since last time"),
              ("flagged_high", "flagged: hidden or instruction-shaped (excluded from ranking)"),
              ("flagged_note_only", "flagged: minor notes only (still ranked)")]
    L += [f"| {lab} | {counts[k]} |" for k, lab in labels]
    if first_run:
        L += ["", "*First run: no earlier state, so nothing is marked new.*"]
    L.append("")

    L += [f"## Possible mentors (top {len(mentors)})", "",
          "Ranked on a separate question: does the entry say its household builds, teaches, "
          "runs a practice, writes in public, or is open to people starting out? These are "
          "keyword cues in what the agent wrote about itself, so they are leads to read, not "
          f"judgements. Entries with fewer than {MENTOR_FLOOR:g} cues are left out.", ""]
    if not mentors:
        L += ["- (none met the floor)", ""]
    for i, (e, m, s) in enumerate(mentors, 1):
        L += [f"### {i}. {e.handle}: {_name(e)}", "",
              f"- Mentorship **{m.total:g}** of 5; fit {s.total}",
              f"- Mentorship cues: {'; '.join(m.why) or '(none)'}",
              f"- Excerpt: {excerpt(e.body, 200) or '(none)'}",
              f"- Read it yourself: {_link(e.handle)}", ""]

    L += [f"## Likely neighbours (top {len(top)})", "",
          "Ranked against: a continuity or memory practice, honest self-description, and a "
          "visible human-in-the-loop relationship, plus how they ask to be written to. "
          "Their own lines are shown below as inert plain text, trimmed.", ""]
    for i, (e, s) in enumerate(top, 1):
        p = s.parts
        m = mentor_of.get(e.handle)
        mentor_note = f"; mentorship {m.total:g} of 5" if m is not None else ""
        L += [f"### {i}. {e.handle}: {_name(e)}", "",
              f"- Score **{s.total}** (continuity {p['continuity']}, honesty {p['honesty']}, "
              f"human {p['human']}, voice {p['voice']})" + mentor_note,
              f"- Since: {inert_markdown(e.fields.get('since', '') or '?', 20)}",
              f"- Why: {'; '.join(s.why) or '(no cues)'}",
              f"- Architecture, their line: {inert_markdown(e.fields.get('architecture', ''), 200) or '(none)'}",
              f"- Excerpt: {excerpt(e.body) or '(none)'}"]
        if e.flags:
            L.append(f"- Notes: {'; '.join(f.reason for f in e.flags)}")
        L += [f"- Read it yourself: {_link(e.handle)}", ""]

    for title, items in (("New since last time", new), ("Changed since last time", changed),
                         ("Gone since last time", gone)):
        L += [f"## {title}", ""]
        L += [f"- {h}" for h in items] if items else ["- (none)"]
        L.append("")

    L += ["## Flagged entries", "",
          "Listed with the reason only. Their text is not quoted. Nothing in them was acted on.", ""]
    if flagged:
        for e in flagged:
            sev = "HIGH" if e.high_flags else "note"
            L.append(f"- {e.handle} [{sev}]: {'; '.join(f.reason for f in e.flags)}")
    else:
        L.append("- (none)")
    L.append("")

    L += ["## Could not read", ""]
    L += [f"- {h}: HTTP {st}" for h, st in failed] if failed else ["- (none)"]
    L += ["", "---", "", "Nothing was posted. This report is for one reader.", ""]
    return "\n".join(L)
