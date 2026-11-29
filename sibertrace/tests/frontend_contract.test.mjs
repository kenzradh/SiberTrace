import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const html = readFileSync(new URL("../../frontend/index.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../../frontend/styles.css", import.meta.url), "utf8");
const app = readFileSync(new URL("../../frontend/app.js", import.meta.url), "utf8");
const pages = readFileSync(new URL("../../frontend/pages-ops.js", import.meta.url), "utf8");

test("shell exposes skip link, named navigation, and focusable main landmark", () => {
  assert.match(html, /class="skip-link" href="#app"/);
  assert.match(html, /<nav[^>]*aria-label="Navigasi utama"/);
  assert.match(html, /<main id="app" tabindex="-1"/);
  assert.match(html, /pages-ops\.js.*defer/);
});

test("route rendering moves keyboard focus to new page heading", () => {
  assert.match(app, /heading\.setAttribute\("tabindex", "-1"\)/);
  assert.match(app, /heading\.focus\(\)/);
});

test("SPA route state exposes current page beyond color styling", () => {
  assert.match(app, /aria-current/);
  assert.match(css, /nav a\[aria-current="page"\]/);
});

test("tables get keyboard-scrollable named regions and semantic column headers", () => {
  assert.match(app, /role:\s*"region"/);
  assert.match(app, /aria-label/);
  assert.match(app, /scope:\s*"col"/);
});

test("global CSS has visible focus and reduced-motion fallbacks", () => {
  assert.match(css, /:focus-visible/);
  assert.match(css, /prefers-reduced-motion/);
  assert.match(css, /forced-colors/);
});

test("loading and fetch failures have screen-reader status semantics", () => {
  assert.match(app, /app\.setAttribute\("aria-busy", "true"\)/);
  assert.match(app, /role: "status"/);
  assert.match(app, /role: "alert"/);
});

test("SPA navigation aborts stale page requests and does not render stale results", () => {
  assert.match(app, /new AbortController\(\)/);
  assert.match(app, /\.abort\(\)/);
  assert.match(app, /signal:\s*activeRequestController\.signal/);
  assert.match(app, /renderId\s*!==\s*renderSequence/);
});

test("navigation cancellation is limited to GET and leaves mutations server-owned", () => {
  assert.match(app, /const method = \(opts\.method \|\| "GET"\)\.toUpperCase\(\)/);
  assert.match(app, /method === "GET" && activeRequestController/);
  assert.match(app, /\.\.\.opts,/);
});

test("Kendali polling is single-instance and pauses for hidden or inactive routes", () => {
  assert.match(app, /document\.visibilityState\s*!==\s*"visible"/);
  assert.match(app, /route\(\)\s*!==\s*"\/"/);
  assert.match(app, /clearInterval\(kendaliTimer\)/);
});

test("operations pages render into their route containers without stale global IDs", () => {
  assert.match(pages, /hosts\.adapters\.replaceChildren/);
  assert.match(pages, /summaryHost\.replaceChildren/);
  assert.doesNotMatch(pages, /document\.querySelector\("#(?:rintis-adapters|lacak-summary)"\)/);
});
