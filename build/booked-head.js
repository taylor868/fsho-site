/* /next-steps/ booked state after a Calendly redirect (Andrew, Dec 14). Inlined by gen.py as the FIRST
   script in <head> on the next-steps page only, so it runs before WhatConverts and GTM read the URL.
   Koa's Calendly event redirects to /next-steps/?booked=1 with "pass event details" on, which appends
   invitee_full_name, invitee_email, answer_1 and friends. This script:
   1) decides the page is in the booked state (booked=1, or Calendly's invitee/event params), and
   2) rewrites the address bar with history.replaceState to the path plus booked=1 and utm_source,
      utm_medium, utm_campaign, utm_term only, so no name, email or answer reaches GA4 page_location,
      WhatConverts or any later Referer. utm_content is dropped too (the CRM reads it as a booking token).
   It sets window.FSHO_BOOKED = { source: "redirect", seen, framed, start } for next-steps.js and
   before-call.js. start is Calendly's event_start_time (a time, no personal data). seen is true when
   this tab already opened the pop-up from the embed in the last 30 minutes (Calendly can also send
   embed bookings through the redirect), so the video does not open twice. No dataLayer pushes here. */
(function () {
  var w = window, l = location, q;
  try { q = new URLSearchParams(l.search); } catch (e) { return; }
  var cal = false, keep = [], b = q.get("booked") || "";
  q.forEach(function (v, k) { if (/^(invitee_|event_|assigned_to$|answer_[0-9]+$|utm_content$|text_reminder_number$|salesforce_uuid$)/.test(k)) cal = true; });
  var booked = b.charAt(0) === "1" || q.has("invitee_email") || q.has("invitee_uuid") || q.has("invitee_full_name") || q.has("event_start_time");
  if (!booked && !cal) return;
  if (booked) {
    var seen = false, framed = false, st = q.get("event_start_time") || "";
    try { seen = Date.now() - Number(sessionStorage.getItem("fsho_bcv_embed") || 0) < 1800000; } catch (e) {}
    try { framed = w.top !== w.self; } catch (e) { framed = true; }
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?(Z|[+-][0-9]{2}:?[0-9]{2})$/.test(st)) st = "";
    w.FSHO_BOOKED = { source: "redirect", seen: seen, framed: framed, start: st };
    document.documentElement.className += framed ? " ns-bk ns-framed" : " ns-bk";
    keep.push("booked=1");
  }
  ["utm_source", "utm_medium", "utm_campaign", "utm_term"].forEach(function (k) { var v = q.get(k); if (v) keep.push(k + "=" + encodeURIComponent(v)); });
  try { history.replaceState(history.state, "", l.pathname + (keep.length ? "?" + keep.join("&") : "") + l.hash); } catch (e) {}
})();
