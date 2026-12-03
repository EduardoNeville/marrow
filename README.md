# marrow

[![CI](https://github.com/EduardoNeville/marrow/actions/workflows/ci.yml/badge.svg)](https://github.com/EduardoNeville/marrow/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

marrow reads one URL and gives you the page as markdown. It fetches the HTML,
runs Readability over it, and if that result is thin while the page ships
JavaScript, renders it in the Chrome already on your machine. It's for people
who want clean page text for a local tool or an LLM without handing their URLs
to a scraping service. One binary, no account, and navigation, cookie banners
and footers dropped on the way out: 0% boilerplate leakage in the
[benchmark](#benchmark).

## Why not just use Firecrawl?

Firecrawl is a platform: cloud infrastructure, queues, crawling, mapping,
anti-bot handling, an account, a bill. marrow is the single-page part of that
(`POST /v2/scrape`), one binary you run yourself on loopback. If you need a
crawler or a managed service, use Firecrawl. If you need one page as markdown
locally, that's the whole scope. It answers in the Firecrawl v2 shape on
purpose, so clients pointed at `firecrawlBaseUrl`-style settings work as-is.
Same pages, same machine, numbers: [bench/RESULTS.md](bench/RESULTS.md).

## Install

```sh
cargo install --git https://github.com/EduardoNeville/marrow --locked
cargo install --git https://github.com/EduardoNeville/marrow --tag v0.1.1 --locked  # pinned
```

There are no prebuilt binaries yet. JavaScript pages need a Chromium: marrow
checks `MARROW_CHROME`, the usual install paths (`/usr/bin/chromium`,
`/usr/bin/google-chrome`, macOS bundles), then `~/.cache/ms-playwright`. No
Chrome means static pages still work, while JavaScript-only pages come back
short with a warning.

## Quick start

```sh
marrow serve        # 127.0.0.1:3002, or --port N / MARROW_PORT
curl -s -X POST http://127.0.0.1:3002/v2/scrape \
  -H 'content-type: application/json' \
  -d '{"url":"https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html"}'
```

Real output, with the `markdown` string cut short:

```json
{"data":{"markdown":"*Ownership* is a set of rules that govern how a Rust program manages memory. ...",
"metadata":{"byline":null,"contentType":"text/html","engine":"marrow-fetch",
"sourceURL":"https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html","statusCode":200,
"title":"What is Ownership? - The Rust Programming Language","wordCount":4379}},"success":true}
```

Same pipeline from the CLI, no server needed:

```sh
marrow scrape https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html
# *Ownership* is a set of rules that govern how a Rust program manages memory. ...
marrow scrape https://linear.app/ --json   # the full envelope, plus data.html
```

## API

| method | path | request body | response |
| --- | --- | --- | --- |
| GET | `/health` | none | `{ok, name, version, chrome}` |
| POST | `/v2/scrape` | JSON | Firecrawl v2 envelope |

Request fields: `url` (string, required, http or https), `formats` (string
array, default markdown only; add `html` or `rawHtml` to get `data.html`), and
`onlyMainContent` (bool, default `true`; `false` keeps the page chrome).

Response fields:

| field | meaning |
| --- | --- |
| `success` | `true`, or `false` with an `error` string |
| `data.markdown` | the main content as markdown |
| `data.metadata.title` | page title |
| `data.metadata.sourceURL` | final URL, after redirects |
| `data.metadata.statusCode` | upstream HTTP status |
| `data.metadata.contentType` | upstream content type |
| `data.metadata.engine` | `marrow-fetch` or `marrow-render` |
| `data.metadata.wordCount` | words in the extracted text |
| `data.metadata.excerpt` | Readability excerpt, or null |
| `data.metadata.byline` | Readability byline, or null |
| `data.warning` | present only when the answer may be incomplete |
| `data.html` | raw upstream HTML, only when `formats` asks for it |

`engine` says which path produced the markdown: `marrow-fetch` means the
static HTML was enough, `marrow-render` means Chrome had to run — so a short
answer that needed JavaScript is visible instead of silent.

Errors use the same envelope, `{"success": false, "error": "..."}`: `400` when
`url` does not parse, `403` when it is not http(s) or resolves into loopback,
private, link-local (including `169.254.169.254`) or carrier-NAT space, `415`
when the content type is not HTML (PDFs and other files are refused), and
`502` when the upstream fetch failed, timed out, or redirected more than 5
times.

## How it works

1. Parse the URL and run the SSRF guard. Every redirect hop gets re-checked —
   up to 5 hops, with a 25 second timeout and a 10 MB body cap.
2. GET the page, following redirects by hand; a non-HTML content type is a
   `415`.
3. Readability (dom_smoothie) extracts the article. htmd then converts it to
   markdown, dropping `script`, `style`, `noscript`, `template` and `svg`.
4. If the markdown is under 500 characters and the raw HTML contains
   `<script`, launch Chrome once, load the URL, wait 600 ms, and extract
   again; the longer result wins.
5. Chrome is launched per render and closed afterwards, one render at a time.
6. Still short after both passes? `data.warning` says why.

## Benchmark

Ten public pages, six tools, one run each on one machine. Each run is scored
on whether the page's content phrases survived and whether its boilerplate
leaked in. Detail: [bench/RESULTS.md](bench/RESULTS.md), raw rows in
[bench/results.json](bench/results.json).

| tool | mean coverage | mean noise | median latency | mean chars | failures |
| --- | --- | --- | --- | --- | --- |
| `marrow` | 90% | 0% | 0.28s | 32819 | 0 |
| `firecrawl-local` | 100% | 37% | 0.35s | 40892 | 0 |
| `jina` (hosted) | 100% | 13% | 0.48s | 35383 | 0 |
| `pi-http` | 90% | 3% | 0.56s | 28184 | 0 |
| `defuddle` | 85% | 3% | 1.11s | 23940 | 1 |
| `trafilatura` | 92% | 10% | 0.67s | 21787 | 0 |

Coverage is the share of a page's real content markers found (higher is
better); noise is the share of boilerplate markers that leaked in (lower is
better). marrow places 4th of 6 on coverage, lowest on noise at 0%, and
fastest of the six on median latency: it trades some coverage for clean
output. `pi-http` is the fetch + Readability + turndown pipeline pi-web-access
uses today, kept as a reference row because it's what marrow replaces in that
setup. Caveat: one run, one machine, 10 fixtures, and the single JavaScript
fixture decides a tenth of every tool's coverage, so small gaps are noise.

## Limitations

- One page per request: no crawl, no map, no search, no queue, no cache.
- HTML only. PDFs, Office files, images and any other content type get `415`.
- One render at a time, and headless Chrome is the only JavaScript path.
- No anti-bot handling, no proxies, no cookie jars, no logins.

## Security

- Binds to `127.0.0.1` only, so there's no remote surface to expose.
- Every URL and every redirect hop is checked against loopback, private,
  link-local (including cloud metadata at `169.254.169.254`), carrier-NAT and
  IPv6 ULA ranges. Non-http(s) schemes are refused.
- No cookies, no stored profiles, no credentials, no request bodies forwarded.
- `shortcut: DNS is resolved by the guard and again by the connection, so a
  hostile server can rebind in between; swap in a resolved-IP client if that
  matters.`

## Development

```sh
cargo test                              # unit + HTTP tests, no network
cargo test -- --ignored                 # one live fetch of example.com
cargo clippy --all-targets -- -D warnings
python3 bench/bench.py --render          # rebuild bench/RESULTS.md from results.json
python3 bench/bench.py                   # refetch every fixture with every tool
python3 bench/verify_fixtures.py         # check the fixture markers still exist
```

The benchmark needs `marrow serve` running on port 3002 and the comparison
tools on the machine. Paths default to this project's development setup;
override them with `MARROW_BENCH_MARROW_URL`, `MARROW_BENCH_FIRECRAWL_URL`,
`MARROW_BENCH_TRAF_PYTHON` and `MARROW_BENCH_NPM_ROOT` — point that last one
at a `node_modules` holding `defuddle`, `linkedom`, `@mozilla/readability` and
`turndown`.

## License

MIT. See [LICENSE](LICENSE).
