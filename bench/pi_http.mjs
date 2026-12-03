#!/usr/bin/env node
// Reimplementation of the pipeline pi-web-access uses today ("pi-http" bench row):
// fetch -> linkedom parseHTML -> @mozilla/readability -> turndown -> markdown,
// falling back to defuddle when Readability yields nothing useful.
// Mirrors extract.ts:1559-1660 of pi-web-access; same libraries, same thresholds.
import { createRequire } from "node:module";

const NPM_ROOT = "/home/eduardoneville/.pi/agent/npm/node_modules/";
const require = createRequire(NPM_ROOT);
const { parseHTML } = require("linkedom");
const { Readability } = require("@mozilla/readability");
const TurndownService = require("turndown");

const MIN_USEFUL_CONTENT = 500; // extract.ts:73
const USER_AGENT = "OpenAI File Downloader, XaiImageApiFetch/1.0"; // ssrf-protection.ts:91 default

const url = process.argv[2];
if (!url) {
  console.error("usage: pi_http.mjs <url>");
  process.exit(2);
}

async function defuddleFallback(html) {
  const { Defuddle } = await import(`file://${NPM_ROOT}defuddle/dist/node.js`);
  const { document } = parseHTML(html);
  Object.defineProperty(document, "location", { value: new URL(url), configurable: true });
  const result = await Defuddle(document, url, { markdown: true, useAsync: false });
  return typeof result?.content === "string" ? result.content : null;
}

const response = await fetch(url, {
  headers: { "User-Agent": USER_AGENT, Accept: "text/html,application/xhtml+xml" },
  redirect: "follow",
});
if (!response.ok) {
  console.error(`HTTP ${response.status}`);
  process.exit(1);
}
const html = await response.text();

const { document } = parseHTML(html);
const article = new Readability(document).parse();
const markdown = typeof article?.content === "string" ? new TurndownService().turndown(article.content) : "";

if (markdown.length < MIN_USEFUL_CONTENT) {
  const fallback = await defuddleFallback(html).catch(() => null);
  if (fallback && fallback.length >= MIN_USEFUL_CONTENT) {
    process.stdout.write(fallback);
    process.exit(0);
  }
}

if (markdown.trim().length === 0) {
  console.error("Readability extracted no content and defuddle fallback failed");
  process.exit(1);
}
process.stdout.write(markdown);
