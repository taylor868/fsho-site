"use strict";
/* Ownership-length gate (Taylor, Dec 22, 2026). No network: mock adapter and stubbed fetch only. */
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const flow = require("./two-stage.js");
const producer = require("../netlify/functions/intake-producer.js");

const CONTACT = { name: "ZZTEST Ownership Gate", phone: "5550100199", email: "zztest.owned@example.com", consent: true };
function memory() {
  const data = Object.create(null);
  return { getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v); }, removeItem: (k) => { delete data[k]; } };
}
function session() {
  const adapter = flow.createMockAdapter();
  const dataLayer = [];
  const wcCalls = [];
  const pixelCalls = [];
  globalThis.FSHOPixels = { onReserved: (id) => pixelCalls.push(id) };
  const s = flow.createFlow(adapter, { loaded: false, load() { this.loaded = true; } }, {
    search: "?gclid=TESTGATE", localStorage: memory(), sessionStorage: memory(), dataLayer, publicForm: true, wcFormSetId: "209270",
    wcHost: { $wc_leads: { track: { form(id, fields) { wcCalls.push({ id, fields }); } } } },
    page: { href: "https://fsho.co/", path: "/", hostname: "fsho.co", referrer: "", now: 1700000000000 }
  });
  return { s, adapter, dataLayer, wcCalls, pixelCalls };
}
const events = (dl) => dl.map((e) => e.event);
async function toOwner(s, type, owner) {
  await s.submitAddress("100 Example Ave, Springfield, IL 62701");
  await s.submitContact(Object.assign({ address: "100 Example Ave, Springfield, IL 62701" }, CONTACT));
  await s.answer("type", type || "sfh");
  await s.answer("ownership", owner || "sole_owner");
}
async function finishOptional(s) {
  for (const [q, v] of [["occupancy", "owner_occupied"], ["condition", "good"], ["listed", "not_listed"], ["timeline", "30d"]]) await s.answer(q, v);
}

test("options: four buttons, unambiguous at 8 years", () => {
  const [label, opts] = flow.QUESTIONS.ownership_length;
  assert.equal(label, "How long have you owned the home?");
  assert.deepEqual(opts, [["owned_under_2y", "Less than 2 years"], ["owned_2_7y", "2\u20137 years"], ["owned_8_15y", "8\u201315 years"], ["owned_15y_plus", "15+ years"]]);
});

test("owner = yes no longer converts: waits on the required ownership-length question", async () => {
  const { s, adapter, dataLayer } = session();
  await toOwner(s);
  assert.equal(s.state.stage, "q_owned_years");
  assert.deepEqual(events(dataLayer), ["seller_form_partial"]);
  assert.equal(adapter.log.filter((r) => r.op === "reserve").length, 1, "Hot reserve (CRM lead) still happens at owner = yes");
  assert.equal((await s.skip()).error, "skip_only_during_enrich", "no Skip on the gate");
});

test("8+ years: seller_form_partial -> seller_form_completed once, answer recorded, optional screens add nothing", async () => {
  for (const v of ["owned_8_15y", "owned_15y_plus"]) {
    const { s, adapter, dataLayer, wcCalls, pixelCalls } = session();
    await toOwner(s, "multi_2_4", "decision_maker");
    await s.answer("ownership_length", v);
    assert.deepEqual(events(dataLayer), ["seller_form_partial", "seller_form_completed"]);
    assert.equal(s.state.stage, "enrich");
    const rec = adapter.log.filter((r) => r.op === "answer").map((r) => [r.req.question, r.req.answer]);
    assert.deepEqual(rec[rec.length - 1], ["ownership_length", v]);
    await finishOptional(s);
    assert.equal(s.state.stage, "thanks");
    assert.equal(dataLayer.filter((e) => e.event === "seller_form_completed").length, 1);
    assert.equal(dataLayer.filter((e) => e.event === "seller_form_low_intent").length, 0);
    assert.equal(wcCalls.length, 1);
    assert.equal(pixelCalls.length, 1);
    const enrich = adapter.log.find((r) => r.op === "enrich").req.enrichment;
    assert.equal("equity" in enrich || "ownership_length" in enrich, false, "enrichment unchanged");
  }
});

test("under 8 years: seller_form_low_intent, zero seller_form_completed, still Hot in the CRM", async () => {
  for (const v of ["owned_under_2y", "owned_2_7y"]) {
    const { s, adapter, dataLayer, wcCalls, pixelCalls } = session();
    await toOwner(s);
    await s.answer("ownership_length", v);
    assert.deepEqual(events(dataLayer), ["seller_form_partial", "seller_form_low_intent"]);
    assert.equal(dataLayer[1].reason, "owned_under_8y");
    assert.equal(dataLayer[1].transaction_id, s.state.leadId);
    assert.equal(dataLayer[1].gclid, "TESTGATE");
    assert.equal(s.state.branch, "hot");
    assert.equal(s.state.downstream, "zap_hot");
    assert.equal(adapter.log.filter((r) => r.op === "reserve").length, 1);
    await finishOptional(s);
    assert.equal(s.state.stage, "thanks");
    assert.deepEqual(events(dataLayer), ["seller_form_partial", "seller_form_low_intent"]);
    assert.equal(wcCalls.length, 0, "no WhatConverts form lead for low intent");
    assert.equal(pixelCalls.length, 0, "no Meta/OpenAI/ClickCease lead pixels for low intent");
    await s.answer("ownership_length", "owned_15y_plus");
    assert.equal(dataLayer.filter((e) => e.event === "seller_form_completed").length, 0, "cannot flip to a conversion afterwards");
  }
});

test("drop-off after owner, before ownership length: seller_form_partial only", async () => {
  const { s, dataLayer } = session();
  await toOwner(s);
  assert.deepEqual(events(dataLayer), ["seller_form_partial"]);
  const bad = await s.answer("ownership_length", "owned_3y");
  assert.equal(bad.ok, false);
  assert.equal(s.state.stage, "q_owned_years");
  assert.deepEqual(events(dataLayer), ["seller_form_partial"]);
});

test("disqualified paths unchanged: quiet property and non-owner fire seller_form_disqualified, no gate", async () => {
  const a = session();
  await a.s.submitContact(Object.assign({ address: "100 Example Ave" }, CONTACT));
  await a.s.answer("type", "condo");
  assert.deepEqual(events(a.dataLayer), ["seller_form_partial", "seller_form_disqualified"]);
  assert.equal(a.dataLayer[1].reason, "quiet_property");
  const b = session();
  await b.s.submitContact(Object.assign({ address: "100 Example Ave" }, CONTACT));
  await b.s.answer("type", "sfh");
  await b.s.answer("ownership", "no");
  assert.deepEqual(events(b.dataLayer), ["seller_form_partial", "seller_form_disqualified"]);
  assert.equal(b.dataLayer[1].reason, "not_owner");
  assert.notEqual(b.s.state.stage, "q_owned_years");
});

test("conversionName needs all three passes", () => {
  assert.equal(flow.conversionName({ type: "sfh", ownership: "sole_owner", ownership_length: "owned_8_15y" }), "seller_form_completed");
  assert.equal(flow.conversionName({ type: "sfh", ownership: "sole_owner", ownership_length: "owned_2_7y" }), "seller_form_low_intent");
  assert.equal(flow.conversionName({ type: "sfh", ownership: "sole_owner" }), "");
  assert.equal(flow.conversionName({ type: "condo", ownership: "sole_owner", ownership_length: "owned_15y_plus" }), "");
});

test("/next-steps/ redirect accepts seller_form_low_intent and does not wait for WhatConverts then", () => {
  const src = fs.readFileSync(path.join(__dirname, "next-redirect.js"), "utf8");
  assert.match(src, /dl\[i\]\.event === "seller_form_low_intent"/);
  assert.match(src, /if \(!completed && lowIntentOnly\(\)\) return true;/);
});

test("producer stores ownership_length under equity and rejects bad values", async () => {
  const calls = [];
  const fake = async (url, init) => {
    const body = init && init.body ? JSON.parse(init.body) : {};
    calls.push({ url: String(url), body });
    const ok = (b) => ({ status: 200, ok: true, headers: { get: () => null }, json: async () => b, text: async () => JSON.stringify(b) });
    if (String(url).endsWith("/mint")) return ok({ ok: true, intake_id: "11111111-1111-4111-8111-111111111111", session_binding: "22222222-2222-4222-8222-222222222222", kid: "kid-test" });
    return ok({ ok: true, status: String(url).endsWith("/park") ? "parked" : "saved" });
  };
  const env = { INTAKE_HMAC_KEY_V1: "dummy-hmac-key", INTAKE_HMAC_KID: "kid-test", INTAKE_EDGE_BASE_URL: "https://edge.example.test/functions/v1", INTAKE_ZAP_HOOK_URL: "https://hooks.example.test/catch" };
  const deps = { env, fetch: fake, now: () => 1700000000000, retryMs: 0 };
  const ev = (op, fields, jar) => ({ httpMethod: "POST", headers: { cookie: jar || "", "x-nf-client-connection-ip": "203.0.113.7" }, body: JSON.stringify(Object.assign({ op }, fields)) });
  const parked = await producer.handle(ev("park", { full_name: "ZZTEST Gate", address_line: "1 Main St", phone: "5550100199", email: "zz@example.com" }), deps);
  const jar = String(parked.headers["set-cookie"] || "").split(";")[0];
  const saved = await producer.handle(ev("answer", { question: "ownership_length", answer: "owned_2_7y" }, jar), deps);
  assert.equal(saved.statusCode, 200);
  const sent = calls.filter((c) => c.url.endsWith("/answer")).pop();
  assert.equal(sent.body.payload.question, "equity");
  assert.equal(sent.body.payload.answer, "owned_2_7y");
  // Old PR #76 values from a cached tab are still stored.
  for (const v of ["owned_under_2y", "owned_8_15y", "owned_15y_plus", "owned_2_4y", "owned_5_10y", "owned_10y_plus"]) {
    const ok = await producer.handle(ev("answer", { question: "ownership_length", answer: v }, jar), deps);
    assert.equal(ok.statusCode, 200, v);
    const row = calls.filter((c) => c.url.endsWith("/answer")).pop();
    assert.deepEqual([row.body.payload.question, row.body.payload.answer], ["equity", v]);
  }
  // Old 5-year values are no longer offered by the form, and are not treated as 8+ answers.
  for (const v of ["owned_2_4y", "owned_5_10y", "owned_10y_plus"]) {
    const { s, dataLayer } = session();
    await toOwner(s);
    const res = await s.answer("ownership_length", v);
    assert.equal(res.ok, false, v);
    assert.deepEqual(events(dataLayer), ["seller_form_partial"], v);
  }
  const before = calls.length;
  const bad = await producer.handle(ev("answer", { question: "ownership_length", answer: "free_clear" }, jar), deps);
  assert.equal(bad.statusCode, 400);
  const unknown = await producer.handle(ev("answer", { question: "owned_years", answer: "owned_2_4y" }, jar), deps);
  assert.equal(unknown.statusCode, 400);
  assert.equal(calls.length, before, "bad values never reach the edge");
});
