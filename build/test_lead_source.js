"use strict";
// Lead-source split (DRAFT). Code-only checks: no network, no live submissions.
// 1) firstTouchSource unit cases. 2) A differential run of the same visitor flow through the
// producer on main and through this branch: every edge call, the Zap hook body and the reserve
// payload are identical except for the two new park fields.
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const branch = require("../netlify/functions/intake-producer.js");
// The baseline is the producer as it is on origin/main (override with PRODUCER_MAIN=/path/to/copy.js).
// Without git history (for example a shallow build) the differential part is skipped, the unit part still runs.
let mainPath = process.env.PRODUCER_MAIN || path.join(os.tmpdir(), "producer-main-baseline.js");
if (!process.env.PRODUCER_MAIN) {
  try {
    const src = require("child_process").execFileSync("git", ["show", "origin/main:netlify/functions/intake-producer.js"], { cwd: path.join(__dirname, ".."), stdio: ["ignore", "pipe", "ignore"] });
    fs.writeFileSync(mainPath, src);
  } catch (e) { mainPath = ""; }
}
const main = mainPath && fs.existsSync(mainPath) ? require(mainPath) : null;

const env = { INTAKE_HMAC_KEY_V1: "dummy-hmac-key", INTAKE_HMAC_KID: "kid-test", INTAKE_EDGE_BASE_URL: "https://edge.example.test/functions/v1", INTAKE_ZAP_HOOK_URL: "https://hooks.example.test/catch" };
const INTAKE = "11111111-1111-4111-8111-111111111111", BINDING = "22222222-2222-4222-8222-222222222222", OWNER = "33333333-3333-4333-8333-333333333333", RES = "44444444-4444-4444-8444-444444444444";

// --- 1. unit cases ---
const f = branch.firstTouchSource;
assert.deepEqual(f(undefined), {});
assert.deepEqual(f({}), {});
assert.deepEqual(f({ visits: [] }), {});
assert.deepEqual(f({ visits: [{ q: {}, t: 1 }] }), {}, "a visit without a landing URL sends nothing (CRM files it Unknown)");
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/", r: "" }] }), { landing_page: "https://fsho.co/" }, "landing page, no referrer = Direct");
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/", r: "https://www.google.com/" }] }), { landing_page: "https://fsho.co/", referrer: "https://www.google.com/" });
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/sell-your-house-fast/?utm_term=x#top", r: "https://www.bing.com/search?q=sell+my+house&form=1#a" }] }),
  { landing_page: "https://fsho.co/sell-your-house-fast/?utm_term=x", referrer: "https://www.bing.com/search" }, "referrer keeps origin and path only; landing page keeps its query, not the fragment");
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/", r: "javascript:alert(1)" }] }), { landing_page: "https://fsho.co/" });
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/", r: "android-app://com.google.android.googlequicksearchbox/https/www.google.com?x=1" }] }), { landing_page: "https://fsho.co/", referrer: "android-app://com.google.android.googlequicksearchbox/https/www.google.com" });
assert.deepEqual(f({ visits: [{ h: "android-app://x", r: "https://www.google.com/" }] }), {}, "a landing page must be http(s)");
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/", r: "data:text/html,hi" }] }), { landing_page: "https://fsho.co/" });
assert.deepEqual(f({ visits: [{ h: "javascript:1", r: "https://x.test/" }] }), {});
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/\u0000<b>", r: "https://a.test/<x>" }] }), { landing_page: "https://fsho.co/b", referrer: "https://a.test/x" });
assert.equal(f({ visits: [{ h: "https://fsho.co/" + "a".repeat(600), r: "" }] }).landing_page.length, 500, "over-long values are capped at 500, the edge limit");
assert.deepEqual(f({ visits: [{ h: "https://fsho.co/", r: "https://fsho.co/how-it-works/" }, { h: "https://fsho.co/x", r: "https://www.google.com/" }] }),
  { landing_page: "https://fsho.co/", referrer: "https://fsho.co/how-it-works/" }, "first visit only; the CRM treats an own-site referrer as Unknown");
assert.deepEqual(f({ visits: "nope" }), {});
assert.deepEqual(f(null), {});

// --- 2. differential flow ---
function json(status, body) { return { status, headers: { get: () => "" }, json: async () => body }; }
function ev(op, fields, jar) { return { httpMethod: "POST", headers: { cookie: jar || "", "x-nf-client-connection-ip": "203.0.113.7" }, body: JSON.stringify(Object.assign({ op }, fields || {})) }; }
const cookie = (res) => String(res.headers["set-cookie"] || "").split(";")[0];

async function run(producer, touch, addressPartials) {
  const calls = [];
  const fake = async (url, init) => {
    const body = init && init.body ? JSON.parse(init.body) : {};
    calls.push({ url: String(url), body });
    if (String(url).endsWith("/mint")) return json(200, { ok: true, intake_id: INTAKE, session_binding: BINDING, kid: "kid-test" });
    if (String(url) === env.INTAKE_ZAP_HOOK_URL) return json(200, { ok: true });
    if (String(url).endsWith("/claim")) return json(200, { ok: true, claimed: true, tier: "hot", status: "late_hot", owner_token: OWNER, session_binding: BINDING });
    if (String(url).endsWith("/reserve")) return json(200, { ok: true, status: "dispatch_intended_committed", reservation_id: RES, reservation_generation: 1, owner_token: OWNER, session_binding: BINDING });
    return json(200, { ok: true, status: "saved", geocode_status: "ok" });
  };
  const e = Object.assign({}, env, addressPartials ? { INTAKE_ADDRESS_PARTIALS: "1" } : {});
  const deps = { env: e, fetch: fake, now: () => 1700000000000, retryMs: 0 };
  let jar = "";
  const step = async (op, fields) => { const r = await producer.handle(ev(op, fields, jar), deps); assert.equal(r.statusCode, 200, op + " " + r.body); jar = cookie(r) || jar; return r; };
  if (addressPartials) await step("park_address", { address_line: "1 Main St, Akron, OH 44301", touch });
  await step("park", { full_name: "Ada Lovelace", address_line: "1 Main St, Akron, OH 44301", phone: "(555) 010-0199", email: "ada@example.com", consent: true, gclid: "", touch });
  await step("answer", { question: "type", answer: "sfh", touch });
  await step("answer", { question: "ownership", answer: "sole_owner", touch });
  await step("claim", { by: "promote", touch });
  await step("enrich", { enrichment: { occupancy: "vacant" }, touch });
  await step("reserve", { stage: "final", destination: "crm_create", touch });
  return calls;
}

// Everything that varies by random ids or by the payload digest is blanked before comparing.
function norm(call) {
  const c = JSON.parse(JSON.stringify(call));
  if (c.body.owner_token) c.body.owner_token = "-";
  if (c.body.envelope) { ["event_id", "sig", "payload_sha256"].forEach((k) => { c.body.envelope[k] = "-"; }); }
  return c;
}

async function differential(label, touch, addressPartials, expectNew) {
  if (!main) { console.log("skip differential (no main copy at " + mainPath + ")"); return; }
  const a = await run(main, touch, addressPartials);
  const b = await run(branch, touch, addressPartials);
  assert.equal(a.length, b.length, label + ": same number of calls");
  let changed = 0;
  a.forEach((call, i) => {
    const x = norm(call), y = norm(b[i]);
    assert.equal(x.url, y.url, label + " url " + i);
    const isPark = /\/park(\/park)?$|\/park$/.test(x.url) || x.url.endsWith("/intake-park/park");
    if (isPark && expectNew) {
      assert.deepEqual(Object.keys(y.body.payload).filter((k) => !(k in x.body.payload)).sort(), Object.keys(expectNew).sort(), label + ": only the new fields are added");
      Object.keys(expectNew).forEach((k) => assert.equal(y.body.payload[k], expectNew[k]));
      Object.keys(expectNew).forEach((k) => { delete y.body.payload[k]; });
      changed += 1;
    }
    assert.deepEqual(y, x, label + " call " + i + " (" + x.url + ") is unchanged");
  });
  assert.equal(changed > 0, !!expectNew, label + ": new fields appear on the park step only");
  const hookBody = b.find((c) => c.url === env.INTAKE_ZAP_HOOK_URL).body;
  const hookMain = a.find((c) => c.url === env.INTAKE_ZAP_HOOK_URL).body;
  assert.deepEqual(hookBody, hookMain, label + ": Zap hook body is identical");
  const reserveB = b.find((c) => c.url.endsWith("/reserve")).body, reserveA = a.find((c) => c.url.endsWith("/reserve")).body;
  assert.deepEqual(reserveB.payload, reserveA.payload, label + ": reserve payload is identical");
  // Signed payloads still verify.
  const crypto = require("crypto");
  b.filter((c) => c.body.envelope).forEach((c) => assert.equal(c.body.envelope.payload_sha256, crypto.createHash("sha256").update(branch.canonicalJson(c.body.payload)).digest("hex")));
}

(async () => {
  const google = [{ h: "https://fsho.co/", r: "https://www.google.com/", q: {}, t: 1700000000000, u: "Mozilla/5.0 (iPhone)" }];
  const direct = [{ h: "https://fsho.co/", r: "", q: {}, t: 1700000000000, u: "Mozilla/5.0 (iPhone)" }];
  const paid = [{ h: "https://fsho.co/sell-your-house-fast/?utm_source=google&utm_medium=cpc&gclid=abc", r: "https://www.google.com/", q: { gclid: "abc", utm_source: "google", utm_medium: "cpc" }, t: 1700000000000 }];
  await differential("google organic", { visits: google }, false, { landing_page: "https://fsho.co/", referrer: "https://www.google.com/" });
  await differential("direct", { visits: direct }, false, { landing_page: "https://fsho.co/" });
  await differential("paid", { visits: paid }, false, { landing_page: paid[0].h, referrer: "https://www.google.com/" });
  await differential("partials on, google", { visits: google }, true, { landing_page: "https://fsho.co/", referrer: "https://www.google.com/" });
  await differential("no touch", undefined, false, null);
  await differential("empty visits", { visits: [] }, false, null);
  console.log("lead source tests passed");
})().catch((e) => { console.error(e); process.exit(1); });
