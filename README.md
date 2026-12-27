# fsho-site

Lean static rebuild of fairandsimplehomeoffer.com (66 pages + 16 301 redirects). Content lives in `content/`; `build/gen.py` turns it into plain HTML in `dist/`. No framework, no client bundle: CSS is inlined, one small inline script. WhatConverts profile 176490 is on for public pages: the official inline snapshot runs in the head, and `176490.js` is deferred. ClickCease visitor monitoring (`stat.js`) and the Meta Pixel file (`fbevents.js`) wait 4 seconds after window load; the Meta stub and PageView stay in the head and queue. The GTM-TM6JSDLB noscript iframe and OpenAI Pixel init are on those same pages. `tracking` stays false, so the footer demo does not load a second `gtm.js` or `stat.js`. GTM's container script still waits for idle after load, or the first pointer or key. ClickCease, Meta, and OpenAI conversions fire after a reserved public form completion, not on a view of `/step-2` or `/thank-you`.

```bash
python3 build/gen.py --check   # validate content, exits 1 on errors
python3 build/gen.py           # build dist/ (public while site.json "preview" is false; Netlify runs this with no --live flag)
python3 build/test_parity.py   # regression tests for drafts, SEO, media, FAQ, 404, form 1, offer links, WhatConverts, pixels
node --test build/test_ads_remarketing.js   # Google Ads remarketing loader: once per page, config only, shared dataLayer, no window.gtag
python3 build/test_wholesalers.py           # /wholesalers/ noindex, no tracking, seller-landing footer link
node --test build/test_wholesaler_visit.js  # IP logger: Netlify headers, timestamps, gclid/UTM, Forms payload
```

- Content schema for editors (Sentinel console Website tab): [docs/CONTENT_SCHEMA.md](docs/CONTENT_SCHEMA.md)
- Deploys: Netlify site `fsho-site`. `content/site.json` `"preview"` is false, so the production command `python3 build/gen.py` is indexable. No DNS changes in this repo.
- Public heroes use the two-stage form. It posts to `/.netlify/functions/intake-producer` when the build env `FSHO_USE_REAL_ADAPTER` is `1`. The older `lead_form` endpoint stays empty. That create-lead path is on `cursor/carrot-lead-routing-f5f7` and is awaiting verified CRM mapping.
- The Catch Hook POST includes the contact fields plus a stable list of `attr_*` strings (first touch, last touch, landing page, host, referrer, cookies, device, and lead id). The signed edge payload still keeps first-touch `gclid`, `gbraid`, and `wbraid` for Zap verify `campaign_id`. The key list is in [docs/TEST-MODE.md](docs/TEST-MODE.md).
- Phone: (910) 636-6669. Email: offer@fsho.co (`dist/llms.txt`, footer, and LocalBusiness JSON-LD).

## Post-submit next-steps page (SL-39, published Dec 4, 2026)

`/next-steps/` (`content/pages/next-steps.md`, `{{next_steps}}` in `build/gen.py`, `build/next-steps.js`) shows Sarah's video (self-hosted in `content/video/`, copied to `dist/video/`), the "Watch for our call or text from (910) 994-5565" line, and a lazy Calendly inline embed. Config is `content/site.json` `next_steps`; `booking_url` is the one line to swap the Calendly event.

- Published Dec 4, 2026 (Taylor: "ship all changes"): `draft: true` was removed, so production builds the page and arms the watcher (`build/next-redirect.js`) on public form pages. Adding `draft: true` back is the switch to turn it off. The page itself stays `noindex: true` and out of the sitemap.
- The watcher is inlined only on public-form pages. It does not touch `two-stage.js`, the form, its payload, GTM, the Google tag or WhatConverts. After a Hot completion (this page's dataLayer already has `seller_form_completed`) and once the form's own thanks box is painted, it waits for the conversion's tags (>= 2 s after the conversion, GTM container loaded + 1.5 s or 8 s, WhatConverts hand-off + 1.5 s, cap 16 s) and then opens `/next-steps/`. Quiet branches keep their in-place screens.
- Booking prefill (name, email, phone) rides in `sessionStorage` `fsho_next_v1` for this tab only, never in a URL. `booking_utm` never uses `utm_content` (the CRM's calendly-webhook reads it as a booking token).
- `calendly.event_scheduled` from the embed pushes `{event: "calendly_event_scheduled"}` (no personal data). No GTM tag listens for it.
- "Before your call" pop-up (`build/before-call.js`, `content/site.json` `before_call_video`): on that same `calendly.event_scheduled`, an accessible dialog opens and plays Andrew's video (`content/video/before-your-call-v1-720.mp4`) muted with Tap for sound. Nothing loads before the booking. Pushes only `before_call_video_open` / `_play` / `_complete`. `enabled: false` removes it. Captions: drop Andrew's `.vtt` in `content/video/` and set `vtt` (a CC button appears). Test: `node --test build/test_before_call.js`.
- noindex meta, `X-Robots-Tag` in `netlify.toml`, out of the sitemap, not in robots.txt Disallow (so crawlers can see the noindex).
- Tests: `python3 build/test_next_steps.py`.
- Call Now: `/next-steps/` also shows a prominent `Call Now (910) 994-5565` button (`tel:+19109945565`) under the video and again above the calendar. Tap-to-call conversion tracking stays off on this page (`callConversion: false`).

## Wholesaler disqualification page

`/wholesalers/` (`content/pages/wholesalers.md`) tells wholesalers that Fair and Simple Home Offer buys directly from homeowners and does not buy contract assignments. The page is `noindex, nofollow`, excluded from `sitemap.xml`, and loads none of the seller conversion or tracking tags.

Seller landing pages (homepage, situation pages, and state/city landers) carry a quiet footer link, `Wholesalers — Click Here to Assign a Contract`, that forwards `gclid` and UTM values from the URL or the site's first-party attribution stores.

On each visit, `build/wholesaler-log.js` posts the landing query to `/.netlify/functions/wholesaler-visit`. The function reads the real IP from `x-nf-client-connection-ip` (then `x-forwarded-for`), stamps UTC time, and writes one Netlify Forms row named `wholesaler-visits`. No extra env var or secret is required. Export: Netlify dashboard → Forms → `wholesaler-visits` → Export CSV.

## Forms and consent (required on every form)

Every form on the site gets the same consent checkbox from `consent_label()` in `build/gen.py`. Don't hand-write a consent box in a page or a new form; call `consent_label()` inside the `<form>`.

- The text is `content/site.json` `consent`, then `consent_google` (the Google Maps line for address suggestions, linking Google's Terms of Service and Privacy Policy in a new tab), then the Text Terms and Privacy links.
- The box is `required` and never pre-checked. The public form JS (`build/two-stage.js`) also blocks the submit when it's unchecked. It shows "Please check the box to continue." in `#consent-err` (role=alert), marks the box `aria-invalid`, moves focus to it, and sends nothing.
- **Build guard:** after every build, `check_forms()` scans every generated page. The build fails if any `<form>` is missing a required, unchecked consent checkbox, the Google Maps line with both Google links, or the error slot. `build/test_parity.py` (`test_consent_guard_fails_a_form_without_required_consent`) covers the guard, and `build/test_two_stage.js` covers the JS block.
- The intake payload is unchanged. `consent` is still sent as a boolean, and it's now always `true` because the form can't be sent unchecked.

## Seller personalization (hero + mobile bar)

All client-side, text only, and it never touches the form's submit, the intake functions, GTM/GA4 events, WhatConverts or the Zaps. A conversion still fires only on `seller_form_completed`.

- **Search-matched headline:** pages with `personalize: true` in front matter (home, Sell Fast, As-Is; Sell For Cash and Companies keep their own H1 by Taylor's call, Dec 14) swap the hero H1 + lede from `content/personalize.json` when `utm_term`, `keyword` or `utm_campaign` matches a bucket (foreclosure, inherited, divorce, landlord, repairs, fast, plus without a realtor, cash home buyers / we buy houses, and sell for cash). No match keeps the page's own copy, which is also what the server HTML always carries. `build/hero-pre.js` is inlined right after the hero copy so the swap happens before first paint (no flash, CLS 0). `?fsho_intent=<bucket id>` forces a bucket for demos.
- **Local line:** `?city=` or `?utm_city=` (letters, spaces, and hyphens only, 2–30 characters, otherwise ignored). Example: `/?city=Raleigh` or `/?utm_city=Grand%20Rapids`. Google Ads has no `{city}` ValueTrack parameter, so a link written as `?city={city}` stays hidden. A numeric location id is ignored too. If neither parameter is valid, the line can still fill from the city saved after Step 1 earlier in the session. Rendered with `textContent` in a hidden subhead slot. It does not replace the H1.
- **Mobile bar:** one fixed Call or text / Get Offer bar (`build/mbar.js`). Its tel: link and hidden number text use the default (910) 636-6669 on purpose so WhatConverts DNI swaps them to the visitor's tracking number, same as the header. It hides while the hero form is on screen or the keyboard is open.
- **Pick up where you left off:** when Step 2 opens, `{address, city, time}` is kept in `localStorage` `fsho_resume_v1` for 7 days and cleared once contact info is sent or the visitor taps Start over. Continue fills the address and presses the form's own Step 1 button.
- Tests: `python3 build/test_personalize.py`.
