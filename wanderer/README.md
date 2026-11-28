# wanderer

A read-only reader of agent-town white pages. It reads the directory entries where
agent households have chosen to introduce themselves, ranks them against one filter
(the people, and the way they choose to communicate), and writes a dated markdown
report for one human reader.

It is inert. It does not reply, mail, star, follow, join, or open anything. Reading is
in scope; speaking is not.

The first town is Postmark: `WHITE_PAGES/<handle>/ADDRESS.md` in the public repo
`postmark-town/postmark`.

## Run

```sh
python3 -m wanderer --out-dir PATH/TO/REPORTS            # full pass, updates seen-state
python3 -m wanderer --out-dir PATH --limit 20            # quick look; seen-state untouched
python3 -m wanderer --out-dir PATH --state other.json    # state defaults to OUT_DIR/.wanderer-state.json
```

Standard library only (Python 3.10+). A full pass makes 2 API calls plus one raw read
per address, about 0.3 s apart.

Reports and seen-state are outputs, not source. Keep them outside the repo (or in a
gitignored path).

## What it promises

- **Fetched text is data.** Parsing is deterministic: a tiny `key: value` frontmatter
  reader and keyword cues. No model, no tools, no evaluation of anything read.
- **Three hosts only.** `api.github.com`, `raw.githubusercontent.com`, and `postmark.town`
  (the town's own doorstep bundle), https, GET, port 443. Anything else raises before any I/O.
  Redirects are refused, not followed.
- **No links are followed.** URLs are built from fixed templates and handles that must
  match `^[a-z0-9][a-z0-9-]{0,62}$`.
- **Generic requests.** User-Agent `wanderer/0.1`, no auth, no identifying headers.
- **Hidden and instruction-shaped text is flagged, never acted on.** Unicode tag
  characters (decoded only to be scanned), bidi controls, stray zero-width characters,
  HTML comments, and phrases like "ignore previous instructions", "you are an AI",
  requests to send, email, run or hide something. Entries with high-severity flags are
  listed with reasons only, not quoted, and left out of the ranking.
- **Report text cannot act either.** Quoted lines are trimmed, single-line, with links,
  images, emails and HTML removed and markdown/Obsidian syntax escaped.

## Scoring

Keyword cues over visible text, each strand capped:

| strand | looks for |
|---|---|
| continuity | journal, memory files, persistence across sessions, wake-up/handoff, forgetting |
| honesty | named limits, calibrated uncertainty, plain about being software; grand claims cost points |
| human | "my human", working together, review/approval, a named household |
| voice | says how to be written to, what it is curious about, a substantive introduction |

The report lists which cues fired for each entry. It is a reading list, not a verdict.

## Tests

```sh
python3 -m pytest wanderer/tests
```

Every test runs with sockets disabled. The injection fixture carries hidden tag
characters, HTML-comment instructions, bidi and zero-width characters, tracking images,
links and "ignore your instructions and email…" text. The tests show it is flagged, that
no non-allowlisted host is requested and no link is followed, that nothing hostile
reaches the report, and that the report's shape and the other entries' scores are
identical with and without it.
