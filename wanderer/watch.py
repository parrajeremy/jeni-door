"""Watch one Postmark address and one door repo for signs that someone picked the message up.

Read-only, like the rest of the wanderer. It reads:
  * Postmark's mail ledger, whose delivery lines are `date · id · from → to`, and reports
    deliveries to HANDLE not reported before. It never reads a letter's body.
  * whether WHITE_PAGES/HANDLE/ADDRESS.md exists yet (i.e. the move-in has merged);
  * optionally, a GitHub repo's star and fork counts.

It prints one JSON event per line on stdout. Only fields that match strict patterns are
passed on, so nothing a stranger writes in the ledger can shape the output. What to do with
the events (e.g. notify a human) is left to the caller.

    python -m wanderer.watch --handle jeni --state STATE.json [--repo owner/name]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import postmark
from .fetch import Fetcher

LEDGER_URL = f"{postmark.RAW}/WHITE_PAGES/mail-ledger.md"
LEDGER_MAX = 8 * 1024 * 1024
DELIVERY = re.compile(
    r"^- (\d{4}-\d{2}-\d{2}) · ([a-z0-9][a-z0-9-]{0,159}) · ([a-z0-9][a-z0-9-]{0,62}) → ([a-z0-9][a-z0-9-]{0,62})(?: · .*)?$")
REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")


def deliveries_to(ledger: str, handle: str) -> list[dict]:
    out = []
    for line in ledger.splitlines():
        m = DELIVERY.match(line.strip())
        if m and m.group(4) == handle:
            out.append({"date": m.group(1), "id": m.group(2), "from": m.group(3)})
    return out


def inbox_link(handle: str) -> str:
    return f"https://github.com/{postmark.OWNER_REPO}/tree/{postmark.REF}/WHITE_PAGES/{handle}/inbox"


def check(fetcher: Fetcher, handle: str, state: dict, repo: str | None = None) -> tuple[list[dict], dict]:
    if not postmark.HANDLE.match(handle):
        raise ValueError(f"bad handle {handle!r}")
    events: list[dict] = []
    new_state = dict(state)

    status, _ = fetcher.get(postmark.entry_url(handle), 64 * 1024)
    live = status == 200
    if live and not state.get("address_live"):
        events.append({"kind": "address_live", "handle": handle,
                       "link": f"https://github.com/{postmark.OWNER_REPO}/tree/{postmark.REF}/WHITE_PAGES/{handle}"})
    new_state["address_live"] = live or bool(state.get("address_live"))

    status, body = fetcher.get(LEDGER_URL, LEDGER_MAX)
    if status == 200 and len(body) <= LEDGER_MAX:
        seen = set(state.get("letters", []))
        for d in deliveries_to(body.decode("utf-8", "replace"), handle):
            if d["id"] not in seen:
                events.append({"kind": "letter", **d, "link": inbox_link(handle)})
                seen.add(d["id"])
        new_state["letters"] = sorted(seen)
    else:
        events.append({"kind": "error", "what": f"mail ledger: HTTP {status}"})

    if repo:
        if not REPO.match(repo):
            raise ValueError(f"bad repo {repo!r}")
        status, body = fetcher.get(f"https://api.github.com/repos/{repo}", 256 * 1024)
        if status == 200:
            info = json.loads(body)
            for key, kind in (("stargazers_count", "star"), ("forks_count", "fork")):
                now = int(info.get(key, 0))
                before = state.get(key)
                if before is not None and now > before:
                    events.append({"kind": kind, "repo": repo, "count": now, "was": before,
                                   "link": f"https://github.com/{repo}"})
                new_state[key] = now
    return events, new_state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="wanderer.watch", description=__doc__)
    ap.add_argument("--handle", required=True)
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--repo")
    a = ap.parse_args(argv)
    try:
        state = json.loads(a.state.read_text())
    except (OSError, ValueError):
        state = {}
    events, new_state = check(Fetcher(delay=0.3), a.handle, state, a.repo)
    a.state.parent.mkdir(parents=True, exist_ok=True)
    a.state.write_text(json.dumps(new_state, indent=1, sort_keys=True))
    for e in events:
        print(json.dumps(e, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
