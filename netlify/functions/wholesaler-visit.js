"use strict";

// Logs a /wholesalers/ visit: real client IP from Netlify headers, UTC timestamps,
// and any gclid/UTM values the page forwarded. Writes one Netlify Forms row so
// Taylor and Andrew can export a CSV from the Netlify dashboard. No secrets.

const ATTR_KEYS = [
  "gclid", "gbraid", "wbraid",
  "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id"
];
const FORM_NAME = "wholesaler-visits";
const TEXT_MAX = 500;
const ATTR_MAX = 200;

function header(headers, name) {
  if (!headers || typeof headers !== "object") return "";
  const want = name.toLowerCase();
  for (const key of Object.keys(headers)) {
    if (String(key).toLowerCase() === want) return String(headers[key] == null ? "" : headers[key]);
  }
  return "";
}

function clientIp(headers) {
  const direct = header(headers, "x-nf-client-connection-ip").trim();
  if (direct) return direct.slice(0, 80);
  const forwarded = header(headers, "x-forwarded-for").split(",")[0].trim();
  if (forwarded) return forwarded.slice(0, 80);
  const real = header(headers, "x-real-ip").trim();
  return real.slice(0, 80);
}

function clip(value, max) {
  return String(value == null ? "" : value).replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, max);
}

function parseBody(event) {
  const raw = event && event.body ? (event.isBase64Encoded ? Buffer.from(event.body, "base64").toString("utf8") : String(event.body)) : "";
  if (!raw) return {};
  try {
    const obj = JSON.parse(raw);
    return obj && typeof obj === "object" && !Array.isArray(obj) ? obj : {};
  } catch (e) {
    return {};
  }
}

function queryFrom(event, body) {
  const out = {};
  const params = (event && event.queryStringParameters) || {};
  ATTR_KEYS.forEach((key) => {
    const fromQuery = clip(params[key], ATTR_MAX);
    const fromBody = clip(body[key], ATTR_MAX);
    if (fromQuery || fromBody) out[key] = fromQuery || fromBody;
  });
  const search = clip(body.landing_query, TEXT_MAX);
  if (search) {
    const q = new URLSearchParams(search.charAt(0) === "?" ? search.slice(1) : search);
    ATTR_KEYS.forEach((key) => {
      if (!out[key]) {
        const v = clip(q.get(key), ATTR_MAX);
        if (v) out[key] = v;
      }
    });
  }
  return out;
}

function readableUtc(date) {
  return date.toLocaleString("en-US", {
    timeZone: "UTC",
    weekday: "short",
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
    hour12: true
  }) + " UTC";
}

function buildRecord(event, now) {
  const headers = (event && event.headers) || {};
  const body = parseBody(event);
  const when = now instanceof Date ? now : new Date();
  const attr = queryFrom(event, body);
  const rec = {
    ip: clientIp(headers),
    timestamp_utc: when.toISOString(),
    timestamp_readable: readableUtc(when),
    landing_path: clip(body.landing_path, 180) || "/wholesalers/",
    landing_query: clip(body.landing_query, TEXT_MAX),
    referrer: clip(body.referrer || header(headers, "referer") || header(headers, "referrer"), TEXT_MAX),
    user_agent: clip(body.user_agent || header(headers, "user-agent"), TEXT_MAX)
  };
  ATTR_KEYS.forEach((key) => { rec[key] = attr[key] || ""; });
  return rec;
}

function formBody(record) {
  const params = new URLSearchParams();
  params.set("form-name", FORM_NAME);
  params.set("bot-field", "");
  Object.keys(record).forEach((key) => params.set(key, record[key] == null ? "" : String(record[key])));
  return params.toString();
}

function siteOrigin(event) {
  const headers = (event && event.headers) || {};
  const host = header(headers, "x-forwarded-host") || header(headers, "host");
  const proto = header(headers, "x-forwarded-proto") || "https";
  if (host) return proto.split(",")[0].trim() + "://" + host.split(",")[0].trim();
  return process.env.URL || process.env.DEPLOY_PRIME_URL || "";
}

function sameSite(event) {
  const headers = (event && event.headers) || {};
  const origin = header(headers, "origin");
  const referer = header(headers, "referer") || header(headers, "referrer");
  const host = (header(headers, "x-forwarded-host") || header(headers, "host")).split(",")[0].trim().toLowerCase();
  if (!host) return true;
  const source = origin || referer;
  if (!source) return true;
  try {
    return new URL(source).host.toLowerCase() === host;
  } catch (e) {
    return false;
  }
}

async function postForm(origin, record, fetchImpl) {
  if (!origin) return { ok: false, skipped: true };
  const fetchFn = fetchImpl || fetch;
  const res = await fetchFn(origin.replace(/\/$/, "") + "/", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: formBody(record)
  });
  return { ok: !!(res && res.ok), status: res && res.status };
}

async function handle(event, opts) {
  const method = String((event && (event.httpMethod || event.method)) || "GET").toUpperCase();
  if (method === "OPTIONS") {
    return { statusCode: 204, headers: { "Cache-Control": "no-store" }, body: "" };
  }
  if (method !== "POST") {
    return { statusCode: 405, headers: { Allow: "POST", "Cache-Control": "no-store" }, body: "" };
  }
  if (!sameSite(event)) {
    return { statusCode: 403, headers: { "Cache-Control": "no-store" }, body: "" };
  }
  const record = buildRecord(event, opts && opts.now);
  const origin = (opts && opts.origin) || siteOrigin(event);
  try {
    await postForm(origin, record, opts && opts.fetch);
  } catch (e) {
    // Visit logging must not break the disqualification page.
  }
  return {
    statusCode: 204,
    headers: { "Cache-Control": "no-store" },
    body: ""
  };
}

exports.handler = async (event) => handle(event);
exports.clientIp = clientIp;
exports.buildRecord = buildRecord;
exports.formBody = formBody;
exports.handle = handle;
exports.ATTR_KEYS = ATTR_KEYS;
exports.FORM_NAME = FORM_NAME;
