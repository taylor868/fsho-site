/* SL-39 post-submit "next steps" page. Inlined by gen.py only on pages with the public form, and
   only while the next-steps page is part of the build. It does not change two-stage.js, the form,
   its payload, or any tag: it only watches. It never pushes a dataLayer event.
   It acts only when this page's dataLayer already has seller_form_completed (the Hot conversion)
   or seller_form_low_intent (Hot lead, owned under 8 years, not a conversion)
   and the form's own thanks box (#ts-thanks) has been painted, which two-stage.js does after the
   optional questions and their enrich call finish. Before leaving the page it waits for the tags
   that the conversion already set off: at least 2 s after the conversion was seen, the GTM
   container loaded plus 1.5 s (or 8 s in total), and the WhatConverts form lead handed off
   (two-stage.js marks it in sessionStorage fsho_ts_fired) plus 1.5 s. Hard cap 16 s, the
   WhatConverts retry budget in two-stage.js.
   Name, email and phone from the form go to sessionStorage (this tab only) for the booking
   prefill. Never into the URL. */
(function () {
  var path = "__NEXT_PATH__", gid = "__GTM_ID__";
  var app = document.getElementById("ts-app"), thanks = document.getElementById("ts-thanks");
  if (!app || !thanks || app.getAttribute("data-public") !== "1" || !window.MutationObserver) return;
  var lead = "", convAt = 0, gtmAt = 0, wcAt = 0, timer = 0;
  var completed = false;
  function lowIntentOnly() {
    var dl = window.dataLayer || [];
    for (var i = 0; i < dl.length; i++) if (dl[i] && dl[i].event === "seller_form_low_intent") return true;
    return false;
  }
  function hasCompleted() {
    var dl = window.dataLayer || [];
    for (var i = 0; i < dl.length; i++) if (dl[i] && dl[i].event === "seller_form_completed") return true;
    return false;
  }
  function conversion() {
    var dl = window.dataLayer || [];
    for (var i = 0; i < dl.length; i++) if (dl[i] && (dl[i].event === "seller_form_completed" || dl[i].event === "seller_form_low_intent")) return String(dl[i].transaction_id || "x");
    return "";
  }
  function wcDone() {
    if (!/^[0-9]+$/.test(String(window.FSHO_WC_FORM_SET || ""))) return true;
    // Low intent (owned under 8 years) sends no WhatConverts form lead, so there is nothing to wait for.
    if (!completed && lowIntentOnly()) return true;
    try {
      var all = JSON.parse(sessionStorage.getItem("fsho_ts_fired") || "{}");
      return !!(all && all[lead] && all[lead].whatconverts);
    } catch (e) { return false; }
  }
  function ready(now) {
    var since = now - convAt;
    if (since >= 16000) return true;
    if (since < 2000) return false;
    var gtm = window.google_tag_manager;
    if (!gtmAt && gtm && gtm[gid]) gtmAt = now;
    if (!wcAt && wcDone()) wcAt = now;
    return !!(((gtmAt && now - gtmAt >= 1500) || since >= 8000) && wcAt && now - wcAt >= 1500);
  }
  function check() {
    if (timer) return;
    if (!convAt) { lead = conversion(); if (!lead) return; completed = hasCompleted(); convAt = Date.now(); }
    if (!thanks.childNodes.length) return;
    try {
      var f = document.getElementById("ts-form"), d = f ? new FormData(f) : null;
      function g(k, n) { return d ? String(d.get(k) || "").trim().slice(0, n) : ""; }
      sessionStorage.setItem("fsho_next_v1", JSON.stringify({ name: g("name", 120), email: g("email", 160), phone: g("phone", 40), t: Date.now() }));
    } catch (e) {}
    mo.disconnect();
    timer = setInterval(function () {
      if (!ready(Date.now())) return;
      clearInterval(timer);
      location.assign(path);
    }, 250);
  }
  var mo = new MutationObserver(check);
  mo.observe(app, { childList: true, subtree: true });
})();
