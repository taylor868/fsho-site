-- 433a classification cases: READ-ONLY, synthetic inputs through the same CASE as website_channel().
with t(label, paid, fbclid, src, med, referrer, landing) as (values
  ('Landing page, no referrer (the Dec 5 lead)',       false, null, null, null, null, 'https://fsho.co/'),
  ('Google result',                            false, null, null, null, 'https://www.google.com/', 'https://fsho.co/'),
  ('Google result, country site',              false, null, null, null, 'https://www.google.co.uk/', 'https://fsho.co/'),
  ('Google app on Android',                    false, null, null, null, 'android-app://com.google.android.googlequicksearchbox', 'https://fsho.co/'),
  ('Bing result',                              false, null, null, null, 'https://www.bing.com/search', 'https://fsho.co/'),
  ('Yahoo result',                             false, null, null, null, 'https://search.yahoo.com/search', 'https://fsho.co/'),
  ('DuckDuckGo result',                        false, null, null, null, 'https://duckduckgo.com/', 'https://fsho.co/'),
  ('Facebook link (fbclid)',                   false, 'IwAR0abc', null, null, null, 'https://fsho.co/'),
  ('Facebook in-app, no fbclid',               false, null, null, null, 'https://l.facebook.com/', 'https://fsho.co/'),
  ('Instagram',                                false, null, null, null, 'https://l.instagram.com/', 'https://fsho.co/'),
  ('Facebook app on Android',                  false, null, null, null, 'android-app://com.facebook.katana', 'https://fsho.co/'),
  ('Another website (a blog)',                 false, null, null, null, 'https://example-blog.com/best-cash-buyers', 'https://fsho.co/'),
  ('ChatGPT / AI answer link',                 false, null, null, null, 'https://chatgpt.com/', 'https://fsho.co/'),
  ('Google Mail link',                         false, null, null, null, 'https://mail.google.com/', 'https://fsho.co/'),
  ('fsho.co itself (window slid mid-session)', false, null, null, null, 'https://fsho.co/how-it-works/', 'https://fsho.co/how-it-works/'),
  ('utm email campaign',                       false, null, 'newsletter', 'email', null, 'https://fsho.co/'),
  ('utm organic, google',                      false, null, 'google', 'organic', null, 'https://fsho.co/'),
  ('utm social, instagram',                    false, null, 'instagram', 'social', null, 'https://fsho.co/'),
  ('utm source only: google (no medium)',      false, null, 'google', null, null, 'https://fsho.co/'),
  ('utm campaign only, google referrer',       false, null, null, null, 'https://www.google.com/', 'https://fsho.co/'),
  ('Google Ads click (gclid)',                 true,  null, 'google', 'cpc', 'https://www.google.com/', 'https://fsho.co/'),
  ('Paid + fbclid: paid wins',                 true,  'IwAR0abc', null, null, null, 'https://fsho.co/'),
  ('Nothing captured (older lead / self-serve)', false, null, null, null, null, null)
)
select t.label,
       case
      when coalesce(t.paid, false) then 'paid'
      when nullif(btrim(t.fbclid), '') is not null then 'social'
      when lower(nullif(btrim(t.src), '')) is not null or lower(nullif(btrim(t.med), '')) is not null then
        case
          when lower(nullif(btrim(t.med), '')) in ('organic', 'seo') then 'organic_search'
          when lower(nullif(btrim(t.med), '')) in ('social', 'social-media', 'social_media', 'paid_social', 'paid-social', 'cpm') then 'social'
          when lower(nullif(btrim(t.src), '')) ~ '^(facebook|fb|instagram|ig|tiktok|twitter|x|linkedin|youtube|pinterest|reddit|nextdoor|snapchat|threads)$' then 'social'
          when lower(nullif(btrim(t.med), '')) is null and lower(nullif(btrim(t.src), '')) ~ '^(google|bing|yahoo|duckduckgo|ecosia|brave|yandex|baidu|ask|aol|startpage|qwant)$' then 'organic_search'
          else 'referral'
        end
      when nullif(regexp_replace(lower(substring(btrim(coalesce(t.referrer, '')) from '^(?:https?|android-app)://([^/?#:@]+)')), '^www\.', ''), '') is not null then
        case
          when nullif(regexp_replace(lower(substring(btrim(coalesce(t.referrer, '')) from '^(?:https?|android-app)://([^/?#:@]+)')), '^www\.', ''), '') = 'fsho.co' then 'unknown'
          when nullif(regexp_replace(lower(substring(btrim(coalesce(t.referrer, '')) from '^(?:https?|android-app)://([^/?#:@]+)')), '^www\.', ''), '') ~ '^(m\.|amp\.)?google\.[a-z]{2,3}(\.[a-z]{2})?$|^bing\.com$|(^|\.)search\.yahoo\.com$|(^|\.)duckduckgo\.com$|^ecosia\.org$|(^|\.)search\.brave\.com$|^yandex\.(com|ru)$|^baidu\.com$|(^|\.)ask\.com$|(^|\.)search\.aol\.com$|^startpage\.com$|^qwant\.com$|(^|\.)search\.naver\.com$|^com\.google\.android\.googlequicksearchbox$' then 'organic_search'
          when nullif(regexp_replace(lower(substring(btrim(coalesce(t.referrer, '')) from '^(?:https?|android-app)://([^/?#:@]+)')), '^www\.', ''), '') ~ '(^|\.)(facebook\.com|fb\.com|fb\.me|messenger\.com|instagram\.com|t\.co|twitter\.com|x\.com|linkedin\.com|lnkd\.in|youtube\.com|youtu\.be|tiktok\.com|pinterest\.com|pin\.it|reddit\.com|nextdoor\.com|snapchat\.com|threads\.net|whatsapp\.com|wa\.me)$|^com\.(facebook\.[a-z.]+|instagram\.android|twitter\.android|linkedin\.android|zhiliaoapp\.musically|reddit\.frontpage|pinterest|snapchat\.android|whatsapp)$' then 'social'
          else 'referral'
        end
      when nullif(btrim(t.landing), '') is not null then 'direct'
      else 'unknown'
    end as channel
  from t;
