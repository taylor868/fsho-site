"use strict";
// Unit checks for the /wholesalers/ IP logger. Does not call Netlify.
// Run: node --test build/test_wholesaler_visit.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fn = require("../netlify/functions/wholesaler-visit.js");

test("client IP prefers x-nf-client-connection-ip, then the first x-forwarded-for hop", () => {
  assert.equal(fn.clientIp({ "x-nf-client-connection-ip": "203.0.113.10", "x-forwarded-for": "198.51.100.2, 192.0.2.1" }), "203.0.113.10");
  assert.equal(fn.clientIp({ "X-Forwarded-For": "198.51.100.9, 192.0.2.8" }), "198.51.100.9");
  assert.equal(fn.clientIp({}), "");
});

test("buildRecord captures UTC timestamps and gclid/UTM from the posted landing query", () => {
  const rec = fn.buildRecord({
    headers: {
      "x-nf-client-connection-ip": "203.0.113.44",
      "user-agent": "TestAgent/1.0",
      referer: "https://fsho.co/sell-your-house-fast/?gclid=abc"
    },
    body: JSON.stringify({
      landing_path: "/wholesalers/",
      landing_query: "?gclid=Cj0KCQ&utm_source=google&utm_medium=cpc&utm_campaign=sellers&utm_term=sell%20house&utm_content=ad1",
      referrer: "https://fsho.co/sell-your-house-fast/?gclid=Cj0KCQ",
      gclid: "Cj0KCQ",
      utm_source: "google"
    })
  }, new Date("2026-12-27T18:04:05.000Z"));
  assert.equal(rec.ip, "203.0.113.44");
  assert.equal(rec.timestamp_utc, "2026-12-27T18:04:05.000Z");
  assert.match(rec.timestamp_readable, /UTC$/);
  assert.equal(rec.gclid, "Cj0KCQ");
  assert.equal(rec.utm_source, "google");
  assert.equal(rec.utm_medium, "cpc");
  assert.equal(rec.utm_campaign, "sellers");
  assert.equal(rec.utm_term, "sell house");
  assert.equal(rec.utm_content, "ad1");
  assert.equal(rec.referrer, "https://fsho.co/sell-your-house-fast/?gclid=Cj0KCQ");
});

test("form body is urlencoded Netlify Forms payload with every registered field", () => {
  const body = fn.formBody({
    ip: "203.0.113.10",
    timestamp_utc: "2026-12-27T18:04:05.000Z",
    timestamp_readable: "Sun, Dec 27, 2026, 6:04:05 PM UTC",
    gclid: "abc",
    utm_source: "google",
    utm_medium: "",
    utm_campaign: "",
    utm_term: "",
    utm_content: "",
    utm_id: "",
    gbraid: "",
    wbraid: "",
    landing_path: "/wholesalers/",
    landing_query: "?gclid=abc",
    referrer: "",
    user_agent: "Test"
  });
  const parsed = new URLSearchParams(body);
  assert.equal(parsed.get("form-name"), "wholesaler-visits");
  assert.equal(parsed.get("ip"), "203.0.113.10");
  assert.equal(parsed.get("gclid"), "abc");
  assert.equal(parsed.get("bot-field"), "");
});

test("POST logs through Netlify Forms and returns 204 with an empty body", async () => {
  const calls = [];
  const res = await fn.handle({
    httpMethod: "POST",
    headers: {
      host: "fsho.co",
      origin: "https://fsho.co",
      "x-nf-client-connection-ip": "203.0.113.77"
    },
    body: JSON.stringify({ gclid: "xyz", landing_query: "?gclid=xyz" })
  }, {
    now: new Date("2026-12-27T18:04:05.000Z"),
    origin: "https://fsho.co",
    fetch: async (url, init) => {
      calls.push({ url, init });
      return { ok: true, status: 200 };
    }
  });
  assert.equal(res.statusCode, 204);
  assert.equal(res.body, "");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://fsho.co/");
  assert.equal(calls[0].init.headers["Content-Type"], "application/x-www-form-urlencoded");
  const posted = new URLSearchParams(calls[0].init.body);
  assert.equal(posted.get("form-name"), "wholesaler-visits");
  assert.equal(posted.get("ip"), "203.0.113.77");
  assert.equal(posted.get("gclid"), "xyz");
});

test("GET is rejected and a cross-site Origin is refused", async () => {
  const get = await fn.handle({ httpMethod: "GET", headers: { host: "fsho.co" } });
  assert.equal(get.statusCode, 405);
  const cross = await fn.handle({
    httpMethod: "POST",
    headers: { host: "fsho.co", origin: "https://evil.example" },
    body: "{}"
  }, { fetch: async () => { throw new Error("should not post"); } });
  assert.equal(cross.statusCode, 403);
});
