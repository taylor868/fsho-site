# Plan: show the real Google review count (Andrew's Dec 4 and Dec 11 ask)

Status: **plan only, nothing built or turned on.** Written Dec 14, 2026.

## Where the site is today

- `content/site.json` `proof.google_rating` is `"5.0"` and `proof.google_count` is `null`. Pages show "5.0 rating in Google reviews" with no number, on purpose: the count could not be re-verified on Dec 3, and the site never prints a guessed number.
- gen.py prints "5.0 from N Google reviews" as soon as `google_count` is a whole number. Nothing else is needed to show a count.

## What I tested

- `GOOGLE_PLACES_API_KEY` in the box environment was called once, read-only (one Text Search, ID-only field mask, no billable fields). Google answered **"API key expired. Please renew the API key."** So that key is dead and a new server key is needed before any API option works. The browser key in `site.json` is referrer-locked to fsho.co and is not usable server-side, and it should not be reused for this.
- No billing, project, key or setting was changed.

## The policy problem (read this first)

Google's Places API policies (developers.google.com/maps/documentation/places/web-service/policies) say not to pre-fetch, cache or store Places content beyond the listed exceptions. Only the `place_id` (stored indefinitely) and latitude/longitude (30 days) are exempt. `rating` and `userRatingCount` are not on the exception list. So a job that fetches the count once a day and keeps it (in a file, in the repo, or baked into static HTML) is the kind of storing the policy warns about. The risk is a policy violation on the Maps project (warning or suspension of that key), not a legal problem for the site. It is small in practice for one number, but it is real, and Taylor should choose it knowingly.

## Options

| | A. Manual dated count | B. Live Places UI Kit widget | C. Daily automated pull | D. Business Profile API (owner data) |
|---|---|---|---|---|
| What it does | Someone reads the count off the live Google listing and we set `google_count` (and an "as of" date) | Google's own web component renders the rating and count live in the page | Scheduled job calls Place Details (`rating`, `userRatingCount`) and the site rebuilds with the number | The owner's Google account authorizes the Business Profile API, which returns `totalReviewCount` and `averageRating` for their own location |
| Policy risk | None. It is a human reading a public page | None for storage (Google renders it and does the attribution) | Medium: the value is cached up to 24 h and baked into the page | Different terms. Not verified. Must be read before building |
| Cost | $0 | Billed per widget load once over the free allowance. Paid traffic makes that grow with page views | About 30 calls a month. Inside the 1,000 free Place Details Enterprise calls a month, then $20 per 1,000. So $0 | $0 |
| Needs | Someone to read the number (weekly) | Maps JavaScript, a Places UI Kit key, billing on the Google Cloud project. It is new third-party code, which the playbook says needs Taylor's approval | Billing enabled on a Google Cloud project, a new server key, the place ID | Google's approval of a Business Profile API access request (can take days or weeks) and an OAuth sign-in by the account that owns the listing |
| Speed hit | None | Real: extra JS and layout work on pages that are tuned for speed | None | None |
| Build effort | 5 minutes each time | 2 to 3 hours, plus perf testing | 2 to 3 hours | 4 to 6 hours once approved |
| Freshness | As fresh as the last reading | Live | Daily | Daily |

## Recommendation

1. **Now, free and safe: A.** Andrew (or anyone with the listing open) sends the number and a date, and Stan sets `google_count` and shows "as of <date>" if Taylor wants the date visible. I will not enter a number nobody read off the listing. The Dec 3 note says a third-party mirror showed 83, Andrew said 75 on Nov 28, and Maps showed 74 on Nov 24, so the real number needs a fresh look.
2. **If Taylor wants it automatic: start the D request in parallel** (it is the cleanest source for the business's own data), and decide between C and staying on A.
3. **Do not do B** unless Taylor specifically wants the widget look and accepts the speed cost.

## If Taylor picks C, the build (about 3 hours, then daily)

1. Prereqs (Taylor or Andrew, not me): enable billing on one Google Cloud project, create a **new** server API key restricted to Places API (New) only, and give it to me through a secure form. The expired key is replaced, not reused.
2. Find the listing's place ID once with Text Search (ID-only field mask, free) and store it. The place ID may be stored indefinitely.
3. A Netlify scheduled function (daily, 6 AM ET) calls `GET https://places.googleapis.com/v1/places/<placeId>` with field mask `rating,userRatingCount` only, then triggers a normal site build. The build reads the number from the function result, not from a stored file in the public repo.
4. Guard rails: ignore the result if the call fails, if the count is missing or lower than `google_count_floor` in site.json, or if it drops by more than 5 percent in a day (keep the last good number and alert). A test covers each case.
5. Show "5.0 from N Google reviews" with the plain Google name as attribution, never reviewer text from the API.
6. Cost check: 30 calls a month against 1,000 free. A budget alert at $1 on the project.

## Open questions for Taylor or Andrew

- Which listing is the source of truth (the Google Business Profile for Fair and Simple Home Offer)? The current share link is in `proof.google_url`.
- Is a manual weekly reading acceptable until the automation exists?
- Is the policy risk in C acceptable, or should we wait for D?
