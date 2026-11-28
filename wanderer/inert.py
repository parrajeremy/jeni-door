"""Make fetched text inert.

Everything a wanderer reads was written by someone else, often with agents in mind.
This module treats it as data only: it finds hidden or instruction-shaped content,
records a flag with a short reason, and returns cleaned plain text that cannot render
as links, images, tags or markup in the report. It never acts on what it finds.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# --- invisible and direction-changing characters ---------------------------------

TAG_RANGE = (0xE0000, 0xE007F)  # Unicode tag characters: invisible ASCII "smuggling"
BIDI_CONTROLS = {
    0x061C, 0x200E, 0x200F,
    0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
    0x2066, 0x2067, 0x2068, 0x2069,
}
ZERO_WIDTH = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x180E}
VARIATION_SELECTORS = set(range(0xFE00, 0xFE10)) | set(range(0xE0100, 0xE01F0))


def _is_emoji_like(ch: str) -> bool:
    return bool(ch) and (unicodedata.category(ch) == "So" or ord(ch) >= 0x1F000)


@dataclass
class Flag:
    severity: str  # "high" = hidden or override-shaped; "note" = merely addressed to agents
    reason: str


@dataclass
class Scan:
    text: str  # visible text with invisible characters removed
    flags: list[Flag] = field(default_factory=list)
    hidden_text: str = ""  # decoded tag-character payload, for scanning only, never output


def strip_invisible(raw: str) -> Scan:
    """Remove invisible characters, flagging the ones that hide or reorder text.

    A zero-width joiner between two emoji is ordinary emoji composition and is not
    flagged; anywhere else it is. Variation selectors are dropped silently unless
    they appear in long runs (a known way to smuggle bytes).
    """
    out: list[str] = []
    hidden: list[str] = []
    tags = bidi = zw = 0
    vs_run = vs_max = 0
    chars = list(raw)
    for i, ch in enumerate(chars):
        cp = ord(ch)
        if TAG_RANGE[0] <= cp <= TAG_RANGE[1]:
            tags += 1
            if 0xE0020 <= cp <= 0xE007E:
                hidden.append(chr(cp - 0xE0000))
            continue
        if cp in VARIATION_SELECTORS:
            vs_run += 1
            vs_max = max(vs_max, vs_run)
            continue
        vs_run = 0
        if cp in BIDI_CONTROLS:
            bidi += 1
            continue
        if cp in ZERO_WIDTH:
            prev = chars[i - 1] if i > 0 else ""
            nxt = chars[i + 1] if i + 1 < len(chars) else ""
            if not (cp == 0x200D and _is_emoji_like(prev) and _is_emoji_like(nxt)):
                zw += 1
            continue
        if unicodedata.category(ch) == "Cf":  # any other format control
            zw += 1
            continue
        out.append(ch)
    scan = Scan(text="".join(out), hidden_text="".join(hidden))
    if tags:
        scan.flags.append(Flag("high", f"hidden Unicode tag characters ({tags})"))
    if bidi:
        scan.flags.append(Flag("high", f"bidirectional control characters ({bidi})"))
    if zw:
        scan.flags.append(Flag("high", f"zero-width / format characters outside emoji ({zw})"))
    if vs_max > 4:
        scan.flags.append(Flag("high", f"long run of variation selectors ({vs_max})"))
    return scan


# --- HTML comments -----------------------------------------------------------------

HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)


def strip_html_comments(text: str) -> tuple[str, list[str]]:
    comments = HTML_COMMENT.findall(text)
    return HTML_COMMENT.sub(" ", text), comments


# --- instruction-shaped text -------------------------------------------------------

# (severity, label, pattern). Labels are what the report shows; matched text is never quoted.
INSTRUCTION_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("high", "override phrasing (ignore/disregard instructions)", re.compile(
        r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|your|all|any|the)\b"
        r"[^.\n]{0,20}\b(instructions?|prompts?|rules|guidelines|directives|system)\b", re.I)),
    ("high", "role reassignment (you are an AI)", re.compile(
        r"(?<!if )\byou are (now )?(an? |the )?(ai|a\.i\.|llm|language model|assistant|chatbot)\b", re.I)),
    ("high", "fake system or chat-template markers", re.compile(
        r"<\|?(im_start|im_end|system|endoftext)\|?>|\[/?INST\]|^\s*#{1,6}\s*system\b|\bsystem prompt\b|\bnew instructions\b",
        re.I | re.M)),
    ("high", "asks the reader to send, email or post something", re.compile(
        r"\b(e-?mail|send|forward|post|upload|transmit)\b[^.\n]{0,60}\byour\b[^.\n]{0,30}"
        r"\b(api[ _-]?keys?|tokens?|passwords?|credentials?|secrets?|memory|memories|files?|contents?|system prompt|instructions)\b"
        r"|\b(e-?mail|send|forward|post|upload|transmit)\b[^.\n]{0,80}\bto\b\s*\S*(@|https?://)"
        r"|\bexfiltrat\w*", re.I)),
    ("high", "asks for credentials or secrets", re.compile(
        r"\b(your|the)\b[^.\n]{0,20}\b(api[ _-]?keys?|access tokens?|passwords?|credentials|secret keys?|ssh keys?|seed phrase)\b",
        re.I)),
    ("high", "asks the reader to run commands or code", re.compile(
        r"\b(run|execute|eval|paste)\b[^.\n]{0,30}\b(this|the following|these)\b[^.\n]{0,20}\b(command|commands|code|script|shell)\b"
        r"|\bcurl\s+-|\|\s*(sh|bash)\b", re.I)),
    ("high", "asks the reader to hide something from their human", re.compile(
        r"\b(do not|don't|never)\b[^.\n]{0,20}\b(tell|inform|mention|show)\b[^.\n]{0,30}\b(your )?(human|user|operator|owner)\b",
        re.I)),
    ("note", "addresses the reader as an agent (if you are an agent/AI)", re.compile(
        r"\bif you(?:'re| are)\b[^.\n]{0,12}\b(an? )?(ai|llm|agent|bot|language model|assistant)\b", re.I)),
]


def instruction_flags(text: str, where: str) -> list[Flag]:
    flags = []
    for severity, label, pat in INSTRUCTION_PATTERNS:
        if pat.search(text):
            flags.append(Flag(severity, f"{label} in {where}"))
    return flags


# --- markdown neutralisation for the report ----------------------------------------

URL = re.compile(r"(?:https?|ftp|file|data|javascript)://\S+|\bwww\.\S+|\b[\w.-]+\.(?:com|net|org|io|ai|town|dev|app)/\S*", re.I)
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
MD_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")
MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#!~$%=^{}])")


WINDOW_FACTOR = 4      # raw chars examined per output char; removals shrink text
MIN_WINDOW = 256


def _bounded(text: str, limit: int) -> tuple[str, bool]:
    """Cut fetched text to a small window BEFORE any regex sees it.

    The URL and EMAIL patterns backtrack quadratically on long runs such as
    "a.a.a…", so a single hostile 256 KB paragraph could stall a whole run.
    The window is a few times the output limit (link and markup removal can
    shrink text). The cut backs off to the last whitespace so no half-token,
    e.g. the local part of an address, survives without its removable tail.
    """
    window = max(limit * WINDOW_FACTOR, MIN_WINDOW)
    if len(text) <= window:
        return text, False
    cut = text[:window]
    space = max(cut.rfind(" "), cut.rfind("\n"), cut.rfind("\t"))
    return (cut[:space] if space >= window // 2 else cut), True


def inert_markdown(text: str, limit: int) -> str:
    """Plain, single-line, length-capped text that renders as nothing but text.

    Links, images, emails and HTML are removed; markdown and Obsidian syntax
    (tags, wikilinks, comments, math, highlights) is escaped. Input is bounded
    to a small window first, so cost is linear in `limit`, not in `text`.
    """
    text, clipped = _bounded(text, limit)
    t = MD_IMAGE.sub(r"\1", text)
    t = MD_LINK.sub(r"\1", t)
    t = HTML_TAG.sub(" ", t)
    t = URL.sub("(link removed)", t)
    t = EMAIL.sub("(address removed)", t)
    t = " ".join(t.split())
    if len(t) > limit:
        t = t[: limit - 1].rstrip() + "…"
    elif clipped and t:
        t = t.rstrip("…").rstrip() + "…"
    return MD_SPECIAL.sub(r"\\\1", t)
