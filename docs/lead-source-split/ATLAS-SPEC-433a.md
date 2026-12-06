# Atlas hand-over spec: split "Website / SEO" into real lead sources (db/433a)

Status: PRE-BUILD. Nothing is merged, applied or deployed. Do not call /ship/check or /ship until Andrew has OK'd the site change
and Taylor gives the go-ahead (guide rule 2). Prepared 2026-12-06 (America/New_York) by Stan for Taylor.

## Why
Every fsho.co lead that is not a Google Ads click is filed as "Website / SEO". That hides what they really are:
The Dec 5 (11:14 PM ET) lead was Direct, the Nov 20 lead came from Facebook. Taylor picked: split it into separate CRM campaigns.

## What the CRM gets (all data, no CRM front-end change)
| Campaign | Code | Group | Texting basis | Sarah |
|---|---|---|---|---|
| Website / Unknown (the old "Website / SEO" row renamed in place, same id ab83357c-eb7d-4f65-ba0c-739abf753c7e) | website-unknown | Website | form (unchanged) | unchanged |
| Website / Organic Search (new) | website-organic-search | Website | form | copy of the SEO entry (delay 2) |
| Website / Direct (new) | website-direct | Website | form | copy |
| Website / Social (new) | website-social | Website | form | copy |
| Website / Referral (new) | website-referral | Website | form | copy |
In House PPC and its routing are untouched. Paid = gclid / gbraid / wbraid or utm_medium cpc / ppc / paid, same as today, and wins over everything.

Why rename instead of adding a new Unknown: "SEO" would be a wrong label for leads we know nothing about; the same id keeps the 3 existing
leads, the consent history and Sarah's settings attached, and nothing in code or the Atlas SOPs references the name (searched, below).

## Files to bring into the CRM repo (branch from latest main of kingkoa-fsho/acq-command-center)
1. `db/433a_website_lead_channel_split.sql` (copy of /workspace/lead-source-audit/433a_website_lead_channel_split.sql, unchanged).
   Re-check the number first: 432a is taken by open PR #543; 433a was free on 2026-12-06 (not on main, not in v_migrations). If it is taken, rename the file AND the
   migration_applied('433a_...') call inside it.
   Contents: staging columns (referrer, landing_page); lead_marketing.channel and .referrer; renames the SEO row; inserts the 4 campaigns + sms_basis_history rows + Sarah entries;
   funnel_intake_config.campaign_{unknown,organic,direct,social,referral}_id (campaign_seo_id left as is); functions intake_referrer_host, intake_source_url, website_channel, intake_channel;
   replaces intake_campaign_id, intake_source_label, intake_merge_tracking, lead_marketing_write_once, intake_push_marketing; grants to service_role only; migration_applied(...).
   It contains no DELETE. It is one transaction (begin/commit).
2. NOT in db/ (keep as docs or the PR description): `433a_website_lead_channel_split_down.sql` (undo; it deletes the 4 new campaigns, which needs a direct yes from Koa or Taylor, guide rule 5)
   and `433a_dry_run.sql`, `433a_dry_run_cases.sql` (read-only checks).
3. OPTIONAL, separate yes: a backfill that moves the two real leads (Dec 5 -> Website / Direct, Nov 20 -> Website / Social) is kept out of this public repo; Taylor/Atlas can get it from Stan, or do the two moves by hand in the lead header's campaign picker. It changes no PPC numbers.
4. Edge function `intake-park` (the one the site calls). Patch: `/workspace/lead-source-audit/intake_fields.patch` against `_shared/intake_fields.ts` (also in the site PR under docs/lead-source-split/).
   Accepts two optional top-level keys, referrer and landing_page, on park_address and park. Best effort: bad values are dropped, never a 400.
   Open question for Atlas/Koa: the source of truth for intake-park is NOT in acq-command-center (the site repo carries a mirror under edge/; the patch was written against the deployed version, v4).
   Tell us where it should live and ship the redeploy the way you ship other edge functions. Order does not matter: an old edge ignores the new keys; old SQL never reads the new columns.
5. SOPs + feature register in the same work (guide rule 9), plain English, no table names or code:
   - `12-manager-settings`: the Campaigns tab lists Website / Organic Search, Direct, Social, Referral and Unknown; how the site decides; Unknown means the visitor's source was not captured.
   - `13-integrations` (web form lead intake): the form now records where a visitor came from (search, direct, social, other site) and files the lead under the matching Website campaign; Google Ads clicks still go to In House PPC.
   - `00-feature-register`: row "Website lead source split" (Live after ship), SOP 12.
   - `99-open-issues`: older website leads stay under Website / Unknown unless moved by hand; self-serve rows made before the change have no channel.
6. Hot alert wording: intake_source_label now returns PPC · ... (unchanged), Facebook (unchanged), Organic Search, Social, Referral · <site>, Direct, or Website when unknown (was "SEO / Organic" for any utm and "Direct" for the rest). No CRM front-end change; the "from X" word in the Slack hot alert changes.

## Dependency search for the name "Website / SEO" (all negative, so nothing else breaks)
- Database: only the 3 leads, 1 consent-history row, funnel_intake_config.campaign_seo_id, the campaign row, and the Sarah app_setting entry. No view, trigger, policy or function body references the name.
- CRM repo kingkoa-fsho/acq-command-center: code search for the id ab83357c and for "Website / SEO" returns nothing. (The Atlas repo search came back "incomplete", so a human check of its SOP text is advised; the Atlas SOPs I read say nothing about Website / SEO.)
- Calendly webhook (edge) has no campaign logic at all; the database side only special-cases the Hesel campaign f84d5fc2 and source_key. Calendly bookings are matched by email / phone, not campaign name.
- Other edge functions checked for the SEO campaign / config column: lead-intake, self-serve, fsho-api, inbound-webhook, intake-reserve: no references.
- Zapier maps campaign_id and hot_alert.text from the Verify call; it does not hard-code campaign names.
- Playbook map (app_setting lead_sources): keyed by campaign GROUP (Website group -> ppc). The new campaigns sit in the same group, so Sarah texting wording is unchanged.

## Checks before ship (Atlas /ship/check will look for these)
- Free number, not applied, rolled-back run clean. Syntax already parses (pglast, all 26 statements incl. 3 plpgsql bodies); a real rolled-back run on Postgres has NOT been done (no local server): Atlas needs to do it.
- Run `433a_dry_run.sql` before and after; the after-state must classify the same (31 In House PPC stay In House PPC).
- The site PR (taylor868/fsho-site) must NOT go before Andrew OKs it. The CRM side alone changes nothing visible until the site and edge change ship (old leads and unchanged traffic stay Unknown/PPC), except the SEO row's new name and the hot alert word.
