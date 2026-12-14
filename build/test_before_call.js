"use strict";
// "Before your call" pop-up (build/before-call.js): opens only on Calendly's booking event on /next-steps/.
// Run: node --test build/test_before_call.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");

const ROOT = path.join(__dirname, "..");
function gen(args, env) {
  const r = spawnSync("python3", [path.join(ROOT, "build", "gen.py")].concat(args || []), { cwd: ROOT, encoding: "utf8", env: Object.assign({}, process.env, env || {}) });
  return r;
}
const built = gen();
assert.equal(built.status, 0, built.stderr);
const HTML = fs.readFileSync(path.join(ROOT, "dist", "next-steps", "index.html"), "utf8");
const SITE = JSON.parse(fs.readFileSync(path.join(ROOT, "content", "site.json"), "utf8"));
const BCV = SITE.before_call_video;

function popupScript(html) {
  const m = (html || HTML).match(/<script>(\/\* "Before your call" video pop-up.*?)<\/script>/s);
  return m && m[1];
}

// ---- a tiny DOM, just enough for the pop-up ----
function makeDom(opts) {
  opts = opts || {};
  const doc = { activeElement: null, listeners: {} };
  class El {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.attrs = {}; this.children = []; this.parent = null; this.listeners = {}; this.style = {}; this._text = ""; this._html = "";
      const self = this; this.classList = { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); }, contains(c) { return this.set.has(c); }, toggle(c, on) { on ? this.set.add(c) : this.set.delete(c); } };
      if (this.tagName === "VIDEO") { this.muted = false; this.defaultMuted = false; this.currentTime = 0; this.plays = 0; this.paused = true;
        this.play = () => { self.plays++; self.paused = false; return opts.autoplayBlocked && self.muted ? Promise.reject(new Error("NotAllowedError")) : Promise.resolve(); };
        this.pause = () => { self.paused = true; }; } }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    hasAttribute(k) { return k in this.attrs; }
    get hidden() { return "hidden" in this.attrs; }
    set hidden(v) { if (v) this.attrs.hidden = ""; else delete this.attrs.hidden; }
    get id() { return this.attrs.id || ""; }
    set textContent(v) { this._text = String(v); this.children = []; }
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
    set innerHTML(v) { this._html = String(v); }
    get innerHTML() { return this._html; }
    appendChild(c) { c.parent = this; this.children.push(c); return c; }
    addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
    fire(t, ev) { ev = Object.assign({ target: this, preventDefault() { ev.prevented = true; } }, ev || {}); (this.listeners[t] || []).forEach((f) => f(ev)); return ev; }
    click() { return this.fire("click"); }
    focus() { doc.activeElement = this; }
    contains(n) { for (; n; n = n.parent) if (n === this) return true; return false; }
    all() { return this.children.reduce((a, c) => a.concat([c], c.all ? c.all() : []), []); }
    querySelectorAll() { return this.all().filter((n) => n.tagName === "BUTTON" || (n.tagName === "VIDEO" && n.hasAttribute("controls"))); }
  }
  const text = (s) => ({ textContent: s, parent: null, all() { return []; } });
  doc.createElement = (t) => new El(t);
  doc.createTextNode = text;
  doc.head = new El("head"); doc.body = new El("body"); doc.documentElement = new El("html");
  doc.documentElement.clientWidth = 1265;
  doc.documentElement.appendChild(doc.head); doc.documentElement.appendChild(doc.body);
  const booked = new El("p"); booked.attrs.id = "ns-booked"; doc.body.appendChild(booked);
  const pageVideo = new El("video"); pageVideo.attrs.id = "ns-v"; pageVideo.paused = false; doc.body.appendChild(pageVideo);
  const iframe = new El("iframe"); doc.body.appendChild(iframe);
  doc.getElementById = (id) => doc.documentElement.all().find((n) => n.attrs && n.attrs.id === id) || null;
  doc.addEventListener = (t, fn) => { (doc.listeners[t] = doc.listeners[t] || []).push(fn); };
  doc.removeEventListener = (t, fn) => { doc.listeners[t] = (doc.listeners[t] || []).filter((f) => f !== fn); };
  doc.activeElement = iframe;
  const win = { listeners: {}, innerWidth: 1280, dataLayer: [{ event: "gtm.js" }],
    addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
    matchMedia() { return { matches: !!opts.reduce }; } };
  if (opts.booked) win.FSHO_BOOKED = opts.booked;
  const ctx = vm.createContext({ window: win, document: doc });
  vm.runInContext(popupScript(), ctx);
  const post = (origin, data) => (win.listeners.message || []).forEach((f) => f({ origin, data }));
  const dialog = () => doc.documentElement.all().find((n) => n.attrs && n.attrs.role === "dialog");
  const find = (cls) => doc.documentElement.all().find((n) => n.attrs && n.attrs.class === cls);
  return { doc, win, post, dialog, find, booked, pageVideo, iframe };
}
function key(d, init) { const ev = Object.assign({ prevented: false, preventDefault() { ev.prevented = true; } }, init); (d.doc.listeners.keydown || []).forEach((f) => f(ev)); return ev; }
const tick = () => new Promise((r) => setTimeout(r, 0));
const BOOKED = { event: "calendly.event_scheduled", payload: { event: { uri: "x" }, invitee: { uri: "y" } } };

test("the pop-up script is on /next-steps/ with the site.json config and no video tag at load", () => {
  assert.ok(popupScript(), "pop-up script missing");
  assert.ok(HTML.includes('"mp4":"' + BCV.mp4 + '"'));
  assert.ok(!HTML.includes(BCV.mp4 + '" type'), "no <source> for the pop-up video in the HTML");
  assert.ok(!/<link[^>]+before-your-call/.test(HTML), "nothing preloads the pop-up video or poster");
  assert.ok(fs.existsSync(path.join(ROOT, "dist", BCV.mp4.slice(1))));
  assert.ok(fs.existsSync(path.join(ROOT, "dist", BCV.poster.slice(1))));
  for (const rel of ["index.html", "sell-your-house-for-cash/index.html", "our-company/index.html", "thank-you/index.html"]) {
    assert.equal(popupScript(fs.readFileSync(path.join(ROOT, "dist", rel), "utf8")), null, rel);
  }
  const src = fs.readFileSync(path.join(ROOT, "build", "before-call.js"), "utf8").replace(/\/\*.*?\*\//gs, "");
  for (const bad of ["gtag(", "$wc_leads", "fbq(", "sessionStorage", "localStorage", "fetch(", "XMLHttpRequest"]) assert.ok(!src.includes(bad), bad);
});

test("nothing happens before the booking event, and other origins or events are ignored", () => {
  const d = makeDom();
  assert.equal(d.dialog(), undefined);
  d.post("https://evil.example", BOOKED);
  d.post("https://calendly.com", { event: "calendly.date_and_time_selected" });
  d.post("https://calendly.com", "calendly.event_scheduled");
  assert.equal(d.dialog(), undefined);
  assert.equal(d.doc.head.children.length, 0, "no styles injected");
  assert.equal(JSON.stringify(d.win.dataLayer), JSON.stringify([{ event: "gtm.js" }]));
});

test("booking opens an accessible dialog that plays muted, with Tap for sound", async () => {
  const d = makeDom();
  d.post("https://calendly.com", BOOKED);
  const dlg = d.dialog();
  assert.ok(dlg);
  assert.equal(dlg.getAttribute("aria-modal"), "true");
  const h = d.doc.getElementById(dlg.getAttribute("aria-labelledby"));
  assert.equal(h.tagName, "H2"); assert.equal(h.textContent, "Before your call");
  assert.equal(d.doc.activeElement, dlg, "focus moves into the dialog");
  assert.ok(d.doc.documentElement.classList.contains("bcv-lock"), "page scroll locked");
  assert.equal(d.doc.body.style.paddingRight, "15px", "scrollbar gap kept so nothing shifts");
  const v = dlg.all().find((n) => n.tagName === "VIDEO");
  assert.equal(v.muted, true); assert.equal(v.plays, 1);
  assert.equal(v.getAttribute("playsinline"), "");
  assert.ok(!v.hasAttribute("controls"), "own buttons, not native controls (they swallow Esc and Tab)");
  assert.equal(d.find("bcv-i bcv-pp").getAttribute("aria-label"), "Pause video");
  assert.equal(d.find("bcv-i bcv-mu").getAttribute("aria-label"), "Turn sound on");
  assert.equal(v.getAttribute("poster"), BCV.poster);
  assert.equal(v.children.find((n) => n.tagName === "SOURCE").getAttribute("src"), BCV.mp4);
  assert.equal(v.children.some((n) => n.tagName === "TRACK"), !!BCV.vtt);
  assert.equal(d.pageVideo.paused, true, "Sarah's page video is paused");
  assert.equal(JSON.stringify(d.win.dataLayer.slice(1)), JSON.stringify([{ event: "before_call_video_open", bcv_source: "embed" }]));
  await tick();
  const snd = d.find("bcv-b");
  assert.equal(snd.hidden, false); assert.ok(snd.innerHTML.includes("Tap for sound"));
  assert.equal(d.find("bcv-big").hidden, true);
  v.fire("playing");
  snd.click();
  assert.equal(v.muted, false); assert.equal(v.currentTime, 0);
  assert.equal(d.find("bcv-i bcv-mu").getAttribute("aria-label"), "Turn sound off");
  assert.equal(d.doc.activeElement, d.find("bcv-i bcv-pp"), "focus moves to the play/pause button");
  assert.equal(snd.hidden, true);
  d.find("bcv-i bcv-pp").click(); assert.equal(v.paused, true); v.fire("pause");
  assert.equal(d.find("bcv-i bcv-pp").getAttribute("aria-label"), "Play video");
  d.find("bcv-i bcv-pp").click(); assert.equal(v.paused, false);
  v.fire("playing"); v.fire("ended"); v.fire("ended");
  assert.equal(JSON.stringify(d.win.dataLayer.slice(1).map((x) => x.event)), JSON.stringify(["before_call_video_open", "before_call_video_play", "before_call_video_complete"]));
  for (const x of d.win.dataLayer.slice(1)) { assert.equal(Object.keys(x).join(), "event,bcv_source", "no extra (personal) data"); assert.equal(x.bcv_source, "embed"); }
});

test("Esc closes, pauses, unlocks, returns focus, offers a replay, and a second booking event does not reopen", async () => {
  const d = makeDom();
  d.booked.hidden = false;
  d.post("https://calendly.com", BOOKED);
  await tick();
  const ov = d.doc.getElementById("bcv"), v = d.dialog().all().find((n) => n.tagName === "VIDEO");
  const ev = key(d, { key: "Escape" });
  assert.ok(ev.prevented);
  assert.equal(ov.hidden, true); assert.equal(v.paused, true);
  assert.ok(!d.doc.documentElement.classList.contains("bcv-lock")); assert.equal(d.doc.body.style.paddingRight, "");
  assert.equal(d.doc.activeElement, d.booked, "focus lands on the booked note (it was in the Calendly iframe)");
  const re = d.doc.getElementById("bcv-re"); assert.ok(re);
  d.post("https://calendly.com", BOOKED);
  assert.equal(ov.hidden, true, "no second pop-up");
  re.click(); assert.equal(ov.hidden, false, "replay reopens it");
  d.find("bcv-x").click(); assert.equal(ov.hidden, true, "X closes");
  re.click(); d.find("bcv-done").click(); assert.equal(ov.hidden, true, "Close video closes");
  re.click(); ov.fire("click", { target: ov }); assert.equal(ov.hidden, true, "backdrop closes");
});

test("focus returns to the element that had it, when that is on the page", () => {
  const d = makeDom();
  const btn = d.doc.createElement("button"); d.doc.body.appendChild(btn); btn.focus();
  d.post("https://calendly.com", BOOKED);
  d.find("bcv-x").click();
  assert.equal(d.doc.activeElement, btn);
});

test("Tab and Shift+Tab stay inside the dialog", async () => {
  const d = makeDom();
  d.post("https://calendly.com", BOOKED);
  await tick();
  const ov = d.doc.getElementById("bcv"), x = d.find("bcv-x"), fin = d.find("bcv-done");
  fin.focus(); let ev = key(d, { key: "Tab" });
  assert.ok(ev.prevented); assert.equal(d.doc.activeElement, x);
  x.focus(); ev = key(d, { key: "Tab", shiftKey: true });
  assert.ok(ev.prevented); assert.equal(d.doc.activeElement, fin);
  d.dialog().focus(); key(d, { key: "Tab", shiftKey: true });
  assert.equal(d.doc.activeElement, fin);
  // Focus escaping to the page (the Calendly iframe) is pulled back.
  (d.doc.listeners.focusin || []).forEach((f) => f({ target: d.iframe }));
  assert.equal(d.doc.activeElement, d.dialog());
});

test("blocked autoplay shows the big play button, which plays with sound", async () => {
  const d = makeDom({ autoplayBlocked: true });
  d.post("https://calendly.com", BOOKED);
  await tick();
  const big = d.find("bcv-big"), v = d.dialog().all().find((n) => n.tagName === "VIDEO");
  assert.equal(big.hidden, false);
  assert.ok(d.find("bcv-b").innerHTML.includes("Play video with sound"));
  big.click();
  assert.equal(v.muted, false); assert.equal(v.plays, 2); assert.equal(big.hidden, true);
});

test("reduced motion: no animation class and no autoplay, a play button instead", () => {
  const d = makeDom({ reduce: true });
  d.post("https://calendly.com", BOOKED);
  const ov = d.doc.getElementById("bcv"), v = d.dialog().all().find((n) => n.tagName === "VIDEO");
  assert.ok(!ov.classList.contains("anim"));
  assert.equal(v.plays, 0); assert.equal(d.find("bcv-big").hidden, false);
});

test("enabled false removes the pop-up, and a missing video file fails the build check", () => {
  const sj = path.join(ROOT, "content", "site.json"), orig = fs.readFileSync(sj, "utf8");
  try {
    const off = JSON.parse(orig); off.before_call_video.enabled = false;
    fs.writeFileSync(sj, JSON.stringify(off, null, 2) + "\n");
    assert.equal(gen().status, 0);
    assert.equal(popupScript(fs.readFileSync(path.join(ROOT, "dist", "next-steps", "index.html"), "utf8")), null);
    const bad = JSON.parse(orig); bad.before_call_video.mp4 = "/video/missing.mp4"; bad.before_call_video.poster = "/nope.webp";
    fs.writeFileSync(sj, JSON.stringify(bad, null, 2) + "\n");
    const r = gen(["--check"]);
    assert.notEqual(r.status, 0);
    assert.match(r.stdout + r.stderr, /before_call_video\.mp4: \/video\/missing\.mp4 is not in content\/video\//);
    assert.match(r.stdout + r.stderr, /before_call_video\.poster: \/nope\.webp must be a \.webp in content\/media\//);
  } finally {
    fs.writeFileSync(sj, orig);
    assert.equal(gen().status, 0);
  }
});

// ---- Calendly redirect path (Dec 14): window.FSHO_BOOKED comes from build/booked-head.js ----
const REDIRECT = { source: "redirect", seen: false, framed: false, start: "2026-12-15T17:00:00Z" };

test("captions: Andrew's .vtt as an English captions track with no default (off), CC toggle starts off", () => {
  assert.equal(BCV.vtt, "/video/before-your-call-v1.vtt");
  assert.equal(BCV.poster, "/before-your-call-poster-v2.webp");
  const vtt = fs.readFileSync(path.join(ROOT, "content", BCV.vtt), "utf8");
  assert.ok(vtt.startsWith("WEBVTT"));
  assert.ok(!/@|https?:\/\//.test(vtt), "no emails or links in the captions");
  assert.ok(fs.existsSync(path.join(ROOT, "dist", BCV.vtt.slice(1))));
  const d = makeDom();
  d.post("https://calendly.com", BOOKED);
  const v = d.dialog().all().find((n) => n.tagName === "VIDEO");
  const tr = v.children.find((n) => n.tagName === "TRACK");
  assert.deepEqual([tr.getAttribute("kind"), tr.getAttribute("srclang"), tr.getAttribute("label"), tr.getAttribute("src")], ["captions", "en", "English", BCV.vtt]);
  assert.equal(tr.hasAttribute("default"), false, "captions off by default (burned in)");
  assert.equal(d.find("bcv-i bcv-cc").getAttribute("aria-pressed"), "false");
});

test("redirect: opens on load, muted autoplay with Tap for sound, events tagged redirect, a later embed event does not reopen", async () => {
  const d = makeDom({ booked: REDIRECT });
  d.booked.hidden = false;
  const dlg = d.dialog();
  assert.ok(dlg, "opened without any Calendly message");
  const v = dlg.all().find((n) => n.tagName === "VIDEO");
  assert.equal(v.muted, true); assert.equal(v.plays, 1);
  await tick();
  assert.equal(d.find("bcv-b").hidden, false); assert.ok(d.find("bcv-b").innerHTML.includes("Tap for sound"));
  v.fire("playing");
  assert.equal(JSON.stringify(d.win.dataLayer.slice(1)), JSON.stringify([{ event: "before_call_video_open", bcv_source: "redirect" }, { event: "before_call_video_play", bcv_source: "redirect" }]));
  key(d, { key: "Escape" });
  assert.equal(d.doc.activeElement, d.booked, "focus lands on the booked note");
  assert.ok(d.doc.getElementById("bcv-re"));
  d.post("https://calendly.com", BOOKED);
  assert.equal(d.doc.getElementById("bcv").hidden, true, "no second pop-up");
});

test("redirect after the embed already opened it: no auto-open, just the replay link; framed: nothing", () => {
  let d = makeDom({ booked: Object.assign({}, REDIRECT, { seen: true }) });
  assert.equal(d.dialog(), undefined);
  assert.ok(d.doc.getElementById("bcv-re"), "replay link offered");
  assert.equal(JSON.stringify(d.win.dataLayer), JSON.stringify([{ event: "gtm.js" }]));
  d.doc.getElementById("bcv-re").click();
  assert.ok(d.dialog()); assert.equal(d.win.dataLayer[1].bcv_source, "redirect");
  d = makeDom({ booked: Object.assign({}, REDIRECT, { framed: true }) });
  assert.equal(d.dialog(), undefined); assert.equal(d.doc.getElementById("bcv-re"), null);
});
