-- ============================================================================
-- 433a_website_lead_channel_split.sql   (Stan for Taylor, 2026-12-06)   NOT APPLIED. DRAFT: needs Andrew's OK first.
--
-- Why
--   Every fsho.co form lead that was not a paid click was filed as "Website / SEO", which lumped
--   Direct, Organic Search, Social and Referral together (the Dec 5 11:14 PM ET lead, was Direct; the
--   Nov 20 lead came from Facebook; both were filed SEO). The site already records document.referrer
--   and the landing page, but only the Zap saw them, as text in the lead's notes. Nothing reached
--   Supabase, so the CRM could not tell the sources apart, and self-serve leads (which skip the Zap)
--   never had them at all.
--
-- What this does (all additive except the one rename)
--   1. funnel_intake_staging gets referrer + landing_page (first touch, write-once).
--      lead_marketing gets channel + referrer (landing_page already exists).
--   2. Website / SEO is RENAMED in place to Website / Unknown (same id, so its 3 leads, its text-consent
--      history and Sarah's call settings stay attached). It becomes the "we could not tell" bucket.
--      Four new campaigns, all in the Website group (so Sarah's playbook is unchanged):
--        Website / Organic Search   Website / Direct   Website / Social   Website / Referral
--      Each starts with the same text-consent basis (form) and the same Sarah new-lead settings as the
--      campaign it replaces. Without the Sarah copy, Sarah would NOT call the new campaigns' leads.
--   3. website_channel() / intake_channel(): paid, social, organic_search, referral, direct, unknown.
--   4. intake_campaign_id() maps the channel to the campaign. Paid routing is unchanged
--      (gclid / gbraid / wbraid or utm_medium cpc / ppc / paid -> In House PPC).
--   5. intake_source_label() (the "from ..." word in the #acquisitions hot-lead alert) stops calling every
--      tagged visit "SEO / Organic" and says Organic Search / Direct / Social / Referral / Website.
--   6. intake_merge_tracking() stores the two new fields (write-once, validated, never an error).
--      intake_push_marketing() fills lead_marketing channel / referrer / landing_page, also for leads with
--      no ad click (before, those got no lead_marketing row at all).
--   7. lead_marketing_write_once() keeps channel + referrer write-once like the other fields.
--
-- Nothing here changes: Zap 386035932 (it maps campaign_id and hot_alert.text from Verify, never a name),
-- the edge function intake-reserve, form fields, tags, GTM, or lead creation. The new site fields need the
-- intake-park edge patch (docs/lead-source-split/intake_fields.patch) to be stored; until then
-- everything non-paid files as Website / Unknown, exactly as safe as today.
--
-- Rollout order is free: site, edge and this migration can ship in any order. Unknown keys are ignored
-- by the old edge; a missing column is never read by old code.
-- Undo: 433a_website_lead_channel_split_down.sql.
-- ============================================================================
begin;

-- 1. Columns ------------------------------------------------------------------
alter table public.funnel_intake_staging
  add column if not exists referrer text,
  add column if not exists landing_page text;
comment on column public.funnel_intake_staging.referrer is
  '433a: first-touch document.referrer (origin + path only), or android-app://package. Null = direct or not captured.';
comment on column public.funnel_intake_staging.landing_page is
  '433a: first-touch landing URL from the site. Null = not captured (a landing page with no referrer = Direct).';

alter table public.lead_marketing
  add column if not exists channel text,
  add column if not exists referrer text;
comment on column public.lead_marketing.channel is
  '433a: website lead channel: paid, organic_search, social, referral, direct, unknown. Null on non-website leads.';

-- 2. Campaigns ---------------------------------------------------------------
-- 2a. Website / SEO becomes the Unknown bucket (same id; only name, code, description change).
update public.campaign
   set name = 'Website / Unknown',
       code = 'website-unknown',
       description = 'fsho.co form leads with no ad click where the visit source was not captured (older leads, or the site could not read a referrer). Was Website / SEO until 433a.'
 where code = 'website-seo';

-- 2b. Four new campaigns in the Website group, text-consent basis = form (the same web form).
insert into public.campaign (name, source_key, active, code, description, group_id, sms_consent_basis)
select v.name, 'website', true, v.code, v.descr, g.id, 'form'
  from (values
    ('Website / Organic Search', 'website-organic-search', 'fsho.co form leads that arrived from a search engine result (Google, Bing, Yahoo, DuckDuckGo and similar) with no ad click.'),
    ('Website / Direct',         'website-direct',         'fsho.co form leads with no ad click and no referrer: typed the address, a bookmark, or a text, email or QR link that passes no referrer.'),
    ('Website / Social',         'website-social',         'fsho.co form leads from Facebook, Instagram or other social sites or apps (a Facebook click id, a social utm, or a social referrer), not a Google ad.'),
    ('Website / Referral',       'website-referral',       'fsho.co form leads that arrived from another website, or from a tagged link that is not search or social (for example an email or QR campaign). Not the person-to-person Referral source.')
  ) as v(name, code, descr)
  cross join (select id from public.campaign_group where code = 'website') g
 where not exists (select 1 from public.campaign c where c.code = v.code or c.name = v.name);

insert into public.sms_basis_history (campaign_id, from_basis, to_basis, changed_by, note)
select c.id, 'none', 'form', null, 'fsho.co seller form, same consent wording as Website / Unknown (433a campaign split)'
  from public.campaign c
 where c.code in ('website-organic-search', 'website-direct', 'website-social', 'website-referral')
   and not exists (select 1 from public.sms_basis_history h where h.campaign_id = c.id);

-- 2c. Sarah's new-lead settings: copy the Website / Unknown entry to each new campaign
--     (a campaign with no entry is OFF for Sarah).
update public.app_setting s
   set value = (s.value::jsonb || (
         select coalesce(jsonb_object_agg(c.id::text, s.value::jsonb -> u.cid), '{}'::jsonb)
           from public.campaign c
          cross join (select campaign_seo_id::text as cid from public.funnel_intake_config where id = 1) u
          where c.code in ('website-organic-search', 'website-direct', 'website-social', 'website-referral')
            and not (s.value::jsonb ? c.id::text)))::text
 where s.key = 'sarah.new_lead_campaigns'
   and s.value::jsonb ? (select campaign_seo_id::text from public.funnel_intake_config where id = 1);

-- 2d. The intake config points at all of them. campaign_seo_id is left as is (legacy name, now Unknown).
alter table public.funnel_intake_config
  add column if not exists campaign_unknown_id  uuid,
  add column if not exists campaign_organic_id  uuid,
  add column if not exists campaign_direct_id   uuid,
  add column if not exists campaign_social_id   uuid,
  add column if not exists campaign_referral_id uuid;

update public.funnel_intake_config f
   set campaign_unknown_id  = coalesce(f.campaign_unknown_id,  f.campaign_seo_id),
       campaign_organic_id  = coalesce(f.campaign_organic_id,  (select id from public.campaign where code = 'website-organic-search')),
       campaign_direct_id   = coalesce(f.campaign_direct_id,   (select id from public.campaign where code = 'website-direct')),
       campaign_social_id   = coalesce(f.campaign_social_id,   (select id from public.campaign where code = 'website-social')),
       campaign_referral_id = coalesce(f.campaign_referral_id, (select id from public.campaign where code = 'website-referral')),
       updated_at = now()
 where f.id = 1;

alter table public.funnel_intake_config
  alter column campaign_unknown_id  set not null,
  alter column campaign_organic_id  set not null,
  alter column campaign_direct_id   set not null,
  alter column campaign_social_id   set not null,
  alter column campaign_referral_id set not null;

-- 3. Channel --------------------------------------------------------------------
-- Host of a referrer: lower case, no www., http(s) or android-app only. Null when there is none.
create or replace function public.intake_referrer_host(p_referrer text)
 returns text
 language sql
 immutable
 set search_path to 'public'
as $function$
  select nullif(regexp_replace(lower(substring(btrim(coalesce(p_referrer, '')) from '^(?:https?|android-app)://([^/?#:@]+)')), '^www\.', ''), '')
$function$;

-- A stored-source URL: http(s) or android-app, no control characters or angle brackets, at most 500 characters.
-- Anything else is dropped, never an error: attribution must never fail a lead.
create or replace function public.intake_source_url(p text)
 returns text
 language sql
 immutable
 set search_path to 'public'
as $function$
  select case when p ~ '^(https?|android-app)://' and char_length(p) <= 500 and p !~ '[[:cntrl:]<>]' then p end
$function$;

-- The one classification. Pure (no table reads) so the dry-run and the live path can never disagree.
--   paid           gclid / gbraid / wbraid, or utm_medium cpc / ppc / paid (p_paid, from intake_is_paid)
--   social         a Facebook click id, a social utm_source / utm_medium, or a social referrer
--   organic_search a search engine referrer, or utm_medium organic / seo, or a search-engine utm_source with no medium
--   referral       any other referring site, or a tagged visit that is not search or social (email, QR, ...)
--   direct         a landing page was captured and there is no referrer
--   unknown        nothing captured, or the referrer is fsho.co itself (the first stored visit was mid-session)
create or replace function public.website_channel(
  p_paid boolean, p_fbclid text, p_utm_source text, p_utm_medium text, p_referrer text, p_landing_page text)
 returns text
 language sql
 immutable
 set search_path to 'public'
as $function$
  select case
      when coalesce(p_paid, false) then 'paid'
      when nullif(btrim(p_fbclid), '') is not null then 'social'
      when lower(nullif(btrim(p_utm_source), '')) is not null or lower(nullif(btrim(p_utm_medium), '')) is not null then
        case
          when lower(nullif(btrim(p_utm_medium), '')) in ('organic', 'seo') then 'organic_search'
          when lower(nullif(btrim(p_utm_medium), '')) in ('social', 'social-media', 'social_media', 'paid_social', 'paid-social', 'cpm') then 'social'
          when lower(nullif(btrim(p_utm_source), '')) ~ '^(facebook|fb|instagram|ig|tiktok|twitter|x|linkedin|youtube|pinterest|reddit|nextdoor|snapchat|threads)$' then 'social'
          when lower(nullif(btrim(p_utm_medium), '')) is null and lower(nullif(btrim(p_utm_source), '')) ~ '^(google|bing|yahoo|duckduckgo|ecosia|brave|yandex|baidu|ask|aol|startpage|qwant)$' then 'organic_search'
          else 'referral'
        end
      when public.intake_referrer_host(p_referrer) is not null then
        case
          when public.intake_referrer_host(p_referrer) = 'fsho.co' then 'unknown'
          when public.intake_referrer_host(p_referrer) ~ '^(m\.|amp\.)?google\.[a-z]{2,3}(\.[a-z]{2})?$|^bing\.com$|(^|\.)search\.yahoo\.com$|(^|\.)duckduckgo\.com$|^ecosia\.org$|(^|\.)search\.brave\.com$|^yandex\.(com|ru)$|^baidu\.com$|(^|\.)ask\.com$|(^|\.)search\.aol\.com$|^startpage\.com$|^qwant\.com$|(^|\.)search\.naver\.com$|^com\.google\.android\.googlequicksearchbox$' then 'organic_search'
          when public.intake_referrer_host(p_referrer) ~ '(^|\.)(facebook\.com|fb\.com|fb\.me|messenger\.com|instagram\.com|t\.co|twitter\.com|x\.com|linkedin\.com|lnkd\.in|youtube\.com|youtu\.be|tiktok\.com|pinterest\.com|pin\.it|reddit\.com|nextdoor\.com|snapchat\.com|threads\.net|whatsapp\.com|wa\.me)$|^com\.(facebook\.[a-z.]+|instagram\.android|twitter\.android|linkedin\.android|zhiliaoapp\.musically|reddit\.frontpage|pinterest|snapchat\.android|whatsapp)$' then 'social'
          else 'referral'
        end
      when nullif(btrim(p_landing_page), '') is not null then 'direct'
      else 'unknown'
    end
$function$;

create or replace function public.intake_channel(p_intake_id text)
 returns text
 language sql
 stable
 security definer
 set search_path to 'public'
as $function$
  select public.website_channel(public.intake_is_paid(s.intake_id), s.fbclid, s.utm_source, s.utm_medium, s.referrer, s.landing_page)
    from funnel_intake_staging s
   where s.intake_id = p_intake_id
$function$;

-- 4. Campaign for a website form lead ------------------------------------------
create or replace function public.intake_campaign_id(p_intake_id text)
 returns uuid
 language sql
 stable
 security definer
 set search_path to 'public'
as $function$
  select case public.intake_channel(p_intake_id)
           when 'paid'           then c.campaign_click_id
           when 'organic_search' then c.campaign_organic_id
           when 'social'         then c.campaign_social_id
           when 'referral'       then c.campaign_referral_id
           when 'direct'         then c.campaign_direct_id
           else c.campaign_unknown_id
         end
    from funnel_intake_staging s
    cross join funnel_intake_config c
   where s.intake_id = p_intake_id
     and c.id = 1
$function$;

-- 5. The "from ..." word in the hot-lead Slack alert ---------------------------------
create or replace function public.intake_source_label(p_intake_id text)
 returns text
 language plpgsql
 stable
 security definer
 set search_path to 'public'
as $function$
declare
  s public.funnel_intake_staging%rowtype;
  v_src text;
  v_med text;
  v_camp text;
  v_host text;
begin
  select * into s from funnel_intake_staging where intake_id = p_intake_id;
  if not found then return null; end if;
  v_src := nullif(btrim(s.utm_source), '');
  v_med := lower(nullif(btrim(s.utm_medium), ''));
  v_camp := nullif(btrim(s.utm_campaign), '');
  if public.intake_is_paid(p_intake_id) then
    return 'PPC · ' || coalesce(v_src, 'google') || ' / ' || coalesce(v_med, 'cpc') || ' / ' || coalesce(v_camp, '—');
  end if;
  if s.fbclid is not null then
    return 'Facebook';
  end if;
  v_host := public.intake_referrer_host(s.referrer);
  return case public.intake_channel(p_intake_id)
           when 'organic_search' then 'Organic Search'
           when 'social'         then 'Social'
           when 'referral'       then case when v_host is not null then 'Referral · ' || v_host else 'Referral' end
           when 'direct'         then 'Direct'
           else 'Website'
         end;
end
$function$;

-- 6. Store the two fields; push channel, referrer and landing page to lead_marketing -----------
create or replace function public.intake_merge_tracking(p_intake_id text, p jsonb)
 returns void
 language sql
 security definer
 set search_path to 'public'
as $function$
  update funnel_intake_staging set
    gclid  = coalesce(gclid,  nullif(p->>'gclid','')),  gbraid = coalesce(gbraid, nullif(p->>'gbraid','')),
    wbraid = coalesce(wbraid, nullif(p->>'wbraid','')), fbclid = coalesce(fbclid, nullif(p->>'fbclid','')),
    utm_source   = coalesce(utm_source,   nullif(p->>'utm_source','')),
    utm_medium   = coalesce(utm_medium,   nullif(p->>'utm_medium','')),
    utm_campaign = coalesce(utm_campaign, nullif(p->>'utm_campaign','')),
    utm_term     = coalesce(utm_term,     nullif(p->>'utm_term','')),
    utm_content  = coalesce(utm_content,  nullif(p->>'utm_content','')),
    utm_id       = coalesce(utm_id,       nullif(p->>'utm_id','')),
    site_lead_id = coalesce(site_lead_id, nullif(p->>'lead_id','')),
    referrer     = coalesce(referrer,     public.intake_source_url(p->>'referrer')),
    landing_page = coalesce(landing_page, public.intake_source_url(p->>'landing_page')),
    updated_at = now()
  where intake_id = p_intake_id
$function$;

create or replace function public.lead_marketing_write_once()
 returns trigger
 language plpgsql
 set search_path to 'public'
as $function$
begin
  new.lead_id          := old.lead_id;
  new.platform         := coalesce(old.platform,         new.platform);
  new.gclid            := coalesce(old.gclid,            new.gclid);
  new.g_keyword        := coalesce(old.g_keyword,        new.g_keyword);
  new.g_campaign       := coalesce(old.g_campaign,       new.g_campaign);
  new.landing_page     := coalesce(old.landing_page,     new.landing_page);
  new.fb_lead_id       := coalesce(old.fb_lead_id,       new.fb_lead_id);
  new.fb_form_name     := coalesce(old.fb_form_name,     new.fb_form_name);
  new.fb_form_id       := coalesce(old.fb_form_id,       new.fb_form_id);
  new.fb_campaign_name := coalesce(old.fb_campaign_name, new.fb_campaign_name);
  new.fb_campaign_id   := coalesce(old.fb_campaign_id,   new.fb_campaign_id);
  new.fb_adset_name    := coalesce(old.fb_adset_name,    new.fb_adset_name);
  new.fb_adset_id      := coalesce(old.fb_adset_id,      new.fb_adset_id);
  new.fb_ad_name       := coalesce(old.fb_ad_name,       new.fb_ad_name);
  new.fb_ad_id         := coalesce(old.fb_ad_id,         new.fb_ad_id);
  new.fb_page_id       := coalesce(old.fb_page_id,       new.fb_page_id);
  new.g_campaign_id    := coalesce(old.g_campaign_id,    new.g_campaign_id);
  new.g_campaign_name  := coalesce(old.g_campaign_name,  new.g_campaign_name);
  new.g_ad_group_id    := coalesce(old.g_ad_group_id,    new.g_ad_group_id);
  new.g_ad_group       := coalesce(old.g_ad_group,       new.g_ad_group);
  new.g_match_type     := coalesce(old.g_match_type,     new.g_match_type);
  new.g_ad_id          := coalesce(old.g_ad_id,          new.g_ad_id);
  new.g_device         := coalesce(old.g_device,         new.g_device);
  new.g_location       := coalesce(old.g_location,       new.g_location);
  new.g_click_day      := coalesce(old.g_click_day,      new.g_click_day);
  new.utm_source       := coalesce(old.utm_source,       new.utm_source);
  new.utm_medium       := coalesce(old.utm_medium,       new.utm_medium);
  new.utm_campaign     := coalesce(old.utm_campaign,     new.utm_campaign);
  new.utm_term         := coalesce(old.utm_term,         new.utm_term);
  new.channel          := coalesce(old.channel,          new.channel);   -- 433a
  new.referrer         := coalesce(old.referrer,         new.referrer);  -- 433a
  new.intake_log_id    := coalesce(old.intake_log_id,    new.intake_log_id);
  new.captured_at      := old.captured_at;
  -- g_lookup_at / g_lookup_status are bookkeeping and may change.
  new.updated_at       := now();
  return new;
end $function$;

create or replace function public.intake_push_marketing(p_intake_id text)
 returns text
 language plpgsql
 security definer
 set search_path to 'public'
as $function$
declare
  v_gclid text; v_src text; v_med text; v_camp text; v_term text;
  v_ref   text; v_land text; v_chan text;
  v_lead  uuid;
  v_plat  text;
  v_lp    text;
  v_gcamp text;
  v_n     int;
begin
  select nullif(btrim(s.gclid), ''), nullif(btrim(s.utm_source), ''),
         nullif(btrim(s.utm_medium), ''), nullif(btrim(s.utm_campaign), ''),
         nullif(btrim(s.utm_term), ''),
         nullif(btrim(s.referrer), ''), nullif(btrim(s.landing_page), ''),
         public.intake_channel(s.intake_id)
    into v_gclid, v_src, v_med, v_camp, v_term, v_ref, v_land, v_chan
    from funnel_intake_staging s where s.intake_id = p_intake_id;
  if not found then return 'no_staging'; end if;
  -- 433a: a visit with a landing page or referrer is tracking too (a Direct or Organic Search lead has no click id or utm).
  if v_gclid is null and v_src is null and v_med is null and v_camp is null and v_term is null
     and v_ref is null and v_land is null then
    return 'no_tracking';
  end if;
  -- Dec 1 (Stan, SL-30): the lead comes from the ledger (normal promote path) and, when there is no ledger row
  -- or it is not linked yet, from the staging row's own link (set by website_insert_lead on timeout / follow-up /
  -- duplicate routes). Before this the sweep path never had a ledger link, so nothing was pushed.
  select coalesce(l.crm_lead_uuid, s.crm_lead_uuid) into v_lead
    from funnel_intake_staging s left join funnel_intake_ledger l on l.intake_id = s.intake_id
   where s.intake_id = p_intake_id;
  if v_lead is null then return 'waiting_for_lead'; end if;
  if not exists (select 1 from lead where id = v_lead) then return 'no_lead'; end if;
  v_plat := case when v_gclid is not null then 'google_ads' else null end;
  -- g_keyword is filled from utm_term only when g_keyword is empty (write-once + coalesce).
  -- Nov 29 (Stan): Google Campaign (g_campaign) = utm_campaign for Google traffic, the same value
  -- the older web-form path stored ("google campaign"). The next-morning GCLID lookup fills
  -- g_campaign_name separately and is not touched here.
  v_gcamp := case when v_gclid is not null or lower(coalesce(v_src, '')) = 'google' then v_camp end;
  -- Landing page: the site's own first-touch URL from staging (433a). Leads from before 433a fall back to the
  -- "landing page:" line the CORE Zap writes into the lead's motivation (Nov 29). The Zap cuts each value at 300
  -- characters, so a 300-character value drops its last, partial query parameter. Nothing is guessed.
  v_lp := v_land;
  if v_lp is null then
    begin
      select nullif(btrim(substring(l.seller_motivation from '(?n)^landing page: (.*)$')), '')
        into v_lp from lead l where l.id = v_lead;
      if v_lp is not null and length(v_lp) >= 300 then
        if position('&' in v_lp) > 0 then v_lp := regexp_replace(v_lp, '&[^&]*$', '');
        elsif position('?' in v_lp) > 0 then v_lp := split_part(v_lp, '?', 1);
        end if;
      end if;
      if v_lp !~* '^https?://' then v_lp := null; end if;
    exception when others then v_lp := null;
    end;
  end if;
  insert into lead_marketing as m (lead_id, platform, gclid, utm_source, utm_medium, utm_campaign, utm_term, g_keyword, g_campaign, landing_page, channel, referrer, captured_at)
  values (v_lead, v_plat, v_gclid, v_src, v_med, v_camp, v_term, v_term, v_gcamp, v_lp, v_chan, v_ref, now())
  on conflict (lead_id) do update
     set platform     = coalesce(m.platform,     excluded.platform),
         gclid        = coalesce(m.gclid,        excluded.gclid),
         utm_source   = coalesce(m.utm_source,   excluded.utm_source),
         utm_medium   = coalesce(m.utm_medium,   excluded.utm_medium),
         utm_campaign = coalesce(m.utm_campaign, excluded.utm_campaign),
         utm_term     = coalesce(m.utm_term,     excluded.utm_term),
         g_keyword    = coalesce(m.g_keyword,    excluded.g_keyword),
         g_campaign   = coalesce(m.g_campaign,   excluded.g_campaign),
         landing_page = coalesce(m.landing_page, excluded.landing_page),
         channel      = coalesce(m.channel,      excluded.channel),
         referrer     = coalesce(m.referrer,     excluded.referrer)
   where m.gclid        is distinct from coalesce(m.gclid,        excluded.gclid)
      or m.utm_source   is distinct from coalesce(m.utm_source,   excluded.utm_source)
      or m.utm_medium   is distinct from coalesce(m.utm_medium,   excluded.utm_medium)
      or m.utm_campaign is distinct from coalesce(m.utm_campaign, excluded.utm_campaign)
      or m.utm_term     is distinct from coalesce(m.utm_term,     excluded.utm_term)
      or m.g_keyword    is distinct from coalesce(m.g_keyword,    excluded.g_keyword)
      or m.g_campaign   is distinct from coalesce(m.g_campaign,   excluded.g_campaign)
      or m.landing_page is distinct from coalesce(m.landing_page, excluded.landing_page)
      or m.channel      is distinct from coalesce(m.channel,      excluded.channel)
      or m.referrer     is distinct from coalesce(m.referrer,     excluded.referrer)
      or m.platform     is distinct from coalesce(m.platform,     excluded.platform);
  get diagnostics v_n = row_count;
  return case when v_n = 1 then 'pushed' else 'unchanged' end;
end
$function$;

-- 7. Grants: same as 339a (the edge and the Zap call these as service_role) ----------------
revoke all on function public.intake_referrer_host(text), public.intake_source_url(text),
  public.website_channel(boolean, text, text, text, text, text), public.intake_channel(text),
  public.intake_campaign_id(text), public.intake_source_label(text), public.intake_merge_tracking(text, jsonb),
  public.intake_push_marketing(text) from public, anon, authenticated;
grant execute on function public.intake_referrer_host(text), public.intake_source_url(text),
  public.website_channel(boolean, text, text, text, text, text), public.intake_channel(text),
  public.intake_campaign_id(text), public.intake_source_label(text), public.intake_merge_tracking(text, jsonb),
  public.intake_push_marketing(text) to service_role;

select migration_applied('433a_website_lead_channel_split.sql', 'fsho.co form leads with no ad click are filed by where the visit came from: Website / Organic Search, Direct, Social, Referral, or Unknown (was Website / SEO). Site referrer + landing page stored first-touch; lead_marketing gets channel + referrer; hot-lead Slack word fixed (Taylor 2026-12-06, Andrew OK pending).');

commit;
