-- 433a dry run: READ-ONLY. How the last 30 days of fsho.co website form leads would be filed.
-- Nothing is created. The CASE below is the same text as the body of website_channel() in the migration;
-- "paid" is intake_is_paid() written out (that function is service_role only).
-- Staging has no referrer / landing_page yet, so the visit evidence is read from the "Lead source:" block the CORE Zap
-- already wrote into each lead's notes (referrer:, landing page:). The Zap keeps the first NON-EMPTY referrer, so this
-- can differ slightly from the site's first-visit rule once the new fields exist.
with base as (
  select l.id lead_id, l.created_at, c.name current_campaign, l.seller_motivation m, l.stage_key,
         coalesce(s1.intake_id, s2.intake_id) intake_id
    from lead l
    left join campaign c on c.id = l.campaign_id
    left join lead_form_answers lfa on lfa.lead_id = l.id
    left join funnel_intake_staging s1 on s1.intake_id = lfa.intake_id
    left join funnel_intake_staging s2 on s2.crm_lead_uuid = l.id
   where l.created_at > now() - interval '30 days' and l.source_key = 'website' and l.merged_into_lead_id is null
     and coalesce(c.name, '') <> 'Website / Inbound Call'
), ev as (
  select b.lead_id, b.created_at, b.current_campaign, b.stage_key, b.intake_id,
         coalesce(s.is_test, false) is_test,
         (coalesce(s.gclid, s.gbraid, s.wbraid) is not null or lower(nullif(btrim(s.utm_medium), '')) in ('cpc', 'ppc', 'paid')) as paid,
         nullif(btrim(s.fbclid), '') as fbclid,
         lower(nullif(btrim(s.utm_source), '')) as src,
         lower(nullif(btrim(s.utm_medium), '')) as med,
         nullif(btrim(substring(b.m from '(?n)^referrer: (.*)$')), '') as referrer,
         nullif(btrim(substring(b.m from '(?n)^landing page: (.*)$')), '') as landing
    from base b left join funnel_intake_staging s on s.intake_id = b.intake_id
), x as (
  select ev.*, nullif(regexp_replace(lower(substring(btrim(coalesce(ev.referrer, '')) from '^(?:https?|android-app)://([^/?#:@]+)')), '^www\.', ''), '') as host from ev
), r as (
  select x.*, case
      when coalesce(x.paid, false) then 'paid'
      when x.fbclid is not null then 'social'
      when x.src is not null or x.med is not null then
        case
          when x.med in ('organic', 'seo') then 'organic_search'
          when x.med in ('social', 'social-media', 'social_media', 'paid_social', 'paid-social', 'cpm') then 'social'
          when x.src ~ '^(facebook|fb|instagram|ig|tiktok|twitter|x|linkedin|youtube|pinterest|reddit|nextdoor|snapchat|threads)$' then 'social'
          when x.med is null and x.src ~ '^(google|bing|yahoo|duckduckgo|ecosia|brave|yandex|baidu|ask|aol|startpage|qwant)$' then 'organic_search'
          else 'referral'
        end
      when x.host is not null then
        case
          when x.host = 'fsho.co' then 'unknown'
          when x.host ~ '^(m\.|amp\.)?google\.[a-z]{2,3}(\.[a-z]{2})?$|^bing\.com$|(^|\.)search\.yahoo\.com$|(^|\.)duckduckgo\.com$|^ecosia\.org$|(^|\.)search\.brave\.com$|^yandex\.(com|ru)$|^baidu\.com$|(^|\.)ask\.com$|(^|\.)search\.aol\.com$|^startpage\.com$|^qwant\.com$|(^|\.)search\.naver\.com$|^com\.google\.android\.googlequicksearchbox$' then 'organic_search'
          when x.host ~ '(^|\.)(facebook\.com|fb\.com|fb\.me|messenger\.com|instagram\.com|t\.co|twitter\.com|x\.com|linkedin\.com|lnkd\.in|youtube\.com|youtu\.be|tiktok\.com|pinterest\.com|pin\.it|reddit\.com|nextdoor\.com|snapchat\.com|threads\.net|whatsapp\.com|wa\.me)$|^com\.(facebook\.[a-z.]+|instagram\.android|twitter\.android|linkedin\.android|zhiliaoapp\.musically|reddit\.frontpage|pinterest|snapchat\.android|whatsapp)$' then 'social'
          else 'referral'
        end
      when x.landing is not null then 'direct'
      else 'unknown'
    end as channel
    from x
)
select left(r.lead_id::text, 8) lead,
       to_char(r.created_at at time zone 'America/New_York', 'MM-DD HH24:MI') et,
       r.current_campaign,
       r.channel,
       case r.channel when 'paid' then 'In House PPC' when 'organic_search' then 'Website / Organic Search'
            when 'social' then 'Website / Social' when 'referral' then 'Website / Referral'
            when 'direct' then 'Website / Direct' else 'Website / Unknown' end as proposed_campaign,
       r.host as referrer_host,
       case when r.paid then 'click id / paid medium' when r.fbclid is not null then 'fbclid'
            when r.src is not null or r.med is not null then 'utm ' || coalesce(r.src, '-') || '/' || coalesce(r.med, '-')
            when r.host is not null then 'referrer' when r.landing is not null then 'landing page, no referrer'
            else 'nothing captured' end as evidence,
       r.is_test
  from r
 order by r.created_at;
