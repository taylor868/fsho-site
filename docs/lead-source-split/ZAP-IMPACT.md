# CORE Zap 386035932: impact of the lead-source split (for Andrew). Nothing was edited.

Step changes: none. Mapping changes: none.
- The Zap gets campaign_id and hot_alert.text from the Verify call (lookup_intake_checkpoint -> intake_campaign_id / intake_hot_alert). It never hard-codes a campaign name.
  After 433a, Verify returns the new campaign id for a non-paid lead, so the lead lands in the right campaign with no Zap edit.
- Only visible change: the word after "from" in the Slack hot alert (was: PPC / Facebook / SEO / Organic / Direct). After: PPC (unchanged), Facebook (fbclid, unchanged), Organic Search, Social, Referral · <site>, Direct, or Website when we can't tell. The old label said "SEO / Organic" for any utm and "Direct" for everything else, which is the bug.
- The Zap's own "Lead source:" note block (referrer: / landing page: lines in the lead's seller motivation) keeps working exactly as today (the producer's hookFields and attr_* fields are untouched).
- Site -> Zap payload is byte-for-byte the same (verified by a differential unit test: same visitor flow through main's producer and the branch's).
- Optional later (not needed): once the CRM stores the channel, the Zap's referrer note lines could be dropped. Not part of this change.
- What Andrew needs to OK: (1) the site now also sends two extra fields (referrer, landing_page) to our own Supabase intake (not to the Zap, not to GTM, not to WhatConverts);
  (2) the new campaign names in the CRM.
