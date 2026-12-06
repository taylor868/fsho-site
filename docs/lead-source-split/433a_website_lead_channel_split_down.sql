-- ============================================================================
-- 433a_website_lead_channel_split_down.sql   Undo for 433a (not run by the ship; deleting the 4 campaigns needs a direct yes).
--   Puts the five functions back to their pre-433a bodies (captured live on 2026-12-06 before the split),
--   moves any lead filed under the four new campaigns back to the campaign that is renamed back to
--   Website / SEO, then removes the four new campaigns.
--   Leaves the added columns (staging.referrer / landing_page, lead_marketing.channel / referrer, the five
--   funnel_intake_config columns): they are nullable or unused by the restored functions, and dropping
--   data columns needs its own yes.
--   Deleting the four campaign rows is a deletion: it needs Taylor's or Koa's direct yes, as the Atlas rules say.
-- ============================================================================
begin;

CREATE OR REPLACE FUNCTION public.intake_campaign_id(p_intake_id text)
 RETURNS uuid
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select case
           when public.intake_is_paid(p_intake_id) then c.campaign_click_id
           else c.campaign_seo_id
         end
    from funnel_intake_staging s
    cross join funnel_intake_config c
   where s.intake_id = p_intake_id
     and c.id = 1
$function$;

CREATE OR REPLACE FUNCTION public.intake_source_label(p_intake_id text)
 RETURNS text
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
declare
  s public.funnel_intake_staging%rowtype;
  v_src text;
  v_med text;
  v_camp text;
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
  if v_src is not null or v_med is not null or v_camp is not null
     or nullif(btrim(s.utm_term), '') is not null
     or nullif(btrim(s.utm_content), '') is not null then
    return 'SEO / Organic';
  end if;
  return 'Direct';
end
$function$;

CREATE OR REPLACE FUNCTION public.intake_merge_tracking(p_intake_id text, p jsonb)
 RETURNS void
 LANGUAGE sql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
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
    updated_at = now()
  where intake_id = p_intake_id
$function$;

CREATE OR REPLACE FUNCTION public.lead_marketing_write_once()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'public'
AS $function$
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
  new.intake_log_id    := coalesce(old.intake_log_id,    new.intake_log_id);
  new.captured_at      := old.captured_at;
  -- g_lookup_at / g_lookup_status are bookkeeping and may change.
  new.updated_at       := now();
  return new;
end $function$;

CREATE OR REPLACE FUNCTION public.intake_push_marketing(p_intake_id text)
 RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
declare
  v_gclid text; v_src text; v_med text; v_camp text; v_term text;
  v_lead  uuid;
  v_plat  text;
  v_lp    text;
  v_gcamp text;
  v_n     int;
begin
  select nullif(btrim(s.gclid), ''), nullif(btrim(s.utm_source), ''),
         nullif(btrim(s.utm_medium), ''), nullif(btrim(s.utm_campaign), ''),
         nullif(btrim(s.utm_term), '')
    into v_gclid, v_src, v_med, v_camp, v_term
    from funnel_intake_staging s where s.intake_id = p_intake_id;
  if not found then return 'no_staging'; end if;
  if v_gclid is null and v_src is null and v_med is null and v_camp is null and v_term is null then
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
  -- Nov 29 (Stan): Landing page comes from the "landing page:" line the CORE Zap writes into the
  -- lead's motivation (it is the site's own first-touch URL). The Zap cuts each value at 300
  -- characters, so a 300-character value drops its last, partial query parameter. Nothing is guessed.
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
  insert into lead_marketing as m (lead_id, platform, gclid, utm_source, utm_medium, utm_campaign, utm_term, g_keyword, g_campaign, landing_page, captured_at)
  values (v_lead, v_plat, v_gclid, v_src, v_med, v_camp, v_term, v_term, v_gcamp, v_lp, now())
  on conflict (lead_id) do update
     set platform     = coalesce(m.platform,     excluded.platform),
         gclid        = coalesce(m.gclid,        excluded.gclid),
         utm_source   = coalesce(m.utm_source,   excluded.utm_source),
         utm_medium   = coalesce(m.utm_medium,   excluded.utm_medium),
         utm_campaign = coalesce(m.utm_campaign, excluded.utm_campaign),
         utm_term     = coalesce(m.utm_term,     excluded.utm_term),
         g_keyword    = coalesce(m.g_keyword,    excluded.g_keyword),
         g_campaign   = coalesce(m.g_campaign,   excluded.g_campaign),
         landing_page = coalesce(m.landing_page, excluded.landing_page)
   where m.gclid        is distinct from coalesce(m.gclid,        excluded.gclid)
      or m.utm_source   is distinct from coalesce(m.utm_source,   excluded.utm_source)
      or m.utm_medium   is distinct from coalesce(m.utm_medium,   excluded.utm_medium)
      or m.utm_campaign is distinct from coalesce(m.utm_campaign, excluded.utm_campaign)
      or m.utm_term     is distinct from coalesce(m.utm_term,     excluded.utm_term)
      or m.g_keyword    is distinct from coalesce(m.g_keyword,    excluded.g_keyword)
      or m.g_campaign   is distinct from coalesce(m.g_campaign,   excluded.g_campaign)
      or m.landing_page is distinct from coalesce(m.landing_page, excluded.landing_page)
      or m.platform     is distinct from coalesce(m.platform,     excluded.platform);
  get diagnostics v_n = row_count;
  return case when v_n = 1 then 'pushed' else 'unchanged' end;
end
$function$;

-- Back to the Website / SEO name (same id).
update public.campaign
   set name = 'Website / SEO', code = 'website-seo',
       description = 'Organic or direct website form leads (no Google click id, and utm_medium is not cpc/ppc/paid). Kept separate from Website / Inbound Call.'
 where code = 'website-unknown';

-- Leads filed under the new campaigns go back to Website / SEO.
update public.lead
   set campaign_id = (select id from public.campaign where code = 'website-seo')
 where campaign_id in (select id from public.campaign where code in ('website-organic-search', 'website-direct', 'website-social', 'website-referral'));

-- Sarah's settings for the new campaigns.
update public.app_setting s
   set value = (s.value::jsonb - coalesce((select array_agg(c.id::text) from public.campaign c where c.code in ('website-organic-search', 'website-direct', 'website-social', 'website-referral')), '{}'::text[]))::text
 where s.key = 'sarah.new_lead_campaigns';

-- The new config columns' campaigns, then the campaigns (consent history cascades).
update public.funnel_intake_config set campaign_organic_id = campaign_unknown_id, campaign_direct_id = campaign_unknown_id,
       campaign_social_id = campaign_unknown_id, campaign_referral_id = campaign_unknown_id where id = 1;
delete from public.campaign where code in ('website-organic-search', 'website-direct', 'website-social', 'website-referral');

drop function if exists public.intake_channel(text);
drop function if exists public.website_channel(boolean, text, text, text, text, text);
drop function if exists public.intake_source_url(text);
drop function if exists public.intake_referrer_host(text);

delete from public.schema_migration where filename = '433a_website_lead_channel_split.sql';
commit;
