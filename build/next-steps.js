/* /next-steps/ page (SL-39): muted autoplay video with a tap-for-sound button, and a lazy Calendly
   inline embed. No tags, no gtag, no WhatConverts calls. The only dataLayer push is
   calendly_event_scheduled with booking_source embed or redirect (no personal data), and no GTM tag
   listens for it today. After a Calendly redirect (window.FSHO_BOOKED) the calendar is not loaded.
   Config is injected by gen.py from content/site.json "next_steps". */
(function () {
  var CFG = __NEXT_STEPS_CFG__;
  var doc = document;
  var v = doc.getElementById("ns-v"), wrap = doc.getElementById("ns-vbox");
  var snd = doc.getElementById("ns-sound"), live = doc.getElementById("ns-live");
  var reduce = false, mode = "";
  /* Booked state (build/booked-head.js): Calendly redirected here after a booking on calendly.com. */
  var BK = window.FSHO_BOOKED && window.FSHO_BOOKED.source === "redirect" ? window.FSHO_BOOKED : null;
  try { reduce = matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) {}
  function say(t) { if (live) live.textContent = t; }
  function withControls() { v.setAttribute("controls", ""); }
  /* One button under the video. "sound": it is playing muted, tap to restart with sound.
     "play": autoplay was skipped (reduced motion) or blocked, tap to play with sound. */
  function setMode(m) {
    mode = m;
    if (!snd) return;
    snd.innerHTML = (m === "play" ? snd.getAttribute("data-play") : snd.getAttribute("data-sound")) + "<span>" + (m === "play" ? "Play video with sound" : "Tap for sound") + "</span>";
    snd.hidden = !m;
    if (wrap) wrap.classList.toggle("muted", m === "sound");
  }
  function playWithSound(restart) {
    setMode(""); v.muted = false;
    if (restart) { try { v.currentTime = 0; } catch (e) {} }
    withControls();
    var p = v.play(); if (p && p.catch) p.catch(function () { setMode("play"); });
    if (restart) say("Sound on. The video restarted from the beginning.");
    try { v.focus(); } catch (e) {}
  }
  if (v && wrap) {
    wrap.classList.add("js");
    if (snd) snd.onclick = function () { playWithSound(mode === "sound"); };
    /* Framed (Calendly loaded the redirect inside its own iframe) or the pop-up is about to open: Sarah's
       page video waits for a tap instead of autoplaying under it. */
    if (reduce || (BK && (BK.framed || !BK.seen))) { withControls(); setMode("play"); }
    else {
      v.muted = true; v.defaultMuted = true; v.removeAttribute("controls"); v.preload = "auto";
      var p = v.play();
      if (p && p.then) p.then(function () { setMode("sound"); }, function () { withControls(); setMode("play"); });
      else setMode("sound");
    }
    /* While it plays muted, a tap anywhere on the video also turns the sound on. */
    v.addEventListener("click", function () { if (mode === "sound" && v.muted) playWithSound(true); });
    v.addEventListener("play", function () { if (mode === "play" && !v.muted) setMode(""); });
    v.addEventListener("ended", function () { setMode(""); withControls(); });
  }
  /* Booking prefill from the form this tab just sent (two-stage.js writes it). */
  var pre = {};
  try {
    var raw = JSON.parse(sessionStorage.getItem("fsho_next_v1") || "null");
    if (raw && typeof raw === "object" && Date.now() - Number(raw.t || 0) < 6 * 3600 * 1000) pre = raw;
  } catch (e) {}
  function clip(x, n) { return typeof x === "string" ? x.trim().slice(0, n) : ""; }
  /* Calendly phone inputs guess the country from the leading digits: a bare 10-digit
     6165550123 lands as +61 (Australia). Send US numbers as +1XXXXXXXXXX. */
  function e164(x) {
    var d = String(x || "").replace(/[^0-9+]/g, "");
    if (d.charAt(0) === "+") return d;
    if (d.length === 10) return "+1" + d;
    if (d.length === 11 && d.charAt(0) === "1") return "+" + d;
    return d;
  }
  function calUrl() {
    var u = CFG.booking_url, q = [];
    function add(k, val) { if (val) q.push(encodeURIComponent(k) + "=" + encodeURIComponent(val)); }
    add("embed_domain", location.hostname); add("embed_type", "Inline"); add("hide_gdpr_banner", "1");
    add("name", clip(pre.name, 120)); add("email", clip(pre.email, 160));
    if (CFG.phone_param) add(CFG.phone_param, e164(clip(pre.phone, 40)));
    Object.keys(CFG.utm || {}).forEach(function (k) { add(k, CFG.utm[k]); });
    return u + (u.indexOf("?") >= 0 ? "&" : "?") + q.join("&");
  }
  var box = doc.getElementById("ns-cal"), loaded = false;
  function loadCal() {
    if (loaded || !box) return; loaded = true;
    var f = doc.createElement("iframe");
    f.src = calUrl(); f.title = "Pick a time for a call with Fair and Simple Home Offer";
    f.setAttribute("loading", "lazy"); f.setAttribute("allow", "payment");
    f.className = "ns-frame";
    box.classList.add("on"); box.appendChild(f);
  }
  /* Lazy: only once the page itself has loaded (so the video gets the bandwidth first) and the
     calendar is near the screen. */
  function watchCal() {
    if (!box) return;
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (es) {
        if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); loadCal(); }
      }, { rootMargin: "300px 0px" });
      io.observe(box);
    } else loadCal();
  }
  var booked = false;
  function bookedNote(start) {
    var ok = doc.getElementById("ns-booked"); if (!ok) return;
    var t = "Your call is booked.";
    if (start) {
      try {
        var d = new Date(start);
        if (!isNaN(d.getTime())) t = "Your call is booked for " + d.toLocaleString("en-US", { weekday: "long", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" }) + ".";
      } catch (e) {}
    }
    ok.textContent = t; ok.hidden = false;
  }
  if (BK) {
    /* Already booked: no calendar (nothing to book twice, no embed inside the redirect), just the booked note. */
    booked = true;
    try { sessionStorage.removeItem("fsho_next_v1"); } catch (x) {}
    bookedNote(BK.start);
    if (!BK.seen && !BK.framed) { var dl0 = window.dataLayer = window.dataLayer || []; dl0.push({ event: "calendly_event_scheduled", booking_source: "redirect" }); }
    say("Your call is booked.");
  } else if (doc.readyState === "complete") setTimeout(watchCal, 1200);
  else addEventListener("load", function () { setTimeout(watchCal, 1200); });
  addEventListener("message", function (e) {
    if (e.origin !== "https://calendly.com" || !e.data || typeof e.data.event !== "string") return;
    if (e.data.event !== "calendly.event_scheduled" || booked) return;
    booked = true;
    var dl = window.dataLayer = window.dataLayer || [];
    dl.push({ event: "calendly_event_scheduled", booking_source: "embed" });
    /* If Calendly then also sends this tab through the redirect, booked-head.js sees this and the pop-up does not open twice. */
    try { sessionStorage.removeItem("fsho_next_v1"); sessionStorage.setItem("fsho_bcv_embed", String(Date.now())); } catch (x) {}
    var ok = doc.getElementById("ns-booked"); if (ok) { ok.hidden = false; }
    say("Your call is booked.");
  });
})();
