"use strict";
// Calendly redirect path on /next-steps/ (Andrew, Dec 14): booked-head.js strips Calendly's invitee params
// from the URL before WhatConverts/GTM run, and next-steps.js shows the booked state without the calendar.
// All names, emails and numbers here are fake. Run: node --test build/test_booked_redirect.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");

const ROOT = path.join(__dirname, "..");
const built = spawnSync("python3", [path.join(ROOT, "build", "gen.py")], { cwd: ROOT, encoding: "utf8" });
assert.equal(built.status, 0, built.stderr);
const read = (rel) => fs.readFileSync(path.join(ROOT, "dist", rel), "utf8");
const HTML = read("next-steps/index.html");
const HEAD = HTML.split("</head>")[0];
const headScript = (html) => { const m = (html || HTML).match(/<script>(\/\* \/next-steps\/ booked state.*?)<\/script>/s); return m && m[1]; };
const nsScript = () => HTML.match(/<script>(\/\* \/next-steps\/ page \(SL-39\).*?)<\/script>/s)[1];

const FAKE = "?booked=1&assigned_to=Koa%20Example&event_type_uuid=et-1&event_type_name=FSHO%20Offer%20Consultation"
  + "&event_start_time=2026-12-15T17%3A00%3A00Z&event_end_time=2026-12-15T17%3A30%3A00Z&invitee_uuid=inv-1"
  + "&invitee_first_name=Pat&invitee_last_name=Example&invitee_full_name=Pat%20Example&invitee_email=pat.example%40example.com"
  + "&answer_1=123%20Fake%20St&answer_2=%2B15555550100&text_reminder_number=%2B15555550100"
  + "&utm_source=fsho.co&utm_medium=website&utm_campaign=next-steps&utm_content=tok-123";
const PII = /Pat|Example|example\.com|5555550100|Fake|tok-123|inv-1/;

function runHead(search, opts) {
  opts = opts || {};
  const calls = [];
  const store = Object.assign({}, opts.store || {});
  const win = {};
  win.self = win; win.top = opts.framed ? {} : win;
  const ctx = vm.createContext({
    window: win, URLSearchParams,
    location: { search, pathname: "/next-steps/", hash: opts.hash || "" },
    history: { state: null, replaceState(s, t, u) { calls.push(u); } },
    sessionStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
    document: { documentElement: { className: "" } },
  });
  vm.runInContext(headScript(), ctx);
  return { calls, booked: win.FSHO_BOOKED, cls: ctx.document.documentElement.className };
}

test("the booked/PII script is the first script in <head> on /next-steps/ only, before WhatConverts and GTM", () => {
  assert.ok(headScript(), "missing");
  const i = HEAD.indexOf("booked state"), wc = HEAD.indexOf("176490"), gtm = HEAD.indexOf("GTM-TM6JSDLB");
  assert.ok(i > 0 && i < wc && wc < gtm, "order " + [i, wc, gtm]);
  assert.equal(HEAD.indexOf("<script"), HEAD.indexOf("<script>/* /next-steps/ booked state"), "first script in head");
  for (const rel of ["index.html", "sell-your-house-for-cash/index.html", "thank-you/index.html", "our-company/index.html", "sell-your-house-without-a-realtor/index.html"]) {
    assert.equal(headScript(read(rel)), null, rel);
  }
  const code = headScript().replace(/\/\*.*?\*\//gs, "");
  for (const bad of ["dataLayer", "gtag(", "$wc_leads", "fbq(", "fetch(", "localStorage"]) assert.ok(!code.includes(bad), bad);
});

test("Calendly's redirect with pass-event-details: booked, and every invitee param is stripped before tags run", () => {
  const r = runHead(FAKE);
  assert.deepEqual(r.calls, ["/next-steps/?booked=1&utm_source=fsho.co&utm_medium=website&utm_campaign=next-steps"]);
  assert.equal(JSON.stringify(r.booked), JSON.stringify({ source: "redirect", seen: false, framed: false, start: "2026-12-15T17:00:00Z" }));
  assert.ok(!PII.test(JSON.stringify(r.booked)) && !PII.test(r.calls[0]));
  assert.match(r.cls, /\bns-bk\b/); assert.doesNotMatch(r.cls, /ns-framed/);
});

test("trigger works with Calendly's params alone, and with a URL Calendly joined with a second ?", () => {
  let r = runHead("?invitee_full_name=Pat%20Example&invitee_email=pat%40example.com&event_start_time=2026-12-15T12:00:00-05:00");
  assert.deepEqual(r.calls, ["/next-steps/?booked=1"]); assert.equal(r.booked.start, "2026-12-15T12:00:00-05:00");
  r = runHead("?booked=1?assigned_to=Koa%20Example&invitee_email=pat%40example.com&answer_1=Fake");
  assert.deepEqual(r.calls, ["/next-steps/?booked=1"]); assert.equal(r.booked.source, "redirect");
  r = runHead("?booked=1"); assert.deepEqual(r.calls, ["/next-steps/?booked=1"]); assert.equal(r.booked.start, "");
});

test("PII params without a booking are still stripped; ordinary URLs are left alone", () => {
  let r = runHead("?answer_1=123%20Fake%20St&utm_source=x");
  assert.deepEqual(r.calls, ["/next-steps/?utm_source=x"]); assert.equal(r.booked, undefined); assert.equal(r.cls, "");
  r = runHead(""); assert.deepEqual(r.calls, []); assert.equal(r.booked, undefined);
  r = runHead("?gclid=abc&utm_source=google"); assert.deepEqual(r.calls, []); assert.equal(r.booked, undefined);
  r = runHead("?booked=0"); assert.deepEqual(r.calls, []);
  r = runHead("?booked=1&invitee_email=pat%40example.com", { hash: "#book" }); assert.deepEqual(r.calls, ["/next-steps/?booked=1#book"]);
});

test("seen (pop-up already opened from the embed in this tab), framed, and a junk start time", () => {
  let r = runHead("?booked=1", { store: { fsho_bcv_embed: String(Date.now() - 60000) } }); assert.equal(r.booked.seen, true);
  r = runHead("?booked=1", { store: { fsho_bcv_embed: String(Date.now() - 3600000) } }); assert.equal(r.booked.seen, false);
  r = runHead("?booked=1", { framed: true }); assert.equal(r.booked.framed, true); assert.match(r.cls, /ns-bk ns-framed/);
  r = runHead("?booked=1&event_start_time=%3Cscript%3Ealert(1)%3C%2Fscript%3E"); assert.equal(r.booked.start, "");
});

test("the page carries the booked-state CSS and copy, so first paint already hides the calendar", () => {
  assert.ok(HTML.includes("html.ns-bk .ns-bk-off,html.ns-bk .ns-cal,html.ns-bk .ns-alt{display:none}"));
  assert.ok(HTML.includes("html.ns-bk #ns-booked[hidden]{display:block}"));
  assert.ok(HTML.includes('<span class="ns-bk-on">You&rsquo;re on the calendar</span>'));
  assert.ok(HTML.includes('<span class="ns-bk-on">You&rsquo;re booked.</span>'));
});

// ---- next-steps.js with a tiny DOM ----
function runNs(booked, opts) {
  opts = opts || {};
  const els = {};
  function El(id, tag) { this.id = id; this.tagName = tag; this.attrs = {}; this.children = []; this.hidden = false; this.textContent = ""; this.innerHTML = "";
    this.classList = { s: new Set(), add: (c) => this.classList.s.add(c), toggle: (c, on) => (on ? this.classList.s.add(c) : this.classList.s.delete(c)), contains: (c) => this.classList.s.has(c) }; this.listeners = {}; }
  El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
  El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
  El.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
  El.prototype.appendChild = function (c) { this.children.push(c); return c; };
  El.prototype.addEventListener = function (t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); };
  El.prototype.focus = function () {};
  for (const [id, tag] of [["ns-v", "VIDEO"], ["ns-vbox", "DIV"], ["ns-sound", "BUTTON"], ["ns-live", "P"], ["ns-cal", "DIV"], ["ns-booked", "P"]]) els[id] = new El(id, tag);
  els["ns-booked"].hidden = true; els["ns-sound"].attrs["data-play"] = "P"; els["ns-sound"].attrs["data-sound"] = "S";
  const v = els["ns-v"]; v.plays = 0; v.play = () => { v.plays++; return Promise.resolve(); };
  const store = { fsho_next_v1: JSON.stringify({ name: "Pat Example", email: "pat@example.com", phone: "5555550100", t: Date.now() }) };
  const listeners = {}, timers = [];
  const win = { dataLayer: [], FSHO_BOOKED: booked };
  const ctx = vm.createContext({
    window: win, location: { hostname: "fsho.co" },
    document: { readyState: "complete", getElementById: (id) => els[id] || null, createElement: (t) => new El("", t.toUpperCase()) },
    matchMedia: () => ({ matches: false }), setTimeout: (f) => { timers.push(f); }, addEventListener: (t, f) => { (listeners[t] = listeners[t] || []).push(f); },
    sessionStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
    IntersectionObserver: function (cb) { this.observe = () => cb([{ isIntersecting: true }]); this.disconnect = () => {}; },
  });
  vm.runInContext(nsScript(), ctx);
  timers.splice(0).forEach((f) => f());
  const post = (origin, data) => (listeners.message || []).forEach((f) => f({ origin, data }));
  return { els, win, store, post, v };
}

test("redirect: booked note with the time, no calendar iframe, one source-tagged push, prefill cleared, page video waits", () => {
  const d = runNs({ source: "redirect", seen: false, framed: false, start: "2026-12-15T17:00:00Z" });
  assert.equal(d.els["ns-cal"].children.length, 0, "no Calendly iframe");
  assert.equal(d.els["ns-booked"].hidden, false);
  assert.match(d.els["ns-booked"].textContent, /^Your call is booked for Tuesday, December 15 at \d{1,2}:00\s?(AM|PM)\.$/);
  assert.equal(JSON.stringify(d.win.dataLayer), JSON.stringify([{ event: "calendly_event_scheduled", booking_source: "redirect" }]));
  assert.ok(!PII.test(JSON.stringify(d.win.dataLayer)));
  assert.equal(d.store.fsho_next_v1, undefined, "form prefill removed");
  assert.equal(d.v.plays, 0, "Sarah's video does not autoplay under the pop-up");
  assert.equal(d.els["ns-sound"].hidden, false);
  d.post("https://calendly.com", { event: "calendly.event_scheduled" });
  assert.equal(d.win.dataLayer.length, 1, "no second push");
});

test("redirect after the embed already opened the pop-up (seen) or inside a frame: no push", () => {
  let d = runNs({ source: "redirect", seen: true, framed: false, start: "" });
  assert.equal(d.win.dataLayer.length, 0); assert.equal(d.els["ns-booked"].textContent, "Your call is booked."); assert.equal(d.els["ns-cal"].children.length, 0);
  d = runNs({ source: "redirect", seen: false, framed: true, start: "" });
  assert.equal(d.win.dataLayer.length, 0); assert.equal(d.v.plays, 0);
});

test("embed path unchanged: calendar loads, booking pushes booking_source embed and marks the tab for the redirect", () => {
  const d = runNs(undefined);
  assert.equal(d.els["ns-cal"].children.length, 1, "iframe loads");
  assert.equal(d.v.plays, 1, "page video autoplays muted as before");
  d.post("https://calendly.com", { event: "calendly.event_scheduled", payload: {} });
  assert.equal(JSON.stringify(d.win.dataLayer), JSON.stringify([{ event: "calendly_event_scheduled", booking_source: "embed" }]));
  assert.ok(Date.now() - Number(d.store.fsho_bcv_embed) < 5000);
  assert.equal(d.store.fsho_next_v1, undefined);
});

test("netlify.toml sends Referrer-Policy strict-origin on /next-steps/ (preload requests before the strip)", () => {
  const toml = fs.readFileSync(path.join(ROOT, "netlify.toml"), "utf8");
  assert.match(toml, /for = "\/next-steps\/\*"\s*\[headers\.values\]\s*X-Robots-Tag = "noindex, nofollow"\s*Referrer-Policy = "strict-origin"/);
});
