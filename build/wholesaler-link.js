/* Seller landing pages: keep gclid/UTM on the quiet /wholesalers/ link.
   Reads the current URL first, then the first-party stores the site already uses
   (fsho_attr, fsho_ts_attr, fsho_ad_clicks). Does not load tags or fire events. */
(function () {
  var KEYS = ["gclid", "gbraid", "wbraid", "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id"];
  var link = document.getElementById("ws-assign");
  if (!link) return;
  function readStore(key) {
    try {
      var raw = localStorage.getItem(key);
      var obj = raw ? JSON.parse(raw) : null;
      return obj && typeof obj === "object" ? obj : {};
    } catch (e) { return {}; }
  }
  function pick() {
    var q = new URLSearchParams(location.search);
    var a = readStore("fsho_attr");
    var t = readStore("fsho_ts_attr");
    var c = readStore("fsho_ad_clicks");
    var out = [];
    KEYS.forEach(function (k) {
      var v = q.get(k) || a[k] || t[k] || c[k] || "";
      v = String(v).trim();
      if (v) out.push(encodeURIComponent(k) + "=" + encodeURIComponent(v.slice(0, 200)));
    });
    return out;
  }
  function apply() {
    var extra = pick();
    link.setAttribute("href", "/wholesalers/" + (extra.length ? "?" + extra.join("&") : ""));
  }
  apply();
  link.addEventListener("click", apply);
  link.addEventListener("auxclick", apply);
})();
