/* "Before your call" video pop-up (Andrew, Dec 11): right after a seller books on the Calendly
   embed, an accessible modal opens and plays the video muted with a Tap for sound button.
   Nothing loads until the booking event: no video, no poster, no styles. The only dataLayer pushes
   are before_call_video_open / _play / _complete with bcv_source "embed" or "redirect" (no personal
   data); no GTM tag listens for them today. It also opens on page load after a Calendly redirect
   (window.FSHO_BOOKED from build/booked-head.js).
   Our own buttons instead of native video controls: Chrome's native controls swallow Esc and Tab,
   which would break closing the dialog from the keyboard.
   Config is injected by gen.py from content/site.json "before_call_video" (enabled: false removes it). */
(function () {
  var CFG = __BCV_CFG__;
  var doc = document, win = window;
  var opened = false, ui = null, lastFocus = null, played = false, done = false, mode = "", src = "embed";
  var reduce = false;
  try { reduce = win.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) {}
  function push(ev) { var dl = win.dataLayer = win.dataLayer || []; dl.push({ event: ev, bcv_source: src }); }
  function el(tag, attrs, html) {
    var n = doc.createElement(tag);
    for (var k in attrs) if (attrs.hasOwnProperty(k)) n.setAttribute(k, attrs[k]);
    if (html) n.innerHTML = html;
    return n;
  }
  function svg(d) { return '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="currentColor" d="' + d + '"/></svg>'; }
  var SPK = svg("M3 9v6h4l5 4V5L7 9H3zm13.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z");
  var MUTE = svg("M3 9v6h4l5 4V5L7 9H3zm13.6 3 2.7-2.7-1.4-1.4-2.7 2.7-2.7-2.7-1.4 1.4 2.7 2.7-2.7 2.7 1.4 1.4 2.7-2.7 2.7 2.7 1.4-1.4z");
  var TRI = svg("M8 5v14l11-7z");
  var PAU = svg("M6 5h4v14H6zm8 0h4v14h-4z");
  var RE = svg("M12 5V2L7 6l5 4V7a5 5 0 1 1-5 5H5a7 7 0 1 0 7-7z");
  var CSS = ".bcv{position:fixed;inset:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:12px;background:rgba(9,20,31,.78)}"
    + ".bcv[hidden]{display:none}"
    + ".bcv-d{position:relative;width:100%;max-width:880px;max-height:100%;overflow:auto;background:#fff;border-radius:16px;box-shadow:0 18px 60px #0008;padding:18px 16px 14px;color:#1F3C56;outline:0}"
    + ".bcv.anim .bcv-d{animation:bcvIn .22s ease-out}.bcv.anim{animation:bcvFade .22s ease-out}"
    + "@keyframes bcvIn{from{opacity:0;transform:translateY(14px) scale(.98)}to{opacity:1;transform:none}}@keyframes bcvFade{from{opacity:0}to{opacity:1}}"
    + "@media (prefers-reduced-motion:reduce){.bcv.anim,.bcv.anim .bcv-d{animation:none}}"
    + ".bcv-h{margin:0 52px 2px 0;font-size:24px;line-height:1.15;color:#1F3C56}.bcv-p{margin:0 52px 12px 0;font-size:16px;color:#3c4650}"
    + ".bcv-x{position:absolute;top:10px;right:10px;width:44px;height:44px;border:0;border-radius:50%;background:#eef2f6;color:#1F3C56;font:700 26px/1 system-ui,sans-serif;cursor:pointer}"
    + ".bcv-x:hover{background:#dde5ee}.bcv-d button:focus-visible{outline:3px solid #B8501C;outline-offset:3px}"
    + ".bcv-v{position:relative;aspect-ratio:16/9;background:#0d1b28;border-radius:12px;overflow:hidden}"
    + ".bcv-v video{display:block;width:100%;height:100%;object-fit:contain;background:#0d1b28;cursor:pointer}"
    + ".bcv-big{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:84px;height:84px;border-radius:50%;border:3px solid #fff;background:#B8501C;color:#fff;cursor:pointer;box-shadow:0 4px 18px #0007;display:flex;align-items:center;justify-content:center;padding:0}"
    + ".bcv-big svg{width:40px;height:40px;margin-left:4px}.bcv-big[hidden]{display:none}"
    + ".bcv-c{display:flex;align-items:center;gap:6px;margin-top:8px}"
    + ".bcv-i{flex:none;display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;border:0;border-radius:10px;background:#eef2f6;color:#1F3C56;cursor:pointer;padding:0;font:800 13px/1 system-ui,sans-serif}"
    + ".bcv-i:hover{background:#dde5ee}.bcv-i svg{width:22px;height:22px}.bcv-i[hidden]{display:none}.bcv-i[aria-pressed=true]{background:#1F3C56;color:#fff}"
    + ".bcv-pr{flex:1;height:6px;border-radius:3px;background:#dde5ee;overflow:hidden;margin:0 6px}.bcv-pr i{display:block;height:100%;width:0;background:#B8501C}"
    + ".bcv-t{flex:none;font:600 14px/1 system-ui,sans-serif;color:#3c4650;font-variant-numeric:tabular-nums;min-width:84px;text-align:right}"
    + ".bcv-sl{min-height:56px;margin-top:8px}"  /* the Tap for sound slot keeps its height, so the dialog never resizes (CLS 0) */
    + ".bcv-b{display:flex;justify-content:center;align-items:center;gap:10px;width:100%;min-height:56px;border:0;border-radius:12px;background:#B8501C;color:#fff;font:800 19px/1.1 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;cursor:pointer}"
    + ".bcv-b:hover{background:#9c4317}.bcv-b svg{width:24px;height:24px;flex:none}.bcv-b[hidden]{display:none}"
    + ".bcv-done{display:block;margin:6px auto 0;min-height:44px;padding:8px 18px;border:0;background:none;color:#1F3C56;font:700 16px/1.2 system-ui,sans-serif;text-decoration:underline;cursor:pointer}"
    + ".bcv-re{display:inline-block;margin-left:6px;padding:0;border:0;background:none;color:#14532d;font:inherit;text-decoration:underline;cursor:pointer}"
    + "html.bcv-lock,html.bcv-lock body{overflow:hidden}"
    + "@media (max-width:380px){.bcv-t{display:none}}"
    + "@media (min-width:760px){.bcv{padding:24px}.bcv-d{padding:24px 24px 16px}.bcv-h{font-size:28px}}";
  function fmt(s) { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2); }
  function build() {
    var st = el("style", { "data-bcv": "" }); st.textContent = CSS; doc.head.appendChild(st);
    var o = el("div", { "class": "bcv", id: "bcv", hidden: "" });
    var d = el("div", { "class": "bcv-d", role: "dialog", "aria-modal": "true", "aria-labelledby": "bcv-h", "aria-describedby": "bcv-p", tabindex: "-1" });
    var x = el("button", { type: "button", "class": "bcv-x", "aria-label": "Close video" }, "&times;");
    var h = el("h2", { "class": "bcv-h", id: "bcv-h" }); h.textContent = CFG.title || "Before your call";
    var p = el("p", { "class": "bcv-p", id: "bcv-p" }); p.textContent = CFG.lede || "";
    var box = el("div", { "class": "bcv-v" });
    var v = el("video", { playsinline: "", "webkit-playsinline": "", preload: "auto", width: String(CFG.width || 1280), height: String(CFG.height || 720), "aria-label": CFG.title || "Before your call" });
    if (CFG.poster) v.setAttribute("poster", CFG.poster);
    if (CFG.webm) v.appendChild(el("source", { src: CFG.webm, type: "video/webm" }));
    v.appendChild(el("source", { src: CFG.mp4, type: "video/mp4" }));
    /* Captions slot: the .vtt from Andrew goes in content/site.json before_call_video.vtt. */
    if (CFG.vtt) v.appendChild(el("track", { kind: "captions", srclang: "en", label: "English", src: CFG.vtt }));
    var big = el("button", { type: "button", "class": "bcv-big", "aria-label": "Play video with sound", hidden: "" }, TRI);
    box.appendChild(v); box.appendChild(big);
    var c = el("div", { "class": "bcv-c" });
    var pp = el("button", { type: "button", "class": "bcv-i bcv-pp" });
    var mu = el("button", { type: "button", "class": "bcv-i bcv-mu" });
    var rs = el("button", { type: "button", "class": "bcv-i bcv-rs", "aria-label": "Restart video" }, RE);
    c.appendChild(pp); c.appendChild(mu); c.appendChild(rs);
    var cc = null;
    if (CFG.vtt) { cc = el("button", { type: "button", "class": "bcv-i bcv-cc", "aria-label": "Captions", "aria-pressed": "false" }, "CC"); c.appendChild(cc); }
    var pr = el("div", { "class": "bcv-pr", "aria-hidden": "true" }, "<i></i>");
    var tm = el("span", { "class": "bcv-t", "aria-hidden": "true" }); tm.textContent = "0:00 / " + fmt(CFG.duration_s);
    c.appendChild(pr); c.appendChild(tm);
    var bar = el("div", { "class": "bcv-sl" });
    var snd = el("button", { type: "button", "class": "bcv-b", hidden: "" });
    var fin = el("button", { type: "button", "class": "bcv-done" }); fin.textContent = "Close video";
    bar.appendChild(snd);
    var live = el("p", { "class": "sr-only", "aria-live": "polite" });
    d.appendChild(x); d.appendChild(h); d.appendChild(p); d.appendChild(box); d.appendChild(c); d.appendChild(bar); d.appendChild(fin); d.appendChild(live);
    o.appendChild(d); doc.body.appendChild(o);
    ui = { o: o, d: d, x: x, v: v, big: big, snd: snd, live: live, fin: fin, box: box, pp: pp, mu: mu, rs: rs, cc: cc, pr: pr, tm: tm };
    x.addEventListener("click", close); fin.addEventListener("click", close);
    o.addEventListener("click", function (e) { if (e.target === o) close(); });
    snd.addEventListener("click", function () { withSound(mode === "sound"); });
    big.addEventListener("click", function () { withSound(false); });
    pp.addEventListener("click", function () { if (v.paused || v.ended) play(); else v.pause(); });
    mu.addEventListener("click", function () {
      if (v.muted && mode === "sound") { withSound(true); return; }
      v.muted = !v.muted; if (!v.muted) setMode(""); sync();
    });
    rs.addEventListener("click", function () { try { v.currentTime = 0; } catch (e) {} play(); });
    if (cc) cc.addEventListener("click", function () {
      var t = v.textTracks && v.textTracks[0]; if (!t) return;
      var on = t.mode !== "showing"; t.mode = on ? "showing" : "hidden"; cc.setAttribute("aria-pressed", on ? "true" : "false");
    });
    v.addEventListener("click", function () { if (mode === "sound" && v.muted) withSound(true); else if (v.paused) play(); else v.pause(); });
    v.addEventListener("playing", function () {
      if (!played) { played = true; push("before_call_video_play"); }
      if (!v.muted && mode) setMode("");
      sync();
    });
    v.addEventListener("pause", sync);
    v.addEventListener("volumechange", sync);
    v.addEventListener("timeupdate", sync);
    v.addEventListener("ended", function () {
      if (!done) { done = true; push("before_call_video_complete"); }
      setMode(""); sync();
    });
  }
  function sync() {
    var v = ui.v, playing = !v.paused && !v.ended;
    ui.pp.innerHTML = playing ? PAU : TRI; ui.pp.setAttribute("aria-label", playing ? "Pause video" : "Play video");
    ui.mu.innerHTML = v.muted ? MUTE : SPK; ui.mu.setAttribute("aria-label", v.muted ? "Turn sound on" : "Turn sound off");
    var dur = v.duration || CFG.duration_s || 0;
    ui.tm.textContent = fmt(v.currentTime) + " / " + fmt(dur);
    var bar = ui.pr.firstChild; if (bar && bar.style) bar.style.width = (dur ? Math.min(100, v.currentTime / dur * 100) : 0) + "%";
  }
  function say(t) { if (ui) ui.live.textContent = t; }
  function play() { var r = ui.v.play(); if (r && r.catch) r.catch(function () { setMode("play"); }); return r; }
  /* "sound": playing muted, the bar button turns sound on. "play": autoplay was blocked or skipped
     (reduced motion), the big button plays with sound. */
  function setMode(m) {
    mode = m;
    ui.snd.innerHTML = m === "play" ? TRI + "<span>Play video with sound</span>" : SPK + "<span>Tap for sound</span>";
    ui.snd.hidden = !m;
    ui.big.hidden = m !== "play";
  }
  function withSound(restart) {
    var v = ui.v;
    setMode(""); v.muted = false;
    if (restart) { try { v.currentTime = 0; } catch (e) {} }
    play(); sync();
    if (restart) say("Sound on. The video restarted from the beginning.");
    try { ui.pp.focus(); } catch (e) {}
  }
  function focusables() {
    var all = ui.d.querySelectorAll("button"), out = [];
    for (var i = 0; i < all.length; i++) if (!all[i].hidden && !all[i].disabled) out.push(all[i]);
    return out;
  }
  function onKey(e) {
    if (e.key === "Escape" || e.key === "Esc") { e.preventDefault(); close(); return; }
    if (e.key !== "Tab") return;
    var f = focusables(); if (!f.length) { e.preventDefault(); return; }
    var first = f[0], last = f[f.length - 1], a = doc.activeElement;
    if (e.shiftKey && (a === first || a === ui.d)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && a === last) { e.preventDefault(); first.focus(); }
    else if (!ui.d.contains(a)) { e.preventDefault(); first.focus(); }
  }
  /* Keep focus inside the dialog even if it escapes (for example to the Calendly iframe). */
  function onFocusIn(e) { if (ui && !ui.o.hidden && !ui.d.contains(e.target)) { try { ui.d.focus(); } catch (x) {} } }
  function lock(on) {
    var de = doc.documentElement;
    if (on) {
      var gap = win.innerWidth - de.clientWidth;
      if (gap > 0) doc.body.style.paddingRight = gap + "px";  /* no shift when the scrollbar goes away */
      de.classList.add("bcv-lock");
    } else { de.classList.remove("bcv-lock"); doc.body.style.paddingRight = ""; }
  }
  function open() {
    if (!ui) build();
    lastFocus = doc.activeElement;
    var page = doc.getElementById("ns-v"); if (page && page.pause) { try { page.pause(); } catch (e) {} }
    if (!reduce && ui.o.classList) ui.o.classList.add("anim");
    ui.o.hidden = false; lock(true);
    doc.addEventListener("focusin", onFocusIn, true);
    doc.addEventListener("keydown", onKey, true);
    try { ui.d.focus(); } catch (e) {}
    push("before_call_video_open");
    var v = ui.v;
    sync();
    if (reduce) { setMode("play"); return; }
    v.muted = true; v.defaultMuted = true;
    try { v.currentTime = 0; } catch (e) {}
    var r = v.play(); sync();
    if (r && r.then) r.then(function () { if (v.muted) setMode("sound"); sync(); }, function () { setMode("play"); sync(); });
    else setMode("sound");
  }
  function addReplay() {
    var ok = doc.getElementById("ns-booked");
    if (ok && !doc.getElementById("bcv-re")) {
      var re = el("button", { type: "button", "class": "bcv-re", id: "bcv-re" }); re.textContent = "Watch the Before your call video";
      re.addEventListener("click", open); ok.appendChild(doc.createTextNode(" ")); ok.appendChild(re);
    }
    return ok;
  }
  function close() {
    if (!ui || ui.o.hidden) return;
    try { ui.v.pause(); } catch (e) {}
    ui.o.hidden = true; lock(false);
    doc.removeEventListener("focusin", onFocusIn, true);
    doc.removeEventListener("keydown", onKey, true);
    var ok = addReplay();
    var t = lastFocus;
    /* Focus usually sat inside the Calendly iframe; land on the booked note instead. */
    if (!t || t === doc.body || (t.tagName && t.tagName.toLowerCase() === "iframe") || !doc.body.contains(t)) t = ok && !ok.hidden ? ok : null;
    if (t) { if (t === ok) ok.setAttribute("tabindex", "-1"); try { t.focus(); } catch (e) {} }
  }
  win.addEventListener("message", function (e) {
    if (e.origin !== "https://calendly.com" || !e.data || e.data.event !== "calendly.event_scheduled") return;
    if (opened) return;
    opened = true;
    open();
  });
  /* Booked on calendly.com (new tab or link) and redirected here: open the same way, once. Not inside a
     frame, and not again if this tab already opened it from the embed (then only the replay link). */
  var BK = win.FSHO_BOOKED;
  if (BK && BK.source === "redirect" && !BK.framed && !opened) {
    opened = true; src = "redirect";
    if (BK.seen) addReplay(); else open();
  }
})();
