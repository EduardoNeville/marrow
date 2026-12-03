#!/usr/bin/env python3
"""Re-check every benchmark marker against the live page.

    python3 bench/verify_fixtures.py            # fetch each fixture and report
    python3 bench/verify_fixtures.py --timeout 30

A `must_contain` marker that is no longer on the page silently lowers every
tool's coverage, and a `must_not_contain` marker that never was on the page
tests nothing. Both are reported as STALE. Exit code is 1 if anything is stale,
so this can run in CI on a schedule.
"""
import argparse
import html
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
FIXTURES = BENCH_DIR / "fixtures.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"


def fetch(url, timeout):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, "replace")


def normalize(text):
    """Match the way a tool prints text, not the way the page encodes it.

    Pages carry entities (`&#39;`) and typographic quotes; every extractor emits
    ASCII apostrophes, so both sides are folded before comparing.
    """
    text = html.unescape(text).lower()
    return text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=60)
    args = ap.parse_args()

    fixtures = json.loads(FIXTURES.read_text())["fixtures"]
    stale = 0
    unverified = 0
    for fixture in fixtures:
        try:
            page = normalize(fetch(fixture["url"], args.timeout))
        except urllib.error.HTTPError as exc:
            # A block or rate limit says nothing about the markers, so it is not
            # counted as a stale fixture.
            if exc.code in (403, 429):
                print(f"{fixture['id']}: UNVERIFIED (HTTP {exc.code}, blocked from here)")
                unverified += 1
                continue
            print(f"{fixture['id']}: FETCH FAILED (HTTP {exc.code})")
            stale += 1
            continue
        except Exception as exc:  # noqa: BLE001 - any fetch failure is a stale fixture
            print(f"{fixture['id']}: FETCH FAILED ({exc})")
            stale += 1
            continue
        print(f"{fixture['id']}:")
        for marker in fixture["must_contain"]:
            ok = normalize(marker) in page
            stale += not ok
            print(f"  {'ok   ' if ok else 'STALE'}  must_contain     {marker}")
        for marker in fixture["must_not_contain"]:
            ok = normalize(marker) in page
            stale += not ok
            print(f"  {'ok   ' if ok else 'STALE'}  must_not_contain {marker}")
    if stale:
        print(f"\n{stale} stale marker(s) or fixture(s): edit bench/fixtures.json before trusting a rerun.")
        return 1
    print(f"\nall markers still present{'' if not unverified else f' ({unverified} fixture(s) unverified: blocked from this host)'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
