"use strict";
// Behavior of the Google Ads remarketing loader (AW-16781895992) that gen.py puts on every public page.
// Run: node --test build/test_ads_remarketing.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");

const ROOT = path.join(__dirname, "..");
const built = spawnSync("python3", [path.join(ROOT, "build", "gen.py")], { cwd: ROOT, encoding: "utf8" });
assert.equal(built.status, 0, built.stderr);

function loaderFrom(rel) {
  const html = fs.readFileSync(path.join(ROOT, "dist", rel), "utf8");
  const m = html.match(/<script>\(function\(w,d,id\)\{function go\(\)\{if\(w\.__fshoAds\).*?<\/script>/s);
  assert.ok(m, "loader missing on " + rel);
  return m[0].replace(/^<script>/, "").replace(/<\/script>$/, "");
}

function fakePage(readyState, preloaded) {
  const listeners = {};
  const appended = [];
  const win = {
    dataLayer: preloaded || undefined,
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    requestIdleCallback(fn) { win.__idle = fn; },
  };
  const doc = {
    readyState,
    createElement(tag) { return { tag, set src(v) { this._src = v; }, get src() { return this._src; } }; },
    head: { appendChild(el) { appended.push(el); } },
  };
  return { win, doc, listeners, appended };
}

function run(rel, page) {
  const ctx = vm.createContext({ window: page.win, document: page.doc, encodeURIComponent, Date });
  vm.runInContext(loaderFrom(rel).replace(/\(window,document,/, "(window,document,"), ctx);
}

const PAGES = ["index.html", "privacy/index.html", "next-steps/index.html", "sell-your-house-for-cash/index.html",
  "selling-a-house-in-probate/index.html", "sell-your-house-fast-in-ohio/index.html", "404.html"];

for (const rel of PAGES) {
  test("loader pushes only js + config once onto the shared dataLayer and loads gtag.js once: " + rel, () => {
    const gtmCommand = { event: "gtm.js" };
    const page = fakePage("loading", [gtmCommand]);
    run(rel, page);
    // Nothing happens at parse time.
    assert.equal(page.win.dataLayer.length, 1);
    assert.equal(page.appended.length, 0);
    // The page finishes loading, then idle fires, and the visitor also taps: still one request.
    page.listeners.load[0]();
    page.win.__idle();
    page.listeners.pointerdown[0]();
    page.listeners.keydown[0]();
    assert.equal(page.appended.length, 1);
    assert.equal(page.appended[0].src, "https://www.googletagmanager.com/gtag/js?id=AW-16781895992");
    assert.equal(page.win.dataLayer.length, 3);
    assert.strictEqual(page.win.dataLayer[0], gtmCommand);
    const cmds = page.win.dataLayer.slice(1).map((a) => Array.prototype.slice.call(a));
    assert.equal(cmds[0][0], "js");
    assert.ok(cmds[0][1] instanceof Date);
    assert.deepEqual(cmds[1], ["config", "AW-16781895992"]);
    // No event, no conversion, no window.gtag.
    assert.equal(page.win.gtag, undefined);
    assert.equal(JSON.stringify(page.win.dataLayer).includes("conversion"), false);
    assert.equal(page.win.__fshoAds, 1);
  });
}

test("a tap before idle loads it at once, and a page that is already complete waits for idle", () => {
  const early = fakePage("loading");
  run("index.html", early);
  early.listeners.pointerdown[0]();
  assert.equal(early.appended.length, 1);
  assert.equal(early.win.dataLayer.length, 2);
  const done = fakePage("complete");
  run("index.html", done);
  assert.equal(done.appended.length, 0);
  done.win.__idle();
  assert.equal(done.appended.length, 1);
});

test("it never defines window.gtag, so pixels.js keeps click-to-call GTM-only", () => {
  const page = fakePage("complete");
  run("index.html", page);
  page.win.__idle();
  assert.equal(typeof page.win.gtag, "undefined");
  const pixels = require("./pixels.js");
  const tracker = pixels.createTracker({ adsCallSendTo: "AW-16781895992/YrLzCKa9g4sdELjSncI-" }, {
    window: page.win, sessionStorage: { getItem() { return null; }, setItem() {} },
    setInterval() { return 1; }, clearInterval() {},
  });
  const link = { getAttribute: () => "tel:+19106366669" };
  tracker.onClick({ target: { closest: () => link } });
  // Only the click_to_call event reaches the dataLayer for the GTM call tag; no direct conversion goes out.
  const events = page.win.dataLayer.filter((x) => x && x.event).map((x) => x.event);
  assert.equal(JSON.stringify(events), '["click_to_call"]');
  assert.equal(typeof page.win.gtag, "undefined");
});
