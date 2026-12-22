"use strict";

const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");
const test = require("node:test");
const flow = require("./two-stage.js");
const pixels = require("./pixels.js");
const producer = require("../netlify/functions/intake-producer.js");

const contact = { name: "TEST LEAD", address: "100 Example Ave", phone: "5550100199", email: "test.lead@example.com" };

function run() {
  const tag = { loaded: false, load: function () { this.loaded = true; } };
  const adapter = flow.createMockAdapter();
  return { tag, adapter, session: flow.createFlow(adapter, tag) };
}

test("production never enables test mode, and other builds still need test=1", () => {
  assert.equal(flow.testModeAllowed("production", "?test=1"), false);
  assert.equal(flow.testModeAllowed("production", "?x=1&test=1"), false);
  assert.equal(flow.testModeAllowed("production", ""), false);
  assert.equal(flow.testModeAllowed("production", "?test=2"), false);
  assert.equal(flow.testModeAllowed("local", ""), false);
  assert.equal(flow.testModeAllowed("deploy-preview", "?test=1"), true);
  assert.equal(flow.testModeAllowed("branch-deploy", "?x=1&test=1"), true);
  assert.equal(flow.testModeAllowed("denied", "?test=1"), false);
});

test("hot single-family and multi-family owners fire the tag only after owner=yes", () => {
  for (const property of ["sfh", "multi_2_4"]) {
    for (const owner of ["sole_owner", "all_agree", "decision_maker"]) {
      const { tag, adapter, session } = run();
      assert.equal(session.submitContact(contact).ok, true);
      assert.equal(tag.loaded, false);
      assert.equal(session.state.googleTagFired, false);
      session.answer("type", property);
      assert.equal(tag.loaded, false);
      assert.equal(session.state.downstream, "staying_parked");
      const hot = session.answer("ownership", owner);
      assert.equal(hot.view.branch, "hot");
      assert.equal(hot.view.googleTagFired, true);
      assert.equal(tag.loaded, true);
      assert.equal(hot.view.downstream, "zap_hot");
      session.answer("timeline", "asap");
      assert.equal(session.state.downstream, "zap_hot");
      assert.equal(adapter.log.filter((row) => row.op === "google" && row.fired).length, 1);
      assert.equal(adapter.log[0].op, "park");
      assert.equal(adapter.log[0].crm, false);
    }
  }
});

test("quiet property types go to the self-serve sweep after 3 minutes and never load the tag", () => {
  const qualifier = require("../content/forms/qualifier.json");
  assert.equal(flow.NOT_FIT.headline, qualifier.endings.not_fit.headline);
  assert.equal(flow.NOT_FIT.body, qualifier.endings.not_fit.body);
  assert.equal(flow.CONFIG.townhouse_route, "quiet");
  for (const property of ["townhouse", "condo", "mobile", "land"]) {
    const { tag, session } = run();
    session.submitContact(contact);
    const done = session.answer("type", property);
    assert.equal(done.view.branch, "quiet_property");
    assert.equal(done.view.downstream, "pg_cron_sweep");
    assert.equal(done.view.googleTagFired, false);
    assert.equal(session.state.sorry.headline, flow.NOT_FIT.headline);
    assert.equal(session.state.sorry.body, flow.NOT_FIT.body);
    assert.equal(tag.loaded, false);
    assert.equal(session.answer("ownership", "sole_owner").error, "unexpected_answer");
  }
});

test("a non-owner is logged with no conversion", () => {
  const { tag, session } = run();
  session.submitContact(contact);
  session.answer("type", "sfh");
  assert.equal(tag.loaded, false);
  const done = session.answer("ownership", "no");
  assert.equal(done.view.branch, "quiet_non_owner");
  assert.equal(done.view.downstream, "crm_follow_up");
  assert.equal(done.view.googleTagFired, false);
  assert.equal(tag.loaded, false);
});

test("abandoning after stage 1 is tagged timeout for the 3 minute sweep and does not load the tag", () => {
  const { tag, adapter, session } = run();
  session.submitContact(contact);
  const left = session.abandon();
  assert.equal(left.view.branch, "abandoned");
  assert.equal(left.view.downstream, "self_serve_timeout");
  assert.equal(left.view.googleTagFired, false);
  assert.equal(tag.loaded, false);
  assert.equal(session.answer("type", "sfh").error, "unexpected_answer");
  assert.equal(adapter.log.some((row) => row.op === "park"), true);
  assert.equal(adapter.log.some((row) => row.op === "downstream" && row.path === "self_serve_timeout"), true);
});

test("townhouse stays listed and is quiet unless townhouse_route is hot", () => {
  assert.deepEqual(flow.QUESTIONS.type[1].map(function (opt) { return opt[0]; }), ["sfh", "townhouse", "multi_2_4", "condo", "mobile", "land"]);
  assert.deepEqual(flow.QUESTIONS.ownership[1].map(function (opt) { return opt[0]; }), ["sole_owner", "all_agree", "decision_maker", "no"]);
  assert.equal(flow.QUESTIONS.ownership[2], "We do not work with agents or wholesalers.");
  assert.equal(flow.QUESTIONS.type[2], undefined);
  const flipped = run();
  flipped.session = flow.createFlow(flipped.adapter, flipped.tag, { townhouse_route: "hot" });
  flipped.session.submitContact(contact);
  flipped.session.answer("type", "townhouse");
  assert.equal(flipped.tag.loaded, false);
  const hot = flipped.session.answer("ownership", "sole_owner");
  flipped.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(hot.view.branch, "hot");
  assert.equal(hot.view.downstream, "zap_hot");
  assert.equal(flipped.tag.loaded, true);
});

test("the dry-run source does not call fetch and waits to load the container", () => {
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  assert.equal(src.includes("fetch("), false);
  assert.equal(src.includes("pointerdown"), true);
  assert.equal(src.includes("supabase"), false);
  global.fetch = function () { throw new Error("network"); };
  const { session } = run();
  session.submitContact(contact);
  session.answer("type", "sfh");
  session.answer("ownership", "sole_owner");
  session.answer("ownership_length", "owned_10y_plus");
  session.answer("situation", "repairs");
});

function memory() {
  return flow.memoryStorage();
}

function payloads(adapter) {
  const rows = [];
  adapter.log.forEach((row) => {
    if (row.op === "park") rows.push(row.row);
    if (row.op === "stage") rows.push(row.payload);
  });
  return rows;
}

const CLICK = "?test=1&gclid=G-FIRST&gbraid=GB1&wbraid=WB1&fbclid=FB1&utm_source=google&utm_medium=cpc&utm_campaign=sell&utm_term=cash-offer&utm_content=ad1";

test("click ids and UTMs stick on first touch and ride every stage payload", () => {
  assert.equal(flow.TRACKING.gtm_id, "GTM-TM6JSDLB");
  assert.equal(flow.CONFIG.gtm_id, "GTM-TM6JSDLB");
  assert.equal(flow.CONFIG.use_real_adapter, false);
  assert.equal(flow.TRACKING.ga4, false);
  assert.equal(flow.TRACKING.meta_pixel, false);
  assert.equal(flow.TRACKING.lazy, true);
  assert.deepEqual(flow.PAYLOAD_FIELDS, ["lead_id", "stage", "gclid", "gbraid", "wbraid", "fbclid", "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"]);
  const local = memory();
  const sessionStore = memory();
  const first = flow.captureAttribution(CLICK, local);
  assert.equal(first.gclid, "G-FIRST");
  assert.equal(first.gbraid, "GB1");
  assert.equal(first.wbraid, "WB1");
  assert.equal(first.fbclid, "FB1");
  assert.equal(first.utm_source, "google");
  assert.equal(first.utm_medium, "cpc");
  assert.equal(first.utm_campaign, "sell");
  assert.equal(first.utm_term, "cash-offer");
  assert.equal(first.utm_content, "ad1");
  const again = flow.captureAttribution("?gclid=LATER&utm_source=facebook&fbclid=NEW", local);
  assert.equal(again.gclid, "G-FIRST");
  assert.equal(again.fbclid, "FB1");
  assert.equal(again.utm_source, "google");
  const ids = [];
  const orig = crypto.randomUUID;
  crypto.randomUUID = () => { const id = orig.call(crypto); ids.push(id); return id; };
  try {
    const tag = { loaded: false, load() { this.loaded = true; } };
    const adapter = flow.createMockAdapter();
    const session = flow.createFlow(adapter, tag, { search: "?gclid=LATER", localStorage: local, sessionStorage: sessionStore, dataLayer: [] });
    session.submitContact(contact);
    session.answer("type", "sfh");
    session.answer("ownership", "sole_owner");
    session.answer("ownership_length", "owned_10y_plus");
    const same = flow.createFlow(flow.createMockAdapter(), tag, { search: "", localStorage: local, sessionStorage: sessionStore, dataLayer: [] });
    assert.equal(ids.length, 1);
    assert.match(session.state.leadId, /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
    assert.equal(same.state.leadId, session.state.leadId);
    const other = flow.createFlow(flow.createMockAdapter(), tag, { localStorage: memory(), sessionStorage: memory(), dataLayer: [] });
    assert.notEqual(other.state.leadId, session.state.leadId);
    assert.equal(ids.length, 2);
    for (const row of payloads(adapter)) {
      for (const key of flow.PAYLOAD_FIELDS) assert.equal(typeof row[key], "string", key);
      assert.equal(row.lead_id, session.state.leadId);
      assert.equal(row.gclid, "G-FIRST");
      assert.equal(row.gbraid, "GB1");
      assert.equal(row.wbraid, "WB1");
      assert.equal(row.fbclid, "FB1");
      assert.equal(row.utm_campaign, "sell");
    }
    assert.equal(payloads(adapter).some((row) => row.stage === "contact" && row.name === contact.name), true);
    assert.equal(adapter.log[0].crm, false);
  } finally {
    crypto.randomUUID = orig;
  }
});

test("the hot path records one seller_form_completed and dedupes on lead id", () => {
  const dataLayer = [];
  const local = memory();
  const sessionStore = memory();
  const { tag, adapter, session } = run();
  const hot = flow.createFlow(adapter, tag, { search: CLICK, localStorage: local, sessionStorage: sessionStore, dataLayer });
  hot.submitContact(contact);
  hot.answer("type", "sfh");
  assert.deepEqual(dataLayer.map((e) => e.event), ["seller_form_partial"]);
  assert.equal(tag.loaded, false);
  hot.answer("ownership", "sole_owner");
  hot.answer("ownership_length", "owned_10y_plus");
  assert.equal(tag.loaded, true);
  assert.deepEqual(dataLayer.map((e) => e.event), ["seller_form_partial", "seller_form_completed"]);
  assert.equal(dataLayer[0].transaction_id, hot.state.leadId);
  assert.equal(dataLayer[1].transaction_id, hot.state.leadId);
  for (const e of dataLayer) {
    assert.equal(e.gclid, "G-FIRST");
    assert.equal(e.gbraid, "GB1");
    assert.equal(e.wbraid, "WB1");
    assert.equal("fbclid" in e, false);
  }
  assert.equal(JSON.stringify(dataLayer).includes(contact.email), false);
  assert.equal(JSON.stringify(dataLayer).includes(contact.phone), false);
  assert.equal(JSON.stringify(dataLayer).includes(contact.name), false);
  assert.equal(JSON.stringify(dataLayer).includes("Example"), false);
  hot.answer("occupancy", "owner");
  hot.answer("condition", "wear");
  hot.answer("listed", "yes");
  hot.answer("timeline", "asap");
  assert.equal(dataLayer.filter((e) => e.event === "seller_form_completed").length, 1);
  const second = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } }, {
    search: CLICK, localStorage: local, sessionStorage: sessionStore, dataLayer
  });
  second.submitContact(contact);
  second.answer("type", "multi_2_4");
  second.answer("ownership", "all_agree");
  second.answer("ownership_length", "owned_10y_plus");
  assert.equal(dataLayer.filter((e) => e.event === "seller_form_completed").length, 1);
  assert.equal(dataLayer.filter((e) => e.event === "seller_form_partial").length, 1);
  assert.equal(second.state.leadId, hot.state.leadId);
});

test("non-hot paths never convert and exits carry a reason code", () => {
  assert.equal(flow.conversionName({ type: "sfh", ownership: "sole_owner", ownership_length: "owned_10y_plus" }), "seller_form_completed");
  assert.equal(flow.conversionName({ type: "multi_2_4", ownership: "decision_maker", ownership_length: "owned_5_10y" }), "seller_form_completed");
  for (const property of ["townhouse", "condo", "mobile", "land"]) {
    assert.equal(flow.conversionName({ type: property, ownership: "sole_owner" }), "");
  }
  assert.equal(flow.conversionName({ type: "sfh", ownership: "no" }), "");
  assert.equal(flow.exitEvent("quiet_property", { type: "condo" }).reason, "quiet_property");
  assert.equal(flow.exitEvent("quiet_non_owner", {}).reason, "not_owner");
  assert.equal(flow.exitEvent("nurture", {}).reason, "nurture");
  assert.equal(flow.exitEvent("dq", {}).reason, "dq");
  assert.equal(flow.exitEvent("abandoned", {}), null);
  assert.equal(flow.exitEvent("hot", {}), null);
  const quiet = ["townhouse", "condo", "mobile", "land"];
  for (const property of quiet) {
    const dataLayer = [];
    const { tag, session } = run();
    const routed = flow.createFlow(session.adapter, tag, { dataLayer });
    routed.submitContact(contact);
    routed.answer("type", property);
    assert.equal(tag.loaded, false);
    assert.deepEqual(dataLayer.map((e) => e.event), ["seller_form_partial", "seller_form_disqualified"]);
    assert.equal(dataLayer[1].reason, "quiet_property");
    assert.equal(dataLayer[1].property_type, property);
    assert.equal(dataLayer[1].transaction_id, routed.state.leadId);
    assert.equal(JSON.stringify(dataLayer).includes(contact.email), false);
  }
  const dataLayer = [];
  const { tag, session } = run();
  const owner = flow.createFlow(session.adapter, tag, { dataLayer });
  owner.submitContact(contact);
  assert.deepEqual(dataLayer.map((e) => e.event), ["seller_form_partial"]);
  owner.answer("type", "sfh");
  owner.answer("ownership", "no");
  assert.equal(tag.loaded, false);
  assert.equal(owner.state.downstream, "crm_follow_up");
  assert.deepEqual(dataLayer.map((e) => e.event), ["seller_form_partial", "seller_form_disqualified"]);
  assert.deepEqual(dataLayer.map((e) => e.reason), [undefined, "not_owner"]);
  const leftLayer = [];
  const left = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } }, { dataLayer: leftLayer });
  left.submitContact(contact);
  left.abandon();
  assert.deepEqual(leftLayer.map((e) => e.event), ["seller_form_partial"]);
  assert.equal(left.state.downstream, "self_serve_timeout");
});

test("enrichment is skippable, stays on the hot lead, and does not move the conversion", () => {
  const dataLayer = [];
  const { tag, adapter, session } = run();
  const hot = flow.createFlow(adapter, tag, { dataLayer });
  hot.submitContact(contact);
  hot.answer("type", "multi_2_4");
  hot.answer("ownership", "all_agree");
  hot.answer("ownership_length", "owned_10y_plus");
  assert.deepEqual(dataLayer.map((e) => e.event), ["seller_form_partial", "seller_form_completed"]);
  assert.equal(hot.state.stage, "enrich");
  assert.equal(hot.skip().view.screen, "condition");
  assert.equal(hot.skip().view.screen, "listed");
  assert.equal(hot.skip().view.screen, "timeline");
  const done = hot.skip();
  assert.equal(done.view.stage, "thanks");
  assert.equal(done.view.branch, "hot");
  assert.equal(done.view.downstream, "zap_hot");
  assert.equal(done.view.googleTagFired, true);
  assert.equal(done.view.priority, "");
  assert.equal(done.view.serverTier, "");
  assert.equal(done.view.tierPending, true);
  assert.deepEqual(adapter.log.find((row) => row.op === "enrich").req.enrichment, {});
  assert.equal(dataLayer.filter((e) => e.event === "seller_form_completed").length, 1);
  assert.equal(adapter.log.filter((row) => row.op === "google" && row.fired).length, 1);
  assert.equal(payloads(adapter).filter((row) => row.stage === "enrich" && row.skipped === true).length, 4);
  assert.equal(payloads(adapter).every((row) => row.lead_id === hot.state.leadId), true);
  const answered = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } }, { dataLayer: [] });
  answered.submitContact(contact);
  answered.answer("type", "sfh");
  answered.answer("ownership", "sole_owner");
  answered.answer("ownership_length", "owned_10y_plus");
  const before = answered.state.dataLayer.length;
  answered.answer("occupancy", "tenant");
  answered.answer("condition", "repairs");
  const listed = answered.answer("listed", "yes");
  assert.equal(listed.view.branch, "hot");
  assert.equal(listed.view.downstream, "zap_hot");
  assert.equal(listed.view.screen, "timeline");
  answered.answer("timeline", "30d");
  assert.equal(answered.state.stage, "thanks");
  assert.equal(answered.state.dataLayer.length, before);
  assert.equal(answered.state.answers.listed, "yes");
  const thanks = payloads(answered.adapter).find((row) => row.stage === "thanks");
  assert.equal(thanks.lead_id, answered.state.leadId);
  assert.equal(thanks.listed, "yes");
  assert.equal(thanks.occupancy, "tenant");
});

test("the mock tier comes only from the claim and complete responses", () => {
  assert.equal(flow.priorityTier, undefined);
  assert.equal(flow.serverPriorityTier, undefined);
  const mock = flow.createMockAdapter();
  assert.equal(mock.claim({ by: "promote" }).priority_tier, null);
  assert.equal(mock.enrich({ enrichment: { occupancy: "vacant" } }).priority_tier, "p1");
  assert.equal(mock.enrich({ enrichment: { timeline: "asap", condition: "needs_work" } }).priority_tier, "p1");
  assert.equal(mock.enrich({ enrichment: { timeline: "30d", listed: "expired" } }).priority_tier, "p1");
  assert.equal(mock.enrich({ enrichment: { timeline: "asap", listed: "listed_over_90" } }).priority_tier, "p1");
  assert.equal(mock.enrich({ enrichment: { timeline: "30d", condition: "major_repairs" } }).priority_tier, "p1");
  assert.equal(mock.enrich({ enrichment: { timeline: "30_90d", condition: "excellent" } }).priority_tier, "p2");
  assert.equal(mock.enrich({ enrichment: { timeline: "asap", condition: "good", listed: "not_listed" } }).priority_tier, "p2");
  assert.equal(mock.enrich({ enrichment: { timeline: "no_rush", condition: "needs_work" } }).priority_tier, "p3");
  assert.equal(mock.enrich({ enrichment: {} }).priority_tier, null);
  const { session } = run();
  session.submitContact(contact);
  session.answer("type", "sfh");
  session.answer("ownership", "decision_maker");
  session.answer("ownership_length", "owned_10y_plus");
  assert.equal(session.state.serverTier, "");
  assert.equal(session.state.tierPending, true);
  assert.equal(session.state.priority, "");
  session.answer("occupancy", "vacant");
  session.answer("condition", "good");
  session.answer("listed", "not_listed");
  session.answer("timeline", "no_rush");
  assert.equal(session.state.serverTier, "p1");
  assert.equal(session.state.branch, "hot");
  assert.equal(session.state.downstream, "zap_hot");
  const priced = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } });
  priced.submitContact(contact);
  priced.answer("type", "multi_2_4");
  priced.answer("ownership", "sole_owner");
  priced.answer("ownership_length", "owned_10y_plus");
  priced.skip();
  priced.skip();
  priced.answer("listed", "not_listed");
  priced.answer("timeline", "no_rush");
  assert.equal(priced.state.stage, "thanks");
  assert.equal(priced.state.serverTier, "p3");
  assert.equal(priced.state.priority, "");
  assert.equal(priced.state.downstream, "zap_hot");
  const quiet = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } });
  quiet.submitContact(contact);
  quiet.answer("type", "land");
  assert.equal(quiet.answer("occupancy", "vacant").error, "unexpected_answer");
  assert.equal(quiet.state.branch, "quiet_property");
});

test("banned phrases fail the test-form check", () => {
  const { execFileSync } = require("node:child_process");
  const root = path.join(__dirname, "..");
  const samples = {
    close: "We can close in 7 days.",
    days: "A 7 days to close promise.",
    closing: "Closing in 14 days is not allowed.",
    hand: "Every file is reviewed by hand.",
    person: "These are person-reviewed offers.",
    person2: "Each one is personally reviewed.",
    stars: "5-star rated on Facebook.",
    stars2: "Facebook star rating.",
    ok: "Within 30 days is a timeline answer, not a promise."
  };
  const report = JSON.parse(execFileSync("python3", ["-c", `
import json, sys
sys.path.insert(0, "build")
import gen
samples = json.loads(sys.stdin.read())
out = {name: gen.banned_test_form_hits(text) for name, text in samples.items()}
errors = []
gen.check_test_form(errors)
out["check"] = errors
print(json.dumps(out))
`], { cwd: root, input: JSON.stringify(samples), encoding: "utf8" }));
  assert.ok(report.close.includes("close_in_days"));
  assert.ok(report.days.includes("days_to_close"));
  assert.ok(report.closing.includes("closing_in_days"));
  assert.ok(report.hand.includes("by_hand"));
  assert.ok(report.person.includes("person_reviewed"));
  assert.ok(report.person2.includes("person_reviewed"));
  assert.ok(report.stars.includes("facebook_stars"));
  assert.ok(report.stars2.includes("facebook_stars"));
  assert.deepEqual(report.ok, []);
  assert.deepEqual(report.check, []);
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  for (const needle of ["fetch(", "maps.googleapis", "places.googleapis", "google-analytics", "facebook.net", "gtag("]) {
    assert.equal(src.includes(needle), false, needle);
  }
});

test("click ids, utms, and lead id are write-once per field", () => {
  const local = memory();
  const first = flow.captureAttribution("?gclid=G-FIRST&utm_source=google", local);
  assert.equal(first.gclid, "G-FIRST");
  assert.equal(first.fbclid, "");
  const added = flow.captureAttribution("?gclid=LATER&fbclid=FB-NEW&utm_source=facebook&utm_id=camp-1", local);
  assert.equal(added.gclid, "G-FIRST");
  assert.equal(added.utm_source, "google");
  assert.equal(added.fbclid, "FB-NEW");
  assert.equal(added.utm_id, "camp-1");
  const sessionStore = memory();
  sessionStore.setItem(flow.TRACKING.lead_key, "lead_already_set");
  const calls = [];
  const orig = crypto.randomUUID;
  crypto.randomUUID = () => { calls.push("mint"); return orig.call(crypto); };
  try {
    const session = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() {} }, { sessionStorage: sessionStore, localStorage: local });
    assert.equal(session.state.leadId, "lead_already_set");
    assert.equal(calls.length, 0);
  } finally {
    crypto.randomUUID = orig;
  }
});

test("a disagreeing claim response decides the screen and blocks reserve", () => {
  const { tag, adapter, session } = run();
  adapter.claim = (req) => {
    adapter.log.push({ op: "claim", req });
    return { ok: true, claimed: true, tier: "follow_up", status: "claimed" };
  };
  adapter.reserve = () => { throw new Error("reserve"); };
  session.submitContact(contact);
  session.answer("type", "sfh");
  const done = session.answer("ownership", "sole_owner");
  session.answer("ownership_length", "owned_10y_plus");
  assert.equal(done.view.branch, "quiet_non_owner");
  assert.equal(done.view.googleTagFired, false);
  assert.equal(tag.loaded, false);
  assert.equal(done.view.conversionFired, false);
  assert.equal(session.state.trace.some((row) => row.id === "server" && row.text.includes("overrides")), true);
  const stopped = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } });
  stopped.adapter.claim = () => ({ ok: true, claimed: false, status: "already_claimed", reserved: true });
  stopped.adapter.reserve = () => { throw new Error("reserve"); };
  stopped.submitContact(contact);
  stopped.answer("type", "multi_2_4");
  const held = stopped.answer("ownership", "all_agree");
  stopped.answer("ownership_length", "owned_10y_plus");
  assert.equal(held.ok, true);
  assert.equal(held.view.branch, "stopped");
  assert.equal(held.view.stage, "thanks");
  assert.equal(held.view.googleTagFired, false);
  assert.equal(held.view.conversionFired, false);
  assert.equal(stopped.state.thanks.headline, flow.THANKS.headline);
  assert.equal(stopped.state.thanks.body, flow.THANKS.body);
  assert.equal(stopped.state.trace.some((row) => row.text.includes("No reserve")), true);
});

test("server priority_tier is shown from the response and is not sent by the client", () => {
  const { adapter, session } = run();
  session.submitContact(contact);
  session.answer("type", "sfh");
  session.answer("ownership", "sole_owner");
  session.answer("ownership_length", "owned_10y_plus");
  session.answer("occupancy", "vacant");
  session.answer("condition", "needs_work");
  session.answer("listed", "not_listed");
  session.answer("timeline", "asap");
  assert.equal(session.state.serverTier, "p1");
  assert.equal(session.state.trace.some((row) => row.id === "tier" && row.text.includes("p1")), true);
  const sent = adapter.log.find((row) => row.op === "enrich");
  assert.equal(sent.req.priority, undefined);
  assert.equal(sent.req.enrichment.occupancy, "vacant");
  assert.equal(Object.prototype.hasOwnProperty.call(sent.req.enrichment, "price_vs_value"), false);
  assert.equal(payloads(adapter).every((row) => row.priority === undefined), true);
  assert.equal(JSON.stringify(adapter.log).includes("price_vs_value"), false);
  assert.equal(JSON.stringify(session.state.trace).includes("price_vs_value"), false);
});

test("the real adapter matches the draft call shapes and never uses the network", async () => {
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  assert.equal(src.includes("fetch("), false);
  assert.equal(src.includes("INTAKE_HMAC_KEY"), false);
  assert.equal(src.includes("INTAKE_ZAP_TOKEN"), false);
  assert.equal(flow.REAL_ADAPTER.enabled, false);
  assert.equal(flow.REAL_ADAPTER.base_url, "https://placeholder.invalid/functions/v1");
  assert.equal(flow.PRICE_VS_VALUE_WIRE, undefined);
  assert.deepEqual(flow.ENRICH_STEPS, ["occupancy", "condition", "listed", "timeline"]);
  let usedNetwork = false;
  global.fetch = () => { usedNetwork = true; throw new Error("network"); };
  let calls = 0;
  const blocked = flow.selectAdapter({
    adapter: "real",
    context: "production",
    search: "",
    transport() { calls += 1; throw new Error("network"); }
  });
  blocked.park({ name: "TEST LEAD", address: "100 Example Ave", phone: "5550100199", email: contact.email });
  assert.equal(calls, 0);
  assert.equal(blocked.log[0].op, "park");
  const noTransport = flow.selectAdapter({ adapter: "real", context: "local", search: "?test=1" });
  noTransport.park({ name: "A", address: "B", phone: "5550100199", email: "a@b.co" });
  assert.equal(noTransport.log[0].op, "park");

  const seen = [];
  let n = 0;
  function uuid() {
    n += 1;
    return "00000000-0000-4000-8000-" + String(n).padStart(12, "0");
  }
  const transport = (url, init) => {
    const body = JSON.parse(init.body);
    seen.push({ url, method: init.method, headers: init.headers, body });
    if (url.endsWith("/mint")) {
      return { status: 200, body: { ok: true, intake_id: "intake-from-mint", session_binding: "bind-from-mint", kid: "kid-from-mint" } };
    }
    if (body.payload && body.payload.phone === "000") {
      return { status: 400, body: { status: "bad_input", fields: ["phone", "email"] } };
    }
    if (url.endsWith("/claim") && body.payload && body.payload.by === "promote" && body.payload.lead_id === "lead-disagree") {
      return { status: 200, body: { ok: true, claimed: true, tier: "follow_up", priority_tier: "p3", status: "claimed" } };
    }
    if (url.endsWith("/reserve")) {
      return { status: 200, body: { ok: true, status: "dispatch_intended_committed", reservation_id: "res-1", reservation_generation: 2, session_binding: body.session_binding, execution_requested: false, exactly_once_external: false, owner_token: "OWNER-TOKEN-DO-NOT-LOG", owner_token_issued: true } };
    }
    if (url.endsWith("/complete")) return { status: 200, body: { ok: true, status: "delivered", priority_tier: "p1" } };
    if (url.endsWith("/reconcile") && body.envelope) {
      return { status: 200, body: { ok: true, status: "needs_reconcile", needs_reconcile: true } };
    }
    if (url.endsWith("/park")) return { status: 200, body: { ok: true, status: "parked", intake_id: "intake-1", geocode_status: "ok" } };
    return { status: 200, body: { ok: true, status: "saved" } };
  };
  const adapter = flow.createRealAdapter({ transport, uuid, now: () => 1700000000, signer: { client_ip: "203.0.113.7" }, isTest: true });
  const track = { lead_id: "lead-1", gclid: "G-FIRST", gbraid: "GB1", wbraid: "WB1", fbclid: "FB1", utm_source: "google", utm_medium: "cpc", utm_campaign: "sell", utm_term: "cash", utm_content: "ad", utm_id: "u1" };
  const parked = await adapter.park(Object.assign({ name: "TEST LEAD", address: "100 Example Ave", phone: "(555) 010-0199", email: contact.email }, track));
  assert.equal(adapter.intakeId, "intake-from-mint");
  assert.equal(parked.status, "parked");
  assert.equal(parked.owner_token, undefined);
  await adapter.answer(Object.assign({ question: "type", answer: "sfh", gclid: "LATER" }, track));
  await adapter.answer(Object.assign({ question: "ownership", answer: "sole_owner" }, track));
  await adapter.claim(Object.assign({ by: "promote", gclid: "LATER" }, track));
  const reserved = await adapter.reserve(Object.assign({ destination: "crm_create", stage: "final" }, track));
  assert.equal(reserved.owner_token, undefined);
  assert.equal(reserved.reservation_id, "res-1");
  await adapter.complete(Object.assign({ mode: "hmac", enrichment: { occupancy: "vacant", condition: "needs_work", price_vs_value: "under_80", listed: "listed_over_90", timeline: "asap" } }, track));
  const verified = await adapter.verify({ reservation_id: "res-1", intake_id: adapter.intakeId, token: "supplied-for-the-test" });
  assert.equal(verified.status, "saved");
  const noToken = await adapter.verify({ reservation_id: "res-1" });
  assert.equal(noToken.http, 401);
  await adapter.complete(Object.assign({ mode: "token", token: "supplied-for-the-test", remote_id: "crm-1", enrichment: { timeline: "30d", price_vs_value: "80_100" } }, track));
  await adapter.reconcile({ mode: "token", token: "supplied-for-the-test", reason: "check\u0001" });
  const hmacReconcile = await adapter.reconcile({ mode: "hmac", reason: "check\u0007" });
  assert.equal(hmacReconcile.status, "needs_reconcile");
  assert.equal(hmacReconcile.needs_reconcile, true);
  await adapter.reserve(Object.assign({ destination: "crm_create", stage: "first" }, track));
  await adapter.reconcile({ mode: "hmac", reason: "later" });
  const bad = await adapter.park(Object.assign({ name: "TEST LEAD", phone: "000", email: "bad", address: "100 Example Ave" }, track));
  assert.equal(bad.ok, false);
  assert.equal(bad.http, 400);
  assert.deepEqual(bad.fields, ["phone", "email"]);
  assert.equal(usedNetwork, false);

  function call(path) { return seen.filter((row) => row.url === flow.REAL_ADAPTER.base_url + path); }
  const paths = ["/intake-reserve/mint", "/intake-park/park", "/intake-park/answer", "/intake-park/claim", "/intake-reserve/reserve", "/intake-reserve/verify", "/intake-reserve/complete", "/intake-reserve/reconcile"];
  paths.forEach((path) => assert.ok(call(path).length > 0, path));
  seen.forEach((row) => {
    assert.equal(row.method, "POST");
    assert.equal(row.headers["content-type"], "application/json");
    assert.equal(row.url.startsWith("https://placeholder.invalid/"), true);
    const signed = /\/intake-park\/(park|answer|claim|enrich)$/.test(row.url);
    const ip = row.body && row.body.payload ? row.body.payload.client_ip : undefined;
    assert.equal(ip, signed ? "203.0.113.7" : undefined, row.url);
    assert.equal(row.body && row.body.payload ? row.body.payload.attribution : undefined, undefined);
  });
  const mint = call("/intake-reserve/mint")[0];
  assert.deepEqual(mint.body, {});
  assert.equal(mint.body.envelope, undefined);
  assert.equal(seen[0].url.endsWith("/intake-reserve/mint"), true);
  const park = call("/intake-park/park")[0].body;
  assert.equal(park.envelope.stage, "partial");
  assert.equal(park.envelope.v, "1");
  assert.equal(park.envelope.kid, "kid-from-mint");
  assert.equal(park.envelope.intake_id, "intake-from-mint");
  assert.equal(park.envelope.route, "ppc_inhouse");
  assert.equal(park.envelope.channel, "website");
  assert.equal(park.envelope.sig, "");
  assert.equal(park.envelope.exp, park.envelope.ts + 900);
  assert.equal(park.envelope.payload_sha256, flow.sha256Hex(flow.canonicalJson(park.payload)));
  assert.equal(park.session_binding, "bind-from-mint");
  assert.equal(adapter.intakeId, "intake-from-mint");
  assert.equal(adapter.sessionBinding, "bind-from-mint");
  assert.equal(park.payload.full_name, "TEST LEAD");
  assert.equal(park.payload.first_name, undefined);
  assert.equal(park.payload.last_name, undefined);
  assert.equal(park.payload.address_line, "100 Example Ave");
  assert.equal(park.payload.address, undefined);
  assert.equal(park.payload.client_ip, "203.0.113.7");
  assert.equal(park.payload.phone, "5550100199");
  assert.equal(park.payload.email, contact.email);
  assert.equal(park.payload.is_test, true);
  assert.equal(park.payload.gclid, "G-FIRST");
  assert.equal(park.payload.lead_id, "lead-1");
  assert.equal(park.payload.utm_id, "u1");
  assert.equal(park.payload.enrichment, undefined);
  assert.equal(park.payload.attribution, undefined);
  const answers = call("/intake-park/answer").map((row) => row.body);
  assert.deepEqual(answers.map((row) => row.payload.question), ["type", "ownership"]);
  assert.equal(answers[0].payload.answer, "sfh");
  assert.equal(answers[0].payload.gclid, "G-FIRST");
  assert.equal(answers[0].payload.client_ip, "203.0.113.7");
  assert.equal(answers[0].payload.enrichment, undefined);
  assert.equal(answers[0].envelope.intake_id, "intake-from-mint");
  assert.equal(answers[0].envelope.stage, "partial");
  const claim = call("/intake-park/claim")[0].body;
  assert.equal(claim.payload.by, "promote");
  assert.equal(claim.payload.lead_id, "lead-1");
  assert.equal(claim.payload.client_ip, "203.0.113.7");
  assert.equal(claim.envelope.stage, "partial");
  const reserve = call("/intake-reserve/reserve")[0].body;
  assert.equal(reserve.envelope.stage, "final");
  assert.equal(reserve.destination, "crm_create");
  assert.equal(reserve.lease_seconds, 120);
  assert.equal(reserve.session_binding, adapter.sessionBinding);
  assert.match(reserve.owner_token, /^[0-9a-f-]{36}$/);
  assert.equal(reserve.payload.gclid, "G-FIRST");
  assert.equal(reserve.payload.client_ip, undefined);
  assert.equal(reserve.envelope.intake_id, "intake-from-mint");
  const verify = call("/intake-reserve/verify");
  assert.equal(verify.length, 1);
  assert.equal(verify[0].headers["x-intake-zap-token"], "supplied-for-the-test");
  assert.equal(verify[0].body.reservation_id, "res-1");
  assert.equal(verify[0].body.envelope, undefined);
  const completes = call("/intake-reserve/complete");
  assert.equal(completes[0].body.payload.enrichment, undefined);
  assert.equal(completes[0].body.payload.client_ip, undefined);
  assert.equal(completes[0].body.payload.priority_tier, undefined);
  assert.equal(completes[0].body.envelope.stage, "final");
  assert.equal(completes[0].body.reservation_id, "res-1");
  assert.equal(completes[0].body.reservation_generation, 2);
  assert.equal(completes[1].headers["x-intake-zap-token"], "supplied-for-the-test");
  assert.equal(completes[1].body.envelope, undefined);
  assert.equal(completes[1].body.enrichment, undefined);
  assert.equal(completes[1].body.lead_id, "lead-1");
  assert.equal(completes[1].body.client_ip, undefined);
  assert.equal(completes[1].body.intake_id, adapter.intakeId);
  assert.equal(src.includes("price_vs_value"), false);
  assert.equal(JSON.stringify(seen).includes("price_vs_value"), false);
  assert.equal(JSON.stringify(seen).includes("attribution"), false);
  const reconciles = call("/intake-reserve/reconcile");
  assert.equal(reconciles[0].headers["x-intake-zap-token"], "supplied-for-the-test");
  assert.equal(reconciles[0].body.reason, "check");
  assert.equal(reconciles[0].body.envelope, undefined);
  assert.equal(reconciles[1].body.envelope.stage, "final");
  assert.equal(reconciles[1].body.envelope.intake_id, "intake-from-mint");
  assert.equal(reconciles[1].body.payload.reason, "check");
  assert.equal(reconciles[1].body.owner_token, undefined);
  assert.equal(reconciles[1].body.session_binding, undefined);
  assert.equal(reconciles[1].body.payload.client_ip, undefined);
  assert.equal(reconciles[2].body.envelope.stage, "first");
  assert.equal(reconciles[2].body.envelope.intake_id, "intake-from-mint");
  assert.equal(reconciles[2].body.owner_token, undefined);
  assert.equal(reconciles[2].body.session_binding, undefined);

  const flowCalls = [];
  const live = flow.createRealAdapter({
    transport(url, init) {
      const body = JSON.parse(init.body);
      flowCalls.push(url);
      if (url.endsWith("/mint")) return { status: 200, body: { ok: true, intake_id: "minted-intake", session_binding: "minted-binding", kid: "kid-from-mint" } };
      if (url.endsWith("/claim")) return { status: 200, body: { ok: true, claimed: true, tier: "follow_up", priority_tier: "p3", status: "claimed" } };
      if (url.endsWith("/park")) return { status: 200, body: { ok: true, status: "parked", intake_id: "i", geocode_status: "ok" } };
      return { status: 200, body: { ok: true, status: "saved" } };
    }
  });
  const session = flow.createFlow(live, { loaded: false, load() { this.loaded = true; } });
  await session.submitContact(contact);
  await session.answer("type", "sfh");
  const overruled = await session.answer("ownership", "sole_owner");
  await session.answer("ownership_length", "owned_10y_plus");
  assert.equal(overruled.view.branch, "quiet_non_owner");
  assert.equal(overruled.view.googleTagFired, false);
  assert.equal(flowCalls.some((url) => url.endsWith("/intake-reserve/mint")), true);
  assert.equal(flowCalls.some((url) => url.endsWith("/reserve")), false);
  assert.equal(JSON.stringify(session.state.trace).includes("OWNER-TOKEN-DO-NOT-LOG"), false);
  assert.equal(usedNetwork, false);
});

test("async and Response-shaped transports set mint ids before every later stage", async () => {
  assert.equal(flow.ENRICH_VIA_PARK, undefined);
  function script(url) {
    if (url.endsWith("/mint")) {
      return { ok: true, intake_id: "async-intake", session_binding: "async-bind", kid: "async-kid" };
    }
    if (url.endsWith("/claim")) return { ok: true, claimed: true, tier: "hot", priority_tier: null, status: "claimed" };
    if (url.endsWith("/reserve")) return { ok: true, status: "dispatch_intended_committed" };
    if (url.endsWith("/enrich")) return { ok: true, status: "saved", priority_tier: "p1" };
    if (url.endsWith("/park")) return { ok: true, status: "parked", intake_id: "async-intake", geocode_status: "ok" };
    return { ok: true, status: "saved" };
  }
  const seen = [];
  const delayed = (url, init) => new Promise((resolve) => {
    setTimeout(() => {
      seen.push(url);
      const payload = script(url);
      resolve({
        status: 200,
        headers: { get: () => "" },
        json: () => new Promise((done) => queueMicrotask(() => done(payload)))
      });
    }, 0);
  });
  const adapter = flow.createRealAdapter({ transport: delayed, signer: { client_ip: "203.0.113.7" }, now: () => 1700000000 });
  let parked;
  const pending = adapter.park({ name: "TEST LEAD", address: "100 Example Ave", phone: "5550100199", email: contact.email, lead_id: "lead-async" });
  assert.equal(adapter.intakeId, "");
  parked = await pending;
  assert.equal(seen[0].endsWith("/intake-reserve/mint"), true);
  assert.equal(seen[1].endsWith("/intake-park/park"), true);
  assert.equal(adapter.intakeId, "async-intake");
  assert.equal(adapter.sessionBinding, "async-bind");
  assert.equal(parked.status, "parked");
  assert.equal(parked.http, 200);
  const answered = await adapter.answer({ question: "type", answer: "sfh", lead_id: "lead-async" });
  const claimed = await adapter.claim({ by: "promote", lead_id: "lead-async" });
  const enriched = await adapter.enrich({ enrichment: { occupancy: "vacant", condition: "good", listed: "not_listed", timeline: "asap" }, lead_id: "lead-async" });
  assert.equal(answered.ok, true);
  assert.equal(claimed.ok, true);
  assert.equal(enriched.priority_tier, "p1");
  const enrichCall = seen.map((url, i) => url.endsWith("/intake-park/enrich") ? i : -1).filter((i) => i >= 0);
  assert.equal(enrichCall.length, 1);
  const tag = { loaded: false, load() { this.loaded = true; } };
  const session = flow.createFlow(adapter, tag);
  await session.submitContact(contact);
  await session.answer("type", "sfh");
  await session.answer("ownership", "sole_owner");
  await session.answer("ownership_length", "owned_10y_plus");
  assert.equal(tag.loaded, true);
  await session.answer("occupancy", "vacant");
  await session.answer("condition", "needs_work");
  await session.answer("listed", "not_listed");
  await session.answer("timeline", "asap");
  assert.equal(session.state.serverTier, "p1");
  assert.equal(seen.some((url) => url.endsWith("/intake-reserve/complete")), false);
  assert.equal(seen.filter((url) => url.endsWith("/intake-park/enrich")).length >= 1, true);
});

test("enrich returns the saved tier, sends {} when skipped, and retries one unavailable response", async () => {
  function mint(url) {
    return url.endsWith("/mint");
  }
  const savedCalls = [];
  const saved = flow.createRealAdapter({
    enrichRetryMs: 0,
    signer: { client_ip: "203.0.113.7" },
    now: () => 1700000000,
    transport(url, init) {
      const body = JSON.parse(init.body);
      savedCalls.push({ url, body });
      if (mint(url)) return { status: 200, body: { ok: true, intake_id: "enrich-intake", session_binding: "enrich-bind", kid: "enrich-kid" } };
      return { status: 200, body: { ok: true, status: "saved", priority_tier: "p1" } };
    }
  });
  const ok = await saved.enrich({ enrichment: { occupancy: "vacant" }, lead_id: "lead-e", gclid: "G-E" });
  assert.equal(ok.priority_tier, "p1");
  const post = savedCalls.find((row) => row.url.endsWith("/intake-park/enrich"));
  assert.equal(post.body.envelope.stage, "partial");
  assert.equal(post.body.envelope.channel, "website");
  assert.equal(post.body.envelope.intake_id, "enrich-intake");
  assert.equal(post.body.session_binding, undefined);
  assert.deepEqual(Object.keys(post.body).sort(), ["envelope", "payload"]);
  assert.equal(post.body.payload.client_ip, "203.0.113.7");
  assert.equal(post.body.payload.lead_id, "lead-e");
  assert.equal(post.body.payload.gclid, "G-E");
  assert.equal(post.body.payload.enrichment.occupancy, "vacant");

  let unavailable = 0;
  const retried = await flow.createRealAdapter({
    enrichRetryMs: 0,
    signer: { client_ip: "203.0.113.7" },
    transport(url) {
      if (mint(url)) return { status: 200, body: { ok: true, intake_id: "i", session_binding: "s", kid: "k" } };
      unavailable += 1;
      if (unavailable === 1) return { status: 503, body: { ok: false, status: "enrich_unavailable" } };
      return { status: 200, body: { ok: true, status: "saved", priority_tier: "p2" } };
    }
  }).enrich({ enrichment: { timeline: "30_90d" } });
  assert.equal(unavailable, 2);
  assert.equal(retried.priority_tier, "p2");

  let gaveUp = 0;
  const failed = await flow.createRealAdapter({
    enrichRetryMs: 0,
    signer: { client_ip: "203.0.113.7" },
    transport(url) {
      if (mint(url)) return { status: 200, body: { ok: true, intake_id: "i", session_binding: "s", kid: "k" } };
      gaveUp += 1;
      return { status: 503, body: { ok: false, status: "enrich_unavailable" } };
    }
  }).enrich({ enrichment: {} });
  assert.equal(gaveUp, 2);
  assert.equal(failed.http, 503);
  const quiet = flow.createFlow(flow.createRealAdapter({
    enrichRetryMs: 0,
    signer: { client_ip: "203.0.113.7" },
    transport(url) {
      if (mint(url)) return { status: 200, body: { ok: true, intake_id: "i", session_binding: "s", kid: "k" } };
      if (url.endsWith("/claim")) return { status: 200, body: { ok: true, claimed: true, tier: "hot", priority_tier: null, status: "claimed" } };
      if (url.endsWith("/reserve")) return { status: 200, body: { ok: true, status: "dispatch_intended_committed" } };
      if (url.endsWith("/enrich")) return { status: 409, body: { ok: false, status: "not_hot" } };
      return { status: 200, body: { ok: true, status: "saved" } };
    }
  }), { loaded: false, load() { this.loaded = true; } });
  await quiet.submitContact(contact);
  await quiet.answer("type", "sfh");
  await quiet.answer("ownership", "sole_owner");
  await quiet.answer("ownership_length", "owned_10y_plus");
  await quiet.skip();
  await quiet.skip();
  await quiet.skip();
  const done = await quiet.skip();
  assert.equal(done.view.stage, "thanks");
  assert.equal(done.view.serverTier, "");
  assert.equal(done.view.tierPending, false);
  assert.equal(quiet.state.trace.some((row) => row.text.indexOf("No tier.") >= 0), true);
});

test("the public homepage flag is separate from test=1", () => {
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  assert.equal(src.includes('data-public'), true);
  assert.equal(src.includes("fetch("), false);
  assert.equal(flow.testModeAllowed("production", ""), false);
  assert.equal(flow.testModeAllowed("production", "?test=1"), false);
  assert.equal(flow.CONFIG.use_real_adapter, false);
  assert.equal(flow.CONFIG.producer_path, "/.netlify/functions/intake-producer");
  assert.equal(flow.CONFIG.gtm_id, "GTM-TM6JSDLB");
  assert.equal(flow.TRACKING.gtm_id, "GTM-TM6JSDLB");
});

test("production does not open the test form, and the real adapter flag still posts", async () => {
  assert.equal(flow.testModeAllowed("production", "?test=1"), false);
  assert.equal(flow.testModeAllowed("production", ""), false);
  const previousFlag = globalThis.FSHO_USE_REAL_ADAPTER;
  const previousFetch = global.fetch;
  const calls = [];
  global.fetch = (url, init) => {
    calls.push({ url, body: JSON.parse(init.body), credentials: init.credentials });
    return { status: 200, body: { ok: true, status: "parked" } };
  };
  globalThis.FSHO_USE_REAL_ADAPTER = "1";
  try {
    const adapter = flow.chooseAdapter();
    await adapter.park({ full_name: "Ada Lovelace", address_line: "1 Main St", phone: "5550100199", email: "ada@example.com" });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "/.netlify/functions/intake-producer");
    assert.equal(calls[0].body.op, "park");
    assert.equal(calls[0].credentials, "same-origin");
    assert.equal(calls[0].body.client_ip, undefined);
    assert.equal(calls[0].body.is_test, false);
    assert.equal(calls[0].body.consent, false);
  } finally {
    if (previousFlag === undefined) delete globalThis.FSHO_USE_REAL_ADAPTER;
    else globalThis.FSHO_USE_REAL_ADAPTER = previousFlag;
    global.fetch = previousFetch;
  }
  globalThis.FSHO_USE_REAL_ADAPTER = "";
  const mock = flow.chooseAdapter();
  assert.equal(Array.isArray(mock.log), true);
  delete globalThis.FSHO_USE_REAL_ADAPTER;
});

test("public park sends is_test false and the test page sends true", async () => {
  async function park(isTest) {
    const calls = [];
    const adapter = flow.createRealAdapter({
      mode: "producer",
      isTest: isTest,
      baseUrl: "/.netlify/functions/intake-producer",
      transport(url, init) {
        calls.push(JSON.parse(init.body));
        return { status: 200, body: { ok: true, status: "parked" } };
      }
    });
    await adapter.park({ full_name: "Ada Lovelace", address_line: "1 Main St", phone: "5550100199", email: "ada@example.com" });
    return calls[0];
  }
  const pub = await park(false);
  assert.equal(pub.is_test, false);
  assert.equal(pub.consent, false);
  assert.equal(pub.op, "park");
  const testPage = await park(true);
  assert.equal(testPage.is_test, true);
  assert.equal(testPage.consent, false);
  const seen = [];
  const direct = flow.createRealAdapter({
    signer: { client_ip: "203.0.113.7" },
    transport(url, init) {
      seen.push(JSON.parse(init.body));
      if (url.endsWith("/mint")) return { status: 200, body: { ok: true, intake_id: "i", session_binding: "s", kid: "k" } };
      return { status: 200, body: { ok: true, status: "parked" } };
    }
  });
  await direct.park({ name: "Ada Lovelace", address: "1 Main St", phone: "5550100199", email: "ada@example.com" });
  assert.equal(seen.find((row) => row.payload).payload.is_test, false);
  assert.equal(seen.find((row) => row.payload).payload.consent, false);
});

test("unchecked consent still parks and a checked box sends true", async () => {
  const { adapter, session } = run();
  const open = session.submitContact(Object.assign({ consent: false }, contact));
  assert.equal(open.ok, true);
  assert.equal(adapter.log[0].row.consent, false);
  const calls = [];
  const producer = flow.createRealAdapter({
    mode: "producer",
    isTest: false,
    baseUrl: "/.netlify/functions/intake-producer",
    transport(url, init) {
      calls.push(JSON.parse(init.body));
      return { status: 200, body: { ok: true, status: "parked" } };
    }
  });
  await producer.park({ name: "Ada Lovelace", address: "1 Main St", phone: "5550100199", email: "ada@example.com", consent: true });
  assert.equal(calls[0].is_test, false);
  assert.equal(calls[0].consent, true);
  const missing = [];
  const plain = flow.createRealAdapter({
    mode: "producer",
    isTest: false,
    baseUrl: "/.netlify/functions/intake-producer",
    transport(url, init) {
      missing.push(JSON.parse(init.body));
      return { status: 200, body: { ok: true, status: "parked" } };
    }
  });
  await plain.park({ name: "Ada Lovelace", address: "1 Main St", phone: "5550100199", email: "ada@example.com" });
  assert.equal(missing[0].consent, false);
});

test("producer mode posts to the function and does not sign in the browser", async () => {
  const calls = [];
  const adapter = flow.createRealAdapter({
    mode: "producer",
    baseUrl: "/.netlify/functions/intake-producer",
    transport(url, init) {
      calls.push({ url, body: JSON.parse(init.body) });
      return { status: 200, body: { ok: true, status: "parked" } };
    }
  });
  await adapter.park({ full_name: "Ada Lovelace", address_line: "1 Main St", phone: "5550100199", email: "ada@example.com", client_ip: "198.51.100.9", gclid: "click-1", attribution: { landing: "/" } });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/.netlify/functions/intake-producer");
  assert.equal(calls[0].body.op, "park");
  assert.equal(calls[0].body.client_ip, undefined);
  assert.equal(calls[0].body.sig, undefined);
  assert.equal(calls[0].body.envelope, undefined);
  assert.equal(calls[0].body.gclid, "click-1");
  assert.equal(calls[0].body.full_name, "Ada Lovelace");
  assert.equal(calls[0].body.attribution, undefined);
});

test("park non-2xx stays on contact and asks to try again", () => {
  for (const http of [401, 429, 503]) {
    const { session } = run();
    session.adapter.park = () => ({ ok: false, http: http, status: "auth_failed" });
    const res = session.submitContact(contact);
    assert.equal(res.ok, false);
    assert.equal(res.error, "try_again");
    assert.equal(session.state.stage, "contact");
    assert.equal(session.state.parked, false);
    assert.equal(res.view.stage, "contact");
  }
  const { session } = run();
  session.adapter.park = () => ({ ok: false, http: 400, status: "bad_input", fields: ["email"] });
  const bad = session.submitContact(contact);
  assert.equal(bad.ok, false);
  assert.equal(bad.error, "bad_input");
  assert.equal(session.state.stage, "contact");
  session.adapter.park = () => ({ ok: true, http: 200, status: "parked" });
  const parked = session.submitContact(contact);
  assert.equal(parked.ok, true);
  assert.equal(session.state.stage, "q_type");
  assert.equal(fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8").includes("You can try again."), true);
});

test("late_hot is a normal hot claim", () => {
  const { tag, adapter, session } = run();
  adapter.claim = () => ({ ok: true, claimed: true, tier: "hot", status: "late_hot", priority_tier: null });
  session.submitContact(contact);
  session.answer("type", "sfh");
  const hot = session.answer("ownership", "sole_owner");
  session.answer("ownership_length", "owned_10y_plus");
  assert.equal(hot.view.branch, "hot");
  assert.equal(hot.view.googleTagFired, true);
  assert.equal(tag.loaded, true);
  assert.equal(hot.view.downstream, "zap_hot");
});

function blankDone(session, res) {
  return !!(res && res.ok === true && res.view && res.view.stage === "done" && !session.state.sorry && !session.state.followup && !session.state.thanks);
}

test("a declining claim stays on ownership and already_claimed shows thanks", async () => {
  const declines = [
    { ok: false, http: 503, status: "not_configured" },
    { ok: false, http: 401, status: "auth_failed" },
    { ok: false, http: 404, status: "not_found" },
    { ok: false, http: 400, status: "bad_input", fields: ["by"] },
    { ok: false, http: 409, status: "not_qualified" },
    { ok: false, http: 409, status: "not_non_owner" },
    { ok: true, http: 200 },
    { ok: true, status: "claimed" }
  ];
  for (const claim of declines) {
    const { session } = run();
    session.adapter.claim = () => claim;
    session.adapter.reserve = () => { throw new Error("reserve"); };
    session.submitContact(contact);
    session.answer("type", "sfh");
    const res = session.answer("ownership", "sole_owner");
    session.answer("ownership_length", "owned_10y_plus");
    assert.equal(res.ok, false, JSON.stringify(claim));
    assert.equal(res.error, "try_again");
    assert.equal(session.state.stage, "q_ownership");
    assert.equal(res.view.stage, "q_ownership");
    assert.equal(blankDone(session, res), false);
    const again = session.answer("ownership", "sole_owner");
    session.answer("ownership_length", "owned_10y_plus");
    assert.equal(again.ok, false);
    assert.equal(session.state.stage, "q_ownership");
  }
  const thrown = run();
  thrown.session.adapter.claim = () => { throw new Error("network"); };
  thrown.session.submitContact(contact);
  thrown.session.answer("type", "sfh");
  const blew = thrown.session.answer("ownership", "sole_owner");
  thrown.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(blew.ok, false);
  assert.equal(blew.error, "try_again");
  assert.equal(thrown.session.state.stage, "q_ownership");
  assert.equal(blankDone(thrown.session, blew), false);

  const rejected = run();
  rejected.session.adapter.claim = () => Promise.reject(new Error("network"));
  rejected.session.submitContact(contact);
  rejected.session.answer("type", "sfh");
  const offline = await rejected.session.answer("ownership", "sole_owner");
  await rejected.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(offline.ok, false);
  assert.equal(offline.error, "try_again");
  assert.equal(rejected.session.state.stage, "q_ownership");
  assert.equal(blankDone(rejected.session, offline), false);

  const recovered = run();
  let claims = 0;
  recovered.session.adapter.claim = () => {
    claims += 1;
    if (claims === 1) return { ok: false, http: 503, status: "not_configured" };
    return { ok: true, claimed: true, tier: "hot", status: "claimed", priority_tier: null };
  };
  recovered.session.submitContact(contact);
  recovered.session.answer("type", "sfh");
  assert.equal(recovered.session.answer("ownership", "sole_owner").error, "try_again");
  recovered.session.answer("ownership_length", "owned_10y_plus");
  const hot = recovered.session.answer("ownership", "sole_owner");
  recovered.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(hot.ok, true);
  assert.equal(hot.view.branch, "hot");
  assert.equal(recovered.session.state.stage, "enrich");
  assert.equal(recovered.session.state.enrichIndex, 0);
  assert.equal(blankDone(recovered.session, hot), false);

  const quiet = run();
  quiet.session.submitContact(contact);
  quiet.session.answer("type", "sfh");
  const follow = quiet.session.answer("ownership", "no");
  assert.equal(follow.ok, true);
  assert.equal(follow.view.branch, "quiet_non_owner");
  assert.equal(quiet.session.state.followup.headline, flow.FOLLOW_UP.headline);
  assert.equal(quiet.session.state.followup.body, flow.FOLLOW_UP.body);
  assert.equal(blankDone(quiet.session, follow), false);

  const stopped = run();
  stopped.session.adapter.claim = () => Promise.resolve({ ok: true, claimed: false, status: "already_claimed", reserved: true });
  stopped.session.adapter.reserve = () => { throw new Error("reserve"); };
  stopped.session.submitContact(contact);
  stopped.session.answer("type", "sfh");
  const held = await stopped.session.answer("ownership", "sole_owner");
  await stopped.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(held.ok, true);
  assert.equal(held.view.branch, "stopped");
  assert.notEqual(held.view.stage, "done");
  assert.equal(stopped.session.state.thanks.headline, flow.THANKS.headline);
  assert.equal(stopped.session.state.thanks.body, flow.THANKS.body);
  assert.equal(stopped.session.state.googleTagFired, false);
  assert.equal(blankDone(stopped.session, held), false);
});

test("a hot claim waits for reserve before enrich, and already_claimed does not look delivered early", async () => {
  const { tag, adapter, session } = run();
  session.submitContact(contact);
  session.answer("type", "sfh");
  const hot = session.answer("ownership", "sole_owner");
  assert.equal(hot.ok, true);
  assert.equal(hot.view.stage, "q_owned_years");
  session.answer("ownership_length", "owned_10y_plus");
  assert.equal(hot.view.branch, "hot");
  assert.equal(adapter.log.filter((row) => row.op === "reserve").length, 1);
  assert.equal(adapter.log.find((row) => row.op === "reserve").res.status, "dispatch_intended_committed");
  assert.equal(tag.loaded, true);

  const replay = run();
  replay.session.adapter.reserve = () => ({ ok: true, status: "idempotent_replay" });
  replay.session.submitContact(contact);
  replay.session.answer("type", "multi_2_4");
  const again = replay.session.answer("ownership", "all_agree");
  assert.equal(again.ok, true);
  assert.equal(again.view.stage, "q_owned_years");
  replay.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(replay.session.state.stage, "enrich");
  assert.equal(replay.tag.loaded, true);

  const failures = [
    () => ({ ok: false, status: "needs_reconcile" }),
    () => ({ ok: false, status: "reservation_held" }),
    () => ({ ok: true, status: "saved" }),
    () => ({ ok: true, http: 500, status: "dispatch_intended_committed" }),
    () => { throw new Error("reserve"); }
  ];
  for (const reserve of failures) {
    const failed = run();
    failed.session.adapter.reserve = reserve;
    failed.session.submitContact(contact);
    failed.session.answer("type", "sfh");
    const res = failed.session.answer("ownership", "sole_owner");
    failed.session.answer("ownership_length", "owned_10y_plus");
    assert.equal(res.ok, false, String(reserve));
    assert.equal(res.error, "try_again");
    assert.equal(failed.session.state.stage, "q_ownership");
    assert.equal(res.view.stage, "q_ownership");
    assert.equal(failed.session.state.thanks, null);
    assert.equal(failed.session.state.branch, null);
    assert.equal(failed.tag.loaded, false);
    assert.equal(failed.session.state.conversionFired, false);
    assert.equal(blankDone(failed.session, res), false);
  }

  const rejected = run();
  rejected.session.adapter.reserve = () => Promise.reject(new Error("reserve"));
  rejected.session.submitContact(contact);
  rejected.session.answer("type", "sfh");
  const offline = await rejected.session.answer("ownership", "sole_owner");
  await rejected.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(offline.ok, false);
  assert.equal(offline.error, "try_again");
  assert.equal(rejected.session.state.stage, "q_ownership");
  assert.equal(rejected.session.state.thanks, null);
  assert.equal(rejected.tag.loaded, false);

  const missing = run();
  missing.session.adapter.reserve = undefined;
  missing.session.submitContact(contact);
  missing.session.answer("type", "sfh");
  const skipped = missing.session.answer("ownership", "decision_maker");
  missing.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(skipped.ok, false);
  assert.equal(skipped.error, "try_again");
  assert.equal(missing.session.state.stage, "q_ownership");
  assert.equal(missing.tag.loaded, false);

  const recovered = run();
  let reserves = 0;
  recovered.session.adapter.reserve = () => {
    reserves += 1;
    if (reserves === 1) return { ok: false, status: "needs_reconcile" };
    return { ok: true, status: "reserved" };
  };
  recovered.session.submitContact(contact);
  recovered.session.answer("type", "sfh");
  assert.equal(recovered.session.answer("ownership", "sole_owner").ok, false);
  const next = recovered.session.answer("ownership", "sole_owner");
  assert.equal(next.ok, true);
  assert.equal(next.view.stage, "q_owned_years");
  recovered.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(recovered.session.state.stage, "enrich");
  assert.equal(reserves, 2);
  assert.equal(recovered.tag.loaded, true);

  const held = run();
  let heldReserves = 0;
  held.session.adapter.claim = () => ({ ok: true, claimed: false, status: "already_claimed" });
  held.session.adapter.reserve = () => {
    heldReserves += 1;
    return { ok: false, status: "needs_reconcile" };
  };
  held.session.submitContact(contact);
  held.session.answer("type", "sfh");
  const undelivered = held.session.answer("ownership", "sole_owner");
  held.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(undelivered.ok, false);
  assert.equal(undelivered.error, "try_again");
  assert.equal(held.session.state.stage, "q_ownership");
  assert.equal(held.session.state.thanks, null);
  assert.equal(heldReserves, 1);
  assert.notEqual(held.session.state.stage, "thanks");
  held.session.adapter.reserve = () => {
    heldReserves += 1;
    return { ok: true, status: "reserved" };
  };
  const delivered = held.session.answer("ownership", "sole_owner");
  held.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(delivered.ok, true);
  assert.equal(delivered.view.stage, "thanks");
  assert.equal(held.session.state.thanks.headline, flow.THANKS.headline);
  assert.equal(heldReserves, 2);
  assert.equal(held.tag.loaded, false);

  const prior = run();
  let priorReserves = 0;
  prior.session.adapter.claim = () => ({ ok: true, claimed: false, status: "already_claimed", reserved: true });
  prior.session.adapter.reserve = () => { priorReserves += 1; throw new Error("reserve"); };
  prior.session.submitContact(contact);
  prior.session.answer("type", "multi_2_4");
  const done = prior.session.answer("ownership", "all_agree");
  prior.session.answer("ownership_length", "owned_10y_plus");
  assert.equal(done.ok, true);
  assert.equal(done.view.stage, "thanks");
  assert.equal(done.view.branch, "stopped");
  assert.equal(prior.session.state.thanks.body, flow.THANKS.body);
  assert.equal(priorReserves, 0);
  assert.equal(prior.session.state.trace.some((row) => row.text.includes("No reserve")), true);
});

function memoryStore() {
  const data = Object.create(null);
  return {
    getItem(key) { return Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null; },
    setItem(key, value) { data[key] = String(value); },
    removeItem(key) { delete data[key]; }
  };
}

function makeNode(tag) {
  return {
    tagName: tag,
    id: "",
    hidden: false,
    className: "",
    type: "",
    textContent: "",
    value: "",
    disabled: false,
    dataset: {},
    attributes: {},
    childNodes: [],
    parentNode: null,
    onclick: null,
    onsubmit: null,
    getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null; },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    appendChild(child) { this.childNodes.push(child); child.parentNode = this; return child; },
    replaceChildren() { this.childNodes.length = 0; },
    querySelector(sel) { return queryAll(this, sel)[0] || null; },
    querySelectorAll(sel) { return queryAll(this, sel); }
  };
}

function queryAll(node, sel) {
  const out = [];
  (node.childNodes || []).forEach((child) => {
    if (sel === "button,input" && (child.tagName === "button" || child.tagName === "input")) out.push(child);
    const named = /^input\[name="([^"]+)"\]$/.exec(sel);
    if (named && child.tagName === "input" && child.getAttribute("name") === named[1]) out.push(child);
    out.push(...queryAll(child, sel));
  });
  return out;
}

function nodeText(node) {
  let out = node && node.textContent ? node.textContent : "";
  (node && node.childNodes || []).forEach((child) => { out += " " + nodeText(child); });
  return out;
}

function cardText(ui) {
  return [
    ui.form.hidden ? "" : nodeText(ui.form),
    nodeText(ui.sorry),
    nodeText(ui.follow),
    nodeText(ui.thanks),
    nodeText(ui.ask),
    ui.error.hidden ? "" : nodeText(ui.error)
  ].join(" ").replace(/\s+/g, " ").trim();
}

function publicDocument() {
  const byId = {};
  function mount(id, tag, parent) {
    const node = makeNode(tag);
    node.id = id;
    node.setAttribute("id", id);
    byId[id] = node;
    if (parent) parent.appendChild(node);
    return node;
  }
  const app = mount("ts-app", "div");
  app.setAttribute("data-public", "1");
  const form = mount("ts-form", "form", app);
  const values = { name: contact.name, address: contact.address, phone: contact.phone, email: contact.email };
  Object.keys(values).forEach((name) => {
    const input = makeNode("input");
    input.setAttribute("name", name);
    input.value = values[name];
    form.appendChild(input);
  });
  const submit = makeNode("button");
  submit.type = "submit";
  form.appendChild(submit);
  const doc = {
    body: makeNode("body"),
    head: makeNode("head"),
    createElement: makeNode,
    getElementById(id) { return byId[id] || null; }
  };
  return {
    doc,
    app,
    form,
    ask: mount("ts-ask", "div", app),
    sorry: mount("ts-sorry", "div", app),
    follow: mount("ts-followup", "div", app),
    thanks: mount("ts-thanks", "div", app),
    error: mount("ts-error", "p", app),
    summary: mount("ts-summary", "p", app),
    events: mount("ts-events", "p", app),
    trace: mount("ts-trace", "ol", app)
  };
}

function findButton(node, value) {
  return queryAll(node, "button,input").find((button) => button.tagName === "button" && button.dataset.v === value);
}

async function settleUi() {
  for (let i = 0; i < 40; i++) await new Promise((resolve) => setImmediate(resolve));
}

function jsonResponse(status, body) {
  return {
    status,
    headers: { get() { return ""; } },
    json() { return Promise.resolve(body); }
  };
}

function producerFetch(claim, reserve) {
  return (url, init) => {
    const body = JSON.parse(init.body);
    if (body.op === "claim") return Promise.resolve(jsonResponse(claim.status, claim.body));
    if (body.op === "reserve") {
      if (reserve && reserve.throw) return Promise.reject(new Error("reserve"));
      const res = reserve || { status: 200, body: { ok: true, status: "reserved" } };
      return Promise.resolve(jsonResponse(res.status, res.body));
    }
    const status = body.op === "park" ? "parked" : "saved";
    return Promise.resolve(jsonResponse(200, { ok: true, status }));
  };
}

async function withPublicForm(fetchImpl, fn, setup) {
  const prev = {
    document: global.document,
    location: global.location,
    localStorage: global.localStorage,
    sessionStorage: global.sessionStorage,
    addEventListener: global.addEventListener,
    fetch: global.fetch,
    FormData: global.FormData,
    flag: global.FSHO_USE_REAL_ADAPTER
  };
  const ui = publicDocument();
  if (setup) setup(ui);
  global.document = ui.doc;
  global.location = { search: "" };
  global.localStorage = memoryStore();
  global.sessionStorage = memoryStore();
  global.addEventListener = () => {};
  global.FormData = class {
    constructor(form) { this.form = form; }
    get(name) {
      const input = queryAll(this.form, "button,input").find((node) => node.tagName === "input" && node.getAttribute("name") === name);
      return input ? input.value : null;
    }
  };
  global.FSHO_USE_REAL_ADAPTER = fetchImpl ? "1" : "";
  if (fetchImpl) global.fetch = fetchImpl;
  const resolved = require.resolve("./two-stage.js");
  delete require.cache[resolved];
  require("./two-stage.js");
  try {
    await fn(ui);
  } finally {
    delete require.cache[resolved];
    global.document = prev.document;
    global.location = prev.location;
    global.localStorage = prev.localStorage;
    global.sessionStorage = prev.sessionStorage;
    global.addEventListener = prev.addEventListener;
    global.fetch = prev.fetch;
    global.FormData = prev.FormData;
    global.FSHO_USE_REAL_ADAPTER = prev.flag;
  }
}

async function clickThrough(ui, property, ownership) {
  ui.form.onsubmit({ preventDefault() {} });
  await settleUi();
  const propertyButton = findButton(ui.ask, property);
  assert.ok(propertyButton, JSON.stringify({ card: cardText(ui), ask: nodeText(ui.ask), err: ui.error.textContent, errHidden: ui.error.hidden, formHidden: ui.form.hidden, summary: nodeText(ui.summary) }));
  propertyButton.onclick();
  await settleUi();
  assert.notEqual(cardText(ui), "");
  findButton(ui.ask, ownership).onclick();
  await settleUi();
  assert.notEqual(cardText(ui), "");
  const years = findButton(ui.ask, "owned_10y_plus");
  if (years) { years.onclick(); await settleUi(); }
}

test("the owner step shows a note and keeps the same choices", async () => {
  await withPublicForm(producerFetch({ status: 200, body: { ok: true, claimed: true, tier: "hot", status: "claimed", priority_tier: null } }), async (ui) => {
    ui.form.onsubmit({ preventDefault() {} });
    await settleUi();
    assert.doesNotMatch(nodeText(ui.ask), /We do not work with agents or wholesalers/);
    findButton(ui.ask, "sfh").onclick();
    await settleUi();
    assert.match(nodeText(ui.ask), /Are you the owner, or can you make the decision to sell\?/);
    assert.match(nodeText(ui.ask), /We do not work with agents or wholesalers\./);
    assert.deepEqual(queryAll(ui.ask, "button,input").filter(function (b) { return b.tagName === "button"; }).map(function (b) { return b.dataset.v; }), ["sole_owner", "all_agree", "decision_maker", "no"]);
    findButton(ui.ask, "sole_owner").onclick();
    await settleUi();
    assert.doesNotMatch(nodeText(ui.ask), /We do not work with agents or wholesalers/);
    assert.match(nodeText(ui.ask), /How long have you owned the home\?/);
    findButton(ui.ask, "owned_10y_plus").onclick();
    await settleUi();
    assert.match(nodeText(ui.ask), /Who is living there\?/);
  });
});

test("paint keeps a screen for hot, follow-up, declined, and thrown renders", async () => {
  await withPublicForm(producerFetch({ status: 200, body: { ok: true, claimed: true, tier: "hot", status: "claimed", priority_tier: null } }), async (ui) => {
    await clickThrough(ui, "sfh", "sole_owner");
    assert.equal(ui.form.hidden, true);
    assert.match(nodeText(ui.ask), /Optional 1 of 4/);
    assert.match(nodeText(ui.ask), /Who is living there\?/);
  });

  await withPublicForm(producerFetch({ status: 200, body: { ok: true, claimed: true, tier: "follow_up", status: "claimed" } }), async (ui) => {
    await clickThrough(ui, "sfh", "no");
    assert.match(nodeText(ui.follow), /Thanks\. We'll follow up\./);
    assert.match(nodeText(ui.follow), /We saved your info and will be in touch\./);
    assert.equal(ui.error.hidden, true);
  });

  await withPublicForm(producerFetch({ status: 503, body: { ok: false, status: "not_configured" } }), async (ui) => {
    await clickThrough(ui, "sfh", "sole_owner");
    assert.equal(ui.form.hidden, true);
    assert.match(nodeText(ui.ask), /Are you the owner, or can you make the decision to sell\?/);
    assert.equal(ui.error.hidden, false);
    assert.equal(ui.error.textContent, "That step did not save. You can try again.");
    assert.equal(nodeText(ui.thanks).trim(), "");
  });

  await withPublicForm(producerFetch(
    { status: 200, body: { ok: true, claimed: true, tier: "hot", status: "claimed", priority_tier: null } },
    { status: 200, body: { ok: false, status: "needs_reconcile" } }
  ), async (ui) => {
    await clickThrough(ui, "sfh", "sole_owner");
    assert.equal(ui.form.hidden, true);
    assert.match(nodeText(ui.ask), /Are you the owner, or can you make the decision to sell\?/);
    assert.equal(ui.error.hidden, false);
    assert.equal(ui.error.textContent, "That step did not save. You can try again.");
    assert.equal(nodeText(ui.thanks).trim(), "");
    assert.doesNotMatch(cardText(ui), /Optional 1 of 4/);
    assert.doesNotMatch(cardText(ui), /Thanks\. We have your info/);
  });

  await withPublicForm(producerFetch(
    { status: 200, body: { ok: true, claimed: true, tier: "hot", status: "claimed" } },
    { throw: true }
  ), async (ui) => {
    await clickThrough(ui, "sfh", "decision_maker");
    assert.match(nodeText(ui.ask), /Are you the owner, or can you make the decision to sell\?/);
    assert.equal(ui.error.textContent, "That step did not save. You can try again.");
    assert.equal(nodeText(ui.thanks).trim(), "");
    assert.doesNotMatch(cardText(ui), /Optional 1 of 4/);
  });

  await withPublicForm(producerFetch({ status: 200, body: { ok: true, status: "claimed" } }), async (ui) => {
    await clickThrough(ui, "sfh", "sole_owner");
    assert.match(nodeText(ui.ask), /Are you the owner, or can you make the decision to sell\?/);
    assert.equal(ui.error.textContent, "That step did not save. You can try again.");
    assert.equal(nodeText(ui.thanks).trim(), "");
    assert.doesNotMatch(cardText(ui), /Optional 1 of 4/);
  });

  let reservedClaims = 0;
  await withPublicForm((url, init) => {
    const body = JSON.parse(init.body);
    if (body.op === "reserve") reservedClaims += 1;
    if (body.op === "claim") return Promise.resolve(jsonResponse(200, { ok: true, claimed: false, status: "already_claimed" }));
    if (body.op === "reserve") return Promise.resolve(jsonResponse(200, { ok: true, status: "reserved" }));
    return Promise.resolve(jsonResponse(200, { ok: true, status: body.op === "park" ? "parked" : "saved" }));
  }, async (ui) => {
    await clickThrough(ui, "multi_2_4", "all_agree");
    assert.equal(reservedClaims, 1);
    assert.match(nodeText(ui.thanks), /Thanks\. We have your info\./);
    assert.match(nodeText(ui.thanks), /Thanks for filling out your info\. Our team will reach out soon\./);
    assert.doesNotMatch(nodeText(ui.thanks), /\blead\b/i);
    assert.equal(ui.error.hidden, true);
    assert.doesNotMatch(cardText(ui), /Optional 1 of 4/);
  });

  await withPublicForm(producerFetch(
    { status: 200, body: { ok: true, claimed: false, status: "already_claimed" } },
    { status: 200, body: { ok: false, status: "needs_reconcile" } }
  ), async (ui) => {
    await clickThrough(ui, "sfh", "sole_owner");
    assert.match(nodeText(ui.ask), /Are you the owner, or can you make the decision to sell\?/);
    assert.equal(ui.error.hidden, false);
    assert.equal(ui.error.textContent, "That step did not save. You can try again.");
    assert.equal(nodeText(ui.thanks).trim(), "");
    assert.doesNotMatch(cardText(ui), /Thanks\. We have your info/);
  });

  let repeatReserves = 0;
  await withPublicForm((url, init) => {
    const body = JSON.parse(init.body);
    if (body.op === "reserve") {
      repeatReserves += 1;
      return Promise.reject(new Error("reserve"));
    }
    if (body.op === "claim") return Promise.resolve(jsonResponse(200, { ok: true, claimed: false, status: "already_claimed", reserved: true }));
    return Promise.resolve(jsonResponse(200, { ok: true, status: body.op === "park" ? "parked" : "saved" }));
  }, async (ui) => {
    await clickThrough(ui, "sfh", "all_agree");
    assert.equal(repeatReserves, 0);
    assert.match(nodeText(ui.thanks), /Thanks\. We have your info\./);
    assert.equal(ui.error.hidden, true);
  });

  await withPublicForm(null, async (ui) => {
    ui.form.onsubmit({ preventDefault() {} });
    await settleUi();
    assert.match(nodeText(ui.ask), /What kind of property is it\?/);
    const orig = ui.ask.replaceChildren.bind(ui.ask);
    let boom = true;
    ui.ask.replaceChildren = function () {
      orig();
      if (boom) {
        boom = false;
        throw new Error("paint failed");
      }
    };
    findButton(ui.ask, "sfh").onclick();
    await settleUi();
    assert.equal(ui.form.hidden, true);
    assert.match(nodeText(ui.ask), /That step did not save\. You can try again\./);
    assert.equal(ui.error.hidden, false);
    assert.equal(ui.error.textContent, "That step did not save. You can try again.");
    assert.notEqual(cardText(ui), "");
  });
});

test("visitor thanks and follow-up copy do not call the person a lead", () => {
  for (const copy of [flow.THANKS, flow.FOLLOW_UP, flow.NOT_FIT]) {
    assert.doesNotMatch(copy.headline + " " + copy.body, /\blead\b/i);
    assert.doesNotMatch(copy.headline + " " + copy.body, /this lead|the lead/i);
  }
  assert.equal(flow.THANKS.headline, "Thanks. We have your info.");
  assert.equal(flow.THANKS.body, "Thanks for filling out your info. Our team will reach out soon.");
  assert.equal(flow.FOLLOW_UP.headline, "Thanks. We'll follow up.");
  assert.equal(flow.FOLLOW_UP.body, "We saved your info and will be in touch.");
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  assert.match(src, /Server already claimed this lead\. Reserve already succeeded\./);
  assert.match(src, /transaction_id is the lead id\./);
  const gen = fs.readFileSync(path.join(__dirname, "gen.py"), "utf8");
  const publicSrc = gen.slice(gen.indexOf("def public_intake"), gen.indexOf("def hero"));
  assert.doesNotMatch(publicSrc, /this lead|the lead/i);
  assert.doesNotMatch(gen, /Park this lead|parks the lead/);
});

test("a new contact submit after a reserved intake shows enrich and can reserve", async () => {
  const KEY = "dummy-hmac-key";
  const KID = "kid-test";
  const EDGE = "https://edge.example.test/functions/v1";
  const HOOK = "https://hooks.example.test/catch";
  const INTAKE_A = "11111111-1111-4111-8111-111111111111";
  const INTAKE_B = "55555555-5555-4555-8555-555555555555";
  const BIND_A = "22222222-2222-4222-8222-222222222222";
  const BIND_B = "66666666-6666-4666-8666-666666666666";
  const env = {
    INTAKE_HMAC_KEY_V1: KEY,
    INTAKE_HMAC_KID: KID,
    INTAKE_EDGE_BASE_URL: EDGE,
    INTAKE_ZAP_HOOK_URL: HOOK
  };
  const issued = [
    { intake_id: INTAKE_A, session_binding: BIND_A },
    { intake_id: INTAKE_B, session_binding: BIND_B }
  ];
  let mintCount = 0;
  const reservedIds = new Set();
  const hooks = [];
  const parks = [];
  function edgeJson(status, body) {
    return { status, headers: { get() { return ""; } }, json: async () => body };
  }
  async function edge(url, init) {
    const target = String(url);
    if (/zapier\.com|fsho\.co|hooks\.zapier/i.test(target)) throw new Error("live call blocked");
    const body = init && init.body ? JSON.parse(init.body) : {};
    if (target === HOOK) {
      hooks.push(body);
      return edgeJson(200, { ok: true });
    }
    if (target.endsWith("/mint")) {
      const row = issued[mintCount];
      mintCount += 1;
      if (!row) return edgeJson(500, { ok: false, status: "too_many_mints" });
      return edgeJson(200, { ok: true, intake_id: row.intake_id, session_binding: row.session_binding, kid: KID });
    }
    if (target.endsWith("/park")) {
      parks.push(body);
      return edgeJson(200, { ok: true, status: "parked" });
    }
    if (target.endsWith("/answer")) return edgeJson(200, { ok: true, status: "saved" });
    if (target.endsWith("/claim")) {
      const id = body.envelope && body.envelope.intake_id;
      if (reservedIds.has(id)) return edgeJson(200, { ok: true, claimed: false, status: "already_claimed" });
      return edgeJson(200, { ok: true, claimed: true, tier: "hot", status: "claimed", priority_tier: null });
    }
    if (target.endsWith("/reserve")) {
      reservedIds.add(body.envelope.intake_id);
      return edgeJson(200, { ok: true, status: "dispatch_intended_committed", reservation_id: "44444444-4444-4444-8444-444444444444", reservation_generation: 1 });
    }
    if (target.endsWith("/enrich")) return edgeJson(200, { ok: true, status: "saved", priority_tier: "p3" });
    return edgeJson(500, { ok: false, status: "unexpected" });
  }
  let jar = "";
  const fetchImpl = async (url, init) => {
    const result = await producer.handle({
      httpMethod: "POST",
      headers: { cookie: jar, "x-nf-client-connection-ip": "203.0.113.7", "content-type": "application/json" },
      body: init.body
    }, { env, fetch: edge, now: () => 1700000000000, retryMs: 0 });
    const next = String(result.headers["set-cookie"] || "").split(";")[0];
    if (next) jar = next;
    return {
      status: result.statusCode,
      headers: { get() { return ""; } },
      json: () => Promise.resolve(JSON.parse(result.body))
    };
  };
  function setField(form, name, value) {
    const input = queryAll(form, "button,input").find((node) => node.tagName === "input" && node.getAttribute("name") === name);
    assert.ok(input, name);
    input.value = value;
  }
  async function choose(ui, value) {
    const button = findButton(ui.ask, value);
    assert.ok(button, nodeText(ui.ask));
    button.onclick();
    await settleUi();
  }

  await withPublicForm(fetchImpl, async (ui) => {
    await clickThrough(ui, "sfh", "sole_owner");
    assert.equal(mintCount, 1);
    assert.equal(parks.length, 1);
    assert.equal(parks[0].envelope.intake_id, INTAKE_A);
    assert.equal(hooks.length, 1);
    assert.equal(hooks[0].intake_id, INTAKE_A);
    assert.equal(hooks[0].full_name, contact.name);
    assert.equal(ui.form.hidden, true);
    assert.equal(nodeText(ui.thanks).trim(), "");
    assert.match(nodeText(ui.ask), /Optional 1 of 4/);
    assert.match(nodeText(ui.ask), /Who is living there\?/);
    assert.equal(ui.error.hidden, true);
  });

  await withPublicForm(fetchImpl, async (ui) => {
    setField(ui.form, "name", "Second Visitor");
    setField(ui.form, "email", "second.visitor@example.com");
    setField(ui.form, "phone", "5550100200");
    setField(ui.form, "address", "200 Example Ave");
    await clickThrough(ui, "sfh", "sole_owner");
    assert.equal(mintCount, 2);
    assert.equal(parks.length, 2);
    assert.equal(parks[1].envelope.intake_id, INTAKE_B);
    assert.notEqual(parks[1].envelope.intake_id, parks[0].envelope.intake_id);
    assert.equal(parks[1].payload.full_name, "Second Visitor");
    assert.equal(parks[1].payload.email, "second.visitor@example.com");
    assert.equal(hooks.length, 2);
    assert.equal(hooks[1].intake_id, INTAKE_B);
    assert.equal(hooks[1].full_name, "Second Visitor");
    assert.equal(hooks[1].email, "second.visitor@example.com");
    assert.equal(hooks[1].phone, "5550100200");
    assert.equal(nodeText(ui.thanks).trim(), "");
    assert.match(nodeText(ui.ask), /Optional 1 of 4/);
    assert.match(nodeText(ui.ask), /Who is living there\?/);
    assert.equal(ui.error.hidden, true);
    await choose(ui, "owner_occupied");
    assert.match(nodeText(ui.ask), /What condition is the property in\?/);
    await choose(ui, "good");
    assert.match(nodeText(ui.ask), /Is it listed with an agent\?/);
    await choose(ui, "not_listed");
    assert.match(nodeText(ui.ask), /When do you need to sell\?/);
    await choose(ui, "asap");
    assert.match(nodeText(ui.thanks), /Thanks\. We have your info\./);
    assert.match(nodeText(ui.thanks), /Thanks for filling out your info\. Our team will reach out soon\./);
    assert.doesNotMatch(nodeText(ui.thanks), /\blead\b/i);
    assert.doesNotMatch(nodeText(ui.follow), /\blead\b/i);
    assert.equal(hooks.length, 2);
    assert.equal(ui.error.hidden, true);
  });
});

test("a reserved public completion notifies pixels once, and a failed reserve does not", () => {
  const calls = [];
  globalThis.FSHOPixels = { onReserved(id) { calls.push(id); } };
  try {
    const quiet = run();
    quiet.session.submitContact(contact);
    quiet.session.answer("type", "sfh");
    quiet.session.answer("ownership", "sole_owner");
    quiet.session.answer("ownership_length", "owned_10y_plus");
    assert.deepEqual(calls, []);

    const dataLayer = [];
    const local = memory();
    const sessionStore = memory();
    const tag = { loaded: false, load() { this.loaded = true; } };
    const condo = flow.createFlow(flow.createMockAdapter(), tag, {
      localStorage: memory(), sessionStorage: memory(), dataLayer: [], publicForm: true
    });
    condo.submitContact(contact);
    condo.answer("type", "condo");
    assert.deepEqual(calls, []);
    const again = flow.createFlow(flow.createMockAdapter(), tag, {
      localStorage: memory(), sessionStorage: memory(), dataLayer: [], publicForm: true
    });
    again.submitContact(contact);
    again.answer("type", "sfh");
    again.adapter.reserve = () => ({ ok: false, status: "held" });
    const held = again.answer("ownership", "sole_owner");
    again.answer("ownership_length", "owned_10y_plus");
    assert.equal(held.ok, false);
    assert.deepEqual(calls, []);
    const adapter = flow.createMockAdapter();
    const pub = flow.createFlow(adapter, tag, {
      localStorage: local, sessionStorage: sessionStore, dataLayer, publicForm: true
    });
    pub.submitContact(contact);
    pub.answer("type", "sfh");
    const hot = pub.answer("ownership", "sole_owner");
    pub.answer("ownership_length", "owned_10y_plus");
    assert.equal(hot.ok, true);
    assert.deepEqual(calls, [pub.state.leadId]);
    pub.answer("occupancy", "owner");
    assert.deepEqual(calls, [pub.state.leadId]);
    const second = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } }, {
      localStorage: local, sessionStorage: sessionStore, dataLayer, publicForm: true
    });
    second.submitContact(contact);
    second.answer("type", "multi_2_4");
    second.answer("ownership", "all_agree");
    second.answer("ownership_length", "owned_10y_plus");
    assert.deepEqual(calls, [pub.state.leadId]);
    globalThis.FSHOPixels = { onReserved() { throw new Error("pixel down"); } };
    const noisy = flow.createFlow(flow.createMockAdapter(), tag, {
      localStorage: memory(), sessionStorage: memory(), dataLayer: [], publicForm: true
    });
    noisy.submitContact(contact);
    noisy.answer("type", "sfh");
    const still = noisy.answer("ownership", "decision_maker");
    noisy.answer("ownership_length", "owned_10y_plus");
    assert.equal(still.ok, true);
    assert.equal(still.view.branch, "hot");
  } finally {
    delete globalThis.FSHOPixels;
  }
});

test("callConversion false: a tel tap pushes nothing and sends no conversion", () => {
  const page = { dataLayer: [] };
  const sent = [];
  page.gtag = (...a) => sent.push(a);
  const off = pixels.createTracker({ adsCallSendTo: "AW-16781895992/YrLzCKa9g4sdELjSncI-", callConversion: false }, { window: page, sessionStorage: memory(), setInterval() { return 1; }, clearInterval() {} });
  const anchor = { getAttribute: (name) => name === "href" ? "tel:+19109945565" : "" };
  off.onClick({ target: { closest: (sel) => sel === "a" ? anchor : null } });
  off.flush();
  assert.deepEqual(page.dataLayer, []);
  assert.deepEqual(sent, []);
  const on = pixels.createTracker({ adsCallSendTo: "AW-16781895992/YrLzCKa9g4sdELjSncI-" }, { window: page, sessionStorage: memory() });
  on.onClick({ target: { closest: (sel) => sel === "a" ? anchor : null } });
  assert.deepEqual(page.dataLayer, [{ event: "click_to_call" }]);
  assert.equal(sent.length, 1);
});

test("pixel conversions dedupe on lead id and click-to-call does not load gtag", () => {
  const src = fs.readFileSync(path.join(__dirname, "pixels.js"), "utf8");
  for (const needle of ["/step-2", "/thank-you", "pagePath", "location.pathname", "gtag/js", 'gtag("config"', "gtag('config'"]) {
    assert.equal(src.includes(needle), false, needle);
  }
  const store = memory();
  const fbqCalls = [];
  const oaiqCalls = [];
  const scripts = [];
  const root = {
    fbq: (...args) => fbqCalls.push(args),
    oaiq: (...args) => oaiqCalls.push(args),
    document: {
      head: { appendChild(node) { scripts.push(node); } },
      createElement() { return { async: false, type: "", src: "" }; }
    }
  };
  const cfg = { adsCallSendTo: "AW-16781895992/YrLzCKa9g4sdELjSncI-", clickceaseConversion: "https://www.clickcease.com/monitor/cccontrack.js" };
  const first = pixels.createTracker(cfg, { window: root, sessionStorage: store, setInterval() { return 1; }, clearInterval() {} });
  first.onReserved("");
  first.onReserved("lead-1");
  first.onReserved("lead-1");
  assert.equal(root.ccConVal, 0);
  assert.equal(scripts.length, 1);
  assert.equal(scripts[0].async, true);
  assert.equal(scripts[0].src, cfg.clickceaseConversion);
  assert.deepEqual(fbqCalls, [["track", "Lead", {}, { eventID: "lead-1" }]]);
  assert.equal(oaiqCalls[0][0], "measure");
  assert.equal(oaiqCalls[0][1], "lead_created");
  assert.deepEqual(oaiqCalls[0][2], { type: "customer_action" });
  assert.deepEqual(oaiqCalls[0][3], { event_id: "lead-1" });
  assert.equal(oaiqCalls[1][1], "custom");
  assert.equal(oaiqCalls[1][3].custom_event_name, "seller_form_completed");
  assert.equal(oaiqCalls[1][3].event_id, "lead-1:seller_form_completed");
  first.onReserved("lead-2");
  assert.equal(fbqCalls.length, 2);
  assert.equal(scripts.length, 1);
  const reloaded = pixels.createTracker(cfg, { window: root, sessionStorage: store });
  reloaded.onReserved("lead-1");
  reloaded.onReserved("lead-2");
  assert.equal(fbqCalls.length, 2);

  const sent = [];
  const page = { dataLayer: [] };
  const queued = pixels.createTracker(cfg, {
    window: page,
    sessionStorage: memory(),
    setInterval() { return 7; },
    clearInterval() {}
  });
  const anchor = { getAttribute: (name) => name === "href" ? "tel:+19106366669" : "" };
  queued.onClick({ target: { closest: (sel) => sel === "a" ? anchor : null } });
  assert.deepEqual(page.dataLayer, [{ event: "click_to_call" }]);
  assert.equal(JSON.stringify(page.dataLayer).includes("636-6669"), false);
  assert.equal(typeof page.gtag, "undefined");
  page.gtag = (command, name, payload) => sent.push([command, name, payload]);
  queued.flush();
  assert.deepEqual(sent, [["event", "conversion", {
    send_to: "AW-16781895992/YrLzCKa9g4sdELjSncI-",
    value: 1.0,
    currency: "USD",
    transport_type: "beacon"
  }]]);
  queued.onClick({ target: { closest: () => anchor } });
  queued.flush();
  assert.equal(sent.length, 2);
  assert.equal(sent.some((row) => row[1] === "config" || row[0] === "config"), false);
  queued.onClick({ target: { closest: () => ({ getAttribute: () => "/faq/" }) } });
  assert.equal(page.dataLayer.length, 2);
});

test("first and last touch, cookies, and device stay off the dataLayer", async () => {
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  assert.equal(/document\.cookie\s*=/.test(src), false);
  assert.equal(src.includes("document.cookie"), true);
  assert.deepEqual(flow.SIGNAL_KEYS, producer.SIGNALS);
  assert.equal(producer.deviceCategory(""), "");
  assert.equal(producer.deviceCategory("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"), "mobile");
  assert.equal(producer.deviceCategory("Mozilla/5.0 (iPad; CPU OS 16_0 like Mac OS X)"), "tablet");
  assert.equal(producer.deviceCategory("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"), "tablet");
  assert.equal(producer.deviceCategory("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"), "mobile");
  assert.equal(producer.deviceCategory("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "desktop");
  assert.equal(producer.gaClientId("GA1.1.111.222"), "111.222");
  assert.equal(producer.gaClientId(""), "");
  const local = memory();
  const first = flow.captureAttribution("?" + flow.SIGNAL_KEYS.map((key) => key + "=" + encodeURIComponent("ft-" + key)).join("&"), local, null, {
    href: "https://fsho.co/landing?gclid=G-FIRST",
    path: "/landing",
    hostname: "fsho.co",
    referrer: "https://www.google.com/search",
    cookie: "_ga=GA1.1.111.222; _gcl_aw=GCL.1.aw; _fbp=fb.1.1.9",
    userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
    now: 1700000000000
  });
  for (const key of flow.SIGNAL_KEYS) assert.equal(first[key], "ft-" + key, key);
  assert.equal(first.visits.length, 1);
  assert.equal(first.visits[0].q.gclid, "ft-gclid");
  assert.equal(first.visits[0].h, "https://fsho.co/landing?gclid=G-FIRST");
  assert.equal(first.visits[0].c.includes("_ga="), true);
  const later = flow.captureAttribution("?" + flow.SIGNAL_KEYS.map((key) => key + "=" + encodeURIComponent("lt-" + key)).join("&") + "&msclkid=bad%20id", local, null, {
    href: "https://fairandsimplehomeoffer.com/sell?utm_source=later",
    hostname: "FairAndSimpleHomeOffer.com",
    referrer: "https://fsho.co/landing",
    cookie: "_fbc=fb.1.9.Ab",
    userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    now: 1700000001000
  });
  for (const key of flow.SIGNAL_KEYS) assert.equal(later[key], "ft-" + key, key);
  assert.equal(later.visits.length, 2);
  assert.equal(later.visits[1].q.gclid, "lt-gclid");
  assert.equal(later.visits[1].q.msclkid, "bad id");
  assert.equal(later.visits[0].q.gclid, "ft-gclid");
  const calls = [];
  const adapter = flow.createRealAdapter({
    mode: "producer",
    transport(url, init) {
      calls.push(JSON.parse(init.body));
      return { status: 200, body: { ok: true, status: "parked" } };
    }
  });
  const parked = await flow.createFlow(adapter, { loaded: false, load() {} }, {
    search: "",
    localStorage: local,
    sessionStorage: memory(),
    dataLayer: [],
    page: { path: "/sell", hostname: "fairandsimplehomeoffer.com", now: 1700000002000 }
  }).submitContact(contact);
  assert.equal(parked.ok, true);
  assert.equal(calls[0].op, "park");
  assert.equal(calls[0].gclid, "ft-gclid");
  assert.equal(calls[0].msclkid, undefined);
  assert.equal(calls[0].attribution, undefined);
  assert.equal(calls[0].touch.visits.length, 3);
  assert.equal(calls[0].touch.visits[0].q.keyword, "ft-keyword");
  assert.equal(calls[0].touch.visits[1].q.utm_source, "lt-utm_source");
  assert.equal(calls[0].touch.visits[2].p, "/sell");
  assert.equal(calls[0].touch.visits[2].o, "fairandsimplehomeoffer.com");
  assert.equal(calls[0].touch.lead_id, parked.view.leadId);
  const visited = await producerSteps([
    Object.assign({
      op: "park",
      full_name: "Ada Lovelace",
      address_line: "1 Main St",
      phone: "5550100199",
      email: "ada@example.com",
      gclid: "ft-gclid",
      lead_id: calls[0].touch.lead_id,
      touch: calls[0].touch
    }),
    { op: "reserve", stage: "final", destination: "crm_create", touch: calls[0].touch, gclid: "lt-gclid" }
  ]);
  const visitHook = visited.capture.find((row) => row.url === visited.env.INTAKE_ZAP_HOOK_URL).body;
  assert.equal(visitHook.attr_gclid, "ft-gclid");
  assert.equal(visitHook.attr_ft_gclid, "ft-gclid");
  assert.equal(visitHook.attr_lt_gclid, "lt-gclid");
  assert.equal(visitHook.attr_ft_msclkid, "ft-msclkid");
  assert.equal(visitHook.attr_lt_msclkid, "ft-msclkid");
  assert.equal(visitHook.attr_lt_utm_source, "lt-utm_source");
  assert.equal(visitHook.attr_landing_page, "https://fsho.co/landing?gclid=G-FIRST");
  assert.equal(visitHook.attr_lt_landing_page, "https://fairandsimplehomeoffer.com/sell?utm_source=later");
  assert.equal(visitHook.attr_landing_path, "/landing");
  assert.equal(visitHook.attr_lt_landing_path, "/sell");
  assert.equal(visitHook.attr_ft_hostname, "fsho.co");
  assert.equal(visitHook.attr_hostname, "fairandsimplehomeoffer.com");
  assert.equal(visitHook.attr_submit_hostname, "fairandsimplehomeoffer.com");
  assert.equal(visitHook.attr_submit_path, "/sell");
  assert.equal(visitHook.attr_referrer, "https://www.google.com/search");
  assert.equal(visitHook.attr_lt_referrer, "https://fsho.co/landing");
  assert.equal(visitHook.attr_device, "desktop");
  assert.equal(visitHook.attr_ga_client_id, "111.222");
  assert.equal(visitHook.attr_gcl_aw, "GCL.1.aw");
  assert.equal(visitHook.attr_fbp, "fb.1.1.9");
  assert.equal(visitHook.attr_fbc, "fb.1.9.Ab");
  assert.equal(visitHook.attr_first_seen, new Date(1700000000000).toISOString());
  assert.equal(visitHook.attr_last_seen, new Date(1700000002000).toISOString());
  assert.equal(visitHook.attr_lead_id, calls[0].touch.lead_id);
  assert.equal(visitHook.attr_transaction_id, calls[0].touch.lead_id);
  assert.equal(visited.capture.find((row) => row.url.endsWith("/park")).body.payload.gclid, "ft-gclid");
  assert.equal(visited.capture.find((row) => row.url.endsWith("/reserve")).body.payload.gclid, "ft-gclid");
  const seen = [];
  const direct = flow.createRealAdapter({
    transport(url, init) {
      seen.push(JSON.parse(init.body));
      if (url.endsWith("/mint")) return { status: 200, body: { ok: true, intake_id: "i", session_binding: "s", kid: "k" } };
      return { status: 200, body: { ok: true, status: "parked" } };
    }
  });
  await direct.park({ name: "Ada Lovelace", address: "1 Main St", phone: "5550100199", email: "ada@example.com", gclid: "G1", touch: { ft: { gclid: "G1", msclkid: "M1" } } });
  const payload = seen.find((row) => row.payload).payload;
  assert.equal(payload.gclid, "G1");
  assert.equal(payload.touch, undefined);
  assert.equal(payload.msclkid, undefined);
  assert.equal(JSON.stringify(seen).includes("msclkid"), false);
  const dataLayer = [];
  const hot = flow.createFlow(flow.createMockAdapter(), { loaded: false, load() { this.loaded = true; } }, {
    localStorage: local, sessionStorage: memory(), dataLayer
  });
  hot.submitContact(contact);
  hot.answer("type", "sfh");
  hot.answer("ownership", "sole_owner");
  hot.answer("ownership_length", "owned_10y_plus");
  // First-touch click ids stay off the dataLayer. Only the 90-day latest-click record
  // (fsho_ad_clicks) feeds gclid, gbraid, and wbraid, and none was captured here.
  const blank = { gclid: "", gbraid: "", wbraid: "" };
  assert.deepEqual(dataLayer, [
    Object.assign({ event: "seller_form_partial", transaction_id: hot.state.leadId }, blank),
    Object.assign({ event: "seller_form_completed", transaction_id: hot.state.leadId }, blank)
  ]);
});

const HOOK_CONTEXT_KEYS = [
  "attr_landing_page", "attr_ft_landing_page", "attr_lt_landing_page",
  "attr_landing_path", "attr_ft_landing_path", "attr_lt_landing_path",
  "attr_hostname", "attr_ft_hostname", "attr_lt_hostname",
  "attr_referrer", "attr_ft_referrer", "attr_lt_referrer",
  "attr_first_seen", "attr_last_seen",
  "attr_submit_path", "attr_submit_hostname", "attr_submit_ts",
  "attr_device", "attr_lead_id", "attr_transaction_id",
  "attr_ga_client_id", "attr_gcl_aw", "attr_gcl_gb", "attr_fbp", "attr_fbc"
];

function hookAttrKeys() {
  return producer.SIGNALS.flatMap((key) => {
    const row = ["attr_ft_" + key, "attr_lt_" + key];
    if (key !== "device") row.unshift("attr_" + key);
    return row;
  }).concat(HOOK_CONTEXT_KEYS);
}

function producerDeps(capture) {
  const env = {
    INTAKE_HMAC_KEY_V1: "dummy-hmac-key",
    INTAKE_HMAC_KID: "kid-test",
    INTAKE_EDGE_BASE_URL: "https://edge.example.test/functions/v1",
    INTAKE_ZAP_HOOK_URL: "https://hooks.example.test/catch",
    INTAKE_SENTINEL: "SENTINEL-NOT-A-FIELD"
  };
  const fetchImpl = async (url, init) => {
    const target = String(url);
    if (/zapier\.com|hooks\.zapier|fsho\.co|fairandsimplehomeoffer\.com/i.test(target)) throw new Error("live call blocked");
    const body = init && init.body ? JSON.parse(init.body) : {};
    capture.push({ url: target, body });
    const json = (status, payload) => ({ status, headers: { get() { return ""; } }, json: async () => payload });
    if (target === env.INTAKE_ZAP_HOOK_URL) return json(200, { ok: true });
    if (target.endsWith("/mint")) {
      return json(200, { ok: true, intake_id: "11111111-1111-4111-8111-111111111111", session_binding: "22222222-2222-4222-8222-222222222222", kid: "kid-test" });
    }
    if (target.endsWith("/reserve")) {
      return json(200, { ok: true, status: "dispatch_intended_committed", reservation_id: "44444444-4444-4444-8444-444444444444", reservation_generation: 1 });
    }
    return json(200, { ok: true, status: target.endsWith("/park") ? "parked" : "saved" });
  };
  return { env, fetch: fetchImpl, now: () => 1700000000000, retryMs: 0 };
}

async function producerSteps(steps, extraCookie) {
  const capture = [];
  const deps = producerDeps(capture);
  let jar = "";
  const responses = [];
  for (const step of steps) {
    const res = await producer.handle({
      httpMethod: "POST",
      headers: {
        cookie: [jar, extraCookie || ""].filter(Boolean).join("; "),
        "x-nf-client-connection-ip": "203.0.113.7"
      },
      body: JSON.stringify(step)
    }, deps);
    const next = String(res.headers["set-cookie"] || "").split(";")[0];
    if (next) jar = next;
    responses.push(res);
  }
  return { capture, responses, env: deps.env };
}

test("the catch hook lists every attribution key, keeps edge first touch, and sanitizes", async () => {
  assert.deepEqual(producer.HOOK_ATTR_KEYS, hookAttrKeys());
  assert.equal(producer.HOOK_ATTR_KEYS.length, 93);
  const edgeKeys = ["gclid", "gbraid", "wbraid", "fbclid", "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id"];
  const ft = {};
  const lt = {};
  const tampered = {};
  producer.SIGNALS.forEach((key) => {
    ft[key] = "ft-" + key;
    lt[key] = "lt-" + key;
    tampered[key] = "zz-" + key;
  });
  const firstTouch = {
    ft, lt: Object.assign({}, ft),
    landing_page: "https://fsho.co/landing?gclid=ft-gclid",
    landing_path: "/landing",
    hostname: "fsho.co",
    referrer: "https://www.google.com/search",
    first_seen: "2026-11-01T15:04:05.000Z",
    last_seen: "2026-11-01T15:04:05.000Z",
    submit_path: "/landing",
    submit_hostname: "fsho.co",
    ua_device: "mobile",
    lead_id: "lead_fixed_1",
    ga_client_id: "111.222",
    gcl_aw: "GCL.1.aw",
    fbp: "fb.1.1.9",
    fbc: "fb.1.client"
  };
  const lastTouch = {
    ft: tampered,
    lt,
    lt_landing_page: "https://fairandsimplehomeoffer.com/sell",
    lt_landing_path: "/sell",
    lt_hostname: "fairandsimplehomeoffer.com",
    lt_referrer: "https://fsho.co/landing",
    last_seen: "2026-11-13T14:35:00.000Z",
    submit_path: "/sell",
    submit_hostname: "fairandsimplehomeoffer.com",
    ua_device: "mobile",
    lead_id: "lead_other",
    landing_page: "javascript:alert(1)"
  };
  const park = Object.assign({
    op: "park",
    full_name: "Ada Lovelace",
    address_line: "1 Main St",
    phone: "5550100199",
    email: "ada@example.com",
    lead_id: "lead_fixed_1",
    touch: firstTouch
  }, Object.fromEntries(edgeKeys.map((key) => [key, "ft-" + key])));
  const answer = Object.assign({
    op: "answer",
    question: "type",
    answer: "sfh",
    lead_id: "lead_other",
    touch: lastTouch
  }, Object.fromEntries(edgeKeys.map((key) => [key, "lt-" + key])));
  const reserved = await producerSteps([
    park,
    answer,
    { op: "reserve", stage: "final", destination: "crm_create", touch: lastTouch, gclid: "lt-gclid" }
  ], "_ga=GA1.1.999.888; _fbc=fb.1.9.FROM-HEADER; _gcl_gb=GCL.header.gb");
  reserved.responses.forEach((res) => assert.equal(res.statusCode, 200, res.body));
  const parks = reserved.capture.filter((row) => row.url.endsWith("/park"));
  const answers = reserved.capture.filter((row) => row.url.endsWith("/answer"));
  const reserves = reserved.capture.filter((row) => row.url.endsWith("/reserve"));
  assert.equal(parks[0].body.payload.gclid, "ft-gclid");
  assert.equal(parks[0].body.payload.utm_source, "ft-utm_source");
  assert.equal(parks[0].body.payload.lead_id, "lead_fixed_1");
  assert.equal(parks[0].body.payload.touch, undefined);
  assert.equal(parks[0].body.payload.msclkid, undefined);
  assert.equal(JSON.stringify(parks[0].body.payload).includes("attr_"), false);
  assert.equal(answers[0].body.payload.gclid, "ft-gclid");
  assert.equal(answers[0].body.payload.utm_campaign, "ft-utm_campaign");
  assert.equal(reserves[0].body.payload.gclid, "ft-gclid");
  assert.equal(reserves[0].body.payload.client_ip, undefined);
  assert.equal(JSON.stringify(reserves[0].body).includes("fairandsimplehomeoffer"), false);
  const hook = reserved.capture.find((row) => row.url === reserved.env.INTAKE_ZAP_HOOK_URL).body;
  const expected = {};
  producer.HOOK_ATTR_KEYS.forEach((key) => { expected[key] = ""; });
  producer.SIGNALS.forEach((key) => {
    if (key !== "device") expected["attr_" + key] = "ft-" + key;
    expected["attr_ft_" + key] = "ft-" + key;
    expected["attr_lt_" + key] = "lt-" + key;
  });
  expected.attr_landing_page = "https://fsho.co/landing?gclid=ft-gclid";
  expected.attr_ft_landing_page = expected.attr_landing_page;
  expected.attr_lt_landing_page = "https://fairandsimplehomeoffer.com/sell";
  expected.attr_landing_path = "/landing";
  expected.attr_ft_landing_path = "/landing";
  expected.attr_lt_landing_path = "/sell";
  expected.attr_ft_hostname = "fsho.co";
  expected.attr_lt_hostname = "fairandsimplehomeoffer.com";
  expected.attr_hostname = "fairandsimplehomeoffer.com";
  expected.attr_submit_hostname = "fairandsimplehomeoffer.com";
  expected.attr_referrer = "https://www.google.com/search";
  expected.attr_ft_referrer = expected.attr_referrer;
  expected.attr_lt_referrer = "https://fsho.co/landing";
  expected.attr_first_seen = "2026-11-01T15:04:05.000Z";
  expected.attr_last_seen = "2026-11-13T14:35:00.000Z";
  expected.attr_submit_path = "/sell";
  expected.attr_device = "mobile";
  expected.attr_lead_id = "lead_fixed_1";
  expected.attr_transaction_id = "lead_fixed_1";
  expected.attr_ga_client_id = "999.888";
  expected.attr_gcl_aw = "GCL.1.aw";
  expected.attr_gcl_gb = "GCL.header.gb";
  expected.attr_fbp = "fb.1.1.9";
  expected.attr_fbc = "fb.1.9.FROM-HEADER";
  expected.attr_submit_ts = new Date(1700000000000).toISOString();
  const base = ["address_line", "consent", "email", "full_name", "intake_id", "owner_token", "phone", "reservation_generation", "reservation_id", "session_binding"];
  assert.deepEqual(Object.keys(hook).sort(), base.concat(producer.HOOK_ATTR_KEYS).sort());
  for (const key of producer.HOOK_ATTR_KEYS) assert.equal(hook[key], expected[key], key);
  assert.equal(hook.full_name, "Ada Lovelace");
  assert.equal(hook.consent, false);
  assert.equal(hook.reservation_generation, 1);
  const blob = JSON.stringify(hook);
  assert.equal(blob.includes(reserved.env.INTAKE_SENTINEL), false);
  assert.equal(blob.includes(reserved.env.INTAKE_HMAC_KEY_V1), false);
  assert.equal(blob.includes(reserved.env.INTAKE_ZAP_HOOK_URL), false);

  const empty = await producerSteps([
    { op: "park", full_name: "Ada Lovelace", address_line: "1 Main St", phone: "5550100199", email: "ada@example.com" },
    { op: "reserve", stage: "final", destination: "crm_create" }
  ]);
  const bare = empty.capture.find((row) => row.url === empty.env.INTAKE_ZAP_HOOK_URL).body;
  for (const key of producer.HOOK_ATTR_KEYS) {
    assert.equal(typeof bare[key], "string", key);
    if (key !== "attr_submit_ts") assert.equal(bare[key], "", key);
  }
  assert.equal(bare.attr_submit_ts, new Date(1700000000000).toISOString());

  const hostileFt = {
    gclid: "bad id",
    msclkid: "good_click",
    utm_source: "goo<gle>\n",
    keyword: "k".repeat(250) + "<x>",
    campaignid: " 99 ",
    fbclid: { nope: true },
    ttclid: "t".repeat(300),
    not_a_signal: "secret-marker"
  };
  const hostile = await producerSteps([
    {
      op: "park",
      full_name: "Ada Lovelace",
      address_line: "1 Main St",
      phone: "5550100199",
      email: "ada@example.com",
      touch: {
        ft: hostileFt,
        lt: { gclid: "also bad", msclkid: "good_click" },
        landing_page: "javascript:alert(1)",
        referrer: "https://evil.example/<tag>",
        hostname: "FSHO.CO.",
        ua_device: "phablet",
        lead_id: "no spaces",
        first_seen: "yesterday",
        ga_client_id: "GA1.2.5.6",
        submit_path: "sell",
        submit_hostname: "ok.example.com:443"
      }
    },
    { op: "reserve", stage: "final", destination: "crm_create" }
  ]);
  const cleaned = hostile.capture.find((row) => row.url === hostile.env.INTAKE_ZAP_HOOK_URL).body;
  assert.equal(cleaned.attr_gclid, "");
  assert.equal(cleaned.attr_ft_gclid, "");
  assert.equal(cleaned.attr_lt_gclid, "");
  assert.equal(cleaned.attr_msclkid, "good_click");
  assert.equal(cleaned.attr_ft_msclkid, "good_click");
  assert.equal(cleaned.attr_utm_source, "google");
  assert.equal(cleaned.attr_keyword, "k".repeat(200));
  assert.equal(cleaned.attr_campaignid, "99");
  assert.equal(cleaned.attr_fbclid, "");
  assert.equal(cleaned.attr_ttclid, "t".repeat(256));
  assert.equal(cleaned.attr_landing_page, "");
  assert.equal(cleaned.attr_referrer, "https://evil.example/tag");
  assert.equal(cleaned.attr_ft_hostname, "fsho.co");
  assert.equal(cleaned.attr_device, "");
  assert.equal(cleaned.attr_lead_id, "");
  assert.equal(cleaned.attr_first_seen, "");
  assert.equal(cleaned.attr_ga_client_id, "5.6");
  assert.equal(cleaned.attr_submit_path, "");
  assert.equal(cleaned.attr_submit_hostname, "ok.example.com");
  assert.equal(JSON.stringify(cleaned).includes("secret-marker"), false);
  assert.equal(JSON.stringify(cleaned).includes("javascript:"), false);
  for (const key of producer.HOOK_ATTR_KEYS) assert.equal(typeof cleaned[key], "string", key);

  const longId = "a".repeat(256);
  const bulkyTouch = {
    ft: Object.fromEntries(producer.SIGNALS.map((key) => [key, longId])),
    lt: Object.fromEntries(producer.SIGNALS.map((key) => [key, longId])),
    landing_page: "https://fsho.co/" + "p".repeat(800),
    referrer: "https://www.google.com/" + "r".repeat(800)
  };
  const bulky = await producerSteps([
    {
      op: "park",
      full_name: "Ada Lovelace",
      address_line: "1 Main St",
      phone: "5550100199",
      email: "ada@example.com",
      gclid: longId,
      touch: bulkyTouch
    },
    { op: "reserve", stage: "final", destination: "crm_create", touch: bulkyTouch }
  ]);
  bulky.responses.forEach((res) => {
    assert.equal(res.statusCode, 200, res.body);
    assert.ok(String(res.headers["set-cookie"] || "").length < 3900, String(res.headers["set-cookie"] || "").length);
  });
  const wide = bulky.capture.find((row) => row.url === bulky.env.INTAKE_ZAP_HOOK_URL).body;
  assert.equal(wide.attr_gclid, longId);
  assert.equal(wide.attr_ft_gclid, longId);
  assert.equal(wide.attr_landing_page.length, 500);
  assert.equal(wide.attr_referrer.length, 500);
  assert.equal(bulky.capture.find((row) => row.url.endsWith("/park")).body.payload.gclid, longId);
  assert.equal(bulky.capture.find((row) => row.url.endsWith("/park")).body.payload.touch, undefined);
});

test("Google Ads click ids persist 90 days and ride on partial and completed events", () => {
  const local = memory();
  const t0 = 1700000000000;
  const day = 24 * 60 * 60 * 1000;
  assert.deepEqual(flow.AD_CLICK_KEYS, ["gclid", "gbraid", "wbraid"]);
  assert.deepEqual(flow.captureAdClicks("?gclid=TEST123&gbraid=G1&wbraid=W1&fbclid=F", local, t0), { gclid: "TEST123", gbraid: "G1", wbraid: "W1" });
  assert.deepEqual(flow.captureAdClicks("", local, t0 + 89 * day), { gclid: "TEST123", gbraid: "G1", wbraid: "W1" });
  assert.deepEqual(flow.captureAdClicks("", local, t0 + 90 * day), { gclid: "", gbraid: "", wbraid: "" });
  assert.deepEqual(flow.captureAdClicks("?utm_source=google", local, t0 + day), { gclid: "TEST123", gbraid: "G1", wbraid: "W1" });
  // A newer ad click replaces the whole set, so ids never mix across clicks.
  assert.deepEqual(flow.captureAdClicks("?gbraid=G2", local, t0 + 2 * day), { gclid: "", gbraid: "G2", wbraid: "" });
});

test("partial and completed events fire once per lead id and survive a reload", () => {
  const local = memory();
  const sessionStore = memory();
  const tag = () => ({ loaded: false, load() { this.loaded = true; } });
  const first = [];
  const page = flow.createFlow(flow.createMockAdapter(), tag(), { search: "?gclid=TEST123&gbraid=G1&wbraid=W1", localStorage: local, sessionStorage: sessionStore, dataLayer: first });
  page.submitContact(contact);
  page.answer("type", "sfh");
  page.answer("ownership", "sole_owner");
  page.answer("ownership_length", "owned_10y_plus");
  assert.deepEqual(first.map((e) => e.event), ["seller_form_partial", "seller_form_completed"]);
  assert.deepEqual(first.map((e) => [e.gclid, e.gbraid, e.wbraid]), [["TEST123", "G1", "W1"], ["TEST123", "G1", "W1"]]);
  // Reload: a fresh dataLayer and a fresh flow, same browser storage.
  const reloaded = [];
  const again = flow.createFlow(flow.createMockAdapter(), tag(), { search: "", localStorage: local, sessionStorage: sessionStore, dataLayer: reloaded });
  assert.equal(again.state.leadId, page.state.leadId);
  assert.deepEqual(again.state.adClicks, { gclid: "TEST123", gbraid: "G1", wbraid: "W1" });
  again.submitContact(contact);
  again.answer("type", "sfh");
  again.answer("ownership", "sole_owner");
  again.answer("ownership_length", "owned_10y_plus");
  assert.deepEqual(reloaded, []);
  // localStorage blocked (memory fallback is empty), sessionStorage still holds the marker.
  const blocked = [];
  const noLocal = flow.createFlow(flow.createMockAdapter(), tag(), { localStorage: memory(), sessionStorage: sessionStore, dataLayer: blocked });
  noLocal.submitContact(contact);
  noLocal.answer("type", "sfh");
  noLocal.answer("ownership", "sole_owner");
  noLocal.answer("ownership_length", "owned_10y_plus");
  assert.deepEqual(blocked, []);
  // A new lead id (new tab or session) is a new lead and fires again.
  const other = [];
  const fresh = flow.createFlow(flow.createMockAdapter(), tag(), { localStorage: local, sessionStorage: memory(), dataLayer: other });
  assert.notEqual(fresh.state.leadId, page.state.leadId);
  fresh.submitContact(contact);
  fresh.answer("type", "sfh");
  fresh.answer("ownership", "sole_owner");
  fresh.answer("ownership_length", "owned_10y_plus");
  assert.deepEqual(other.map((e) => e.event), ["seller_form_partial", "seller_form_completed"]);
  assert.equal(other[1].gclid, "TEST123");
});

test("only seller_form_completed is a conversion event name", () => {
  const src = fs.readFileSync(path.join(__dirname, "two-stage.js"), "utf8");
  assert.equal(flow.conversionName({ type: "sfh", ownership: "sole_owner", ownership_length: "owned_10y_plus" }), "seller_form_completed");
  assert.equal(/seller_form_completed/.test("seller_form_partial"), false);
  assert.equal(src.includes("GTM-WWPBQGDZ"), false);
});

test("a Hot completion sends one WhatConverts form lead with contact and attribution", () => {
  const sent = [];
  const host = { $wc_leads: { track: { form(id, data) { sent.push({ id, data }); } } } };
  const local = memory();
  const sessionStore = memory();
  const tag = () => ({ loaded: false, load() { this.loaded = true; } });
  const opts = (extra) => Object.assign({
    localStorage: local, sessionStorage: sessionStore, dataLayer: [], publicForm: true, wcFormSetId: "209270", wcHost: host,
    page: { href: "https://fsho.co/selling-a-house-in-probate/?gclid=TEST123&utm_source=google&utm_medium=cpc&utm_term=sell%20estate%20house", path: "/selling-a-house-in-probate/" }
  }, extra || {});
  const hot = flow.createFlow(flow.createMockAdapter(), tag(), opts({ search: "?gclid=TEST123&utm_source=google&utm_medium=cpc&utm_term=sell%20estate%20house" }));
  hot.submitContact(Object.assign({}, contact, { name: "Ada  Byron Lovelace", consent: true }));
  assert.equal(sent.length, 0, "stage 1 does not reach WhatConverts");
  hot.answer("type", "sfh");
  hot.answer("ownership", "sole_owner");
  hot.answer("ownership_length", "owned_10y_plus");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].id, "209270");
  const d = sent[0].data;
  assert.equal(d.First, "Ada");
  assert.equal(d.Last, "Byron Lovelace");
  assert.equal(d["Email*"], contact.email);
  assert.equal(d["Phone #*"], contact.phone);
  assert.equal(d["Street Address"], contact.address);
  assert.equal(d["Text Consent"], "yes");
  assert.equal(d.gclid, "TEST123");
  assert.equal(d.utm_source, "google");
  assert.equal(d.utm_term, "sell estate house");
  assert.equal(d["Landing Page"], "https://fsho.co/selling-a-house-in-probate/?gclid=TEST123&utm_source=google&utm_medium=cpc&utm_term=sell%20estate%20house");
  assert.equal(d["Site Lead ID"], hot.state.leadId);
  assert.equal(d["Property Type"], "sfh");
  assert.equal(d.Form, "fsho.co seller form");
  assert.equal("gbraid" in d, false, "empty values are dropped");
  // Enrichment answers after the conversion do not send again.
  hot.answer("occupancy", "vacant");
  assert.equal(sent.length, 1);
  // Reload and finish again: same lead id, nothing new.
  const again = flow.createFlow(flow.createMockAdapter(), tag(), opts());
  again.submitContact(contact);
  again.answer("type", "sfh");
  again.answer("ownership", "sole_owner");
  again.answer("ownership_length", "owned_10y_plus");
  assert.equal(sent.length, 1);
});

test("WhatConverts is skipped for exits, test pages, and an empty form set, and waits for the script", () => {
  const sent = [];
  const host = { $wc_leads: { track: { form(id, data) { sent.push({ id, data }); } } } };
  const tag = () => ({ loaded: false, load() { this.loaded = true; } });
  const base = () => ({ localStorage: memory(), sessionStorage: memory(), dataLayer: [], publicForm: true, wcFormSetId: "209270", wcHost: host });
  const quiet = flow.createFlow(flow.createMockAdapter(), tag(), base());
  quiet.submitContact(contact); quiet.answer("type", "condo");
  const nonOwner = flow.createFlow(flow.createMockAdapter(), tag(), base());
  nonOwner.submitContact(contact); nonOwner.answer("type", "sfh"); nonOwner.answer("ownership", "no");
  const left = flow.createFlow(flow.createMockAdapter(), tag(), base());
  left.submitContact(contact); left.abandon();
  const harness = flow.createFlow(flow.createMockAdapter(), tag(), Object.assign(base(), { publicForm: false }));
  harness.submitContact(contact); harness.answer("type", "sfh"); harness.answer("ownership", "sole_owner");
  harness.answer("ownership_length", "owned_10y_plus");
  const off = flow.createFlow(flow.createMockAdapter(), tag(), Object.assign(base(), { wcFormSetId: "" }));
  off.submitContact(contact); off.answer("type", "sfh"); off.answer("ownership", "sole_owner");
  off.answer("ownership_length", "owned_10y_plus");
  assert.equal(sent.length, 0);
  // Script not loaded yet: retry until it appears, then send once.
  const late = {};
  const queue = [];
  const waiting = flow.createFlow(flow.createMockAdapter(), tag(), Object.assign(base(), { wcHost: late, wcWait: (fn) => queue.push(fn) }));
  waiting.submitContact(contact); waiting.answer("type", "multi_2_4"); waiting.answer("ownership", "all_agree");
  waiting.answer("ownership_length", "owned_10y_plus");
  assert.equal(queue.length, 1);
  queue.shift()();
  assert.equal(queue.length, 1);
  late.$wc_leads = host.$wc_leads;
  queue.shift()();
  assert.equal(queue.length, 0);
  assert.equal(sent.length, 1);
  // Never loads (blocked): gives up after 30 retries without throwing.
  const never = [];
  const blocked = flow.createFlow(flow.createMockAdapter(), tag(), Object.assign(base(), { wcHost: {}, wcWait: (fn) => never.push(fn) }));
  blocked.submitContact(contact); blocked.answer("type", "sfh"); blocked.answer("ownership", "sole_owner");
  blocked.answer("ownership_length", "owned_10y_plus");
  let n = 0;
  while (never.length) { never.shift()(); n += 1; }
  assert.equal(n, 30);
  assert.equal(sent.length, 1);
});

test("a required, unchecked consent box blocks the submit and sends nothing; checking it lets the form go", async () => {
  const calls = [];
  const fetchImpl = (url, init) => { calls.push(url); return Promise.resolve(jsonResponse(200, { ok: true, status: "parked", intake_id: "i1" })); };
  let box;
  await withPublicForm(fetchImpl, async (ui) => {
    ui.form.onsubmit({ preventDefault() {} });
    await settleUi();
    assert.equal(calls.length, 0);
    assert.equal(box.getAttribute("aria-invalid"), "true");
    assert.equal(box.focused, true);
    assert.equal(ui.form.hidden, false);
    box.checked = true;
    ui.form.onsubmit({ preventDefault() {} });
    await settleUi();
    assert.equal(box.getAttribute("aria-invalid"), "false");
    assert.ok(calls.length >= 1);
  }, (ui) => {
    box = makeNode("input");
    box.setAttribute("name", "consent");
    box.type = "checkbox";
    box.required = true;
    box.checked = false;
    box.focus = function () { this.focused = true; };
    ui.form.appendChild(box);
  });
});
