#!/usr/bin/env python3
"""Benchmark marrow against other crawlers/extractors on a fixed fixture set.

    python3 bench/bench.py            # fetch every fixture with every tool, write results.json + RESULTS.md
    python3 bench/bench.py --render   # rebuild RESULTS.md from the existing results.json (no fetching)

Every tool is a subprocess, so wall clock includes process startup. Runs are
sequential; one run per (tool, url). A timeout or a non-zero exit is a failure,
never a success.
"""
import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
FIXTURES = BENCH_DIR / "fixtures.json"
RESULTS_JSON = BENCH_DIR / "results.json"
RESULTS_MD = BENCH_DIR / "RESULTS.md"

NPM_ROOT = os.environ.get("MARROW_BENCH_NPM_ROOT", "/home/eduardoneville/.pi/agent/npm/node_modules")
TRAF_PYTHON = os.environ.get("MARROW_BENCH_TRAF_PYTHON", "/tmp/traf-venv/bin/python")
MARROW_BASE = os.environ.get("MARROW_BENCH_MARROW_URL", "http://127.0.0.1:3002")
FIRECRAWL_BASE = os.environ.get("MARROW_BENCH_FIRECRAWL_URL", "http://127.0.0.1:3010")
TIMEOUT_S = 90
JINA_PAUSE_S = 3


class Call:
    """Outcome of one subprocess tool invocation."""

    def __init__(self, ok, text, error, ms):
        self.ok, self.text, self.error, self.ms = ok, text, error, ms


def run_process(cmd, timeout=TIMEOUT_S):
    """Run cmd, return (returncode, stdout, stderr, elapsed_ms). Timeout counts as failure."""
    started = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, "", f"timeout after {timeout}s", (time.perf_counter() - started) * 1000
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
    return proc.returncode, proc.stdout, proc.stderr, elapsed_ms


def scrape_api(url, base, timeout=TIMEOUT_S):
    """POST /v2/scrape and return its markdown, Firecrawl-shaped response."""
    body = json.dumps({"url": url, "formats": ["markdown"], "onlyMainContent": True})
    cmd = [
        "curl", "-sS", "--max-time", str(timeout),
        "-X", "POST", base + "/v2/scrape",
        "-H", "Content-Type: application/json",
        "-d", body,
        "-w", "\n%{http_code}",
    ]
    rc, out, err, ms = run_process(cmd, timeout + 5)
    if rc != 0:
        return Call(False, "", err.strip() or f"curl exit {rc}", ms)
    payload, _, status = out.rpartition("\n")
    if status.strip() != "200":
        return Call(False, "", f"HTTP {status.strip()}: {payload.strip()[:200]}", ms)
    try:
        doc = json.loads(payload)
    except ValueError:
        return Call(False, "", f"response was not JSON: {payload.strip()[:200]}", ms)
    data = doc.get("data") or {}
    markdown = data.get("markdown") or ""
    if not doc.get("success"):
        return Call(False, "", f"API reported failure: {str(doc.get('error') or data.get('error') or doc)[:200]}", ms)
    if not markdown.strip():
        return Call(False, "", "empty markdown", ms)
    return Call(True, markdown, "", ms)


def plain_stdout(cmd, label, timeout=TIMEOUT_S):
    rc, out, err, ms = run_process(cmd, timeout)
    if rc != 0:
        return Call(False, "", (err.strip() or f"{label} exit {rc}")[:300], ms)
    if not out.strip():
        return Call(False, "", f"{label} produced no output", ms)
    return Call(True, out, "", ms)


def jina(url, timeout=TIMEOUT_S):
    cmd = ["curl", "-sS", "--max-time", str(timeout), "-w", "\n%{http_code}", "https://r.jina.ai/" + url]
    rc, out, err, ms = run_process(cmd, timeout + 5)
    if rc != 0:
        return Call(False, "", err.strip() or f"curl exit {rc}", ms)
    body, _, status = out.rpartition("\n")
    if status.strip() != "200":
        return Call(False, "", f"HTTP {status.strip()}: {body.strip()[:200]}", ms)
    if not body.strip():
        return Call(False, "", "empty response body", ms)
    return Call(True, body, "", ms)


TOOLS = [
    ("marrow", lambda url: scrape_api(url, MARROW_BASE)),
    ("firecrawl-local", lambda url: scrape_api(url, FIRECRAWL_BASE)),
    ("trafilatura", lambda url: plain_stdout(
        [TRAF_PYTHON, str(BENCH_DIR / "trafilatura_extract.py"), url], "trafilatura")),
    ("defuddle", lambda url: plain_stdout(
        ["node", f"{NPM_ROOT}/defuddle/dist/cli.js", "parse", url, "--md"], "defuddle")),
    ("pi-http", lambda url: plain_stdout(
        ["node", str(BENCH_DIR / "pi_http.mjs"), url], "pi-http")),
    ("jina", jina),
]

TOOL_DESCRIPTIONS = {
    "marrow": "the `marrow` service already running on :3002, `POST /v2/scrape` with `onlyMainContent`",
    "firecrawl-local": "self-hosted Firecrawl v0.1.1 binary on :3010 (AGPL, `FIRECRAWL_CLOUD=off`), same `/v2/scrape` call",
    "trafilatura": "trafilatura 2.4.0: `fetch_url` then `extract(output_format='markdown', include_links=True)`",
    "defuddle": "the `defuddle` CLI: `parse <url> --md` and nothing else",
    "pi-http": "reimplementation of the pipeline pi-web-access uses today: `fetch` -> linkedom -> Readability -> turndown, defuddle fallback",
    "jina": "hosted `r.jina.ai` reference row, labelled: not local, not free, rate limited",
}


def matched(needles, haystack):
    low = haystack.lower()
    return [n for n in needles if n.lower() in low]


def measure(tool, run_tool, fixture):
    call = run_tool(fixture["url"])
    found = matched(fixture["must_contain"], call.text) if call.ok else []
    noise = matched(fixture["must_not_contain"], call.text) if call.ok else []
    return {
        "tool": tool,
        "fixture_id": fixture["id"],
        "category": fixture["category"],
        "url": fixture["url"],
        "ok": call.ok,
        "error": call.error,
        "chars": len(call.text),
        "ms": round(call.ms, 1),
        "must_contain_found": found,
        "must_contain_missing": [p for p in fixture["must_contain"] if p not in found],
        "must_not_contain_found": noise,
        "coverage": len(found) / len(fixture["must_contain"]),
        "noise": len(noise) / len(fixture["must_not_contain"]),
    }


def p90(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def aggregate(rows, fixtures, tool_names):
    per_tool = {}
    for tool in tool_names:
        tool_rows = [r for r in rows if r["tool"] == tool]
        ok_rows = [r for r in tool_rows if r["ok"]]
        latencies = [r["ms"] for r in ok_rows]
        per_tool[tool] = {
            "runs": len(tool_rows),
            "failures": len(tool_rows) - len(ok_rows),
            "coverage": sum(r["coverage"] for r in tool_rows) / len(tool_rows),
            "noise": sum(r["noise"] for r in tool_rows) / len(tool_rows),
            "median_ms": statistics.median(latencies) if latencies else None,
            "p90_ms": p90(latencies) if latencies else None,
            "mean_chars": round(statistics.fmean(r["chars"] for r in ok_rows)) if ok_rows else None,
            "per_fixture": {r["fixture_id"]: r for r in tool_rows},
        }
    return {
        "fixtures": len(fixtures),
        "tools": per_tool,
    }


def tool_versions():
    versions = {}
    try:
        with urllib.request.urlopen(MARROW_BASE + "/health", timeout=10) as resp:
            versions["marrow"] = json.load(resp).get("version", "unknown")
    except (urllib.error.URLError, ValueError):
        versions["marrow"] = "unknown"
    probes = {
        "firecrawl-local": ["/tmp/fcroot/bin/firecrawl-local", "--version"],
        "trafilatura": [TRAF_PYTHON, "-c", "import trafilatura; print(trafilatura.__version__)"],
        "defuddle": ["node", f"{NPM_ROOT}/defuddle/dist/cli.js", "--version"],
        "pi-http": ["node", "-v"],
    }
    for tool, cmd in probes.items():
        rc, out, err, _ = run_process(cmd, 60)
        versions[tool] = (out or err).strip().splitlines()[-1] if (out or err).strip() else "unknown"
        if rc != 0:
            versions[tool] = "unavailable"
    if versions.get("pi-http") != "unavailable":
        libs = []
        for package in ["@mozilla/readability", "linkedom", "turndown", "defuddle"]:
            try:
                manifest = json.loads(Path(NPM_ROOT, package, "package.json").read_text())
                libs.append(f"{package} {manifest['version']}")
            except (OSError, ValueError, KeyError):
                libs.append(f"{package} unknown")
        versions["pi-http"] = f"node {versions['pi-http']}, " + ", ".join(libs)
    versions["jina"] = "hosted (r.jina.ai), no version"
    return versions


def run():
    fixtures = json.loads(FIXTURES.read_text())["fixtures"]
    tool_names = [name for name, _ in TOOLS]
    versions = tool_versions()
    rows = []
    started = time.time()
    for tool, run_tool in TOOLS:
        for fixture in fixtures:
            row = measure(tool, run_tool, fixture)
            rows.append(row)
            status = "ok" if row["ok"] else f"FAILED ({row['error'][:60]})"
            print(f"{tool:16} {fixture['id']:22} {row['ms']:8.0f}ms {row['chars']:7}d "
                  f"cov {row['coverage']:.0%} noise {row['noise']:.0%} {status}", flush=True)
            if tool == "jina":
                time.sleep(JINA_PAUSE_S)
    elapsed_s = round(time.time() - started, 1)
    results = {
        "meta": {
            "date": time.strftime("%Y-%m-%d"),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "runs_per_pair": 1,
            "timeout_s": TIMEOUT_S,
            "wall_clock_s": elapsed_s,
            "tool_order": tool_names,
            "versions": versions,
            "platform": f"{sys.platform} python {sys.version.split()[0]}",
        },
        "rows": rows,
        "aggregates": aggregate(rows, fixtures, tool_names),
    }
    RESULTS_JSON.write_text(json.dumps(results, indent=1) + "\n")
    RESULTS_MD.write_text(render(results, fixtures))
    print_summary(results)
    print(f"\nwrote {RESULTS_JSON.relative_to(BENCH_DIR.parent)} and {RESULTS_MD.relative_to(BENCH_DIR.parent)}"
          f" in {elapsed_s}s")


def print_summary(results):
    aggs = results["aggregates"]["tools"]
    print(f"\n{'tool':16} {'coverage':>9} {'noise':>7} {'median_ms':>10} {'p90_ms':>8} {'chars':>8} {'fails':>6}")
    for tool, a in sorted(aggs.items(), key=lambda kv: -kv[1]["coverage"]):
        print(f"{tool:16} {a['coverage']:9.0%} {a['noise']:7.0%} "
              f"{(a['median_ms'] or 0):10.0f} {(a['p90_ms'] or 0):8.0f} "
              f"{(a['mean_chars'] or 0):8d} {a['failures']:6d}")


def md_table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join([" --- "] * len(header)) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def render(results, fixtures):
    meta = results["meta"]
    aggs = results["aggregates"]["tools"]
    rows = results["rows"]
    fixtures_by_id = {f["id"]: f for f in fixtures}
    ordered = sorted(aggs.items(), key=lambda kv: (-kv[1]["coverage"], kv[1]["noise"], kv[0]))
    tool_names = list(aggs)

    def cell(tool, fixture_id):
        row = aggs[tool]["per_fixture"].get(fixture_id)
        if row is None:
            return "n/a"
        return f"{row['coverage']:.0%}" if row["ok"] else "fail"

    best_tool, best = ordered[0]
    marrow = aggs.get("marrow")
    ranking = tool_names_sorted(aggs)
    rank = ranking.index("marrow") + 1 if "marrow" in aggs else 0
    tied = [t for t in ranking if t != "marrow" and abs(aggs[t]["coverage"] - marrow["coverage"]) < 1e-9]
    front = [t for t in ranking if abs(aggs[t]["coverage"] - best["coverage"]) < 1e-9]
    js_ids = [f["id"] for f in fixtures if f.get("js_rendered")]
    medians = [a["median_ms"] for a in aggs.values() if a["median_ms"]]
    lines = []
    lines.append("# marrow vs. other crawlers/extractors: a small reproducible benchmark\n")
    lines.append(
        f"**Verdict.** Over {len(fixtures)} fixtures and {len(tool_names)} tools, "
        + (f"{human_list(front)} were tied at the top with {best['coverage']:.0%} mean marker "
           f"coverage; " if len(front) > 1 else f"`{front[0]}` had the highest mean marker coverage "
           f"({best['coverage']:.0%}); ")
        + f"marrow scored {marrow['coverage']:.0%}, "
        f"{ordinal(rank)} of {len(tool_names)}"
        + (f" (level with {human_list(tied)})" if tied else "") + ". "
        + js_verdict(aggs, js_ids)
        + f"Median latency stayed between {min(medians)/1000:.1f}s and {max(medians)/1000:.1f}s per page and "
        f"boilerplate leakage ranged from {min(a['noise'] for a in aggs.values()):.0%} to "
        f"{max(a['noise'] for a in aggs.values()):.0%}: no tool here is both the most complete and the cleanest. "
        f"These are single runs on one machine, so gaps of a few points are noise.\n")

    lines.append("## What was measured\n")
    lines.append(
        "Each tool was asked for the main content of the same 10 public pages, as markdown, once per page. For every "
        "run the harness records wall-clock time, output size, which of the page's four `must_contain` content markers "
        "survived, and which of its three `must_not_contain` boilerplate markers leaked into the output. Coverage is "
        "`found / total` content markers, noise is `found / total` boilerplate markers. Higher coverage is better, "
        "lower noise is better.\n")
    lines.append(
        "Note on cloud Firecrawl: it is absent. `npx firecrawl-cli` keyless cloud access is refused from this "
        "machine's IP (the service detects a VPN/proxy), so the honest self-hosted Firecrawl data point here is "
        "`firecrawl-local`.\n")

    lines.append("## Tools\n")
    lines.append(md_table(
        ["tool", "what actually ran"],
        [[f"`{name}`", TOOL_DESCRIPTIONS[name]] for name, _ in TOOLS]))
    lines.append("")

    lines.append("## Fixtures\n")
    lines.append(md_table(
        ["id", "category", "url", "JS-rendered"],
        [[f["id"], f["category"], f["url"], "yes" if f.get("js_rendered") else "no"] for f in fixtures]))
    lines.append("")
    js_notes = [f"{f['id']}: {f['notes']}" for f in fixtures if f["notes"]]
    lines.append("Fixture notes:\n\n" + "\n".join(f"- {n}" for n in js_notes) + "\n")

    lines.append("## Method\n")
    versions = meta.get("versions", {})
    lines.append(
        f"- Date: {meta['date']}; one run per (tool, url), {len(tool_names)} tools x {len(fixtures)} fixtures = "
        f"{len(rows)} runs, sequential, {meta['timeout_s']}s timeout per call; total wall clock {meta['wall_clock_s']}s.")
    lines.append("- Wall clock is the whole subprocess: process start, HTTP fetch(s), extraction. It includes "
                 "framework startup, so CLI tools pay a startup tax that long-running services do not.")
    lines.append("- Markers were fixed in `bench/fixtures.json` before the run, from the pages themselves, and never "
                 "from a single tool's output. Matching is case-insensitive substring matching.")
    lines.append("- A timeout, a non-zero exit, an HTTP error or empty output counts as a failure. Failed runs score "
                 "0 coverage and are excluded from latency statistics.")
    lines.append(f"- Machine: single local machine, {meta['platform']}. Tools and versions: "
                 + ", ".join(f"`{k}` {v}" for k, v in versions.items()) + ".")
    lines.append("- Raw rows: [`bench/results.json`](results.json).\n")

    lines.append("## Summary (sorted by mean coverage)\n")
    lines.append(md_table(
        ["tool", "mean coverage", "mean noise", "median latency", "p90 latency", "mean chars", "failures"],
        [[f"`{t}`", f"{a['coverage']:.0%}", f"{a['noise']:.0%}",
          f"{(a['median_ms'] or 0)/1000:.2f}s", f"{(a['p90_ms'] or 0)/1000:.2f}s",
          a["mean_chars"] if a["mean_chars"] is not None else "n/a", a["failures"]]
         for t, a in ordered]))
    lines.append("")
    lines.append("`mean coverage` and `mean noise` are averages over all "
                 f"{len(fixtures)} fixtures, with failed runs scored as 0 coverage. `mean chars` is the mean output "
                 "size over successful runs only.\n")

    lines.append("## Per-URL coverage matrix\n")
    lines.append(md_table(
        ["fixture"] + [f"`{t}`" for t in tool_names],
        [[f["id"]] + [cell(t, f["id"]) for t in tool_names] for f in fixtures]))
    lines.append("")

    lines.append("## Per-URL noise matrix\n")
    lines.append(md_table(
        ["fixture"] + [f"`{t}`" for t in tool_names],
        [[f["id"]] + [f"{aggs[t]['per_fixture'][f['id']]['noise']:.0%}"
                      if aggs[t]["per_fixture"][f["id"]]["ok"] else "fail" for t in tool_names]
         for f in fixtures]))
    lines.append("")
    lines.append("Noise is the share of the page's boilerplate markers (nav, cookie banner, footer, sign-in links) that "
                 "appeared in the tool's markdown.\n")

    lines.append("## Latency and output size\n")
    lines.append("Per-fixture wall clock (seconds; failed runs in parentheses):\n")
    lines.append(md_table(
        ["fixture"] + [f"`{t}`" for t in tool_names],
        [[f["id"]] + [f"{aggs[t]['per_fixture'][f['id']]['ms']/1000:.2f}s"
                      if aggs[t]["per_fixture"][f["id"]]["ok"]
                      else f"fail ({aggs[t]['per_fixture'][f['id']]['ms']/1000:.1f}s)" for t in tool_names]
         for f in fixtures]))
    lines.append("")
    lines.append("Per-fixture output size in characters (0 for failed runs):\n")
    lines.append(md_table(
        ["fixture"] + [f"`{t}`" for t in tool_names],
        [[f["id"]] + [str(aggs[t]["per_fixture"][f["id"]]["chars"]) for t in tool_names]
         for f in fixtures]))
    lines.append("")

    failures = [r for r in rows if not r["ok"]]
    lines.append("## Failures\n")
    if failures:
        lines.append(md_table(
            ["tool", "fixture", "error"],
            [[f"`{r['tool']}`", r["fixture_id"], r["error"].replace("|", "\\|")[:160]] for r in failures]))
    else:
        lines.append("No failures: every tool returned output for every fixture in this run.")
    lines.append("")

    empty = [r for r in rows if r["ok"] and r["coverage"] == 0]
    if empty:
        lines.append("## Runs that returned something, but none of the page's content\n")
        lines.append(md_table(
            ["tool", "fixture", "chars", "latency"],
            [[f"`{r['tool']}`", r["fixture_id"], r["chars"], f"{r['ms']/1000:.2f}s"] for r in empty]))
        lines.append("")
        lines.append("These are not harness failures (the tool exited 0 and printed text) but the output contains none "
                     "of the page's content: something else was fetched or extracted. They score 0 coverage above.")
        lines.append("")

    lines.append("## Where marrow loses, and caveats\n")
    for note in caveats(results, fixtures, aggs, tool_names):
        lines.append(f"- {note}")
    lines.append("")
    lines.append("## Reproducing\n")
    lines.append("```sh\n"
                 "CARGO_INSTALL_ROOT=/tmp/fcroot cargo install --locked firecrawl-local --version 0.1.1\n"
                 "CARGO_INSTALL_ROOT=/tmp/fcroot FIRECRAWL_CLOUD=off /tmp/fcroot/bin/firecrawl-local serve --port 3010 &\n"
                 "python3 -m venv /tmp/traf-venv && /tmp/traf-venv/bin/pip install trafilatura==2.4.0\n"
                 "# marrow must already be listening on 127.0.0.1:3002\n"
                 "python3 bench/bench.py            # re-run everything, rewrites results.json + RESULTS.md\n"
                 "python3 bench/bench.py --render   # rebuild RESULTS.md from the existing results.json\n"
                 "python3 bench/verify_fixtures.py  # re-check every marker against the live page\n```\n")
    lines.append("Defaults match the commands above. Override them with `MARROW_BENCH_MARROW_URL`, "
                 "`MARROW_BENCH_FIRECRAWL_URL`, `MARROW_BENCH_TRAF_PYTHON` (the venv python) and "
                 "`MARROW_BENCH_NPM_ROOT` (the `node_modules` holding `defuddle`, `linkedom`, "
                 "`@mozilla/readability` and `turndown`). Set the npm root before the first run: "
                 "`MARROW_BENCH_NPM_ROOT=$(npm root -g)`.\n")
    lines.append("`bench/verify_fixtures.py` re-fetches every fixture and reports, per marker, whether it is still on "
                 "the page. Fixtures rot when pages are edited, and a stale marker silently lowers every tool's "
                 "coverage.\n")
    return "\n".join(lines)


def js_verdict(aggs, js_ids):
    if not js_ids:
        return ""
    fidelity = {tool: max(a["per_fixture"][i]["coverage"] for i in js_ids if i in a["per_fixture"])
                for tool, a in aggs.items()}
    scored = []
    for tool in sorted(aggs, key=lambda t: -fidelity[t]):
        row = aggs[tool]["per_fixture"][js_ids[0]]
        scored.append(f"`{tool}` " + ("failed to fetch" if not row["ok"] else f"{row['coverage']:.0%}"))
    return (f"The JavaScript-rendered fixture ({', '.join(f'`{i}`' for i in js_ids)}) split the field: "
            + ", ".join(scored) + ". ")


def tool_names_sorted(aggs):
    return [t for t, _ in sorted(aggs.items(), key=lambda kv: (-kv[1]["coverage"], kv[1]["noise"], kv[0]))]


def ordinal(n):
    return f"{n}th" if 10 <= n % 100 <= 20 else {1: "1st", 2: "2nd", 3: "3rd"}.get(n % 10, f"{n}th")


def human_list(names):
    names = [f"`{n}`" for n in names]
    if len(names) <= 1:
        return "".join(names)
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + " and " + names[-1]


def caveats(results, fixtures, aggs, tool_names):
    rows = results["rows"]
    notes = []
    marrow = aggs.get("marrow")
    if marrow:
        behind = []
        for fixture in fixtures:
            mine = marrow["per_fixture"][fixture["id"]]
            champion = max(tool_names, key=lambda t: aggs[t]["per_fixture"][fixture["id"]]["coverage"])
            theirs = aggs[champion]["per_fixture"][fixture["id"]]
            if theirs["coverage"] > mine["coverage"] + 1e-9:
                what = "marrow returned output without those phrases" if mine["ok"] else f"marrow failed: {mine['error'][:60]}"
                behind.append(f"`{fixture['id']}` {mine['coverage']:.0%} vs {theirs['coverage']:.0%} for "
                              f"`{champion}` ({what})")
        if behind:
            notes.append("Fixtures where another tool beat marrow: " + "; ".join(behind) + ".")
        ahead = [t for t, a in aggs.items() if a["coverage"] > marrow["coverage"] + 1e-9]
        if not ahead:
            notes.append("No tool beat marrow on mean coverage in this run.")
        cleanest = min(aggs, key=lambda t: aggs[t]["noise"])
        if abs(aggs[cleanest]["noise"] - marrow["noise"]) < 1e-9:
            notes.append(
                f"Marrow had the lowest boilerplate leakage of the {len(tool_names)} tools "
                f"({marrow['noise']:.0%}); the coverage gaps above are what it trades for that.")
        else:
            notes.append(
                f"Marrow leaked {marrow['noise']:.0%} of boilerplate markers; `{cleanest}` was cleanest at "
                f"{aggs[cleanest]['noise']:.0%}.")
        js_ids = [f["id"] for f in fixtures if f.get("js_rendered")]
        for fixture_id in js_ids:
            mine = marrow["per_fixture"][fixture_id]
            champion = max(tool_names, key=lambda t: aggs[t]["per_fixture"][fixture_id]["coverage"])
            best_row = aggs[champion]["per_fixture"][fixture_id]
            if best_row["coverage"] > mine["coverage"]:
                notes.append(f"On the JavaScript-rendered `{fixture_id}` marrow did render (its output is not the raw "
                             f"page) but returned {mine['chars']} characters against {best_row['chars']} for "
                             f"`{champion}`, matching {mine['coverage']:.0%} vs {best_row['coverage']:.0%} of the "
                             f"markers: rendering is necessary but not sufficient there.")
    worst = sorted(fixtures, key=lambda f: statistics.fmean(
        aggs[t]["per_fixture"][f["id"]]["coverage"] for t in tool_names))[:3]
    notes.append("Three lowest-coverage fixtures across all tools: "
                 + ", ".join(f"`{f['id']}` ({statistics.fmean(aggs[t]['per_fixture'][f['id']]['coverage'] for t in tool_names):.0%})"
                             for f in worst)
                 + ". A fixture where every tool scores low says more about the fixture (JS shell, non-article "
                   "layout, anti-bot wall) than about the tools.")
    missed = []
    for tool in tool_names:
        a = aggs[tool]
        lost = [fid for fid, r in a["per_fixture"].items() if r["ok"] and r["coverage"] < 1]
        if lost:
            missed.append(f"`{tool}` ({', '.join(lost)})")
    if missed:
        notes.append("Content markers missed, by tool: " + "; ".join(missed) + ".")
    noisy = sorted(tool_names, key=lambda t: -aggs[t]["noise"])[:3]
    notes.append("Highest mean boilerplate leakage: "
                 + ", ".join(f"`{t}` {aggs[t]['noise']:.0%}" for t in noisy)
                 + ". Readability-style extractors keep some chrome on marketing and app pages; header/footer "
                   "suppression is part of the product, not a detail.")
    notes.append("One run per (tool, url): no warmup, no repeated sampling, so p90 over 10 fixtures is just the "
                 "second-worst successful run. Network conditions and CDN cache state move single runs by tens of "
                 "percent.")
    notes.append("Wall clock includes interpreter/binary startup (node, python, curl, and for services a warm server). "
                 "The hosted `jina` row also includes a cross-internet round trip to a third-party service, so it is "
                 "not directly comparable to local extraction; it is included as a labelled reference, and it is the "
                 "least reproducible row: on the BBC fixture alone it has been seen to follow an ad redirect and return "
                 "a 1x1 tracker image description with HTTP 200 instead of the article.")
    notes.append("Markers test survival of specific phrases, not overall fidelity: a tool can score 100% coverage "
                 "and still drop tables, ordering or code fences. Output size (`mean chars`) is the crude proxy for "
                 "completeness, and no tool was scored on markdown structure quality here. Pick a phrase that straddles "
                 "an inline link and a tool that renders links as `[text](url)` will lose that marker even though the "
                 "words are there.")
    js_ids = [f["id"] for f in fixtures if f.get("js_rendered")]
    if js_ids:
        notes.append("The JavaScript-rendered fixture "
                     f"({', '.join(f'`{i}`' for i in js_ids)}) can only be won by a tool that renders, and it is worth "
                     f"{100/len(fixtures):.0f}% of the mean coverage of every tool: one row decides a tenth of the "
                     "ranking.")
    firecrawl = aggs.get("firecrawl-local")
    if firecrawl and firecrawl["failures"] == len(fixtures):
        notes.append("`firecrawl-local` produced no successful runs, so its row is not a measurement of Firecrawl's "
                     "extraction quality.")
    return notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true",
                        help="regenerate RESULTS.md from results.json without fetching anything")
    args = parser.parse_args()
    if args.render:
        results = json.loads(RESULTS_JSON.read_text())
        fixtures = json.loads(FIXTURES.read_text())["fixtures"]
        RESULTS_MD.write_text(render(results, fixtures))
        print(f"re-rendered {RESULTS_MD} from {RESULTS_JSON}")
        return
    run()


if __name__ == "__main__":
    main()
