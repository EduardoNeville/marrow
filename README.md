# marrow

Local page reader for pi. Fetches a URL, extracts the main content, renders it
with the Chrome already on this machine when the static pass comes back thin, and
answers in the Firecrawl v2 shape, so `pi-web-access` picks it up through
`firecrawlBaseUrl` with no pi-side code.

One binary, loopback only, no container, no queue, no database, no cloud.

## What it does

```
POST /v2/scrape {url, formats?, onlyMainContent?}

guard the URL (every redirect hop)
  → GET, manual redirects, 10 MB cap
  → Readability (dom_smoothie) over the static HTML
  → under 500 chars and the page ships <script>? render in headless Chrome, extract again
  → {success, data: {markdown, metadata: {title, sourceURL, engine, wordCount, ...}}}
```

`metadata.engine` is `marrow-fetch` or `marrow-render`, so a thin answer that
needed JavaScript is visible rather than silent. Anything short after both passes
carries a `data.warning`.

Deliberately not implemented: PDF/Office parsing (pi already parses PDFs locally
with `unpdf`), search (SearXNG), crawl/map, caching, queues, screenshots, browser
actions, structured JSON. Those are either cloud infrastructure or already owned
elsewhere in this repo.

## Run it

```bash
cargo install --git https://github.com/EduardoNeville/marrow --locked   # or: cargo install --path .
marrow serve [--port 3002]               # default, loopback only
marrow scrape https://example.com        # markdown on stdout
marrow scrape https://example.com --json # full envelope
```

Needs a Chromium on the machine for JavaScript pages (`MARROW_CHROME` to point at
one). Without it, static pages still work and a JavaScript-only page comes back
short with a warning.

`install.sh` in [dotpi](https://github.com/EduardoNeville/dotpi) pins a released
tag, builds it, writes `~/.config/systemd/user/marrow.service`, and keeps it
running.

## Configuration

| Env | Default | Effect |
| `MARROW_CHROME` | auto-discovered | Chromium binary for JavaScript pages |
| `MARROW_PORT` | 3002 | Port for `serve` |

Chrome discovery order: `MARROW_CHROME`, the standard install paths, then
agent-browser's pinned Playwright bundle (`~/.cache/ms-playwright/chromium-*/`).
One render runs at a time; Chrome is launched per render and closed after it.

## Security

- Binds `127.0.0.1` only.
- Refuses non-http(s) schemes and any URL that resolves to loopback, private,
  link-local (including `169.254.169.254`), carrier-NAT, or IPv6 ULA space — on
  the initial URL and on every redirect hop.
- No cookies, no profiles, no credentials, no request body forwarded from callers.
- `shortcut: TOCTOU on DNS between the guard and the connection. Only matters for
  a hostile server; swap in a resolved-IP-connecting client if that changes.`

## Tests

```bash
cargo test    # guard ranges + Readability/htmd extraction
```

## License

MIT. Dependencies are pinned in `Cargo.lock`; all are MIT, Apache-2.0, ISC, or
MPL-2.0 (the `cssparser`/`selectors` pair under `dom_query`), none copyleft at
the file level, none modified.
