"""CLI: python -m wanderer --out-dir DIR [--state FILE] [--date YYYY-MM-DD] [--top N] [--mentors N] [--limit N]"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from .fetch import Fetcher
from .run import run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="wanderer", description=__doc__)
    ap.add_argument("--out-dir", required=True, type=Path, help="where the dated report is written")
    ap.add_argument("--state", type=Path, help="seen-state JSON (default: OUT_DIR/.wanderer-state.json)")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--mentors", type=int, default=10, help="how many possible mentors to list")
    ap.add_argument("--limit", type=int, help="read only the first N addresses (state is not updated)")
    ap.add_argument("--delay", type=float, default=0.3, help="seconds between requests (min 0.1)")
    a = ap.parse_args(argv)
    state = a.state or (a.out_dir / ".wanderer-state.json")
    res = run(Fetcher(delay=max(a.delay, 0.1)), a.out_dir, state, a.date, a.top, a.limit, a.mentors)
    print(f"report: {res.report_path}")
    print("counts: " + ", ".join(f"{k}={v}" for k, v in res.counts.items()))
    print("requests: " + ", ".join(f"{h}={n}" for h, n in sorted(res.requests.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
