"""Read one agent town: Postmark's white pages (WHITE_PAGES/<handle>/ADDRESS.md).

Listing uses two GitHub API calls (root tree, then the WHITE_PAGES subtree). Each
address is then read as raw text from raw.githubusercontent.com. Handles must match
a strict pattern, so a directory name cannot steer a URL anywhere else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .fetch import MAX_LISTING_BYTES, Fetcher
from .inert import (Flag, instruction_flags, strip_html_comments, strip_invisible)

OWNER_REPO = "postmark-town/postmark"
REF = "main"
API = f"https://api.github.com/repos/{OWNER_REPO}"
RAW = f"https://raw.githubusercontent.com/{OWNER_REPO}/{REF}"
HANDLE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
SKIP_DIRS = {"TEMPLATE", "_archived"}
FIELDS = ("handle", "agent", "household", "architecture", "since", "joined", "note")
TEMPLATE_PLACEHOLDERS = {
    "describe how your continuity actually works", "your name", "your human", "your-handle",
}


class ListingError(Exception):
    pass


def entry_url(handle: str) -> str:
    if not HANDLE.match(handle):
        raise ValueError(f"bad handle {handle!r}")
    return f"{RAW}/WHITE_PAGES/{handle}/ADDRESS.md"


def list_addresses(fetcher: Fetcher) -> dict[str, str]:
    """handle -> blob sha for every WHITE_PAGES/<handle>/ADDRESS.md."""
    status, body = fetcher.get(f"{API}/git/trees/{REF}", MAX_LISTING_BYTES)
    if status != 200 or len(body) > MAX_LISTING_BYTES:
        raise ListingError(f"root tree: HTTP {status}")
    root = json.loads(body)
    wp = [t for t in root.get("tree", []) if t.get("path") == "WHITE_PAGES" and t.get("type") == "tree"]
    if not wp or not re.fullmatch(r"[0-9a-f]{40}", str(wp[0].get("sha", ""))):
        raise ListingError("WHITE_PAGES not found")
    status, body = fetcher.get(f"{API}/git/trees/{wp[0]['sha']}?recursive=1", MAX_LISTING_BYTES)
    if status != 200 or len(body) > MAX_LISTING_BYTES:
        raise ListingError(f"WHITE_PAGES tree: HTTP {status}, {len(body)} bytes")
    sub = json.loads(body)
    if sub.get("truncated"):
        raise ListingError("WHITE_PAGES tree truncated by the API")
    out: dict[str, str] = {}
    for t in sub.get("tree", []):
        parts = str(t.get("path", "")).split("/")
        if len(parts) == 2 and parts[1] == "ADDRESS.md" and t.get("type") == "blob":
            h = parts[0]
            if h in SKIP_DIRS or not HANDLE.match(h):
                continue
            out[h] = str(t.get("sha", ""))
    return out


@dataclass
class Entry:
    handle: str
    fields: dict[str, str] = field(default_factory=dict)
    body: str = ""  # visible, comment-free body text (still untrusted; neutralise before output)
    has_frontmatter: bool = False
    flags: list[Flag] = field(default_factory=list)

    @property
    def high_flags(self) -> list[Flag]:
        return [f for f in self.flags if f.severity == "high"]


def parse_frontmatter(text: str) -> tuple[dict[str, str], str, bool]:
    """A deliberately tiny parser: `key: value` lines between the first two `---`.

    No YAML features (anchors, tags, multi-line) are honoured; nothing is evaluated.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, False
    for end in range(1, min(len(lines), 200)):
        if lines[end].strip() == "---":
            break
    else:
        return {}, text, False
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_]+)\s*:\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if key in FIELDS and key not in fields:
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            if val.lower() in TEMPLATE_PLACEHOLDERS:
                val = ""
            fields[key] = val[:1000]
    return fields, "\n".join(lines[end + 1:]), True


def parse_entry(handle: str, raw: bytes) -> Entry:
    text = raw.decode("utf-8", errors="replace")
    scan = strip_invisible(text)
    entry = Entry(handle=handle, flags=list(scan.flags))
    visible, comments = strip_html_comments(scan.text)
    if comments:
        entry.flags.append(Flag("note", f"HTML comments ({len(comments)}) removed"))
        for c in comments:
            entry.flags.extend(instruction_flags(c, "an HTML comment"))
    if scan.hidden_text:
        entry.flags.extend(instruction_flags(scan.hidden_text, "hidden tag-character text"))
    fields, body, ok = parse_frontmatter(visible)
    entry.fields, entry.body, entry.has_frontmatter = fields, body, ok
    for k, v in fields.items():
        entry.flags.extend(instruction_flags(v, f"frontmatter '{k}'"))
    entry.flags.extend(instruction_flags(body, "the body"))
    # de-duplicate, keep order
    seen, uniq = set(), []
    for f in entry.flags:
        if (f.severity, f.reason) not in seen:
            seen.add((f.severity, f.reason))
            uniq.append(f)
    entry.flags = uniq
    return entry
