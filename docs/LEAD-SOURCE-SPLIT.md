# Lead source split: stop filing every non-ad lead as "Website / SEO"

Shipped 2026-12-06 on Taylor's go-ahead (6:34 PM ET). CRM side: migration 433a through Atlas (CRM PR #544, applied 6:38 PM ET). Open item: the intake-park edge patch is not deployed yet (its source is not in the CRM repo, so Atlas has no ship path for it); until it is, the two new fields are ignored by the edge and non-paid leads without a Facebook click or utm file as Website / Unknown.

## The problem
Every fsho.co lead without an ad click is filed in the CRM as Website / SEO. Of the 2 real ones in the last 30 days, the Dec 5 (11:14 PM ET) lead was **Direct** and the Nov 20 lead came from **Facebook**.
The site already records the referrer, but only the Zap saw it (as note text); the Supabase intake ignored it.

## What this PR changes (site side)
Only `netlify/functions/intake-producer.js`: on the address step (`park_address`) and contact step (`park`) it adds two optional fields to the call to our own Supabase intake:
`landing_page` (first visit's URL) and `referrer` (first visit's referrer, origin + path only, no query). Nothing else.

**Not touched:** form fields, GTM, the Google tag, seller form tags, dataLayer events, WhatConverts calls, the Zap hook payload (`hookFields`), reserve / answer / claim / enrich payloads, `two-stage.js`, `pixels.js`, `app.js`, content, `netlify.toml`.

## Proof (code and unit checks only, no real or test lead submitted)
- The Netlify build (`python3 build/gen.py`) output `dist/` is **byte-identical** to main's (`diff -rq` clean). So the browser code, GTM, dataLayer and WhatConverts behave exactly the same.
- `build/test_lead_source.js`: unit cases for the new helper, plus a differential run of one visitor flow through main's producer and this branch's. Every edge call, the Zap hook body and the reserve payload are identical except the 2 new fields on the two park calls; signatures verify.
- Existing suites still pass (producer, two-stage, address-first, parity).

## The rest of the package (in `docs/lead-source-split/`)
| File | What |
|---|---|
| `433a_website_lead_channel_split.sql` | Supabase migration (applied 2026-12-06 via Atlas): new columns, 4 new campaigns, rename of the SEO row to Website / Unknown, channel logic, fixed hot-alert word |
| `..._down.sql` | Undo |
| `433a_dry_run.sql`, `433a_dry_run_cases.sql` | Read-only classification checks |
| `intake_fields.patch` | Edge function patch: accept the two fields, best effort, never a 400 |
| `ATLAS-SPEC-433a.md` | How the CRM side ships through Atlas (no direct merges) |
| `ZAP-IMPACT.md` | What changes in CORE Zap 386035932 (no step edits) |

## How a lead is classified (Google Ads wins first, unchanged)
paid (gclid / gbraid / wbraid or utm_medium cpc / ppc / paid) → In House PPC; fbclid → Social; utm source / medium → Organic Search, Social or Referral; otherwise by the referrer's site
(search engines → Organic Search, Facebook / Instagram etc. → Social, anything else → Referral, fsho.co itself → Unknown); a landing page with no referrer → Direct; nothing captured → Unknown.

### Dry run on the last 30 days (read-only, 34 website leads)
31 stay In House PPC. The other 3:

| Lead | Filed (ET) | Today | After | Evidence |
|---|---|---|---|---|
| Nov 11 test lead | 11-11 22:27 | Website / SEO | Website / Organic Search | utm google/organic |
| Nov 20 lead | 11-20 12:10 | Website / SEO | Website / Social | fbclid |
| Dec 5 lead | 12-05 23:14 | Website / SEO | Website / Direct | landing page, no referrer |

## Deploy order
Any order works: an old edge ignores the new fields and old SQL never reads the new columns. Done: migration (Atlas) → this PR. Pending: edge patch.
