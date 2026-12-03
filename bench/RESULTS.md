# marrow vs. other crawlers/extractors: a small reproducible benchmark

**Verdict.** Over 10 fixtures and 6 tools, `jina` and `firecrawl-local` were tied at the top with 100% mean marker coverage; marrow scored 90%, 4th of 6 (level with `pi-http`). The JavaScript-rendered fixture (`vercel-changelog`) split the field: `firecrawl-local` 100%, `trafilatura` 100%, `jina` 100%, `defuddle` 75%, `marrow` 25%, `pi-http` 25%. Median latency stayed between 0.3s and 1.1s per page and boilerplate leakage ranged from 0% to 37%: no tool here is both the most complete and the cleanest. These are single runs on one machine, so gaps of a few points are noise.

## What was measured

Each tool was asked for the main content of the same 10 public pages, as markdown, once per page. For every run the harness records wall-clock time, output size, which of the page's four `must_contain` content markers survived, and which of its three `must_not_contain` boilerplate markers leaked into the output. Coverage is `found / total` content markers, noise is `found / total` boilerplate markers. Higher coverage is better, lower noise is better.

Note on cloud Firecrawl: it is absent. `npx firecrawl-cli` keyless cloud access is refused from this machine's IP (the service detects a VPN/proxy), so the honest self-hosted Firecrawl data point here is `firecrawl-local`.

## Tools

| tool | what actually ran |
| --- | --- |
| `marrow` | the `marrow` service already running on :3002, `POST /v2/scrape` with `onlyMainContent` |
| `firecrawl-local` | self-hosted Firecrawl v0.1.1 binary on :3010 (AGPL, `FIRECRAWL_CLOUD=off`), same `/v2/scrape` call |
| `trafilatura` | trafilatura 2.4.0: `fetch_url` then `extract(output_format='markdown', include_links=True)` |
| `defuddle` | the `defuddle` CLI: `parse <url> --md` and nothing else |
| `pi-http` | reimplementation of the pipeline pi-web-access uses today: `fetch` -> linkedom -> Readability -> turndown, defuddle fallback |
| `jina` | hosted `r.jina.ai` reference row, labelled: not local, not free, rate limited |

## Fixtures

| id | category | url | JS-rendered |
| --- | --- | --- | --- |
| mdn-array-map | docs (JS reference) | https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Array/map | no |
| cloudflare-pqc | engineering blog | https://blog.cloudflare.com/project-quantum-leap/ | no |
| bbc-turing | news article | https://www.bbc.com/news/technology-18475646 | no |
| hn-thread | forum thread (HN) | https://news.ycombinator.com/item?id=50744609 | no |
| wikipedia-rust | encyclopedia (Wikipedia) | https://en.wikipedia.org/wiki/Rust_(programming_language) | no |
| vercel-changelog | SPA / JS-rendered changelog | https://vercel.com/changelog | yes |
| linear-home | marketing page | https://linear.app/ | no |
| rust-book-ownership | tutorial with code blocks | https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html | no |
| github-rust-release | release notes | https://github.com/rust-lang/rust/releases/tag/1.76.0 | no |
| postgres-join | docs with tables | https://www.postgresql.org/docs/current/tutorial-join.html | no |

Fixture notes:

- mdn-array-map: Server-rendered docs page with a large sidebar navigation tree.
- cloudflare-pqc: Blog post buried under a tag cloud that lists thousands of tags in the raw HTML.
- bbc-turing: Long-lived BBC feature story with consent banner and cross-promo rails.
- hn-thread: HN discussion page: the value is in nested comments, not in a single article body.
- wikipedia-rust: Very large page with table of contents, infobox, 60+ language links and references.
- vercel-changelog: Content is client-rendered: the raw HTML contains only navigation. Phrases were verified against a headless Chrome DOM dump, not against any benchmarked tool. Entries rotate as new ones are published, so phrases are stable only as of the measurement date.
- linear-home: Marketing landing page with mega-menu, product screenshots and cookie chrome.
- rust-book-ownership: mdBook tutorial page; its theme picker and keyboard-shortcut hint exist only in the raw HTML, so they test real chrome removal.
- github-rust-release: GitHub release page: release body plus repository navigation and marketing footer. `Rust 1.76.0` is the page's h1, so body-only extractors drop it.
- postgres-join: Short SQL tutorial containing two result tables and a docs nav/banner stack.

## Method

- Date: 2026-12-03; one run per (tool, url), 6 tools x 10 fixtures = 60 runs, sequential, 90s timeout per call; total wall clock 75.3s.
- Wall clock is the whole subprocess: process start, HTTP fetch(s), extraction. It includes framework startup, so CLI tools pay a startup tax that long-running services do not.
- Markers were fixed in `bench/fixtures.json` before the run, from the pages themselves, and never from a single tool's output. Matching is case-insensitive substring matching.
- A timeout, a non-zero exit, an HTTP error or empty output counts as a failure. Failed runs score 0 coverage and are excluded from latency statistics.
- Machine: single local machine, linux python 3.13.5. Tools and versions: `marrow` 0.1.0, `firecrawl-local` firecrawl-local 0.1.1, `trafilatura` 2.4.0, `defuddle` 0.19.3, `pi-http` node v24.21.0, @mozilla/readability 0.6.0, linkedom 0.16.11, turndown 7.2.4, defuddle 0.19.3, `jina` hosted (r.jina.ai), no version.
- Raw rows: [`bench/results.json`](results.json).

## Summary (sorted by mean coverage)

| tool | mean coverage | mean noise | median latency | p90 latency | mean chars | failures |
| --- | --- | --- | --- | --- | --- | --- |
| `jina` | 100% | 13% | 0.48s | 1.13s | 35383 | 0 |
| `firecrawl-local` | 100% | 37% | 0.35s | 0.59s | 40892 | 0 |
| `trafilatura` | 92% | 10% | 0.67s | 1.47s | 21787 | 0 |
| `marrow` | 90% | 0% | 0.28s | 0.94s | 32819 | 0 |
| `pi-http` | 90% | 3% | 0.56s | 1.74s | 28184 | 0 |
| `defuddle` | 85% | 3% | 1.11s | 3.49s | 23940 | 1 |

`mean coverage` and `mean noise` are averages over all 10 fixtures, with failed runs scored as 0 coverage. `mean chars` is the mean output size over successful runs only.

## Per-URL coverage matrix

| fixture | `marrow` | `firecrawl-local` | `trafilatura` | `defuddle` | `pi-http` | `jina` |
| --- | --- | --- | --- | --- | --- | --- |
| mdn-array-map | 100% | 100% | 100% | 100% | 100% | 100% |
| cloudflare-pqc | 100% | 100% | 100% | 100% | 100% | 100% |
| bbc-turing | 100% | 100% | 100% | 100% | 100% | 100% |
| hn-thread | 100% | 100% | 25% | fail | 100% | 100% |
| wikipedia-rust | 100% | 100% | 100% | 100% | 100% | 100% |
| vercel-changelog | 25% | 100% | 100% | 75% | 25% | 100% |
| linear-home | 100% | 100% | 100% | 100% | 100% | 100% |
| rust-book-ownership | 100% | 100% | 100% | 100% | 100% | 100% |
| github-rust-release | 75% | 100% | 100% | 75% | 75% | 100% |
| postgres-join | 100% | 100% | 100% | 100% | 100% | 100% |

## Per-URL noise matrix

| fixture | `marrow` | `firecrawl-local` | `trafilatura` | `defuddle` | `pi-http` | `jina` |
| --- | --- | --- | --- | --- | --- | --- |
| mdn-array-map | 0% | 33% | 0% | 0% | 0% | 0% |
| cloudflare-pqc | 0% | 33% | 0% | 0% | 0% | 0% |
| bbc-turing | 0% | 0% | 0% | 0% | 0% | 0% |
| hn-thread | 0% | 67% | 100% | fail | 0% | 0% |
| wikipedia-rust | 0% | 33% | 0% | 0% | 0% | 0% |
| vercel-changelog | 0% | 33% | 0% | 0% | 0% | 100% |
| linear-home | 0% | 33% | 0% | 0% | 0% | 0% |
| rust-book-ownership | 0% | 67% | 0% | 0% | 33% | 33% |
| github-rust-release | 0% | 33% | 0% | 0% | 0% | 0% |
| postgres-join | 0% | 33% | 0% | 33% | 0% | 0% |

Noise is the share of the page's boilerplate markers (nav, cookie banner, footer, sign-in links) that appeared in the tool's markdown.

## Latency and output size

Per-fixture wall clock (seconds; failed runs in parentheses):

| fixture | `marrow` | `firecrawl-local` | `trafilatura` | `defuddle` | `pi-http` | `jina` |
| --- | --- | --- | --- | --- | --- | --- |
| mdn-array-map | 0.19s | 0.12s | 0.36s | 0.89s | 0.55s | 0.46s |
| cloudflare-pqc | 0.16s | 0.19s | 0.45s | 1.13s | 0.53s | 0.43s |
| bbc-turing | 0.20s | 0.17s | 0.39s | 1.11s | 0.57s | 0.49s |
| hn-thread | 0.94s | 1.13s | 1.47s | fail (1.0s) | 1.98s | 1.13s |
| wikipedia-rust | 0.42s | 0.45s | 1.19s | 3.49s | 1.74s | 1.11s |
| vercel-changelog | 0.36s | 0.44s | 0.68s | 1.07s | 0.55s | 0.43s |
| linear-home | 0.43s | 0.59s | 0.85s | 2.10s | 1.12s | 0.61s |
| rust-book-ownership | 0.05s | 0.14s | 0.46s | 0.72s | 0.42s | 1.18s |
| github-rust-release | 0.94s | 0.30s | 1.50s | 1.65s | 0.73s | 0.41s |
| postgres-join | 0.19s | 0.40s | 0.66s | 0.88s | 0.53s | 0.43s |

Per-fixture output size in characters (0 for failed runs):

| fixture | `marrow` | `firecrawl-local` | `trafilatura` | `defuddle` | `pi-http` | `jina` |
| --- | --- | --- | --- | --- | --- | --- |
| mdn-array-map | 11776 | 15694 | 10183 | 10643 | 11797 | 10114 |
| cloudflare-pqc | 10073 | 11352 | 10309 | 10105 | 10177 | 10215 |
| bbc-turing | 8061 | 9165 | 5923 | 7577 | 8123 | 8295 |
| hn-thread | 53317 | 101630 | 964 | 0 | 35904 | 27944 |
| wikipedia-rust | 196075 | 206866 | 152071 | 134730 | 165819 | 206131 |
| vercel-changelog | 1353 | 5003 | 1851 | 2211 | 1598 | 14711 |
| linear-home | 7480 | 14491 | 3761 | 7422 | 7657 | 7753 |
| rust-book-ownership | 27920 | 27834 | 22710 | 27572 | 28507 | 43997 |
| github-rust-release | 6202 | 7701 | 3769 | 5216 | 6301 | 18471 |
| postgres-join | 5929 | 9186 | 6325 | 9983 | 5962 | 6201 |

## Failures

| tool | fixture | error |
| --- | --- | --- |
| `defuddle` | hn-thread | Error: Failed to fetch: 419 |

## Where marrow loses, and caveats

- Fixtures where another tool beat marrow: `vercel-changelog` 25% vs 100% for `firecrawl-local` (marrow returned output without those phrases); `github-rust-release` 75% vs 100% for `firecrawl-local` (marrow returned output without those phrases).
- Marrow had the lowest boilerplate leakage of the 6 tools (0%); the coverage gaps above are what it trades for that.
- On the JavaScript-rendered `vercel-changelog` marrow did render (its output is not the raw page) but returned 1353 characters against 5003 for `firecrawl-local`, matching 25% vs 100% of the markers: rendering is necessary but not sufficient there.
- Three lowest-coverage fixtures across all tools: `hn-thread` (71%), `vercel-changelog` (71%), `github-rust-release` (88%). A fixture where every tool scores low says more about the fixture (JS shell, non-article layout, anti-bot wall) than about the tools.
- Content markers missed, by tool: `marrow` (vercel-changelog, github-rust-release); `trafilatura` (hn-thread); `defuddle` (vercel-changelog, github-rust-release); `pi-http` (vercel-changelog, github-rust-release).
- Highest mean boilerplate leakage: `firecrawl-local` 37%, `jina` 13%, `trafilatura` 10%. Readability-style extractors keep some chrome on marketing and app pages; header/footer suppression is part of the product, not a detail.
- One run per (tool, url): no warmup, no repeated sampling, so p90 over 10 fixtures is just the second-worst successful run. Network conditions and CDN cache state move single runs by tens of percent.
- Wall clock includes interpreter/binary startup (node, python, curl, and for services a warm server). The hosted `jina` row also includes a cross-internet round trip to a third-party service, so it is not directly comparable to local extraction; it is included as a labelled reference, and it is the least reproducible row: on the BBC fixture alone it has been seen to follow an ad redirect and return a 1x1 tracker image description with HTTP 200 instead of the article.
- Markers test survival of specific phrases, not overall fidelity: a tool can score 100% coverage and still drop tables, ordering or code fences. Output size (`mean chars`) is the crude proxy for completeness, and no tool was scored on markdown structure quality here. Pick a phrase that straddles an inline link and a tool that renders links as `[text](url)` will lose that marker even though the words are there.
- The JavaScript-rendered fixture (`vercel-changelog`) can only be won by a tool that renders, and it is worth 10% of the mean coverage of every tool: one row decides a tenth of the ranking.

## Reproducing

```sh
CARGO_INSTALL_ROOT=/tmp/fcroot cargo install --locked firecrawl-local --version 0.1.1
CARGO_INSTALL_ROOT=/tmp/fcroot FIRECRAWL_CLOUD=off /tmp/fcroot/bin/firecrawl-local serve --port 3010 &
python3 -m venv /tmp/traf-venv && /tmp/traf-venv/bin/pip install trafilatura==2.4.0
# marrow must already be listening on 127.0.0.1:3002
python3 bench/bench.py            # re-run everything, rewrites results.json + RESULTS.md
python3 bench/bench.py --render   # rebuild RESULTS.md from the existing results.json
python3 bench/verify_fixtures.py  # re-check every marker against the live page
```

Defaults match the commands above. Override them with `MARROW_BENCH_MARROW_URL`, `MARROW_BENCH_FIRECRAWL_URL`, `MARROW_BENCH_TRAF_PYTHON` (the venv python) and `MARROW_BENCH_NPM_ROOT` (the `node_modules` holding `defuddle`, `linkedom`, `@mozilla/readability` and `turndown`). Set the npm root before the first run: `MARROW_BENCH_NPM_ROOT=$(npm root -g)`.

`bench/verify_fixtures.py` re-fetches every fixture and reports, per marker, whether it is still on the page. Fixtures rot when pages are edited, and a stale marker silently lowers every tool's coverage.
