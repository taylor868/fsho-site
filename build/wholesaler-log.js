/* /wholesalers/ only: first-party visit log. No tags, no pixels, no conversion events.
   POSTs the landing query and referrer to the Netlify function, which adds the real IP. */
(function () {
  var KEYS = ["gclid", "gbraid", "wbraid", "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id"];
  function readStore(key) {
    try {
      var raw = localStorage.getItem(key);
      var obj = raw ? JSON.parse(raw) : null;
      return obj && typeof obj === "object" ? obj : {};
    } catch (e) { return {}; }
  }
  var q = new URLSearchParams(location.search);
  var a = readStore("fsho_attr");
  var t = readStore("fsho_ts_attr");
  var c = readStore("fsho_ad_clicks");
  var body = {
    landing_path: location.pathname || "/wholesalers/",
    landing_query: location.search || "",
    referrer: document.referrer || "",
    user_agent: navigator.userAgent || ""
  };
  KEYS.forEach(function (k) {
    var v = q.get(k) || a[k] || t[k] || c[k] || "";
    if (v) body[k] = String(v).trim().slice(0, 200);
  });
  try {
    fetch("/.netlify/functions/wholesaler-visit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      keepalive: true,
      credentials: "same-origin"
    }).catch(function () {});
  } catch (e) {}
})();
