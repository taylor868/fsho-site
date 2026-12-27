#!/usr/bin/env python3
"""FSHO static site generator. Reads content/, writes dist/.
Usage: python build/gen.py            build into dist/
       python build/gen.py --check    validate content only (non-zero exit on errors; WARN lines do not fail)
       python build/gen.py --live     force a build without preview guards when site.json preview is still true

Preview guards (noindex, the PREVIEW banner, robots.txt Disallow: /, and X-Robots-Tag)
follow content/site.json "preview". Netlify production runs `python3 build/gen.py` with
no --live flag, so a public build requires "preview": false in that file.

Drafts: a page or market with `draft: true` is built in preview builds and skipped in
live/prod builds. Preview builds are a normal gen.py run while site.json preview is true,
plus Netlify deploy-preview, branch-deploy, and netlify dev (CONTEXT). Live/prod builds are
`gen.py --live`, Netlify production (CONTEXT=production), and any run with preview false
(except those Netlify preview contexts, which still include drafts). Omit `draft` when
published. Never write `draft: false`. The home page (empty slug) cannot be draft.
"""
import os, re, sys, json, glob, shutil, html, subprocess, urllib.parse

def _scalar(v):
    v = v.strip()
    if v in ('true', 'false'): return v == 'true'
    if v in ('', '~', 'null'): return None if v else ''
    if v == '[]': return []
    if len(v) >= 2 and v[0] == v[-1] == '"': return json.loads(v)
    if len(v) >= 2 and v[0] == v[-1] == "'": return v[1:-1].replace("''", "'")
    if re.fullmatch(r'-?\d+', v): return int(v)
    return v

def parse_frontmatter(text):
    """Dependency-free parser for the YAML subset used in content/pages:
    `key: scalar` lines and a list of flat mappings (`faq:` then `  - q: ..` / `    a: ..`)."""
    out, key, item = {}, None, None
    for n, line in enumerate(text.split('\n'), 1):
        if not line.strip() or line.lstrip().startswith('#'): continue
        m = re.match(r'^([A-Za-z_][\w-]*):(?:\s+(.*))?$', line)
        if m and not line[0].isspace():
            val = (m.group(2) or '').split(' #')[0] if not (m.group(2) or '').lstrip().startswith(('"', "'")) else m.group(2)
            key = m.group(1)
            out[key] = [] if val.strip() == '' else _scalar(val); item = None; continue
        m = re.match(r'^\s+-\s+([A-Za-z_]\w*):\s*(.*)$', line)
        if m and key and isinstance(out.get(key), list):
            item = {m.group(1): _scalar(m.group(2))}; out[key].append(item); continue
        m = re.match(r'^\s+([A-Za-z_]\w*):\s*(.*)$', line)
        if m and item is not None:
            item[m.group(1)] = _scalar(m.group(2)); continue
        raise ValueError(f'frontmatter line {n} not understood: {line.strip()[:60]}')
    return out

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = os.path.join(ROOT, 'content'); OUT = os.path.join(ROOT, 'dist'); B = os.path.join(ROOT, 'build')
TEMPLATES = {'home', 'market', 'situation', 'basic'}
MAX_IMG = 200 * 1024
PREVIEW_CTX = {'deploy-preview', 'branch-deploy', 'dev'}  # Netlify CONTEXT values that are draft deploys
IMG_SRC = re.compile(r'<img\b[^>]*?\bsrc\s*=\s*(["\'])([^"\']+)\1', re.I)
FORM1_NAMES = {'address': 1, 'first': 2, 'phone': 2, 'email': 2}  # names the hero form and step-2 handoff require
# Stay out of sitemap.xml even if noindex or sitemap frontmatter changes.
# Absolute URLs use site.json "domain" (the canonical origin). Never a deploy or preview hostname.
SITEMAP_SKIP = {'test-intake', 'step-2', 'thank-you', 'next-steps', 'wholesalers'}
# Pages that must never load seller conversion or tracking scripts.
NO_TRACK = {'test-intake', 'wholesalers'}
WHOLESALER_LINK = 'Wholesalers — Click Here to Assign a Contract'
# Paid ad landing pages. Not in the header nav. Slim header (logo, phone, jump to the
# form) and a short footer (address, phone, privacy links, and one How It Works link).
PAID_LANDINGS = {
    'companies-that-buy-houses',
    'sell-your-house-as-is',
    'sell-your-house-fast',
    'sell-your-house-for-cash',
    'sell-your-house-without-a-realtor',
    'selling-a-house-in-divorce',
    'selling-a-house-in-pre-foreclosure',
    'selling-a-house-in-probate',
    'selling-a-house-with-tenants',
    'selling-an-inherited-house',
}
# Self-hosted video for the post-submit /next-steps/ page: content/video/ -> dist/video/.
VIDEO_EXT = {'.mp4', '.webm', '.vtt'}
MAX_VIDEO = 6 * 1024 * 1024

def esc(s):
    return str(s).replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;').replace('>', '&gt;')

def link_preview(s):
    """Unfurl tags use the word and, so a pasted link never shows the characters &amp;."""
    return re.sub(r'\s{2,}', ' ', re.sub(r'\s*&\s*', ' and ', str(s or ''))).strip()

def pos_int(v):
    return type(v) is int and v > 0

_JS_WORD = re.compile(r'[A-Za-z0-9_$]')
_JS_REGEX_PREV = set('(,=:[!&|?{};+-*%<>~^')
_JS_REGEX_KW = ('return', 'typeof', 'case', 'in', 'of', 'delete', 'void', 'throw', 'new', 'else', 'do')

def js_squeeze(src):
    """Whitespace-only JS squeeze for inlined scripts: drops comments and the spaces between tokens,
    keeps every string, regex literal, and newline (so ASI never changes). Same tokens, same program."""
    out, i, n = [], 0, len(src)
    last = ''  # last significant token, for regex-vs-divide
    def need_space(a, b):
        return bool(a) and bool(b) and _JS_WORD.match(a[-1]) and _JS_WORD.match(b[0]) or (a[-1:] in '+-' and b[:1] == a[-1:])
    def emit(tok):
        nonlocal last
        if out and out[-1] == ' ':
            out.pop()
            if out and need_space(out[-1], tok): out.append(' ')
        out.append(tok)
        if tok != '\n': last = tok
    while i < n:
        c = src[i]
        if c in ' \t\r':
            if out and out[-1] not in (' ', '\n'): out.append(' ')
            i += 1; continue
        if c == '\n':
            if out and out[-1] == ' ': out.pop()
            if out and out[-1] != '\n': out.append('\n')
            i += 1; continue
        if src.startswith('//', i):
            j = src.find('\n', i); i = n if j < 0 else j; continue
        if src.startswith('/*', i):
            j = src.find('*/', i + 2)
            if j < 0: raise ValueError('unterminated comment')
            i = j + 2
            if out and out[-1] not in (' ', '\n'): out.append(' ')
            continue
        if c in '"\'`':
            j = i + 1
            while j < n and src[j] != c:
                if src[j] == '\\': j += 1
                elif c != '`' and src[j] == '\n': raise ValueError('newline in string')
                j += 1
            emit(src[i:j + 1]); i = j + 1; continue
        if c == '/' and (not last or last[-1] in _JS_REGEX_PREV or last in _JS_REGEX_KW):
            j, cls = i + 1, False
            while j < n:
                d = src[j]
                if d == '\\': j += 2; continue
                if d == '\n': raise ValueError('newline in regex')
                if d == '[': cls = True
                elif d == ']': cls = False
                elif d == '/' and not cls: break
                j += 1
            j += 1
            while j < n and _JS_WORD.match(src[j]): j += 1
            emit(src[i:j]); i = j; continue
        if _JS_WORD.match(c):
            j = i
            while j < n and (_JS_WORD.match(src[j]) or (src[j] == '.' and src[i].isdigit())): j += 1
            emit(src[i:j]); i = j; continue
        emit(c); i += 1
    return ''.join(out).strip() + '\n'

def deploy_context(live):
    """Baked into the test page. Production cannot be overridden by a query string."""
    if live or os.environ.get('CONTEXT') == 'production':
        return 'production'
    ctx = os.environ.get('CONTEXT', '')
    if ctx in ('deploy-preview', 'branch-deploy', 'dev'):
        return ctx
    if not ctx:
        return 'local'
    return 'denied'

def show_drafts(site, live):
    """True when this build should include draft:true pages and markets."""
    if live:
        return False
    ctx = os.environ.get('CONTEXT', '')
    if ctx == 'production':
        return False
    if ctx in PREVIEW_CTX:
        return True
    return bool(site.get('preview', True))

def local_image_name(url, domain):
    if not isinstance(url, str): return None
    u = url.strip()
    if not u: return None
    if domain and u.startswith(domain): u = u[len(domain):]
    if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*://', u) or u.startswith('//'): return None
    u = u.split('#', 1)[0].split('?', 1)[0]
    name = os.path.basename(u)
    if not name or '.' not in name: return None
    if not name.lower().endswith(('.webp', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.avif')): return None
    return name

def walk_text(obj, out):
    if isinstance(obj, str): out.append(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.startswith('_'): continue
            walk_text(v, out)
    elif isinstance(obj, list):
        for v in obj: walk_text(v, out)

# Dashed [F]/[C] notes and blank strings are not answers. A question that has nothing else is left off /faq/.
_PLACEHOLDER_ANSWER = re.compile(r'placeholder,\s*waiting|\[(?:F/C|F|C)\]|not confirmed:', re.I)

def is_placeholder_answer(text):
    raw = html.unescape(re.sub(r'<[^>]+>', ' ', text or ''))
    raw = re.sub(r'\s+', ' ', raw).strip()
    if not raw:
        return True
    return bool(_PLACEHOLDER_ANSWER.search(raw))

def answer_markup(text):
    text = (text or '').strip()
    if not text:
        return ''
    if text.startswith('<'):
        return text
    return '<p>' + html.escape(text, quote=False) + '</p>'

def faq_item_html(item, answers):
    """Confirmed copy, plus one faq_answers string when that string is a real answer."""
    parts = []
    base = item.get('a') or ''
    if not is_placeholder_answer(base):
        parts.append(answer_markup(base))
    aid = item.get('answer_id') or ''
    extra = answers.get(aid, '') if aid else ''
    if isinstance(extra, str) and not is_placeholder_answer(extra):
        parts.append(answer_markup(extra))
    return ''.join(parts)

def render_faq_page(site):
    """Grouped /faq/ body. Unanswered slots in faq_answers are omitted, not rendered as notes."""
    page = site.get('faq_page') or {}
    answers = site.get('faq_answers') or {}
    visible = []
    for group in page.get('groups') or []:
        items = []
        for item in group.get('items') or []:
            body = faq_item_html(item, answers)
            if item.get('q') and body:
                items.append((item['q'], body))
        if items:
            visible.append((group, items))
    blocks = []
    if page.get('reviewed'):
        blocks.append(f'<p class="fine reviewed">{page["reviewed"]}</p>')
    blocks.append('<nav class="faq-toc" aria-label="FAQ sections">' + ''.join(
        f'<a href="#{g["id"]}">{g["title"]}</a>' for g, _items in visible) + '</nav>')
    for group, items in visible:
        details = ''.join(f'<details><summary>{q}</summary>{a}</details>' for q, a in items)
        blocks.append(f'<h2 id="{group["id"]}">{group["title"]}</h2><div class="faq">{details}</div>')
    return ''.join(blocks)

def faq_details(body):
    items = []
    for q, inner in re.findall(r'<details><summary>(.*?)</summary>(.*?)</details>', body or '', re.S):
        qtext = html.unescape(re.sub(r'<[^>]+>', '', q)).strip()
        atext = html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', inner)))
        atext = re.sub(r'\s+([.,;:])', r'\1', atext).strip()
        if qtext and atext and not is_placeholder_answer(atext):
            items.append({'q': qtext, 'a': atext})
    return items

def faq_ld_items(rendered, own, source_body, slug):
    """FAQPage JSON-LD for /faq/ from the details that shipped, and for a page with its own faq.
    The shared FAQ is not repeated on the homepage, how-it-works, stop-foreclosure, or state pages.
    Ad landing pages keep the faq in their frontmatter, so they still get the schema."""
    if slug == 'faq':
        return faq_details(rendered)
    items = [f for f in (own or []) if isinstance(f, dict) and f.get('q') and f.get('a') and not is_placeholder_answer(f.get('a'))]
    if not items:
        return []
    renders = re.findall(r'\{\{faq(?::(\d+))?\}\}', source_body or '')
    if renders and all(n for n in renders):
        items = items[:max(int(n) for n in renders)]
    return items

CLEVER_URL = 'https://listwithclever.com/cash-home-buyers/michigan/'
CLEVER_US_CLAIM = re.compile(r'#\s?1[^<>]{0,60}(?:in the (?:US|U\.S\.|USA|United States)|nationwide|in America|national(?:ly)?\b)', re.I)

def check_clever(site, E):
    """Clever Michigan ranking (Dec 2026). Facts live in site.json "clever"; every page text is built from them.
    Michigan-only and always dated: the numbers must be real, the link must be Clever's canonical page."""
    c = site.get('clever')
    if c is None: return
    if not isinstance(c, dict):
        E.append('content/site.json: clever must be an object'); return
    if c.get('url') != CLEVER_URL:
        E.append('content/site.json: clever.url must be ' + CLEVER_URL)
    for k in ('rank', 'total', 'reviews'):
        if not isinstance(c.get(k), int) or isinstance(c.get(k), bool) or c.get(k) < 1:
            E.append(f'content/site.json: clever.{k} must be a whole number')
    for k in ('score', 'month', 'short_date', 'list_name', 'verified'):
        if not isinstance(c.get(k), str) or not c.get(k).strip():
            E.append(f'content/site.json: clever.{k} must be a non-empty string')
    if not isinstance(c.get('show'), bool):
        E.append('content/site.json: clever.show must be true or false')
    for i, b in enumerate(c.get('badges') or []):
        if not isinstance(b, dict) or not all(isinstance(b.get(k), str) and b.get(k).strip() for k in ('market', 'file', 'url', 'caption')):
            E.append(f'content/site.json: clever.badges[{i}] needs market, file, url, caption'); continue
        if not b['url'].startswith(CLEVER_URL):
            E.append(f'content/site.json: clever.badges[{i}].url must be a Clever Michigan market URL starting with ' + CLEVER_URL)
        if not os.path.isfile(os.path.join(C, 'media', b['file'])):
            E.append(f'content/site.json: clever.badges[{i}].file {b["file"]} is not in content/media/')

def check_faq_content(site, E):
    answers = site.get('faq_answers')
    page = site.get('faq_page')
    if not isinstance(answers, dict):
        E.append('content/site.json: faq_answers must be an object of answer strings')
        answers = {}
    else:
        for key, val in answers.items():
            if not re.fullmatch(r'faq_[a-z0-9_]+', str(key)) or not isinstance(val, str):
                E.append(f'content/site.json: faq_answers.{key} must be a faq_* string')
    if not isinstance(page, dict) or not isinstance(page.get('groups'), list) or not page.get('groups'):
        E.append('content/site.json: faq_page.groups must be a non-empty list')
        return
    seen = set()
    for group in page['groups']:
        gid = group.get('id') if isinstance(group, dict) else ''
        if not isinstance(group, dict) or not gid or not group.get('title') or not isinstance(group.get('items'), list):
            E.append('content/site.json: each faq_page group needs id, title, and items')
            continue
        for item in group['items']:
            if not isinstance(item, dict) or not item.get('q'):
                E.append(f'content/site.json: faq_page {gid} item needs q')
                continue
            aid = item.get('answer_id') or ''
            if aid:
                if aid in seen:
                    E.append(f'content/site.json: duplicate faq answer id {aid}')
                seen.add(aid)
                if aid not in answers:
                    E.append(f'content/site.json: {aid} is missing from faq_answers')
            elif is_placeholder_answer(item.get('a') or ''):
                E.append(f'content/site.json: faq question has no publishable answer and no answer_id ({item.get("q")})')
    for key in answers:
        if key not in seen:
            E.append(f'content/site.json: faq_answers.{key} is not used by a question')

ENTITY_FIELDS = ('same_as', 'area_served', 'address', 'founder', 'founding_date')
ADDRESS_KEYS = ('streetAddress', 'addressLocality', 'addressRegion', 'postalCode', 'addressCountry')

ENTITY_ID_SUFFIX = '/#business'

def entity_cfg(S):
    """Optional entity facts from site.json "entity". Empty by default; anything empty is left out of the schema."""
    e = S.get('entity') or {}
    same = [u for u in (e.get('same_as') or []) if isinstance(u, str) and u.strip()]
    area = [a for a in (e.get('area_served') or []) if isinstance(a, str) and a.strip()]
    addr = e.get('address') or {}
    addr = {k: addr[k].strip() for k in ADDRESS_KEYS if isinstance(addr.get(k), str) and addr[k].strip()} if isinstance(addr, dict) else {}
    return same, area, addr

def check_entity(site, E):
    e = site.get('entity')
    if e is None: return
    if not isinstance(e, dict): E.append('content/site.json: entity must be an object'); return
    for k in e:
        if k != "_note" and k not in ENTITY_FIELDS: E.append(f'content/site.json: entity.{k} is not a known field ({", ".join(ENTITY_FIELDS)})')
    for k in ('founder', 'founding_date'):
        if k in e and not isinstance(e[k], str): E.append(f'content/site.json: entity.{k} must be a string')
    for k in ('same_as', 'area_served'):
        v = e.get(k, [])
        if not isinstance(v, list) or any(not isinstance(x, str) for x in v): E.append(f'content/site.json: entity.{k} must be a list of strings')
    for u in e.get('same_as') or []:
        if isinstance(u, str) and u.strip() and not u.startswith('https://'): E.append(f'content/site.json: entity.same_as needs absolute https URLs: {u}')
    a = e.get('address', {})
    if not isinstance(a, dict): E.append('content/site.json: entity.address must be an object'); return
    a = {k: v for k, v in a.items() if isinstance(v, str) and v.strip()}
    for k in a:
        if k not in ADDRESS_KEYS: E.append(f'content/site.json: entity.address.{k} is not a known field')
    if a and not all(k in a for k in ('addressLocality', 'addressRegion')): E.append('content/site.json: entity.address needs at least addressLocality and addressRegion when used')

def git_lastmod(rel):
    """Date (YYYY-MM-DD) of the last commit that touched this file. None when git has no answer, so no lastmod is invented."""
    try:
        out = subprocess.run(['git', 'log', '-1', '--format=%cs', '--', rel], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        return None
    return out if re.fullmatch(r'\d{4}-\d{2}-\d{2}', out) else None

def address_line(S):
    """One-line visible address from site.json entity.address, or '' when none is set."""
    a = entity_cfg(S)[2]
    if not a.get('addressLocality') or not a.get('addressRegion'): return ''
    first = ' '.join(x for x in (a.get('streetAddress'),) if x)
    tail = ' '.join(x for x in (a['addressRegion'], a.get('postalCode')) if x)
    return html.escape(', '.join(x for x in (first, a['addressLocality'], tail) if x))

def short_title(title):
    return html.unescape(re.split(r'\s+\|\s+', str(title))[0]).strip()

def ld_script(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    return '<script type="application/ld+json">' + raw + '</script>'

# Official WhatConverts standard snippet (Tracking > Tracking Code), profile 176490.
# The inline script is copied as WhatConverts ships it so the landing URL and referrer
# are snapshotted while the HTML parses. defer on the profile file keeps 176490.js off
# the first-paint path; it still runs after that snapshot.
WC_PROFILE = '176490'
WC_HOST = '//s.ksrndkehqnwntyxlhgto.com'
WC_INIT_JS = (
    'var $wc_load=function(a){return JSON.parse(JSON.stringify(a))},'
    '$wc_leads=$wc_leads||{doc:{url:$wc_load(document.URL),ref:$wc_load(document.referrer),'
    'search:$wc_load(location.search),hash:$wc_load(location.hash)}};'
)

def check_whatconverts(site, E):
    wc = site.get('whatconverts')
    src = 'content/site.json'
    if not isinstance(wc, dict):
        E.append(f'{src}: missing "whatconverts" object')
        return
    if not isinstance(wc.get('enabled'), bool):
        E.append(f'{src}: whatconverts.enabled must be true or false')
    if wc.get('profile_id') != WC_PROFILE:
        E.append(f'{src}: whatconverts.profile_id must be {WC_PROFILE}')
    if wc.get('script_host') != WC_HOST:
        E.append(f'{src}: whatconverts.script_host must be {WC_HOST}')
    fs = wc.get('form_set_id', '')
    if not isinstance(fs, str) or (fs and not re.fullmatch(r'[0-9]{1,12}', fs)):
        E.append(f'{src}: whatconverts.form_set_id must be a string of digits or ""')

def wc_form_set(site):
    """Form set id for $wc_leads.track.form, only when the profile snippet is on."""
    if not whatconverts_snippet(site):
        return ''
    fs = site['whatconverts'].get('form_set_id', '')
    return fs if isinstance(fs, str) and re.fullmatch(r'[0-9]{1,12}', fs) else ''

def whatconverts_snippet(site):
    """Empty unless the official profile is explicitly enabled. Never emits another host or id."""
    wc = site.get('whatconverts')
    if not isinstance(wc, dict) or wc.get('enabled') is not True:
        return ''
    if wc.get('profile_id') != WC_PROFILE or wc.get('script_host') != WC_HOST:
        return ''
    return '<script>' + WC_INIT_JS + '</script><script src="' + WC_HOST + '/' + WC_PROFILE + '.js" defer></script>'

# Approved pixels. IDs are locked. tracking stays false so the footer demo does not
# load a second gtm.js or stat.js. cccontrack.js is not in the head: it records a
# conversion when it loads. pixels.js injects it after a reserved public completion.
GTM_ID = 'GTM-TM6JSDLB'
ADS_CALL_SEND_TO = 'AW-16781895992/YrLzCKa9g4sdELjSncI-'
# Google Ads remarketing tag (Andrew Collier, Dec 4 and Dec 11, 2026). GTM-TM6JSDLB only carries the call-conversion
# tag, and GTM is not edited from here, so the page loads gtag.js for the Ads account itself. It MUST share GTM's
# dataLayer: a standalone gtag.js on its own layer (&l=) registers AW-16781895992 first and the GTM call-conversion
# tag then sends nothing (tested Dec 14: 4 conversion requests per tap with the shared layer, 0 with a separate one).
# The loader pushes only the two setup commands, once, and never an event. window.gtag is never defined, so
# pixels.js click-to-call stays GTM-only.
ADS_REMARKETING_ID = 'AW-16781895992'
META_PIXEL_ID = '959620977142967'
OPENAI_PIXEL_ID = 'AMsRexCaeaxScDiV9SGJcP'
OPENAI_SRC = 'https://bzrcdn.openai.com/sdk/oaiq.min.js'
CC_MONITOR = 'https://www.clickcease.com/monitor/stat.js'
# Facebook fbevents.js and ClickCease stat.js wait this long after window load.
# The fbq stub and PageView stay in the head and queue. WhatConverts and GTM are not delayed here.
PIXEL_DELAY_MS = 4000
CC_CONVERSION = 'https://www.clickcease.com/monitor/cccontrack.js'
CC_STATS_IMG = 'https://monitor.clickcease.com/stats/stats.aspx'

def check_pixels(site, E):
    src = 'content/site.json'
    px = site.get('pixels')
    if not isinstance(px, dict):
        E.append(f'{src}: missing "pixels" object')
        return
    if not isinstance(px.get('enabled'), bool):
        E.append(f'{src}: pixels.enabled must be true or false')
    if site.get('gtm_id') != GTM_ID:
        E.append(f'{src}: gtm_id must be {GTM_ID}')
    if px.get('gtm_id') != GTM_ID:
        E.append(f'{src}: pixels.gtm_id must be {GTM_ID}')
    if px.get('ads_call_send_to') != ADS_CALL_SEND_TO:
        E.append(f'{src}: pixels.ads_call_send_to must be {ADS_CALL_SEND_TO}')
    if px.get('ads_remarketing_id') != ADS_REMARKETING_ID:
        E.append(f'{src}: pixels.ads_remarketing_id must be {ADS_REMARKETING_ID}')
    if not isinstance(px.get('ads_remarketing'), bool):
        E.append(f'{src}: pixels.ads_remarketing must be true or false')
    if px.get('meta_pixel_id') != META_PIXEL_ID:
        E.append(f'{src}: pixels.meta_pixel_id must be {META_PIXEL_ID}')
    if px.get('openai_pixel_id') != OPENAI_PIXEL_ID:
        E.append(f'{src}: pixels.openai_pixel_id must be {OPENAI_PIXEL_ID}')

def pixels_on(site):
    px = site.get('pixels')
    if not isinstance(px, dict) or px.get('enabled') is not True:
        return False
    if site.get('gtm_id') != GTM_ID or px.get('gtm_id') != GTM_ID:
        return False
    if px.get('ads_call_send_to') != ADS_CALL_SEND_TO:
        return False
    if px.get('meta_pixel_id') != META_PIXEL_ID or px.get('openai_pixel_id') != OPENAI_PIXEL_ID:
        return False
    return True

def clickcease_visitor():
    # stat.js itself waits. The noscript image is for browsers with JS off.
    return (
        '<script>var script=document.createElement("script");'
        'script.async=true;script.type="text/javascript";'
        'var target="' + CC_MONITOR + '";'
        'window.__fshoDelay(function(){script.src=target;document.head.appendChild(script)});'
        '</script>'
        '<noscript><a href="https://www.clickcease.com" rel="nofollow">'
        '<img src="' + CC_STATS_IMG + '" alt="ClickCease"></a></noscript>'
    )

def meta_pixel(pid):
    # The stub and PageView run while the HTML parses, so a later Lead stays queued.
    # fbevents.js itself waits until __fshoDelay fires.
    return (
        "<script>!function(f,b,e,v,n,t,s)"
        "{if(f.fbq)return;n=f.fbq=function(){n.callMethod?"
        "n.callMethod.apply(n,arguments):n.queue.push(arguments)};"
        "if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version='2.0';"
        "n.queue=[];t=b.createElement(e);t.async=!0;"
        "window.__fshoDelay(function(){t.src=v;s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)})"
        "}(window,document,'script',"
        "'https://connect.facebook.net/en_US/fbevents.js');"
        "fbq('init', '" + pid + "');"
        "fbq('track', 'PageView');"
        "</script>"
        '<noscript><img height="1" width="1" style="display:none" alt="" '
        'src="https://www.facebook.com/tr?id=' + pid + '&amp;ev=PageView&amp;noscript=1"></noscript>'
    )

def openai_pixel(pid, late=False):
    inject = 'var f=d.getElementsByTagName(s)[0];f.parentNode.insertBefore(js,f);'
    if late: inject = 'w.__fshoLate(function(){' + inject + '});'
    return (
        '<script>(function(w,d,s,u){'
        'if(w.oaiq)return;'
        'var q=function(){q.q.push(arguments)};'
        'q.q=[];w.oaiq=q;'
        'var js=d.createElement(s);js.async=true;js.src=u;'
        + inject +
        '})(window,document,"script","' + OPENAI_SRC + '");'
        'oaiq("init", { pixelId: "' + pid + '" });'
        '</script>'
    )

DELAY_SCHED = (
    '<script>(function(w,d){var q=[],on=0;w.__fshoDelay=function(f){on?f():q.push(f)};'
    'function run(){if(on)return;on=1;while(q.length)try{q.shift()()}catch(e){}}'
    'function arm(){setTimeout(run,' + str(PIXEL_DELAY_MS) + ')}'
    'if(d.readyState==="complete")arm();else w.addEventListener("load",arm,{once:true})'
    '})(window,document)</script>'
)

LATE_SCHED = (
    '<script>(function(w,d){var q=[],on=0;w.__fshoLate=function(f){on?f():q.push(f)};'
    'function run(){if(on)return;on=1;while(q.length)try{q.shift()()}catch(e){}}'
    'function idle(){w.requestIdleCallback?w.requestIdleCallback(run,{timeout:2000}):setTimeout(run,1500)}'
    'd.readyState==="complete"?idle():w.addEventListener("load",idle,{once:true});'
    'w.addEventListener("pointerdown",run,{once:true,passive:true});'
    'w.addEventListener("keydown",run,{once:true,passive:true})})(window,document)</script>'
)

def approved_head(site, late=False):
    """ClickCease visitor, Meta PageView, and OpenAI init. No conversion on parse.
    stat.js and fbevents.js load PIXEL_DELAY_MS after window load. The fbq stub and PageView
    stay in the head so a Lead that happens first is queued. No preconnect: that would open
    the connection during first paint. late=True (late_third_party) still delays only the
    OpenAI file, after window load (idle, 2 s cap) or at the first tap or keypress.
    The GTM loader and WhatConverts are not touched by this."""
    if not pixels_on(site):
        return ''
    px = site['pixels']
    return (
        DELAY_SCHED
        + clickcease_visitor()
        + meta_pixel(px['meta_pixel_id'])
        + (LATE_SCHED if late else '')
        + openai_pixel(px['openai_pixel_id'], late)
    )

def gtm_noscript(site):
    if not pixels_on(site):
        return ''
    return (
        '<noscript><iframe src="https://www.googletagmanager.com/ns.html?id='
        + site['gtm_id']
        + '" height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
    )

def gtm_loader(site):
    """GTM container on page load, deferred to idle. The dataLayer exists first so early
    pushes queue. requestIdleCallback (2 s timeout) after window load, else setTimeout 1.5 s.
    A pointerdown or keydown before then loads it at once. window.__fshoGtm is shared with
    two-stage.js armGtm, so the page requests gtm.js once."""
    if not pixels_on(site):
        return ''
    gid = str(site.get('gtm_id') or '')
    if not re.fullmatch(r'GTM-[A-Z0-9]+', gid):
        return ''
    return (
        '<script>window.dataLayer=window.dataLayer||[];(function(w,d,id){'
        'if(!id)return;'
        'function go(){if(w.__fshoGtm)return;w.__fshoGtm=1;'
        'w.dataLayer.push({"gtm.start":Date.now(),event:"gtm.js"});'
        'var s=d.createElement("script");s.async=true;'
        's.src="https://www.googletagmanager.com/gtm.js?id="+encodeURIComponent(id);d.head.appendChild(s)}'
        'function idle(){if(w.requestIdleCallback)w.requestIdleCallback(go,{timeout:2000});else setTimeout(go,1500)}'
        'if(d.readyState==="complete")idle();else w.addEventListener("load",idle,{once:true});'
        'w.addEventListener("pointerdown",go,{once:true,passive:true});'
        'w.addEventListener("keydown",go,{once:true,passive:true})'
        '})(window,document,' + json.dumps(gid) + ')</script>'
    )

def ads_remarketing_loader(site):
    """Google Ads remarketing tag (gtag.js config for AW-16781895992) on every public page.
    Same timing as the GTM loader: after window load on idle (2 s timeout, else 1.5 s), or at the first
    pointerdown or keydown, whichever comes first, once per page (window.__fshoAds). It shares GTM's dataLayer
    on purpose (a separate layer silently stops the GTM call-conversion tag) and pushes only 'js' and
    'config', never an event, so nothing is double counted. gtag() is a local function: window.gtag stays
    undefined, so pixels.js does not send its direct click-to-call conversion next to the GTM call tag.
    pixels.ads_remarketing false turns it off, for example after the same tag is added inside GTM."""
    if not pixels_on(site):
        return ''
    px = site['pixels']
    if px.get('ads_remarketing') is not True or px.get('ads_remarketing_id') != ADS_REMARKETING_ID:
        return ''
    return (
        '<script>(function(w,d,id){'
        'function go(){if(w.__fshoAds)return;w.__fshoAds=1;'
        'var L=w.dataLayer=w.dataLayer||[];function g(){L.push(arguments)}'
        'g("js",new Date());g("config",id);'
        'var s=d.createElement("script");s.async=true;'
        's.src="https://www.googletagmanager.com/gtag/js?id="+encodeURIComponent(id);d.head.appendChild(s)}'
        'function idle(){if(w.requestIdleCallback)w.requestIdleCallback(go,{timeout:2000});else setTimeout(go,1500)}'
        'if(d.readyState==="complete")idle();else w.addEventListener("load",idle,{once:true});'
        'w.addEventListener("pointerdown",go,{once:true,passive:true});'
        'w.addEventListener("keydown",go,{once:true,passive:true})'
        '})(window,document,' + json.dumps(ADS_REMARKETING_ID) + ')</script>'
    )

def pixels_script(site, call_conversion=True):
    if not pixels_on(site):
        return ''
    px = site['pixels']
    c = {
        'adsCallSendTo': px['ads_call_send_to'],
        'clickceaseConversion': CC_CONVERSION,
    }
    # Post-submit /next-steps/ (SL-44): the visitor is already a lead, so a tel: tap there is not
    # a new Google Ads call conversion. pixels.js then skips both the click_to_call push (GTM call tag)
    # and its direct gtag call conversion. Every other page is unchanged.
    if not call_conversion:
        c['callConversion'] = False
    cfg = json.dumps(c, separators=(',', ':'), ensure_ascii=True)
    src = open(os.path.join(B, 'pixels.js'), encoding='utf-8').read().strip().replace('</', '<\\/')
    return '<script>window.FSHO_PIXELS=' + cfg + ';\n' + src + '</script>'

def decorate_imgs(html_text, idx):
    """Add width/height (and alt, when the tag has none) for images listed in media.json."""
    def repl(m):
        tag = m.group(0)
        sm = IMG_SRC.search(tag)
        if not sm or not idx: return tag
        info = idx.get(os.path.basename(sm.group(2).split('?', 1)[0].split('#', 1)[0]))
        if not info: return tag
        extra = ''
        if not re.search(r'\bwidth\s*=', tag) and pos_int(info.get('width')): extra += f' width="{info["width"]}"'
        if not re.search(r'\bheight\s*=', tag) and pos_int(info.get('height')): extra += f' height="{info["height"]}"'
        if not re.search(r'\balt\s*=', tag) and isinstance(info.get('alt'), str) and info['alt'].strip():
            extra += f' alt="{esc(info["alt"])}"'
        return tag[:-1] + extra + '>' if extra else tag
    return re.sub(r'<img\b[^>]*>', repl, html_text, flags=re.I)

def webp_size(path):
    """Canvas size of a WebP file, or None when the header is not one we can read."""
    try:
        data = open(path, 'rb').read(64)
    except OSError:
        return None
    if len(data) < 30 or data[0:4] != b'RIFF' or data[8:12] != b'WEBP':
        return None
    if data[12:16] == b'VP8X' and len(data) >= 30:
        return 1 + int.from_bytes(data[24:27], 'little'), 1 + int.from_bytes(data[27:30], 'little')
    if data[12:16] == b'VP8L' and len(data) >= 25 and data[20] == 0x2f:
        bits = int.from_bytes(data[21:25], 'little')
        return (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
    if data[12:16] == b'VP8 ':
        i = data.find(b'\x9d\x01\x2a')
        if i >= 0 and i + 7 <= len(data):
            w = int.from_bytes(data[i + 3:i + 5], 'little') & 0x3fff
            h = int.from_bytes(data[i + 5:i + 7], 'little') & 0x3fff
            if w and h:
                return w, h
    return None

def load_media(errs):
    fp = os.path.join(C, 'media', 'media.json')
    if not os.path.exists(fp):
        errs.append('content/media/media.json: missing'); return None
    try: data = json.load(open(fp, encoding='utf-8'))
    except Exception as e:
        errs.append(f'content/media/media.json: {e}'); return None
    if not isinstance(data, list):
        errs.append('content/media/media.json: must be an array of {file, alt, width, height}'); return None
    return data

def load_page(fp):
    raw = open(fp, encoding='utf-8').read()
    m = re.match(r'^---\n(.*?)\n---\n?(.*)$', raw, re.S)
    if not m: raise ValueError('missing YAML frontmatter')
    fm = parse_frontmatter(m.group(1))
    fm.setdefault('slug', os.path.splitext(os.path.basename(fp))[0])
    if isinstance(fm.get('slug'), int): fm['slug'] = str(fm['slug'])
    if fm['slug'] == 'home': fm['slug'] = ''
    fm['body'] = m.group(2)
    return fm

def load_all():
    site = json.load(open(os.path.join(C, 'site.json'), encoding='utf-8'))
    pages, errs = [], []
    for fp in sorted(glob.glob(os.path.join(C, 'pages', '*.md'))):
        try: p = load_page(fp); p['_src'] = os.path.relpath(fp, ROOT); pages.append(p)
        except Exception as e: errs.append(f'{os.path.relpath(fp, ROOT)}: {e}')
    markets = []
    for fp in sorted(glob.glob(os.path.join(C, 'markets', '*.json'))):
        try: m = json.load(open(fp, encoding='utf-8')); m['_src'] = os.path.relpath(fp, ROOT); markets.append(m)
        except Exception as e: errs.append(f'{os.path.relpath(fp, ROOT)}: {e}')
    cities = []
    for fp in sorted(glob.glob(os.path.join(C, 'cities', '*.md'))):
        try: c = load_page(fp); c['_src'] = os.path.relpath(fp, ROOT); cities.append(c)
        except Exception as e: errs.append(f'{os.path.relpath(fp, ROOT)}: {e}')
    site['_cities'] = cities
    redirects = json.load(open(os.path.join(C, 'redirects.json'), encoding='utf-8'))
    site['_qualifier'] = load_qualifier(errs)
    site['_media'] = load_media(errs)
    site['_videos'] = load_videos(errs)
    return site, pages, markets, redirects, errs

QF = os.path.join(C, 'forms', 'qualifier.json')
MAX_QJS = 3584  # bytes: qualifier.js budget (about 3 KB)
PROTECTED = r'\b(race|racial|color|religio\w*|church|national origin|nationality|ethnic\w*|immigra\w*|citizen\w*|sex|gender|pregnan\w*|disab\w*|handicap\w*|wheelchair|familial|children|kids|married|marital|age|elderly|senior)\b'

def load_qualifier(errs):
    if not os.path.exists(QF): return None
    try: return json.load(open(QF, encoding='utf-8'))
    except Exception as e: errs.append(f'content/forms/qualifier.json: {e}'); return None

def check_qualifier(q):
    E, src = [], 'content/forms/qualifier.json'
    if q is None: return E
    L = list('EMOTA')
    Q = {x.get('id'): x for x in q.get('questions', [])}
    if len(Q) != len(q.get('questions', [])): E.append(f'{src}: duplicate or missing question id')
    ends, cats, res = q.get('endings', {}), q.get('categories', {}), q.get('result', {})
    if q.get('start') not in Q: E.append(f'{src}: start "{q.get("start")}" is not a question')
    for l in L:
        if l not in cats: E.append(f'{src}: categories is missing EMOTA letter {l}')
        if not any(x.get('category') == l for x in Q.values()): E.append(f'{src}: no question asks about {l} ({cats.get(l, "?")}). All 5 EMOTA categories need one')
    if 'tiers' in q: E.append(f'{src}: "tiers" is a v1 key and is no longer used. Use result.all_pass / result.any_fail')
    for l in list(cats):
        n = sum(1 for x in Q.values() if x.get('category') == l)
        if n > 1: E.append(f'{src}: {n} questions in category {l}. Keep it to one tap per step: merge them into one question')
    ap, af = res.get('all_pass', {}), res.get('any_fail', {})
    for k, r in (('all_pass', ap), ('any_fail', af)):
        if r.get('ending') not in ends: E.append(f'{src}: result.{k} ending "{r.get("ending")}" does not exist')
        if not r.get('tier') or not r.get('cadence'): E.append(f'{src}: result.{k} needs tier and cadence')
    if not af.get('fail_tag'): E.append(f'{src}: result.any_fail needs fail_tag (e.g. "emota-fail-")')
    for k, e in ends.items():
        if not e.get('headline'): E.append(f'{src}: ending {k} needs a headline')
        if k != ap.get('ending') and e.get('conversion', 'none') != 'none':
            E.append(f'{src}: ending "{k}" has conversion "{e.get("conversion")}". Only the all-pass ending may fire an Ads conversion')
        if k not in (ap.get('ending'), af.get('ending')) and (not e.get('tier') or not e.get('cadence')): E.append(f'{src}: ending {k} needs its own tier and cadence')
    def targets(x):
        if not x.get('options'): E.append(f'{src}: question {x.get("id")} has no options'); return []
        return [(o.get('next'), o) for o in x['options']]
    for x in Q.values():
        c = x.get('category')
        if not x.get('label'): E.append(f'{src}: question {x.get("id")} needs a label')
        if c not in cats: E.append(f'{src}: question {x.get("id")} needs a category ({", ".join(cats) or "E/M/O/T/A"})')
        for k in ('points', 'force_tier'):
            if k in x: E.append(f'{src}: question {x.get("id")}: "{k}" is a v1 key and is no longer used. Use pass on its answers')
        for nx, o in targets(x):
            if not o.get('label') or not o.get('value'): E.append(f'{src}: {x["id"]}: every option needs label and value')
            p = o.get('pass')
            if c in L and p is None and not (isinstance(nx, str) and nx.startswith('@')) and nx in Q and Q[nx].get('category') == c: pass
            elif c in L and p is None: E.append(f'{src}: {x["id"]}/{o.get("value")}: EMOTA answers need pass: true/false')
            if c not in L and p is not None: E.append(f'{src}: {x["id"]}: {c} questions are gates, not scored. Remove pass')
            if isinstance(p, dict) and not p: E.append(f'{src}: {x["id"]}/{o.get("value")}: pass {{}} is empty')
            elif isinstance(p, dict) and c in L and c not in p: E.append(f'{src}: {x["id"]}/{o.get("value")}: pass must include its own letter {c}')
            for k in ('points', 'force_tier'):
                if k in o: E.append(f'{src}: {x["id"]}/{o.get("value")}: "{k}" is a v1 key and is no longer used. Use pass')
            if isinstance(p, dict) and any(k not in L or not isinstance(v, bool) for k, v in p.items()): E.append(f'{src}: {x["id"]}/{o.get("value")}: pass must be true/false or {{"E": true, ...}}')
            elif p is not None and not isinstance(p, (bool, dict)): E.append(f'{src}: {x["id"]}/{o.get("value")}: pass must be true/false')
            if nx == '@score': continue
            if isinstance(nx, str) and nx.startswith('@end:'):
                if nx[5:] not in ends: E.append(f'{src}: {x["id"]}: ending "{nx[5:]}" does not exist (dead end)')
                elif nx[5:] != 'not_fit': E.append(f'{src}: {x["id"]}: next "{nx}" is not allowed. Only @end:not_fit can stop the form; every other result must come from @score')
                continue
            if nx not in Q: E.append(f'{src}: {x["id"]}: next "{nx}" goes nowhere (dead end)')
    # walk every path: no loops, and every path that is graded must have answered all 5 letters
    bad = set()
    def walk(qid, seen, got, depth=0):
        if qid in seen: E.append(f'{src}: loop: ' + ' -> '.join(seen + [qid])); return
        if qid not in Q or depth > 60: return
        g = got | ({Q[qid].get('category')} & set(L))
        for nx, o in targets(Q[qid]):
            if nx == '@score':
                miss = [l for l in L if l not in g]
                if miss: bad.add(f'{src}: a path reaches @score via {qid} without asking {"".join(miss)}')
            elif isinstance(nx, str) and nx.startswith('@end:'): pass
            else: walk(nx, seen + [qid], g, depth + 1)
    if q.get('start') in Q: walk(q['start'], [], set())
    E += sorted(bad)
    seen_ids = set()
    def reach(qid):
        if qid in seen_ids or qid not in Q: return
        seen_ids.add(qid); [reach(nx) for nx, _ in targets(Q[qid])]
    reach(q.get('start'))
    for k in Q:
        if k not in seen_ids: E.append(f'{src}: question {k} can never be reached')
    words = ' '.join([x.get('label', '') for x in Q.values()] + [o.get('label', '') for x in Q.values() for o in x.get('options', [])] + [e.get('headline', '') + ' ' + e.get('body', '') for e in ends.values()])
    for w in sorted(set(m.group(0).lower() for m in re.finditer(PROTECTED, words, re.I))):
        E.append(f'{src}: Fair Housing: wording mentions "{w}". Ask about the property and situation, never protected classes')
    c = q.get('consent', {})
    if not isinstance(c.get('enabled'), bool) or not c.get('field'): E.append(f'{src}: consent needs enabled (true/false) and field')
    if c.get('enabled') and (not c.get('text') or 'PLACEHOLDER' in c.get('text', '')): E.append(f'{src}: consent is on but the wording is still a placeholder')
    if os.path.getsize(QF) > 20000: E.append(f'{src}: over the 20 KB size limit')
    qjs = os.path.join(B, 'qualifier.js')
    if os.path.getsize(qjs) > MAX_QJS: E.append(f'build/qualifier.js: {os.path.getsize(qjs)} bytes is over the {MAX_QJS} byte budget')
    return E

def check_draft(src, obj, E):
    if 'draft' not in obj: return
    if obj.get('draft') is not True:
        E.append(f'{src}: draft must be true; omit the key when the page is published (never write draft: false)')

def check_seo(src, obj, titles, W):
    title, desc = obj.get('title'), obj.get('meta_description')
    if isinstance(title, str) and title:
        if len(title) > 60: W.append(f'{src}: title is {len(title)} characters (keep it to 60)')
        titles.setdefault(title, []).append(src)
    if isinstance(desc, str) and len(desc) > 155: W.append(f'{src}: meta_description is {len(desc)} characters (keep it to 155)')
    if obj.get('og_title') is not None and (not isinstance(obj.get('og_title'), str) or not obj.get('og_title').strip()):
        W.append(f'{src}: og_title is set but empty')
    can = obj.get('canonical')
    if can is not None and (not isinstance(can, str) or not can.startswith('https://')):
        return f'{src}: canonical must be an absolute https URL'
    return None

def check_form1(site, E):
    src = 'content/site.json'
    fields = site.get('form1_fields')
    if not isinstance(fields, list) or not fields:
        E.append(f'{src}: form1_fields must be a non-empty list'); return
    names = []
    for i, x in enumerate(fields):
        if not isinstance(x, dict):
            E.append(f'{src}: form1_fields[{i}] must be an object'); continue
        name = x.get('name')
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]*', name):
            E.append(f'{src}: form1_fields[{i}] name must be a lowercase identifier')
        elif name in names:
            E.append(f'{src}: form1_fields duplicate name "{name}"')
        else:
            names.append(name)
        if not x.get('label'): E.append(f'{src}: form1_fields {name or i} needs a label')
        if x.get('type') not in ('text', 'tel', 'email'): E.append(f'{src}: form1_fields {name or i} type must be text, tel, or email')
        if type(x.get('required')) is not bool: E.append(f'{src}: form1_fields {name or i} required must be true or false')
        if type(x.get('step')) is not int or x.get('step') not in (1, 2): E.append(f'{src}: form1_fields {name or i} step must be 1 or 2')
        if 'pair' in x and (not isinstance(x.get('pair'), str) or not x.get('pair').strip()):
            E.append(f'{src}: form1_fields {name or i} pair must be a non-empty string')
    for name, step in FORM1_NAMES.items():
        hit = next((x for x in fields if isinstance(x, dict) and x.get('name') == name), None)
        if not hit: E.append(f'{src}: form1_fields is missing "{name}" (the hero form hands it to step 2)')
        elif hit.get('step') != step: E.append(f'{src}: form1_fields {name} must be step {step}')
    i = 0
    seen_pairs = set()
    while i < len(fields):
        x = fields[i] if isinstance(fields[i], dict) else {}
        pair = x.get('pair')
        if not pair:
            i += 1; continue
        nxt = fields[i + 1] if i + 1 < len(fields) and isinstance(fields[i + 1], dict) else {}
        if nxt.get('pair') != pair or (i + 2 < len(fields) and isinstance(fields[i + 2], dict) and fields[i + 2].get('pair') == pair):
            E.append(f'{src}: form1_fields pair "{pair}" must be exactly two consecutive fields'); break
        if pair in seen_pairs: E.append(f'{src}: form1_fields pair "{pair}" is used twice')
        seen_pairs.add(pair)
        if x.get('step') != nxt.get('step'): E.append(f'{src}: form1_fields pair "{pair}" must share a step')
        i += 2

def check_reviews(site, E):
    rows = site.get('reviews', [])
    if rows is None: return
    if not isinstance(rows, list):
        E.append('content/site.json: reviews must be a list'); return
    for i, t in enumerate(rows):
        if not isinstance(t, dict) or not t.get('quote') or not t.get('name') or not t.get('source') or not t.get('date'):
            E.append(f'content/site.json: reviews[{i}] needs quote, name, source, and date')

def check_media(site, pages, markets, E, W):
    media = site.get('_media')
    if media is None: return
    by_file, src = {}, 'content/media/media.json'
    for i, item in enumerate(media):
        if not isinstance(item, dict):
            E.append(f'{src}: item {i} must be an object'); continue
        name = item.get('file')
        if not isinstance(name, str) or '/' in name or '\\' in name or not name.lower().endswith('.webp'):
            E.append(f'{src}: item {i} file must be a .webp basename (no folders)'); name = None
        elif name in by_file:
            E.append(f'{src}: duplicate file "{name}"')
        else:
            path = os.path.join(C, 'media', name)
            if not os.path.isfile(path): E.append(f'{src}: {name} is not in content/media/')
            by_file[name] = item
        label = name or f'item {i}'
        if not pos_int(item.get('width')): E.append(f'{src}: {label} needs a positive integer width')
        if not pos_int(item.get('height')): E.append(f'{src}: {label} needs a positive integer height')
        alt = item.get('alt')
        if not isinstance(alt, str) or not alt.strip(): W.append(f'{src}: {label} is missing alt')
    domain = str(site.get('domain') or '')
    refs = {}  # basename -> [labels]
    def add(label, url):
        name = local_image_name(url, domain)
        if not name or name == 'favicon.png': return
        refs.setdefault(name, []).append(label)
    add('content/site.json logo', site.get('logo'))
    blobs = []
    walk_text({k: v for k, v in site.items() if not str(k).startswith('_')}, blobs)
    for m in markets: walk_text(m, blobs)
    for p in pages: walk_text(p.get('body') or '', blobs)
    for text in blobs:
        for m in IMG_SRC.finditer(text):
            add('content image', m.group(2))
    for p in pages:
        if p.get('og_image'): add(p['_src'] + ' og_image', p['og_image'])
    for mkt in markets:
        if mkt.get('og_image'): add(mkt['_src'] + ' og_image', mkt['og_image'])
    if site.get('og_image'): add('content/site.json og_image', site.get('og_image'))
    missing = set()
    for name, labels in refs.items():
        if name not in by_file:
            missing.add(name)
            where = ', '.join(labels[:4])
            E.append(f'{src}: missing entry for referenced image "{name}" ({where})')
    # A team portrait may be one unlisted file, content/media/<photo>.webp. Adding that
    # file is the whole photo drop-in, so it is not a missing manifest entry.
    drop_in = set()
    team = site.get('team') if isinstance(site.get('team'), dict) else {}
    for member in team.get('members') or []:
        if not isinstance(member, dict): continue
        photo = str(member.get('photo') or '').strip()
        if re.fullmatch(r'[A-Za-z0-9-]+', photo):
            drop_in.add(photo + '.webp')
    # Photos saved for a person whose card is not up yet (team "held_photos": list of stems).
    for photo in team.get('held_photos') or []:
        photo = str(photo or '').strip()
        if re.fullmatch(r'[A-Za-z0-9-]+', photo):
            drop_in.add(photo + '.webp')
    for fp in glob.glob(os.path.join(C, 'media', '*.webp')):
        n = os.path.basename(fp)
        if n not in by_file and n not in missing and n not in drop_in:
            W.append(f'content/media/{n}: not listed in media.json')

def load_test_form_guard():
    fp = os.path.join(B, 'test_form_guard.json')
    data = json.load(open(fp, encoding='utf-8'))
    if not isinstance(data.get('patterns'), list) or not data['patterns']:
        raise ValueError('build/test_form_guard.json: patterns must be a non-empty list')
    return data['patterns']

def banned_test_form_hits(text):
    hits = []
    for item in load_test_form_guard():
        if re.search(item['re'], text or '', re.I):
            hits.append(item['id'])
    return hits

def test_form_sources():
    items = [('build/two-stage.js', open(os.path.join(B, 'two-stage.js'), encoding='utf-8').read())]
    page = os.path.join(C, 'pages', 'test-intake.md')
    if os.path.isfile(page):
        items.append((os.path.relpath(page, ROOT), open(page, encoding='utf-8').read()))
    src = open(os.path.join(B, 'gen.py'), encoding='utf-8').read()
    found = re.search(r'\n    def test_intake\(\):\n.*?\n    def qualifier_form\(\):', src, re.S)
    if not found:
        items.append(('build/gen.py test_intake()', ''))
    else:
        items.append(('build/gen.py test_intake()', found.group(0)))
    return items

def check_test_form(E):
    for label, text in test_form_sources():
        if label == 'build/gen.py test_intake()' and not text:
            E.append('build/gen.py: test_intake() source was not found for the copy check')
            continue
        for hit in banned_test_form_hits(text):
            E.append(f'{label}: banned test-form phrase ({hit})')

def guard_test_page():
    """Test intake only: transferred bytes and subresource count. Does not change other pages."""
    page_path = os.path.join(OUT, 'test-intake', 'index.html')
    if not os.path.isfile(page_path):
        return
    raw = open(page_path, encoding='utf-8').read()
    urls = set()
    for m in re.finditer(r'<(script|img|iframe|link)\b([^>]*)>', raw, re.I):
        tag, attrs = m.group(1).lower(), m.group(2)
        if tag == 'link':
            rel = re.search(r'\brel\s*=\s*"([^"]*)"', attrs, re.I)
            relv = (rel.group(1).lower() if rel else '').split()
            if 'icon' not in relv and 'stylesheet' not in relv:
                continue
        src = re.search(r'\b(?:src|href)\s*=\s*"([^"]+)"', attrs, re.I)
        if not src:
            continue
        url = src.group(1).strip()
        if not url or url.startswith(('#', 'data:', 'mailto:', 'tel:')):
            continue
        urls.add(url.split('#', 1)[0])
    total = os.path.getsize(page_path)
    for url in urls:
        if re.match(r'(?:https?:)?//', url):
            continue
        fp = os.path.join(OUT, url.lstrip('/'))
        if os.path.isfile(fp):
            total += os.path.getsize(fp)
    requests = 1 + len(urls)
    if total > 100 * 1024 or requests >= 10:
        raise SystemExit(f'test-intake budget: {total} bytes, {requests} requests (limit 100KB and under 10 requests)')

ADDR_KEY_RE = r'AIza[0-9A-Za-z_-]{35}'

def check_places(site, E):
    pl = site.get('places')
    if pl is None: return
    if not isinstance(pl, dict): E.append('content/site.json: places must be an object'); return
    key = pl.get('api_key', '')
    if not isinstance(key, str) or (key and not re.fullmatch(ADDR_KEY_RE, key)):
        E.append('content/site.json: places.api_key must be empty or a Google browser API key (AIza...)')
    try:
        sb = json.load(open(os.path.join(C, 'state_bounds.json'), encoding='utf-8')).get('states', {})
    except Exception as e:
        E.append(f'content/state_bounds.json: {e}'); return
    for name, box in sb.items():
        if not (isinstance(box, list) and len(box) == 4 and all(isinstance(x, (int, float)) for x in box) and box[0] < box[2]):
            E.append(f'content/state_bounds.json: {name} must be [south, west, north, east]')

def state_bias(state):
    """'s,w,n,e' for a state lander, or '' when the state is not in content/state_bounds.json."""
    try:
        box = json.load(open(os.path.join(C, 'state_bounds.json'), encoding='utf-8')).get('states', {}).get(state)
    except Exception:
        return ''
    return ','.join(str(x) for x in box) if box else ''

def addr_src():
    return re.sub(r'\n[ \t]+', '\n', open(os.path.join(B, 'addr.js'), encoding='utf-8').read().strip()) + '\n'

def addr_boot(site, live, bias=''):
    """Inline loader for build/addr.js. Loads the lookup only on the first focus or tap of the
    address field. With no api_key, and outside a ?addrdemo=1 deploy preview, it does nothing."""
    import hashlib
    key = ((site.get('places') or {}).get('api_key') or '').strip()
    demo = deploy_context(live) != 'production'
    if not key and not demo:
        return ''
    ver = hashlib.sha1(addr_src().encode('utf-8')).hexdigest()[:10]
    cfg = json.dumps({'key': key, 'demo': demo, 'bias': bias}, separators=(',', ':')).replace('</', '<\\/')
    return ('<script>(function(d,w){var c=' + cfg + ';c.demo=c.demo&&/[?&]addrdemo=1(&|$)/.test(location.search);'
            'if(!c.key&&!c.demo)return;w.FSHO_ADDR=c;var i=d.querySelector(\'#ts-form input[name="address"]\');if(!i)return;'
            'function go(){if(w.__fshoAddr)return;w.__fshoAddr=1;var s=d.createElement("script");s.async=true;s.src="/addr.js?v=' + ver + '";d.head.appendChild(s)}'
            'i.addEventListener("focus",go,{once:true});i.addEventListener("pointerdown",go,{once:true,passive:true})})(document,window)</script>')

GOOGLE_TERMS = 'https://policies.google.com/terms'
GOOGLE_PRIVACY = 'https://policies.google.com/privacy'

def form_consent_problems(raw):
    """Every <form> must hold a required, unchecked consent checkbox whose label has the Google line."""
    out = []
    for i, m in enumerate(re.finditer(r'<form\b[^>]*>(.*?)</form>', raw, re.S | re.I)):
        tag_full = re.search(r'<form\b[^>]*>', m.group(0)).group(0)
        # Hidden Netlify Forms log on /wholesalers/: not a seller lead form.
        if re.search(r'\bname\s*=\s*["\']wholesaler-visits["\']', tag_full, re.I):
            continue
        body = m.group(1)
        lab = re.search(r'<label class="consent"[^>]*>(.*?)</label>', body, re.S)
        box = re.search(r'<input\b[^>]*\bname="consent"[^>]*>', body)
        tag = tag_full[:60]
        if not lab or not box: out.append(f'{tag}: no consent checkbox'); continue
        b = box.group(0)
        if 'type="checkbox"' not in b or not re.search(r'\srequired(\s|>|=)', b): out.append(f'{tag}: consent checkbox is not required')
        if re.search(r'\schecked(\s|>|=)', b): out.append(f'{tag}: consent checkbox is pre-checked')
        if GOOGLE_TERMS not in lab.group(1) or GOOGLE_PRIVACY not in lab.group(1) or 'Google Maps' not in lab.group(1):
            out.append(f'{tag}: consent text is missing the Google Maps line')
        if 'class="consent-err"' not in body: out.append(f'{tag}: consent error message slot is missing')
    return out

MIN_CONSENT_PX = 12

def consent_font_problems(raw):
    """Consent text must be at least 12px: every CSS rule aimed at label.consent (or its small) that sets a font-size."""
    out = []
    css = ''.join(re.findall(r'<style[^>]*>(.*?)</style>', raw, re.S))
    for sel, body in re.findall(r'([^{}]*)\{([^{}]*)\}', css):
        if 'label.consent' not in sel: continue
        m = re.search(r'font-size:\s*([0-9.]+)(px|rem|em)', body)
        if not m: continue
        n, unit = float(m.group(1)), m.group(2)
        if unit == 'em' and n >= 1: continue  # inherits the label size
        px = n * 16 if unit in ('rem', 'em') else n
        if px < MIN_CONSENT_PX: out.append(f'consent text is {m.group(0)} in "{sel.strip()[-60:]}" (minimum {MIN_CONSENT_PX}px)')
    return out

# The consent box is required on every form, so no copy may tell a seller it is optional or can be left blank.
CONSENT_OPTIONAL_RE = re.compile(
    r"do(?:es)? not have to (?:check|tick|agree)|don't have to (?:check|tick|agree)|does not block the form|doesn't block the form|"
    r"consent (?:is|isn't|is not) (?:not )?(?:required|optional)(?! to buy| to sell| as a condition)|consent box (?:is|was) optional|optional consent|consent is optional|"
    r"(?:leave|leaving|left) (?:it|the box) (?:blank|unchecked)|form still (?:submits|sends|works)", re.I)

def consent_optional_hits(text):
    t = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', text or '')))
    hits = []
    for m in CONSENT_OPTIONAL_RE.finditer(t):
        # "Consent is not a condition of purchase" is the approved legal line and stays allowed.
        hits.append(t[max(0, m.start() - 30):m.end() + 30].strip())
    return hits

def check_forms():
    """Build guard: fails if any generated page has a form without the required consent box."""
    bad = []
    for fp in sorted(glob.glob(os.path.join(OUT, '**', '*.html'), recursive=True)):
        raw = open(fp, encoding='utf-8').read()
        for problem in form_consent_problems(raw) + (consent_font_problems(raw) if '<form' in raw else []):
            bad.append(os.path.relpath(fp, OUT) + ': ' + problem)
    for fp in sorted(glob.glob(os.path.join(OUT, '**', '*.html'), recursive=True)) + [os.path.join(OUT, 'llms.txt')]:
        if not os.path.isfile(fp): continue
        raw = open(fp, encoding='utf-8').read()
        raw = re.sub(r'<script(?![^>]*ld\+json)[^>]*>.*?</script>|<style[^>]*>.*?</style>', ' ', raw, flags=re.S)
        for h in consent_optional_hits(raw):
            bad.append(os.path.relpath(fp, OUT) + f': copy says consent is optional: "{h}"')
        for h in CLEVER_US_CLAIM.finditer(raw):
            bad.append(os.path.relpath(fp, OUT) + f': Clever ranking must stay Michigan-only, never a US claim: "{h.group(0)}"')
    if bad:
        raise SystemExit('consent guard failed:\n' + '\n'.join(bad))

def sticky_guard():
    """Mobile: hide the fixed Call/Get Offer bar while a form field has focus or the keyboard is open,
    so it can't ride up over the field or the address suggestions. Fades out; no fade with reduced motion."""
    return ('<style>.mbar{transition:opacity .18s,transform .18s,visibility .18s}html.kb-open .mbar{opacity:0;transform:translateY(110%);pointer-events:none;visibility:hidden}'
            '@media(prefers-reduced-motion:reduce){.mbar{transition:none}}</style>'
            '<script>(function(d,w){var h=d.documentElement,vv=w.visualViewport,base=vv?vv.height:w.innerHeight,f=0;'
            'function field(t){return t&&/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)&&t.type!=="checkbox"&&t.type!=="radio"&&t.type!=="hidden"&&t.type!=="submit"}'
            'function set(){var kb=vv&&base-vv.height>150;h.classList.toggle("kb-open",!!(f||kb))}'
            'd.addEventListener("focusin",function(e){if(field(e.target)){f=1;set()}});'
            'd.addEventListener("focusout",function(){f=0;setTimeout(function(){var a=d.activeElement;f=field(a)?1:0;set()},60)});'
            'if(vv)vv.addEventListener("resize",function(){if(!d.activeElement||!field(d.activeElement))base=Math.max(base,vv.height);set()})'
            '})(document,window)</script>')

# ---- YouTube videos (content/videos.json) ----
YT_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
# Claims fsho.co does not use. Video copy must stick to: fair cash offer in 24 hours; as-is, no repairs or fees; close on your timeline.
YT_BANNED = re.compile(r'\$\s*2[,.]?000|\$\s*2k|\b2,000\b|7\s*(?:-|–|—|to)\s*14\s*days|\bbeat (?:any|it|your)\b', re.I)
YT_MAX_PER_PAGE = 2

def load_videos(errs):
    vf = os.path.join(C, 'videos.json')
    if not os.path.exists(vf): return None
    try: return json.load(open(vf, encoding='utf-8'))
    except Exception as e: errs.append(f'content/videos.json: {e}'); return None

def yt_on(v):
    """A video renders only when it has a real id and is confirmed."""
    return bool(v and v.get('confirmed') and isinstance(v.get('id'), str) and YT_ID.match(v['id']))

def iso_dur(sec):
    sec = int(sec); h, r = divmod(sec, 3600); m, s_ = divmod(r, 60)
    return 'PT' + (f'{h}H' if h else '') + (f'{m}M' if m else '') + (f'{s_}S' if s_ or not (h or m) else '')

def mmss(sec):
    sec = int(sec); h, r = divmod(sec, 3600); m, s_ = divmod(r, 60)
    return f'{h}:{m:02d}:{s_:02d}' if h else f'{m}:{s_:02d}'

def yt_watch(v):
    return (f'https://www.youtube.com/shorts/{v["id"]}' if v['kind'] == 'short' else f'https://www.youtube.com/watch?v={v["id"]}')

def yt_thumb_url(v):
    # Google-facing thumbnail (schema + video sitemap). The page itself shows the self-hosted WebP.
    return f'https://i.ytimg.com/vi/{v["id"]}/{"maxresdefault" if v["kind"] == "long" else "hqdefault"}.jpg'

def check_videos(site, pages, markets, E, W):
    VJ = site.get('_videos')
    if VJ is None: return
    src = 'content/videos.json'
    V, P, G = VJ.get('videos') or {}, VJ.get('pages') or {}, VJ.get('grids') or {}
    for k, v in V.items():
        if v.get('kind') not in ('long', 'short'): E.append(f'{src}: {k} kind must be long|short')
        vid = v.get('id', '')
        if vid and not YT_ID.match(vid): E.append(f'{src}: {k} id "{vid}" is not an 11-character YouTube id')
        if v.get('confirmed') and not vid: E.append(f'{src}: {k} is confirmed but has no id')
        if vid and not v.get('confirmed'): E.append(f'{src}: {k} has an id but confirmed is false (unsure ids stay in proposed_id)')
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', str(v.get('upload_date', ''))): E.append(f'{src}: {k} upload_date must be YYYY-MM-DD')
        if not pos_int(v.get('duration_s')): E.append(f'{src}: {k} duration_s must be a positive integer')
        for f in ('name', 'display_title', 'alt', 'caption', 'description', 'schema_page'):
            if not isinstance(v.get(f), str) or not v[f].strip(): E.append(f'{src}: {k} needs "{f}"')
        for f in ('display_title', 'alt', 'caption', 'description', 'summary', 'transcript'):
            if isinstance(v.get(f), str) and YT_BANNED.search(v[f]): E.append(f'{src}: {k} {f} uses a claim fsho.co does not use ({YT_BANNED.search(v[f]).group(0)})')
        last = -1
        for c in v.get('chapters') or []:
            if not isinstance(c.get('t'), int) or c['t'] <= last or c['t'] >= int(v.get('duration_s') or 0): E.append(f'{src}: {k} chapter times must increase and stay inside the video')
            last = c.get('t') if isinstance(c.get('t'), int) else last
        if yt_on(v):
            need = []
            if any(k in (pg.get('videos') or []) for pg in P.values()):
                need += [f'yt-{vid}-640.webp', f'yt-{vid}-720.webp', f'yt-{vid}-960.webp'] if v['kind'] == 'long' else [f'yt-{vid}-360.webp']
            if any(k in g for g in G.values()) or any(k in (pg.get('grid') or []) for pg in P.values()): need.append(f'yt-{vid}-4x3.webp')
            for n in need:
                if not os.path.isfile(os.path.join(C, 'media', n)): E.append(f'{src}: {k} needs content/media/{n} (run python3 build/yt_thumbs.py)')
    slugs = {p['slug'] for p in pages} | {m['slug'] for m in markets}
    for pk, pg in P.items():
        slug = pk if pk != 'home' else ''
        if slug not in slugs: E.append(f'{src}: pages.{pk} has no page or market with that slug (do not create pages for videos)')
        if pg.get('path') != ('/' + slug + '/' if slug else '/'): E.append(f'{src}: pages.{pk} path must be /{slug}/')
        for k in (pg.get('videos') or []) + (pg.get('grid') or []):
            if k not in V: E.append(f'{src}: pages.{pk} lists unknown video {k}')
        if len(pg.get('videos') or []) + len(pg.get('grid') or []) > YT_MAX_PER_PAGE: E.append(f'{src}: pages.{pk} has more than {YT_MAX_PER_PAGE} videos')
    for gk, g in G.items():
        for k in g:
            if k not in V: E.append(f'{src}: grids.{gk} lists unknown video {k}')
    # A video's schema page must actually show the video.
    for k, v in V.items():
        if not yt_on(v): continue
        sp = v['schema_page']; key = sp.strip('/') or 'home'
        shown = k in ((P.get(key) or {}).get('videos') or []) or k in ((P.get(key) or {}).get('grid') or []) or k in (G.get(key) or [])
        if not shown: E.append(f'{src}: {k} schema_page {sp} does not show the video')
    for p in pages:
        for m in re.finditer(r'\{\{(yt|videos)(?::([^}]*))?\}\}', p.get('body', '')):
            arg = m.group(2) or ('home' if m.group(1) == 'videos' else '')
            if m.group(1) == 'yt' and arg not in P: E.append(f'{p["_src"]}: {{{{yt:{arg}}}}} is not in content/videos.json pages')
            if m.group(1) == 'videos' and arg not in G: E.append(f'{p["_src"]}: {{{{videos:{arg}}}}} is not in content/videos.json grids')

def check_next_steps(site, pages, E):
    """content/site.json "next_steps": the post-submit page (SL-39). Optional; off when absent."""
    ns = site.get('next_steps')
    if ns is None: return
    src = 'content/site.json next_steps'
    if not isinstance(ns, dict): E.append(f'{src} must be an object'); return
    if not isinstance(ns.get('enabled'), bool): E.append(f'{src}.enabled must be true or false')
    if not re.fullmatch(r'/[a-z0-9-]+/', str(ns.get('path') or '')): E.append(f'{src}.path must look like /next-steps/')
    if not re.fullmatch(r'https://calendly\.com/[A-Za-z0-9_./-]+', str(ns.get('booking_url') or '')): E.append(f'{src}.booking_url must be a plain https://calendly.com/... link (no query string)')
    if not re.fullmatch(r'\+1[0-9]{10}', str(ns.get('call_from_tel') or '')): E.append(f'{src}.call_from_tel must be +1 and 10 digits')
    utm = ns.get('booking_utm') or {}
    if not isinstance(utm, dict) or any(k not in ('utm_source', 'utm_medium', 'utm_campaign', 'utm_term') for k in utm):
        # utm_content is reserved: the CRM's calendly-webhook reads it as a booking token.
        E.append(f'{src}.booking_utm keys must be utm_source/utm_medium/utm_campaign/utm_term (never utm_content)')
    vid = ns.get('video') or {}
    for k in ('mp4', 'poster'):
        if not vid.get(k): E.append(f'{src}.video.{k} is required')
    for k in ('mp4', 'webm', 'vtt'):
        f = vid.get(k)
        if f and not (str(f).startswith('/video/') and os.path.isfile(os.path.join(C, 'video', str(f)[len('/video/'):]))):
            E.append(f'{src}.video.{k}: {f} is not in content/video/')
    vdir = os.path.join(C, 'video')
    for fp in glob.glob(os.path.join(vdir, '*')):
        n = os.path.basename(fp)
        if os.path.splitext(n)[1].lower() not in VIDEO_EXT: E.append(f'content/video/{n}: only .mp4, .webm and .vtt belong here')
        elif os.path.getsize(fp) > MAX_VIDEO: E.append(f'content/video/{n}: {os.path.getsize(fp)//1024} KB is over the {MAX_VIDEO//1048576} MB limit')
    slug = str(ns.get('path') or '').strip('/')
    pg = next((x for x in pages if x.get('slug') == slug), None)
    if pg is not None and not pg.get('noindex'): E.append(f'{pg["_src"]}: the next-steps page must be noindex: true')

def check_before_call_video(site, E):
    """content/site.json "before_call_video": the pop-up after a Calendly booking on the next-steps page. Optional."""
    bc = site.get('before_call_video')
    if bc is None: return
    src = 'content/site.json before_call_video'
    if not isinstance(bc, dict): E.append(f'{src} must be an object'); return
    if not isinstance(bc.get('enabled'), bool): E.append(f'{src}.enabled must be true or false')
    if not str(bc.get('title') or '').strip(): E.append(f'{src}.title is required')
    if not bc.get('mp4'): E.append(f'{src}.mp4 is required')
    for k in ('mp4', 'webm', 'vtt'):
        f = bc.get(k)
        if f and not (str(f).startswith('/video/') and os.path.isfile(os.path.join(C, 'video', str(f)[len('/video/'):]))):
            E.append(f'{src}.{k}: {f} is not in content/video/')
    v = bc.get('vtt')
    if v and os.path.isfile(os.path.join(C, 'video', str(v)[len('/video/'):])) and not open(os.path.join(C, 'video', str(v)[len('/video/'):]), encoding='utf-8').read().lstrip('\ufeff').startswith('WEBVTT'):
        E.append(f'{src}.vtt: {v} must start with WEBVTT')
    p = bc.get('poster')
    if p and not (re.fullmatch(r'/[A-Za-z0-9._-]+\.webp', str(p)) and os.path.isfile(os.path.join(C, 'media', str(p)[1:]))):
        E.append(f'{src}.poster: {p} must be a .webp in content/media/')
    for k in ('width', 'height', 'duration_s'):
        if not pos_int(bc.get(k)): E.append(f'{src}.{k} must be a positive whole number')

def check(site, pages, markets, redirects, errs):
    E = list(errs) + check_qualifier(site.get('_qualifier'))
    W = []
    for k in ['company', 'phone', 'tel', 'email', 'domain', 'brand', 'nav', 'footer', 'trust_badges', 'faq', 'situations', 'steps', 'comparison', 'testimonials', 'cta']:
        if k not in site: E.append(f'content/site.json: missing "{k}"')
    check_whatconverts(site, E)
    check_next_steps(site, pages, E)
    check_before_call_video(site, E)
    check_places(site, E)
    cg = site.get('consent_google')
    if not isinstance(cg, str) or GOOGLE_TERMS not in cg or GOOGLE_PRIVACY not in cg or 'Google Maps' not in cg:
        E.append('content/site.json: consent_google must name Google Maps and link Google Terms and Privacy')
    check_pixels(site, E)
    for c in ('orange', 'navy'):
        if not re.fullmatch(r'#[0-9A-Fa-f]{6}', str(site.get('brand', {}).get(c, ''))): E.append(f'content/site.json: brand.{c} must be #RRGGBB')
    if not re.fullmatch(r'\+1\d{10}', str(site.get('tel', ''))): E.append('content/site.json: tel must be +1XXXXXXXXXX')
    if not re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', str(site.get('email', ''))): E.append('content/site.json: email must be a plain address such as offer@fsho.co')
    consent = site.get('consent')
    # Taylor, Nov 22, 2026: one required consent box; the "isn't required to buy or sell" sentence is removed.
    if not isinstance(consent, str) or 'msg &amp; data rates' not in consent or 'STOP to opt out' not in consent:
        E.append('content/site.json: consent must keep the approved communication disclosure')
    elif 'required to buy or sell' in consent:
        E.append('content/site.json: consent is required on every form, so it must not say consent is not required')
    for f in site.get('faq', []):
        if not isinstance(f, dict) or not f.get('q') or not f.get('a'): E.append('content/site.json: faq item needs q and a')
    check_faq_content(site, E)
    check_clever(site, E)
    check_form1(site, E)
    check_reviews(site, E)
    check_entity(site, E)
    slugs, titles = {}, {}
    for p in pages:
        for k in ('title', 'template'):
            if not p.get(k): E.append(f'{p["_src"]}: missing "{k}"')
        if 'meta_description' not in p: E.append(f'{p["_src"]}: missing "meta_description"')
        if p.get('template') not in TEMPLATES - {'market'}: E.append(f'{p["_src"]}: template must be home|situation|basic (markets live in content/markets/)')
        if p.get('template') in ('home', 'situation'):
            for k in ('hero_headline', 'hero_sub'):
                if not p.get(k): E.append(f'{p["_src"]}: template {p["template"]} needs "{k}"')
        if not isinstance(p.get('noindex', False), bool): E.append(f'{p["_src"]}: noindex must be true/false')
        for hk in ('hero_compact', 'hero_rating', 'hero_proof'):
            if not isinstance(p.get(hk, False), bool): E.append(f'{p["_src"]}: {hk} must be true/false')
        for hk in ('hero_proof_lite', 'late_third_party', 'hero_review_top'):
            if not isinstance(p.get(hk, False), bool): E.append(f'{p["_src"]}: {hk} must be true/false')
        if p.get('hero_video') is not None and not isinstance(p.get('hero_video'), bool): E.append(f'{p["_src"]}: hero_video must be true/false')
        if p.get('hero_trust_line') is not None and (not isinstance(p.get('hero_trust_line'), str) or not p['hero_trust_line'].strip()):
            E.append(f'{p["_src"]}: hero_trust_line must be a non-empty string when set')
        if p.get('hero_review_top') and p.get('hero_proof'):
            E.append(f'{p["_src"]}: hero_review_top repeats the review already shown by hero_proof')
        # The $2,000 line is its own element, never inside .lede: hero-pre.js replaces the lede
        # text when a keyword matches, and that swap must not remove this sentence.
        if 'hero_beat' in p and p.get('hero_beat') != 'We beat any cash offer by $2,000.':
            E.append(f'{p["_src"]}: hero_beat must be exactly "We beat any cash offer by $2,000."')
        if p.get('hero_eyebrow') is not None and (not isinstance(p.get('hero_eyebrow'), str) or not p['hero_eyebrow'].strip()):
            E.append(f'{p["_src"]}: hero_eyebrow must be a non-empty string when set')
        check_draft(p['_src'], p, E)
        if p.get('draft') is True and p['slug'] == '':
            E.append(f'{p["_src"]}: home page cannot be draft; the site would have no index')
        if p['slug'] == 'wholesalers':
            if not p.get('noindex'): E.append(f'{p["_src"]}: wholesalers page must be noindex: true')
            if p.get('sitemap', True): E.append(f'{p["_src"]}: wholesalers page must set sitemap: false')
            if p.get('template') != 'basic': E.append(f'{p["_src"]}: wholesalers page must use template basic')
        bad_can = check_seo(p['_src'], p, titles, W)
        if bad_can: E.append(bad_can)
        for f in p.get('faq') or []:
            if not isinstance(f, dict) or not f.get('q') or not f.get('a'): E.append(f'{p["_src"]}: faq items need q and a')
        if not re.fullmatch(r'[a-z0-9-]*', p['slug']): E.append(f'{p["_src"]}: bad slug "{p["slug"]}"')
        slugs.setdefault(p['slug'], []).append(p['_src'])
    for m in markets:
        for k in ('state', 'slug', 'title', 'meta_description', 'headline', 'hero_sub'):
            if not m.get(k): E.append(f'{m["_src"]}: missing "{k}"')
        if not isinstance(m.get('cities', []), list): E.append(f'{m["_src"]}: cities must be a list')
        for t in m.get('testimonials', []):
            if not t.get('quote') or not t.get('name'): E.append(f'{m["_src"]}: testimonials need quote and name')
        check_draft(m['_src'], m, E)
        bad_can = check_seo(m['_src'], m, titles, W)
        if bad_can: E.append(bad_can)
        slugs.setdefault(m.get('slug', ''), []).append(m['_src'])
    market_states = {m.get('state') for m in markets}
    for c in site.get('_cities') or []:
        src = c['_src']
        for k in ('state', 'city', 'title', 'meta_description', 'headline', 'hero_sub', 'answer'):
            if not c.get(k): E.append(f'{src}: missing "{k}"')
        if c.get('state') and c['state'] not in market_states: E.append(f'{src}: state "{c["state"]}" has no page in content/markets/')
        if c.get('template', 'city') != 'city': E.append(f'{src}: cities always use the city template; remove "template"')
        if not isinstance(c.get('noindex', False), bool): E.append(f'{src}: noindex must be true/false')
        check_draft(src, c, E)
        bad_can = check_seo(src, c, titles, W)
        if bad_can: E.append(bad_can)
        if not re.fullmatch(r'[a-z0-9-]+', str(c.get('slug', ''))): E.append(f'{src}: bad slug "{c.get("slug")}"')
        faq = c.get('faq') or []
        for f in faq:
            if not isinstance(f, dict) or not f.get('q') or not f.get('a'): E.append(f'{src}: faq items need q and a')
        if c.get('draft') is not True:
            if len(faq) < 2: E.append(f'{src}: a published city page needs at least 2 local FAQ items')
            if '[PLACEHOLDER' in json.dumps(c, ensure_ascii=False): E.append(f'{src}: remove the [PLACEHOLDER] text before publishing')
        slugs.setdefault(c.get('slug', ''), []).append(src)
    for s, srcs in slugs.items():
        if len(srcs) > 1: E.append(f'duplicate slug "/{s}/": ' + ', '.join(srcs))
    for r in redirects:
        if not str(r.get('from', '')).startswith('/') or not str(r.get('to', '')).startswith('/'): E.append(f'content/redirects.json: bad entry {r}')
        if r.get('code') not in (301, 302): E.append(f'content/redirects.json: code must be 301 or 302: {r}')
        if r.get('from', '').strip('/') in slugs: E.append(f'content/redirects.json: {r["from"]} redirects away from a live page')
    for fp in glob.glob(os.path.join(C, 'media', '*')):
        if not os.path.isfile(fp): continue
        n = os.path.basename(fp)
        if n == 'media.json': continue
        sz = os.path.getsize(fp)
        if sz > MAX_IMG: E.append(f'content/media/{n}: {sz//1024} KB is over the 200 KB limit')
        if not n.lower().endswith('.webp') and n != 'favicon.png': E.append(f'content/media/{n}: images must be .webp (favicon.png is the only exception)')
    check_media(site, pages, markets, E, W)
    check_videos(site, pages, markets, E, W)
    blobs = []
    walk_text(site, blobs); walk_text([m for m in markets], blobs); walk_text([c for c in site.get('_cities') or []], blobs)
    for p in pages: walk_text(p, blobs)
    for b in blobs:
        for h in consent_optional_hits(b): E.append(f'copy says consent is optional, but the consent box is required on every form: "{h}"')
    check_test_form(E)
    for title, srcs in titles.items():
        if len(srcs) > 1: W.append('duplicate title "%s": %s' % (title, ', '.join(srcs)))
    return E, W

# ---------- rendering ----------
def llms_text(S, pages=(), markets=(), cities=()):
    """AI-facing summary. Every line comes from site.json or the published pages; nothing is written here that the site does not say."""
    about = html.unescape(re.sub(r'<[^>]+>', '', S['footer']['about']))
    sents = [x.strip() for x in about.split('. ') if x.strip()]
    desc = sents[0] if sents else ''
    if desc and not desc.endswith('.'): desc += '.'
    operator = next((x if x.endswith('.') else x + '.' for x in sents[1:] if 'operated by' in x), '')
    dom = S['domain']
    ph = S['phone']
    def line(p):
        d = html.unescape((p.get('meta_description') or '').replace('{{phone}}', ph)).strip()
        return f"- [{short_title(p['title'])}]({dom}{p['path']}): {d}" if d else f"- [{short_title(p['title'])}]({dom}{p['path']})"
    pub = [dict(p, path='/' if not p['slug'] else f'/{p["slug"]}/') for p in pages
           if not p.get('draft') and not p.get('noindex') and p.get('sitemap', True) and p['slug'] not in SITEMAP_SKIP and p['slug'] != '404']
    key_slugs = ['', 'how-it-works', 'faq', 'our-company', 'reviews', 'contact-us', 'service-areas']
    by = {p['slug']: p for p in pub}
    legal_slugs = ('privacy', 'terms-conditions', 'text-messaging-terms')
    topic = [p for p in pub if p['slug'] not in key_slugs and p['slug'] not in legal_slugs]
    out = [f"# {S['company']}", '', f"> {desc}", '']
    if operator: out += [operator, '']
    cl = S.get('clever') or {}
    if cl.get('show'):
        out += [f"Recognition: Ranked #{cl['rank']} in Clever's '{cl['list_name']}' ({cl['month']}): " + cl['url'].replace('https://', ''), '']
    out += ['## What we do', '',
            'Homeowners can ask for a no-obligation cash offer on a house, sold as-is, with no fees or commissions, closing on the seller\'s timeline. '
            'We can also walk sellers through selling on the market. Submitting a form does not obligate anyone to sell.', '',
            '## Key pages', '']
    out += [line(by[k]) for k in key_slugs if k in by]
    if topic:
        out += ['', '## Situations and guides', ''] + [line(p) for p in topic]
    live_markets = [m for m in markets if not m.get('draft') and not m.get('noindex')]
    if live_markets:
        out += ['', '## Where we buy', '',
                f"- [Where we buy houses]({dom}/service-areas/): one page per state, {len(live_markets)} states in all, each at {dom}/sell-your-house-fast-in-<state>/"]
    live_cities = [c for c in cities if not c.get('draft') and not c.get('noindex')]
    if live_cities:
        out += [f"- [{c['city']}, {c['state']}]({dom}/{c['slug']}/)" for c in live_cities]
    out += ['', '## Contact', '', f"Site: {dom}/", f"Contact: {S['email']}", f"Phone: {ph} (call or text)", f"Sitemap: {dom}/sitemap.xml", '']
    legal = [by[k] for k in legal_slugs if k in by]
    if legal:
        out += ['## Legal', ''] + [f"- [{short_title(p['title'])}]({dom}{p['path']})" for p in legal] + ['']
    return '\n'.join(out)

def build(site, pages, markets, redirects, live):
    S = site; PH, TEL = S['phone'], S['tel']; EMAIL = html.escape(S['email'], quote=True); preview = S.get('preview', True) and not live
    include_drafts = show_drafts(S, live)
    ENTITY_ID = S['domain'] + ENTITY_ID_SUFFIX
    cities = [c for c in (S.get('_cities') or []) if include_drafts or not c.get('draft')]
    lastmods = {}
    media_idx = {it['file']: it for it in (S.get('_media') or []) if isinstance(it, dict) and it.get('file')}
    logo_info = media_idx.get(os.path.basename(str(S.get('logo') or '')))
    logo_alt = esc(logo_info['alt']) if logo_info and isinstance(logo_info.get('alt'), str) and logo_info['alt'].strip() else S['company_html']
    lead_on = S.get('lead_form', {}).get('enabled', False)
    CSS = open(os.path.join(B, 'style.css'), encoding='utf-8').read().replace('{{orange}}', S['brand']['orange']).replace('{{navy}}', S['brand']['navy'])
    JS = open(os.path.join(B, 'app.js'), encoding='utf-8').read().strip()
    JS = re.sub(r'var FSHO=\{endpoint:"[^"]*"', 'var FSHO={endpoint:"%s"' % (S['lead_form'].get('endpoint', '') if lead_on else ''), JS)
    JS = re.sub(r'tracking:(true|false)', 'tracking:' + ('true' if S.get('tracking') else 'false'), JS)
    JS = re.sub(r'gtm:"[^"]*",clickcease:""', 'gtm:"%s",clickcease:"%s"' % (S.get('gtm_id', ''), S.get('clickcease_id', '')), JS)
    if not lead_on and not preview:
        JS = 'document.addEventListener("submit",function(e){var t=e.target;if(!t||t.id==="ts-form")return;e.preventDefault();e.stopImmediatePropagation();alert("Preview only, forms are off. Nothing was sent.")},true);' + JS
    navl = ''.join(f'<a href="{n["href"]}">{n["label"]}</a>' for n in S['nav'])
    # ---- Clever Michigan ranking (Andrew Collier, Dec 2026) ----
    # Facts: content/site.json "clever". Michigan-only and always dated. Never says "#1 in the US".
    # Every piece carries data-clever, so page() adds the LocalBusiness "award" only where the ranking is visible.
    CL = S.get('clever') or {}
    CL_ON = bool(CL.get('show'))
    # Dec 20, 2026 (Taylor): the Clever badge and copy say just "#1" (no "of 59") everywhere it shows.
    CL_RANK = f"#{CL.get('rank')}" if CL else ''
    CL_URL = esc(CL.get('url') or '')
    CL_NEW = 'target="_blank" rel="noopener"'
    CL_SR = '<span class="sr-only"> (opens in a new tab)</span>'
    CLEVER_CSS = ('<style data-head>'
                  # Homepage trust row: Clever badge is sized like the logo badges beside it (.trust a.badge img is 52px tall):
                  # 52px tall, auto width, same vertical centering. Plain HTML/CSS, no image.
                  '.trust a.badge[data-clever]{display:flex;flex-direction:column;justify-content:center;align-items:center;box-sizing:border-box;width:auto;height:52px;flex:0 0 auto;padding:4px 10px;background:#fff;color:#1F3C56;'
                  'border:2px solid #ffd2b8;border-radius:8px;overflow:hidden;text-align:center;text-decoration:none;line-height:1.1;'
                  'font-family:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}'
                  '.trust a.badge[data-clever]:hover{border-color:#fff;box-shadow:0 0 0 2px #fff}'
                  '.trust a.badge[data-clever]:focus-visible{outline:3px solid #fff;outline-offset:3px}'
                  '.cb-n{display:block;font-size:19px;font-weight:800;line-height:1;color:#1F3C56}'
                  '.cb-n i{font-style:normal;color:#A35F00}'
                  '.cb-t{display:block;font-size:9px;font-weight:700;line-height:1.1;margin-top:2px;color:#1F3C56;white-space:nowrap}'
                  '.cb-s{display:block;font-size:8.5px;font-weight:600;line-height:1.1;margin-top:1px;color:#3b4f63;white-space:nowrap}'
                  '.cform{margin:6px 0 0;text-align:center;font-size:13px;line-height:1.4}'
                  '.cform a{display:inline-block;padding:6px 4px;color:#1F3C56;font-weight:600;text-decoration:underline;text-underline-offset:2px}'
                  '.cnote{max-width:860px;margin:0 auto;padding:18px 20px 0;text-align:center;font-size:16px;line-height:1.5;color:#33475b}'
                  '.cnote a{color:#1F3C56;font-weight:700;text-decoration:underline;text-underline-offset:2px}'
                  '.crec{margin:0;font-size:17px;line-height:1.5}.crec a{color:#1F3C56;font-weight:600;text-underline-offset:2px}'
                  '.creviews{max-width:860px;margin:0 auto;padding:18px 20px;border:1px solid #d5dde5;border-radius:12px;background:#f6f8fa}'
                  '.creviews h2{margin:0 0 6px;font-size:20px}.creviews p{margin:0;font-size:16px;line-height:1.5}.creviews a{color:#1F3C56;font-weight:600;text-underline-offset:2px}'
                  '.cbadges{display:flex;flex-wrap:wrap;justify-content:center;gap:18px 22px;margin:18px 0 0;padding:0;list-style:none}'
                  '.cbadges li{flex:0 0 254px;max-width:254px;margin:0;text-align:center}'
                  '.cbadges a.cbl{display:block;border-radius:12px;line-height:0}'
                  '.cbadges a.cbl:focus-visible{outline:3px solid #1F3C56;outline-offset:3px}'
                  '.cbadges img{display:block;width:100%;height:auto;aspect-ratio:254/157}'
                  '.cbadges .cbc{display:block;margin-top:6px;font-size:14px;font-weight:600;line-height:1.3;color:#33475b}'
                  '@media(max-width:640px){.cbadges{gap:14px 14px}.cbadges li{flex:0 0 calc(50% - 7px);max-width:170px}.cbadges li:first-child{flex-basis:100%;max-width:240px}}'
                  '</style>')
    # Pill in a plain trust row (Michigan page): same look and mobile sizing as the .hlite/.hproof Google pill.
    CLEVER_PILL_CSS = ('<style data-head>'
                       '.trust li:has(a.cpill){background:none;padding:0;border:0;box-shadow:none}'
                       '.trust a.gpill.cpill{display:inline-block;background:#fff;color:#1F3C56!important;text-decoration:none;font-weight:600;font-size:15px;padding:8px 14px;border-radius:999px;line-height:1.3}'
                       '.trust a.gpill.cpill .stars{color:#A35F00;letter-spacing:1px}'
                       '.trust a.gpill.cpill:focus-visible{outline:3px solid #fff;outline-offset:3px}'
                       '@media(max-width:860px){.trust a.gpill.cpill{font-size:13px;padding:6px 10px;white-space:nowrap}.trust a.gpill.cpill .stars{letter-spacing:0}}'
                       '</style>')
    def clever_badge():
        # 52px tall to match the Google/BBB/Facebook logo badges (height reserved in CSS, so no layout shift). Plain HTML/CSS, system font, no hosted image.
        # Visible text is kept inside the accessible name; "Ranked" and the new-tab note are screen-reader only.
        return (f'<a class="badge" data-clever="badge" href="{CL_URL}" {CL_NEW}>'
                f'<span class="sr-only">Ranked </span><span class="cb-n">{CL_RANK}</span> '
                f'<span class="cb-t">Cash Home Buyers in Michigan</span> <span class="cb-s">Clever &middot; {esc(CL["short_date"])}</span>{CL_SR}</a>')
    def clever_pill():
        # Same .gpill class as the Google pill, so font, padding, line-height and mobile nowrap match and the heights are equal.
        return (f'<a class="gpill cpill" data-clever="pill" href="{CL_URL}" {CL_NEW}><span class="stars" aria-hidden="true">&#9733;</span> '
                f'#{CL["rank"]} in Michigan &middot; Clever, {esc(CL["short_date"])}{CL_SR}</a>')
    def clever_badges():
        # Clever's official 2026 Top Cash Home Buyer badges. Same markup Clever's embed gives (a link around the image), image self-hosted.
        # Plain link to Clever's exact market URL (no nofollow, so the backlink counts). width/height reserved: no layout shift.
        items = []
        for b in (CL.get('badges') or []):
            alt = f'Clever 2026 Top Cash Home Buyer badge, {b["market"]}'
            items.append(f'<li><a class="cbl" href="{esc(b["url"])}" {CL_NEW}><img src="/{esc(b["file"])}" width="254" height="157" alt="{esc(alt)}" loading="lazy" decoding="async">{CL_SR}</a>'
                         f'<span class="cbc">{esc(b["caption"])}</span></li>')
        return ('<ul class="cbadges" data-clever="badges" aria-label="Clever 2026 Top Cash Home Buyer badges">' + ''.join(items) + '</ul>') if items else ''
    def clever_form_line():
        return (f'<p class="cform" data-clever="form"><a href="{CL_URL}" {CL_NEW}>Ranked #{CL["rank"]} cash home buyer in Michigan by Clever ({esc(CL["short_date"])}).{CL_SR}</a></p>')
    def clever_note():
        # Michigan page, under the hero. Only the last sentence is the link.
        return (CLEVER_CSS + f'<p class="cnote" data-clever="note">In {esc(CL["month"])}, Clever ranked Fair and Simple Home Offer the {CL_RANK} cash home buyer in Michigan, '
                f'with an overall score of {esc(CL["score"])} based on customer reviews, recent activity and credibility. '
                f'<a href="{CL_URL}" {CL_NEW}>See Clever&rsquo;s Michigan rankings.{CL_SR}</a></p>' + '<div class="cnote" style="padding-top:0">' + clever_badges() + '</div>')
    def clever_recognition():
        if not CL_ON: return ''
        return (CLEVER_CSS + '<section class="wrap pad" data-clever="recognition"><div style="max-width:860px;margin:0 auto"><p class="crec"><strong>Recognition:</strong> '
                f'<a href="{CL_URL}" {CL_NEW}>Ranked the {CL_RANK} cash home buyer in Michigan by Clever ({esc(CL["month"])}).{CL_SR}</a></p>' + clever_badges() + '</div></section>')
    def clever_reviews():
        # Its own labelled region, apart from the Google/Facebook/BBB links. Clever's own review count, not ours.
        if not CL_ON: return ''
        return (CLEVER_CSS + '<section class="wrap pad" data-clever="reviews" aria-labelledby="clever-rank-h"><div class="creviews"><h2 id="clever-rank-h">Clever&rsquo;s Michigan ranking</h2>'
                f'<p><a href="{CL_URL}" {CL_NEW}>Clever ranked us the {CL_RANK} Michigan cash home buyer in {esc(CL["month"])}{CL_SR}</a>, '
                f'based on {CL["reviews"]} reviews across platforms (Clever&rsquo;s count).</p>' + clever_badges() + '</div></section>')
    def trust_list(items):
        # Official logo links share one centered row. Each text chip is its own
        # centered row, so a wide hero column cannot sit a chip beside the logos.
        parts, logos = [], []
        def flush():
            if logos:
                parts.append('<li class="trust-logos">' + ''.join(logos) + '</li>')
                logos.clear()
        for t in items:
            if 'class="badge"' in t:
                logos.append(t)
            else:
                flush()
                parts.append(f'<li>{t}</li>')
        flush()
        return '<ul class="trust">' + ''.join(parts) + '</ul>'
    trust = trust_list(S['trust_badges'])
    trust_clever = (CLEVER_CSS + trust_list([clever_badge()] + list(S['trust_badges']))) if CL_ON else trust
    # Michigan page (Andrew, Dec 16): the same pill as the paid slim-header pages, in place of the 160x91 badge.
    trust_clever_pill = (CLEVER_CSS + CLEVER_PILL_CSS + trust_list([clever_pill()] + list(S['trust_badges']))) if CL_ON else trust
    QC = S.get('_qualifier') or {}
    def consent_box():
        # Legacy hero form (#f): same required consent as every other form.
        return consent_label()
    def stage_boot(ctx, real_flag, src):
        return f'<script>window.FSHO_DEPLOY_CONTEXT="{ctx}";window.FSHO_USE_REAL_ADAPTER="{real_flag}";</script><script>{src}</script>'
    def consent_label():
        # The one consent checkbox every form uses. Required, never pre-checked; check_forms() fails the build without it.
        return (f'<label class="consent" data-consent-size="12"><input type="checkbox" name="consent" required aria-describedby="consent-err">'
                f'<small>{S.get("consent") or ""} {S.get("consent_google") or ""} <a href="/text-messaging-terms/">Text Terms</a> · <a href="/privacy/">Privacy</a></small></label>'
                '<p class="consent-err" id="consent-err" role="alert"></p>')
    def ts_steps(go_label, contact_label):
        # Address-first form (Andrew + Taylor, Nov 23, 2026): Step 1 is the property address only,
        # Step 2 is name, phone, email and the one required consent box right above the button,
        # Step 3 is the qualifying questions (two-stage.js paints them in #ts-ask).
        # One <form>, so check_forms() still sees the required consent box on it. Step 2 starts
        # disabled so its required fields do not block the Step 1 submit; two-stage.js swaps the steps.
        # autocomplete="address-line1" (not street-address) keeps the browser's own autofill menu
        # from covering the Google Places suggestions; addr.js sets it to off once Places attaches.
        # The label names the house being sold (Andrew Collier, Dec 2026) so a mailing address
        # is not what goes in the box. The input name, autocomplete, and submit are unchanged.
        return (
            '<p class="ts-prog" id="ts-prog" aria-live="polite">Step 1 of 3 &middot; Property</p>'
            '<fieldset class="ts-step" id="ts-s1" data-step="1">'
            '<label>Address of the property you want to sell<input name="address" autocomplete="address-line1" required></label>'
            f'<button class="btn btn-o" type="submit">{go_label}</button>'
            '</fieldset>'
            '<fieldset class="ts-step" id="ts-s2" data-step="2" hidden disabled>'
            '<p class="ts-echo"><span class="ts-echo-t"><span>Property</span><b id="ts-addr-echo"></b></span><button type="button" class="ts-back" id="ts-back" aria-label="Edit the property address">Edit</button></p>'
            '<label>Name<input name="name" autocomplete="name" required></label>'
            '<div class="row"><label>Phone<input name="phone" type="tel" autocomplete="tel" inputmode="tel" required></label>'
            '<label>Email<input name="email" type="email" autocomplete="email" required></label></div>'
            + consent_label() +
            f'<button class="btn btn-o" type="submit">{contact_label}</button>'
            '</fieldset>'
        )
    def two_stage_assets(squeeze=False):
        ctx = deploy_context(live)
        real_flag = '1' if os.environ.get('FSHO_USE_REAL_ADAPTER') == '1' else ''
        raw = open(os.path.join(B, 'two-stage.js'), encoding='utf-8').read()
        if squeeze:
            # /test-intake/ only: it has a hard 100 KB budget. js_squeeze drops comments and spaces between tokens.
            src = js_squeeze(raw).replace('</', '<\\/')
        else:
            # Drop blank lines and leading indentation (the file has no template or multi-line strings).
            src = re.sub(r'\n[ \t]+', '\n', re.sub(r'\n\s*\n', '\n', raw.strip())).replace('</', '<\\/')
        return ctx, real_flag, src
    def test_intake():
        ctx, real_flag, src = two_stage_assets(squeeze=True)
        if ctx == 'production':
            return (
                '<section class="wrap pad" id="two-stage"><h1>This page isn\'t in use.</h1>'
                '<p>This page isn\'t used anymore. Call or text '
                f'<a href="tel:{TEL}">{PH}</a>, or <a href="/#offer">start the form on the homepage</a>.</p>'
                '<p class="fine">If you want an offer, use the homepage form or call us.</p></section>'
            )
        return (
            '<section class="wrap pad" id="two-stage"><h1>This page isn\'t in use.</h1>'
            '<p class="fine">Test mode only. Needs ?test=1. This page stays noindex.</p>'
            '<p id="ts-off" hidden>Test mode is off. Production builds cannot enable it, and other builds need ?test=1.</p>'
            '<div id="ts-app" hidden><form id="ts-form" action="#" method="post">'
            '<div class="lead-h"><strong>Stage 1</strong><span>Address first, then contact info. This only saves the info.</span></div>'
            + ts_steps('Continue', 'Save this info') +
            '</form>'
            '<div id="ts-sorry"></div><div id="ts-followup"></div><div id="ts-thanks"></div><div id="ts-ask"></div>'
            '<h2 id="ts-trace-title">Step trace</h2><p id="ts-summary" data-google="not-loaded" data-downstream="" data-priority=""></p>'
            '<p id="ts-error" hidden role="alert"></p><p id="ts-events"></p><ol id="ts-trace"></ol></div>'
            '<style>'
            '#ts-app{max-width:32rem}'
            '#ts-form label{display:block;font-weight:700;font-size:14px;margin:14px 0 0;color:var(--n)}'
            '#ts-form input{display:block;width:100%;margin-top:6px;padding:14px 16px;border:1.5px solid #c8d1da;border-radius:12px;font-size:16px;background:#fff}'
            '#ts-form input:focus{outline:2px solid var(--o);border-color:var(--o)}'
            '#ts-form .btn{width:100%;margin-top:16px;min-height:48px}'
            '#ts-app h2{font-size:1.35rem;margin:18px 0 10px}'
            '#ts-app .qo{display:block;width:100%;text-align:left;margin:0 0 10px;min-height:48px;padding:14px 16px;border-radius:12px}'
            '#ts-abandon{display:block;width:100%;margin-top:4px;min-height:44px;font-weight:700}'
            '#ts-summary{font-size:15px;line-height:1.4}'
            '#ts-trace{margin:8px 0 0;padding-left:1.2em}'
            '#ts-trace li{margin:8px 0}'
            '#ts-form label.consent input{display:inline-block;width:12px;height:12px;min-height:0;margin:0;padding:0;border:0;border-radius:2px;flex:0 0 auto}'
            '@media(max-width:860px){#two-stage{padding-bottom:104px}}'
            '</style>'
            f'{stage_boot(ctx, real_flag, src)}</section>'
        )
    def qualifier_form():
        cfg = {k: QC[k] for k in ('id', 'version', 'start', 'result', 'endings') if k in QC}
        cfg['questions'] = [{k: v for k, v in x.items() if not k.startswith('_')} for x in QC['questions']]
        cfg['consent'] = {k: QC['consent'][k] for k in ('enabled', 'field', 'text')}
        qjs = open(os.path.join(B, 'qualifier.js'), encoding='utf-8').read().strip()
        data = json.dumps(cfg, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
        return (f'<div class="lead qf" id="qf"><div class="qbar" role="progressbar" aria-label="Progress"><i></i></div><div class="qbox" aria-live="polite">'
                f'<noscript><p>Please call or text <a href="tel:{TEL}">{PH}</a> and we\'ll finish this together.</p></noscript></div>'
                f'<p class="fine">Prefer to talk? Call/text <a href="tel:{TEL}">{PH}</a></p></div>'
                f'<script type="application/json" id="qcfg">{data}</script><script>{qjs}</script>')
    def field_html(x):
        attrs = [f'name="{x["name"]}"', f'type="{x["type"]}"']
        if x.get('autocomplete'): attrs.append(f'autocomplete="{esc(x["autocomplete"])}"')
        if x.get('placeholder'): attrs.append(f'placeholder="{esc(x["placeholder"])}"')
        if x.get('required'): attrs.append('required')
        return f'<label>{x["label"]}<input {" ".join(attrs)}></label>'
    def fields_html(xs):
        out, i = [], 0
        while i < len(xs):
            pair = xs[i].get('pair')
            if pair and i + 1 < len(xs) and xs[i + 1].get('pair') == pair:
                out.append('<div class="row">' + field_html(xs[i]) + field_html(xs[i + 1]) + '</div>'); i += 2
            else:
                out.append(field_html(xs[i])); i += 1
        return ''.join(out)
    def form():
        fields = S.get('form1_fields') or []
        s1 = fields_html([x for x in fields if x.get('step') == 1])
        s2 = fields_html([x for x in fields if x.get('step') == 2])
        return f'''<form class="lead" id="f" action="/step-2/" method="post" novalidate>
<div class="lead-h"><strong>Get your fair cash offer</strong><span>Takes about 60 seconds. No obligation.</span></div>
<ol class="steps-ind"><li class="on">1. Property</li><li>2. Contact</li></ol>
<input type="hidden" name="gclid"><input type="hidden" name="utm_campaign"><input type="hidden" name="utm_term"><input type="hidden" name="utm_source"><input type="hidden" name="utm_medium"><input type="hidden" name="form_id" value="1"><fieldset class="s1">{s1}
<button type="button" class="btn btn-o nx">Get My Offer &rarr;</button></fieldset>
<fieldset class="s2" hidden>{s2}
{consent_box()}
<button class="btn btn-o">Send Me My Offer</button><button type="button" class="bk">&larr; Back</button></fieldset>
<p class="fine">🔒 Your info stays private. Or call/text <a href="tel:{TEL}">{PH}</a></p></form>'''
    def step2():
        f = ''
        for x in S['step2_fields']:
            if x['type'] == 'select': f += f'<label>{x["label"]}<select name="{x["name"]}"><option value="">Choose…</option>' + ''.join(f'<option>{o}</option>' for o in x['options']) + '</select></label>\n'
            else: f += f'<label>{x["label"]}<textarea name="{x["name"]}" rows="3"></textarea></label>\n'
        return ('<form class="lead step2" action="/thank-you/" method="post" novalidate><input type="hidden" name="form_id" value="6"><input type="hidden" name="address"><input type="hidden" name="phone"><input type="hidden" name="email">\n'
                '<div class="lead-h"><strong>Almost done: tell us about the house</strong><span>Optional details help us make a more accurate offer faster.</span></div>\n'
                + f + consent_label() + f'<button class="btn btn-o">Submit Details</button><p class="fine">Prefer to talk? Call/text <a href="tel:{TEL}">{PH}</a></p></form>')
    def testis(lst):
        bits = []
        for t in lst:
            quote = t['quote']
            url = t.get('source_url') or ''
            if url:
                quote = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{quote}</a>'
            bits.append(f'<blockquote class="testi">“{quote}”<cite>{t["name"]}</cite></blockquote>')
        return ''.join(bits)
    def reviewsh(lst):
        bits = []
        for t in lst:
            cite = t['name']
            extra = ' · '.join(x for x in (t.get('source'), t.get('date')) if x)
            if extra: cite += ' · ' + extra
            bits.append(f'<blockquote class="testi">“{t["quote"]}”<cite>{cite}</cite></blockquote>')
        return ''.join(bits)
    def faqh(items, n=99): return '<div class="faq">' + ''.join(f'<details><summary>{f["q"]}</summary><p>{f["a"]}</p></details>' for f in items[:n]) + '</div>'
    def cta(h=None, href='#offer'):
        # href is #offer on pages that render the hero form, and /#offer everywhere else.
        c = S['cta']; return f'<section class="band"><div class="wrap"><h2>{h or c["heading"]}</h2><p>{c["text"]}</p><a class="btn btn-o" href="{href}">{c["button"]}</a> <a class="btn btn-w" href="tel:{TEL}">Call {PH}</a></div></section>'
    def public_intake(bias='', cform=False):
        ctx, real_flag, src = two_stage_assets()
        return (
            '<div class="lead" id="two-stage"><div id="ts-app" data-public="1"><form id="ts-form" action="#" method="post">'
            '<div class="lead-h"><strong>Get your fair cash offer</strong><span>Takes about 60 seconds. No obligation.</span></div>'
            + ts_steps('Get My Offer &rarr;', 'Continue &rarr;') +
            f'<p class="fine">Your info stays private. Or call/text <a href="tel:{TEL}">{PH}</a></p></form>'
            '<div id="ts-sorry"></div><div id="ts-followup"></div><div id="ts-thanks"></div><div id="ts-ask"></div>'
            '<p id="ts-error" hidden role="alert"></p>'
            '<p id="ts-summary" hidden data-google="not-loaded" data-downstream="" data-priority=""></p>'
            '<p id="ts-events" hidden></p><ol id="ts-trace" hidden></ol></div>'
            + ((CLEVER_CSS + clever_form_line()) if (cform and CL_ON) else '')
            + stage_boot(ctx, real_flag, src) + addr_boot(S, live, bias) + sticky_guard() + '</div>'
        )
    PF = S.get('proof') or {}
    def g_rating_text():
        # Verified Google Business Profile figures from site.json "proof". Update only from the live listing.
        # google_count empty/null = no verified count on hand: show the rating only, never a guessed number.
        n = PF.get('google_count')
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            return f'<b>{PF["google_rating"]}</b> from {n} Google reviews'
        return f'<b>{PF["google_rating"]}</b> rating in Google reviews'
    PROOF_CSS = ('<style data-head>.hproof{margin:16px 0 0}.hproof-row{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}'
                 '.hproof .gpill{display:inline-block;background:#fff;color:#1F3C56!important;text-decoration:none;font-weight:600;font-size:15px;padding:8px 14px;border-radius:999px;line-height:1.3}'
                 '.hproof .gpill .stars{color:#A35F00;letter-spacing:1px}.hproof .gpill b{font-weight:800}'
                 '.hproof a.bbb,.hproof a.badge{display:inline-flex;align-items:center;line-height:0}.hproof a.bbb img,.hproof a.badge img{height:46px;width:auto;display:block}'
                 '.hproof blockquote{margin:12px 0 0;padding:0 0 0 12px;border-left:3px solid #ffd2b8;font-size:16px;line-height:1.45;color:#fff;font-style:italic}'
                 '.hproof cite{display:block;font-style:normal;font-size:14px;margin-top:4px;color:#e8eef4}.hproof cite a{color:#ffd2b8}'
                 '.hproof .hvid{display:inline-block;margin-top:8px;font-size:14px;font-weight:700;color:#ffd2b8}'
                 '.hero.hasproof .eyebrow{color:#ffd2b8!important}'
                 '@media(max-width:860px){.hero.hasproof{padding:14px 0}.hero.hasproof .eyebrow{display:none}.hero.hasproof h1{font-size:26px;margin:0 0 6px}'
                 '.hero.hasproof .lede{font-size:15px;margin:0}.hero.hasproof .hg{gap:12px}.hproof{margin:10px 0 0}.hproof-row{gap:8px 10px}.hproof .gpill{font-size:13px;padding:6px 10px;white-space:nowrap}.hproof .gpill .stars{letter-spacing:0}'
                 '.hproof a.bbb img,.hproof a.badge img{height:38px}.hproof blockquote{font-size:14px;margin-top:8px}.hproof cite{font-size:13px}.hproof .hvid{font-size:13px;margin-top:4px}'
                 '.hero.hasproof#offer{padding-bottom:96px}}</style>')
    def proof_block(video=True, pill=False):
        # Google stars + BBB A+ seal + one real Google review, word for word, all linked to their sources.
        # The video opens on YouTube on click; nothing heavy loads above the fold.
        r, v = PF['review'], PF.get('video') or {}
        vid = (f'<a class="hvid" href="https://www.youtube.com/watch?v={esc(v["id"])}" target="_blank" rel="noopener noreferrer">&#9654; {v["label"]}'
               '<span class="sr-only"> (video, opens in a new tab)</span></a>') if (v.get('id') and video) else ''
        # Keep the existing Facebook profile badge from trust_badges beside the BBB seal.
        fb = ''.join(t for t in S['trust_badges'] if 'facebook.com' in t)
        return (PROOF_CSS + '<div class="hproof"><div class="hproof-row">'
                f'<a class="gpill" href="{esc(PF["google_url"])}" target="_blank" rel="noopener noreferrer"><span class="stars" aria-hidden="true">&#9733;&#9733;&#9733;&#9733;&#9733;</span> {g_rating_text()}<span class="sr-only"> (opens in a new tab)</span></a>'
                + (clever_pill() if pill else '') +
                f'<a class="bbb" href="{esc(PF["bbb_url"])}" target="_blank" rel="noopener noreferrer"><img src="{PF["bbb_img"]}" alt="BBB Accredited Business, {PF["bbb_rating"]} rating" width="160" height="112"></a>'
                + fb + '</div>'
                f'<blockquote>&ldquo;{esc(r["quote"])}&rdquo;<cite>&mdash; {esc(r["name"])}, <a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">{r["source"]}<span class="sr-only"> (opens in a new tab)</span></a></cite></blockquote>'
                + vid + '</div>')
    def proof_band():
        # Below-the-form trust band: the same verified Google rating, BBB A+ seal and word-for-word
        # Google review as proof_block(), plus phone and the office address from site.json entity.
        # Static images only (lazy, with width/height); no widget or iframe.
        r = PF['review']
        addr = address_line(S)
        return ('<section class="pband"><div class="wrap pad"><h2 class="c">Why families call us</h2>'
                '<div class="pband-row">'
                f'<a class="gpill" href="{esc(PF["google_url"])}" target="_blank" rel="noopener noreferrer"><span class="stars" aria-hidden="true">&#9733;&#9733;&#9733;&#9733;&#9733;</span> {g_rating_text()}<span class="sr-only"> (opens in a new tab)</span></a>'
                f'<a class="bbb" href="{esc(PF["bbb_url"])}" target="_blank" rel="noopener noreferrer"><img src="/bbb-white.webp" alt="BBB Accredited Business, {PF["bbb_rating"]} rating" width="160" height="112" loading="lazy" decoding="async"><span class="sr-only"> (opens in a new tab)</span></a>'
                '</div>'
                f'<blockquote class="testi">&ldquo;{esc(r["quote"])}&rdquo;<cite>&mdash; {esc(r["name"])}, <a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">{r["source"]}<span class="sr-only"> (opens in a new tab)</span></a></cite></blockquote>'
                f'<p class="c pband-c">Call or text <a href="tel:{TEL}">{PH}</a>' + (f' &middot; <span class="pband-a">{addr}</span>' if addr else '') + '</p>'
                '</div></section>')
    LITE_CSS = ('<style data-head>.hlite{margin:14px 0 0}.hlite .hproof-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}'
                '.hlite .gpill{display:inline-block;background:#fff;color:#1F3C56!important;text-decoration:none;font-weight:600;font-size:15px;padding:8px 14px;border-radius:999px;line-height:1.3}'
                '.hlite .gpill .stars{color:#A35F00;letter-spacing:1px}.hlite .gpill b{font-weight:800}'
                '.hlite a.bbb{display:inline-flex;align-items:center;line-height:0}.hlite a.bbb img{height:44px;width:auto;display:block}'
                '.hline{margin:10px 0 0;font-size:16px;font-weight:700;color:#fff}'
                '.hq{grid-column:1/-1;max-width:860px;margin:0 auto}.hq blockquote{margin:0;padding:0 0 0 14px;border-left:3px solid #ffd2b8;font-size:17px;line-height:1.45;color:#fff;font-style:italic}'
                '.hq cite{display:block;font-style:normal;font-size:14px;margin-top:6px;color:#e8eef4}.hq cite a{color:#ffd2b8}'
                '@media(max-width:860px){.hlite{margin:10px 0 0}.hlite .gpill{font-size:13px;padding:6px 10px;white-space:nowrap}.hlite .gpill .stars{letter-spacing:0}.hlite a.bbb img{height:36px}'
                '.hline{font-size:14px;margin:8px 0 0}.hq blockquote{font-size:14px}.hq cite{font-size:13px}.hero.hlite .lede{margin:0}}</style>')
    def proof_lite(line, pill=False):
        # Compact trust for the form: verified Google rating pill + BBB A+ seal + the "as-is" line.
        # The one real review (site.json proof.review, word for word) renders below the form via review_below().
        return (LITE_CSS + '<div class="hlite"><div class="hproof-row">'
                f'<a class="gpill" href="{esc(PF["google_url"])}" target="_blank" rel="noopener noreferrer"><span class="stars" aria-hidden="true">&#9733;&#9733;&#9733;&#9733;&#9733;</span> {g_rating_text()}<span class="sr-only"> (opens in a new tab)</span></a>'
                + (clever_pill() if pill else '') +
                f'<a class="bbb" href="{esc(PF["bbb_url"])}" target="_blank" rel="noopener noreferrer"><img src="{PF["bbb_img"]}" alt="BBB Accredited Business, {PF["bbb_rating"]} rating" width="160" height="112"><span class="sr-only"> (opens in a new tab)</span></a>'
                '</div>' + (f'<p class="hline">{line}</p>' if line else '') + '</div>')
    def proof_quote():
        # The one real Google review (site.json proof.review), word for word, for a light page section.
        r = PF['review']
        return (f'<blockquote class="testi">&ldquo;{esc(r["quote"])}&rdquo;<cite>&mdash; {esc(r["name"])}, '
                f'<a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">{r["source"]}'
                '<span class="sr-only"> (opens in a new tab)</span></a></cite></blockquote>')
    def review_below(top=False):
        # top=True (hero_review_top pages): the same review renders in the headline column, above the
        # form, instead of below it. It is still the one site.json proof.review, word for word.
        # The quote rules live here so a page can show the review without the lite proof CSS.
        r = PF['review']
        css = ('<style data-head>.hq blockquote{margin:0;padding:0 0 0 14px;border-left:3px solid #ffd2b8;font-size:17px;line-height:1.45;color:#fff;font-style:italic}'
               '.hq cite{display:block;font-style:normal;font-size:14px;margin-top:6px;color:#e8eef4}.hq cite a{color:#ffd2b8}'
               '.hq.hq-top{margin:12px 0 0;max-width:none}'
               '@media(max-width:860px){.hq.hq-top{margin:8px 0 0}.hq.hq-top blockquote{font-size:14px;line-height:1.4}}</style>') if top else ''
        return (css + f'<div class="hq{" hq-top" if top else ""}"><blockquote>&ldquo;{esc(r["quote"])}&rdquo;<cite>&mdash; {esc(r["name"])}, <a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">{r["source"]}<span class="sr-only"> (opens in a new tab)</span></a></cite></blockquote></div>')
    def video_lite():
        # Click-to-load YouTube facade: local WebP thumbnail + play button, no iframe and no YouTube
        # request until the visitor clicks. The shared click handler in app.js swaps in the
        # youtube-nocookie iframe. The fixed 16:9 box keeps the layout from shifting on click.
        v = PF.get('video') or {}
        if not v.get('id'): return ''
        vid = esc(v['id']); title = esc(v.get('title') or 'Seller video')
        return ('<section class="wrap pad vlite-s"><h2 class="c">Hear a seller&rsquo;s story</h2>'
                '<style data-head>.vlite-box{aspect-ratio:16/9;max-width:640px;margin:0 auto;border-radius:12px;overflow:hidden;background:#000}'
                '.vlite-box button.vid{aspect-ratio:auto;height:100%;border-radius:0}.vlite-box button.vid img{aspect-ratio:auto;height:100%;object-fit:cover}'
                '.vlite-box .vidf{aspect-ratio:auto;height:100%;border-radius:0;display:block}'
                '.vlite-box button.vid i{display:grid;place-items:center;width:68px;height:68px;border-radius:50%;background:#B94F19;color:#fff;font-style:normal;font-size:28px;text-shadow:none;padding-left:4px;box-shadow:0 4px 16px #0006}'
                '.vlite-box button.vid:focus-visible{outline:3px solid #ffd2b8;outline-offset:-6px}.vlite-cap{max-width:640px;margin:10px auto 0;font-size:15px;color:#445}</style>'
                f'<div class="vlite-box"><button type="button" class="vid" data-yt="{vid}" aria-label="Play video: {title}">'
                '<img loading="lazy" decoding="async" src="/video-veteran-960.webp" srcset="/video-veteran-480.webp 480w, /video-veteran-960.webp 960w" sizes="(max-width:700px) 92vw, 640px" alt="" width="960" height="540">'
                '<span aria-hidden="true"><i>&#9654;</i></span></button></div>'
                f'<p class="vlite-cap c">{esc(v.get("title") or "")}</p>'
                f'<noscript><p class="c"><a href="https://www.youtube.com/watch?v={vid}" target="_blank" rel="noopener noreferrer">Watch on YouTube<span class="sr-only"> (opens in a new tab)</span></a></p></noscript>'
                '</section>')
    NS = S.get('next_steps') or {}
    # The redirect is armed only when the next-steps page is part of this build: a draft page is
    # left out of production, so production keeps the in-place thanks screen until it is published.
    ns_slug = str(NS.get('path') or '').strip('/')
    NS_ON = bool(NS.get('enabled')) and any(p.get('slug') == ns_slug and (include_drafts or not p.get('draft')) for p in pages)
    def vtt_lines(rel):
        fp = os.path.join(C, 'video', rel[len('/video/'):]) if rel else ''
        if not fp or not os.path.isfile(fp): return []
        out = []
        for blk in re.split(r'\n\s*\n', open(fp, encoding='utf-8').read().replace('\r', '')):
            ls = [l for l in blk.strip().split('\n') if l and '-->' not in l and not l.startswith('WEBVTT') and not l.strip().isdigit()]
            if ls: out.append(' '.join(x.strip() for x in ls))
        return out
    BCV = S.get('before_call_video') or {}
    def before_call_js():
        """The "Before your call" pop-up rides with the Calendly embed: it opens on calendly.event_scheduled.
        before_call_video.enabled false leaves it out of the page entirely."""
        if BCV.get('enabled') is not True: return ''
        cfg = {k: BCV.get(k) or '' for k in ('title', 'lede', 'mp4', 'webm', 'vtt', 'poster')}
        cfg.update(width=int(BCV.get('width') or 1280), height=int(BCV.get('height') or 720), duration_s=int(BCV.get('duration_s') or 0))
        return re.sub(r'\n\s*\n', '\n', inline_js('before-call.js', '__BCV_CFG__', cfg))
    def next_steps_block():
        v = NS.get('video') or {}
        ph, tel = esc(NS.get('call_from') or ''), esc(NS.get('call_from_tel') or '')
        w, h = int(v.get('width') or 1280), int(v.get('height') or 720)
        track = (f'<track kind="captions" srclang="en" label="English" src="{esc(v["vtt"])}"' + (' default' if v.get('captions_default') else '') + '>') if v.get('vtt') else ''
        srcs = (f'<source src="{esc(v["webm"])}" type="video/webm">' if v.get('webm') else '') + f'<source src="{esc(v["mp4"])}" type="video/mp4">'
        tx = vtt_lines(v.get('vtt') or '')
        # Transcript paragraphs: join caption lines into sentences.
        tx_html = ''
        if tx:
            words = ' '.join(tx)
            # A sentence ends at . ! or ? followed by a space or the end, so "fsho.co" stays inside its sentence.
            sents = re.findall(r'(?:[^.!?]|[.!?](?=\S))+[.!?]+(?=\s|$)|(?:[^.!?]|[.!?](?=\S))+$', words)
            tx_html = '<details class="ns-tx"><summary>Read what Sarah says</summary>' + ''.join(f'<p>{esc(x.strip())}</p>' for x in sents if x.strip()) + '</details>'
        mins = int(NS.get('booking_minutes') or 15)
        utm = NS.get('booking_utm') or {}
        link = NS['booking_url'] + ('?' + '&'.join(f'{k}={urllib.parse.quote(str(x))}' for k, x in utm.items()) if utm else '')
        cfg = {'booking_url': NS['booking_url'], 'phone_param': NS.get('booking_phone_param') or '', 'utm': utm}
        css = ('<style data-head>.mbar{display:none!important}'
               '.ns-hero{background:linear-gradient(135deg,#1F3C56,#2d5577);color:#fff;padding:28px 0 22px}.ns-hero h1{color:#fff;margin:.1em 0 .25em}.ns-hero .lede{margin:0;font-size:18px;color:#e8eef4}'
               '.ns-hero .eyebrow{color:#ffd2b8!important}.ns-main{max-width:820px;margin:0 auto;padding:22px 16px 8px}'
               '.ns-vbox{position:relative;aspect-ratio:16/9;background:#0d1b28;border-radius:14px;overflow:hidden;box-shadow:0 6px 24px #0003}'
               '.ns-vbox video{display:block;width:100%;height:100%;object-fit:cover;background:#0d1b28}'
               '.ns-btn{position:absolute;left:50%;bottom:14%;transform:translateX(-50%);display:inline-flex;align-items:center;gap:10px;min-height:52px;padding:12px 22px;border:2px solid #fff;border-radius:999px;background:#B8501C;color:#fff;font:800 18px/1.1 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;cursor:pointer;box-shadow:0 4px 18px #0007}'
               '.ns-btn:hover{background:#9c4317}.ns-btn:focus-visible{outline:3px solid #ffd2b8;outline-offset:3px}.ns-btn svg{width:24px;height:24px;flex:none}'
               '.ns-btn[hidden]{display:none}'
               '.ns-sbar{min-height:66px;padding-top:10px}.ns-nojs{margin:6px 0 0;text-align:center;font-weight:700;color:#1F3C56}'
               '#ns-sound{position:static;transform:none;display:flex;justify-content:center;width:100%;margin:0;border-radius:12px;border:0;min-height:56px;font-size:19px}#ns-sound[hidden]{display:none}'
               '.ns-vbox.js.muted video{cursor:pointer}'
               '.ns-call{margin:18px 0 6px;padding:18px;border-radius:14px;background:#fff4ee;border:2px solid #f3c9b1;text-align:center}'
               '.ns-call p{margin:0 0 8px;font-weight:700;font-size:18px;color:#1F3C56}.ns-tel{display:inline-block;background:#1F3C56;color:#fff;font-size:22px;font-weight:800;padding:14px 22px;border-radius:12px;text-decoration:none;min-height:48px}'
               '.ns-tel:focus-visible{outline:3px solid #B8501C;outline-offset:3px}.ns-call .fine{font-weight:400;font-size:15px;color:#3c4650;margin:10px 0 0}'
               '.ns-callnow{display:inline-flex;align-items:center;justify-content:center;gap:8px;margin:14px 0 0;min-height:52px;padding:14px 26px;border-radius:12px;background:#B8501C;color:#fff;font-size:20px;font-weight:800;text-decoration:none}'
               '.ns-callnow:hover{filter:brightness(.93)}.ns-callnow:focus-visible{outline:3px solid #1F3C56;outline-offset:3px}'
               '.ns-callnow-wrap{text-align:center;margin:18px 0 0}'
               '.ns-tx{margin:12px 0 0;font-size:16px}.ns-tx summary{cursor:pointer;font-weight:700;color:#1F3C56;padding:8px 0}.ns-tx p{margin:.4em 0}'
               '.ns-book{padding:34px 16px 44px}.ns-book h2{margin-top:0}.ns-cal{max-width:1000px;margin:16px auto 0;height:720px;border-radius:14px;background:#fff;border:1px solid #dde3e9;display:grid;place-items:center;overflow:hidden}'
               '.ns-cal.on{display:block}.ns-cal.on .ns-fb{display:none}.ns-frame{display:block;width:100%;height:100%;border:0}'
               '.ns-alt{text-align:center;font-size:15px;margin:12px 0 0}#ns-booked{max-width:820px;margin:14px auto 0;padding:14px 18px;border-radius:12px;background:#e9f6ee;border:1px solid #9fd3b3;color:#14532d;font-weight:700;text-align:center}'
               # Booked state after a Calendly redirect (html.ns-bk set in <head> by booked-head.js, so first paint is right).
               '.ns-bk-on{display:none}html.ns-bk .ns-bk-on{display:inline}html.ns-bk .ns-bk-off,html.ns-bk .ns-cal,html.ns-bk .ns-alt{display:none}'
               'html.ns-bk #ns-booked[hidden]{display:block}html.ns-framed body>header,html.ns-framed body>footer,html.ns-framed .ns-hero,html.ns-framed .ns-main{display:none}'
               '@media (min-width:760px){.ns-hero{padding:40px 0 30px}.ns-main{padding-top:30px}}'
               '@media (max-width:520px){.ns-btn{font-size:16px;min-height:48px;padding:10px 16px}.ns-cal{height:1040px}}</style>')
        spk = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="currentColor" d="M3 9v6h4l5 4V5L7 9H3zm13.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/></svg>'
        tri = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="currentColor" d="M8 5v14l11-7z"/></svg>'
        return (css
            + '<section class="ns-hero"><div class="wrap"><p class="eyebrow"><span class="ns-bk-off">Got it. Your info is in.</span><span class="ns-bk-on">You&rsquo;re booked.</span></p><h1>Here&rsquo;s what happens next</h1>'
            + '<p class="lede">Sarah, our AI assistant, explains it in about a minute.</p></div></section>'
            + '<section class="ns-main" aria-labelledby="ns-vt"><h2 id="ns-vt" class="sr-only">Video: what happens next</h2>'
            + f'<div class="ns-vbox" id="ns-vbox"><video id="ns-v" controls playsinline preload="metadata" width="{w}" height="{h}" poster="{esc(v["poster"])}" aria-label="Sarah explains what happens next">{srcs}{track}'
            + f'<a href="{esc(v["mp4"])}">Watch the video</a></video>'
            + '</div>'
            # Below the video, not on it: the video has burned-in captions along the bottom. The slot keeps
            # its height from first paint, so showing the button never moves the page (no layout shift).
            + f'<div class="ns-sbar"><button type="button" class="ns-btn" id="ns-sound" hidden data-play="{esc(tri)}" data-sound="{esc(spk)}">{spk}<span>Tap for sound</span></button>'
            + '<noscript><p class="ns-nojs">Press play on the video to watch with sound.</p></noscript></div>'
            + '<p id="ns-live" class="sr-only" aria-live="polite"></p>'
            + f'<div class="ns-call"><p>Watch for our call or text from</p><a class="ns-tel" href="tel:{tel}">{ph}</a>'
            + f'<div><a class="ns-callnow" href="tel:{tel}">Call Now {ph}</a></div>'
            + '<p class="fine">Save it in your phone so you know it&rsquo;s us.</p></div>'
            + tx_html + '</section>'
            + '<section class="alt ns-book" id="book" aria-labelledby="ns-bt"><div class="wrap"><h2 class="c" id="ns-bt"><span class="ns-bk-off">Don&rsquo;t want to wait? Pick a time.</span><span class="ns-bk-on">You&rsquo;re on the calendar</span></h2>'
            + f'<p class="c ns-bk-off">Choose a {mins}-minute phone call that works for you.</p>'
            + f'<div class="ns-cal" id="ns-cal"><a class="btn btn-o ns-fb" href="{esc(link)}" target="_blank" rel="noopener">Open the calendar<span class="sr-only"> (opens in a new tab)</span></a></div>'
            + '<p id="ns-booked" hidden>Your call is booked.</p>'
            + f'<p class="ns-callnow-wrap ns-bk-off"><a class="ns-callnow" href="tel:{tel}">Call Now {ph}</a></p>'
            + f'<p class="ns-alt">Calendar not loading? <a href="{esc(link)}" target="_blank" rel="noopener">Open it in a new tab<span class="sr-only"> (opens in a new tab)</span></a> or call <a href="tel:{tel}">{ph}</a>.</p>'
            + '</div></section>'
            # md() splits the page body on blank lines, so the inlined script must not contain any.
            + re.sub(r'\n\s*\n', '\n', inline_js('next-steps.js', '__NEXT_STEPS_CFG__', cfg))
            + before_call_js())
    PZ = json.load(open(os.path.join(C, 'personalize.json'), encoding='utf-8'))
    def inline_head_js(name):
        src = open(os.path.join(B, name), encoding='utf-8').read().strip()
        return '<script>' + src.replace('</script', '<\\/script') + '</script>'
    def inline_js(name, token, data):
        src = open(os.path.join(B, name), encoding='utf-8').read().strip()
        blob = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
        return '<script>' + src.replace(token, blob).replace('</script', '<\\/script') + '</script>'
    MBAR = '<script>' + open(os.path.join(B, 'mbar.js'), encoding='utf-8').read().strip().replace('</script', '<\\/script') + '</script>'
    def hero_slots(personalize):
        # Seller personalization (hero-pre.js runs before first paint). The server HTML keeps the page's
        # own H1 and lede; the slots below stay hidden unless there is something to show.
        data = {"cp": PZ['city_params'], "ct": PZ['city_line']}
        if personalize:
            data["src"] = PZ['sources']
            data["b"] = [{"id": b['id'], "m": b['match'], "h": b['h1'], "s": b['sub']} for b in PZ['buckets']]
        return ('<p class="hcity" hidden></p>'
                '<div class="ts-resume" role="region" aria-label="Pick up where you left off" hidden>'
                '<p><b>Welcome back.</b> Pick up where you left off with <span class="ts-resume-a"></span>?</p>'
                '<button type="button" class="btn btn-o ts-resume-go">Continue</button>'
                '<button type="button" class="ts-resume-over">Start over</button></div>'
                + inline_js('hero-pre.js', '__FSHO_P__', data))
    def hero(h, sub, intake=False, bias='', compact=False, rating=False, proof=False, personalize=False, eyebrow=None, lite=False, trust_line='', pvideo=True, review_top=False, beat='', cl=()):
        # cl: which Clever pieces this page shows: 'badge' (trust logos row), 'pill' (next to the Google pill; on plain trust-row pages like Michigan, its own row above the logos), 'form' (line under the form).
        cl = cl if CL_ON else ()
        panel = public_intake(bias, cform='form' in cl) if intake else form()
        if rating:
            panel = (f'<div class="hrate"><a href="{esc(PF["google_url"])}" target="_blank" rel="noopener noreferrer">'
                     f'<span class="stars" aria-hidden="true">&#9733;&#9733;&#9733;&#9733;&#9733;</span> {g_rating_text()}</a></div>' + panel)
            panel = f'<div class="hform">{panel}</div>'
        cls = 'hero compact' if compact else 'hero'
        if proof or lite: cls += ' hasproof'
        if lite: cls += ' hlite'
        badges = (PROOF_CSS + proof_lite(trust_line, 'pill' in cl)) if lite else (proof_block(pvideo, 'pill' in cl) if proof else (trust_clever if 'badge' in cl else (trust_clever_pill if 'pill' in cl else trust)))
        below = review_below() if lite else ''
        if 'pill' in cl and (lite or proof): badges = CLEVER_CSS + badges
        if review_top and lite:
            badges, below = badges + review_below(top=True), ''
        elif review_top and not proof:
            # Homepage: keep the trust badges, and put the same review in the headline column.
            badges = badges + review_below(top=True)
        # Sibling of .lede, not a child: a keyword swap sets .lede textContent and would erase
        # a sentence that lived inside it. Pages without hero_beat emit nothing here.
        beat_html = ('<style data-head>.hbeat{font-size:20px;font-weight:800;line-height:1.35;margin:.4em 0 0}'
                     '@media(max-width:860px){.hero .hbeat{font-size:15px}}</style>'
                     f'<p class="hbeat"><strong>{esc(beat)}</strong></p>') if beat else ''
        return f'<section class="{cls}" id="offer"><div class="wrap hg"><div><p class="eyebrow">{eyebrow or S["hero_eyebrow"]}</p><h1>{h}</h1><p class="lede">{sub}</p>{beat_html}{hero_slots(personalize) if intake else ""}{badges}</div>{panel}{below}</div></section>'
    sits = '<div class="grid3">' + ''.join(f'<div class="card"><div class="ic">{x["icon"]}</div><h3>{x["title"]}</h3><p>{x["text"]}</p></div>' for x in S['situations']) + '</div>'
    # State pages (Dec 7, 2026): one row of situation links instead of the shared 6-card grid, so each state page's
    # own local section carries the copy (lower cross-page overlap) and the situation pages get inbound links.
    def sit_links(s):
      return ('<style data-head>.sitl{display:flex;flex-wrap:wrap;justify-content:center;gap:10px;list-style:none;padding:0;margin:18px auto 0;max-width:900px}'
                 '.sitl a{display:inline-block;padding:10px 16px;border:2px solid var(--n);border-radius:999px;font-weight:700;text-decoration:none;color:var(--n)}'
                 '.sitl a:hover,.sitl a:focus-visible{background:var(--n);color:#fff}</style><ul class="sitl">'
                 + ''.join(f'<li><a href="{h}">{t}</a></li>' for t, h in ((f'Inherited house in {s}', '/selling-an-inherited-house/'), (f'Probate in {s}', '/selling-a-house-in-probate/'),
                     (f'Facing foreclosure in {s}', '/stop-foreclosure/'), (f'Tenants in place in {s}', '/selling-a-house-with-tenants/'), (f'Divorce in {s}', '/selling-a-house-in-divorce/'),
                     (f'{s} house needs repairs: sell as-is', '/sell-your-house-as-is/'), (f'Need to sell fast in {s}', '/sell-your-house-fast/'))) + '</ul>')
    def state_steps(s):
        out = []
        for x in S['steps']:
            t, tx = x['title'], x['text']
            if x['n'] == 1: t = f'Tell us about your {s} house'
            if x['n'] == 2: tx = tx.replace('We evaluate the property', f'We evaluate the property in {s}')
            out.append(f'<div class="card"><b>{x["n"]}</b><h3>{t}</h3><p>{tx}</p></div>')
        return '<div class="grid3 steps">' + ''.join(out) + '</div>'
    steps = '<div class="grid3 steps">' + ''.join(f'<div class="card"><b>{x["n"]}</b><h3>{x["title"]}</h3><p>{x["text"]}</p></div>' for x in S['steps']) + '</div>'
    cp = S['comparison']
    comp = ('<div class="tbl" tabindex="0" role="region" aria-label="Comparison table: cash offer, market sale, and traditional listing. Scroll sideways to see every column."><table><thead><tr><th></th>' + ''.join(f'<th{" class=\"us\"" if i == 0 else ""}>{h}</th>' for i, h in enumerate(cp['headers'])) + '</tr></thead><tbody>\n'
            + ''.join(f'<tr><td>{r[0]}</td><td class="us">{r[1]}</td><td>{r[2]}</td><td>{r[3]}</td></tr>\n' for r in cp['rows']) + f'</tbody></table><p class="fine">{cp["note"]}</p></div>')
    # Click-to-load YouTube player (content/videos.json). Self-hosted WebP thumbnail + play button;
    # the youtube-nocookie iframe is only created by app.js after a tap, so no YouTube request on load.
    VJ = S.get('_videos') or {'videos': {}, 'pages': {}, 'grids': {}}
    YV, YP, YG = VJ.get('videos') or {}, VJ.get('pages') or {}, VJ.get('grids') or {}
    yt_shown = {}  # page path -> [video keys], for the video sitemap
    def yt_button(v, tile=False):
        vid, t = v['id'], esc(v['display_title'])
        if tile: img = f'<img loading="lazy" decoding="async" src="/yt-{vid}-4x3.webp" alt="{esc(v["alt"])}" width="480" height="360">'
        elif v['kind'] == 'long': img = (f'<img loading="lazy" decoding="async" src="/yt-{vid}-640.webp" srcset="/yt-{vid}-640.webp 640w, /yt-{vid}-720.webp 720w, /yt-{vid}-960.webp 960w" '
                                         f'sizes="(max-width:760px) 92vw, 720px" alt="{esc(v["alt"])}" width="640" height="360">')
        else: img = f'<img loading="lazy" decoding="async" src="/yt-{vid}-360.webp" alt="{esc(v["alt"])}" width="360" height="640">'
        return (f'<button type="button" class="vid" data-yt="{vid}" data-title="{t}" aria-label="Play video: {t} ({mmss(v["duration_s"])})">{img}'
                '<span aria-hidden="true"><i>&#9654;</i></span></button>')
    def yt_fig(v, tile=False):
        box = 'yt-t' if tile else ('yt-l' if v['kind'] == 'long' else 'yt-s')
        return (f'<figure class="yt {box}" data-ytkey="{v["id"]}"><div class="ytbox">{yt_button(v, tile)}</div>'
                f'<figcaption><strong>{esc(v["display_title"])}</strong> <span class="ytd">{mmss(v["duration_s"])}</span><br>{esc(v["caption"])}</figcaption>'
                f'<noscript><a href="{yt_watch(v)}" target="_blank" rel="noopener noreferrer">Watch on YouTube<span class="sr-only"> (opens in a new tab)</span></a></noscript></figure>')
    def yt_main_extra(v):
        # Main page of a long-form video: summary, visible chapter list, collapsed transcript.
        out = f'<div class="ytx"><p>{esc(v["summary"])}</p>' if v.get('summary') else '<div class="ytx">'
        ch = v.get('chapters') or []
        if ch:
            out += ('<h3>Chapters</h3><ol class="ytch">' + ''.join(f'<li><span class="ytt">{mmss(c["t"])}</span> {esc(c["title"])}</li>' for c in ch) + '</ol>')
        elif include_drafts:
            out += '<p class="ph">TODO: chapter list (no YouTube chapters yet).</p>'
        if (v.get('transcript') or '').strip():
            paras = ''.join(f'<p>{esc(x.strip())}</p>' for x in re.split(r'\n\s*\n', v['transcript'].strip()) if x.strip())
            out += f'<details class="ytr"><summary>Read the transcript</summary>{paras}</details>'
        elif include_drafts:
            out += '<details class="ytr"><summary>Read the transcript</summary><p class="ph">PLACEHOLDER: Andrew&rsquo;s cleaned-up script goes here. Not shown on the live site until it is filled in.</p></details>'
        return out + '</div>'
    def yt_page(key, path):
        pg = YP.get(key) or {}
        vs = [YV[k] for k in (pg.get('videos') or []) if yt_on(YV.get(k))]
        gs = [YV[k] for k in (pg.get('grid') or []) if yt_on(YV.get(k))]
        if not vs and not gs: return ''
        yt_shown.setdefault(path, []).extend(k for k in (pg.get('videos') or []) + (pg.get('grid') or []) if yt_on(YV.get(k)))
        body = ''
        for v in vs:
            main = v['kind'] == 'long' and v.get('schema_page') == path
            body += (f'<div class="ytmain">{yt_fig(v)}{yt_main_extra(v)}</div>' if main else yt_fig(v))
        if gs: body += '<div class="ytgrid">' + ''.join(yt_fig(v, tile=True) for v in gs) + '</div>'
        h = esc(pg.get("heading") or vs[0]["display_title"])
        body = body.replace(f'<strong>{h}</strong> ', '', 1)  # no repeat of the section heading in the caption
        cls = 'yts two' if len(vs) == 2 and all(v['kind'] == 'short' for v in vs) else 'yts'
        return f'<!--ytcss--><section class="wrap pad {cls}"><h2 class="c">{h}</h2>{body}</section>'
    def yt_grid(key, path):
        gs = [YV[k] for k in (YG.get(key) or []) if yt_on(YV.get(k))]
        if not gs: return ''
        yt_shown.setdefault(path, []).extend(k for k in (YG.get(key) or []) if yt_on(YV.get(k)))
        return '<!--ytcss--><div class="ytgrid">' + ''.join(yt_fig(v, tile=True) for v in gs) + '</div>'
    YT_CSS = open(os.path.join(B, 'yt.css'), encoding='utf-8').read().replace('{{orange}}', S['brand']['orange']).replace('{{navy}}', S['brand']['navy'])
    YT_CSS = '<style>' + re.sub(r'\n+', '', YT_CSS) + '</style>'
    def yt_css(body):
        # Player CSS ships only on pages that show a video (keeps every other page, incl. /test-intake/, the same size).
        if '<!--ytcss-->' not in body: return body
        return body.replace('<!--ytcss-->', YT_CSS, 1).replace('<!--ytcss-->', '')
    def yt_schema(path, canon, body):
        # VideoObject only on each video's schema_page, and only when the page really shows it.
        out = []
        ids = set(re.findall(r'data-ytkey="([A-Za-z0-9_-]{11})"', body))
        for k, v in YV.items():
            if not yt_on(v) or v.get('schema_page') != path or v['id'] not in ids: continue
            o = {"@context": "https://schema.org", "@type": "VideoObject", "@id": f'{canon}#video-{v["id"]}', "name": v['name'],
                 "description": v['description'], "thumbnailUrl": [yt_thumb_url(v)], "uploadDate": v['upload_date'],
                 "duration": iso_dur(v['duration_s']), "embedUrl": f'https://www.youtube.com/embed/{v["id"]}', "contentUrl": yt_watch(v),
                 "publisher": {"@id": ENTITY_ID}}
            ch = v.get('chapters') or []
            if ch:
                o["hasPart"] = [{"@type": "Clip", "name": c['title'], "startOffset": c['t'],
                                 "endOffset": (ch[i + 1]['t'] if i + 1 < len(ch) else int(v['duration_s'])),
                                 "url": f'https://www.youtube.com/watch?v={v["id"]}&t={c["t"]}'} for i, c in enumerate(ch)]
            out.append(ld_script(o))
        return ''.join(out)
    def team_grid():
        # About page team (content/site.json "team"). Nothing is guessed. A member is shown, on
        # previews and production alike, once heading, a photo stem and photo_alt are set (role and bio are optional). Each one renders like the "Meet Andrew" section above it: text on
        # the left, a 4:5 portrait on the right, stacked on phones.
        # The portrait is the usual pair (<stem>-400.webp + <stem>-768.webp in media.json).
        # Until that pair exists, one file is enough: content/media/<stem>.webp. If that file
        # is not there yet, the same frame shows a monogram so the card is up and the photo is
        # a later file drop, with no other edit.
        T = S.get('team') or {}
        if not T.get('show'): return ''  # master switch
        navy = S['brand']['navy']
        # On-navy letter color already used for hero text. Orange on navy is about 2.3:1.
        letter = '#ffd2b8'
        sizes = 'sizes="(max-width: 860px) calc(100vw - 40px), calc((min(100vw, 1160px) - 68px) / 2)" '
        out = []
        is_prod = deploy_context(live) == 'production'
        any_ph = False
        for t in T.get('members') or []:
            name, role = (t.get('name') or '').strip(), (t.get('role') or '').strip()
            head = (t.get('heading') or '').strip()
            bio = [x.strip() for x in (t.get('bio') or []) if isinstance(x, str) and x.strip()] if isinstance(t.get('bio'), list) else []
            photo, alt = (t.get('photo') or '').strip(), (t.get('photo_alt') or '').strip()
            # role and bio are optional (a person can go up with just a name and photo while the
            # words are pending). Nothing is ever invented for them. Production leaves them out
            # with no empty elements. Any other build (deploy preview, branch deploy, local)
            # shows one dashed, clearly marked placeholder so the gap cannot be missed.
            if not (name and head and photo and alt): continue
            if not re.fullmatch(r'[A-Za-z0-9-]+', photo): continue
            big, small = media_idx.get(f'{photo}-768.webp'), media_idx.get(f'{photo}-400.webp')
            single = os.path.join(C, 'media', f'{photo}.webp')
            if big and small:
                pic = (f'<figure class="portrait"><img src="/{photo}-768.webp" srcset="/{photo}-400.webp 400w, /{photo}-768.webp 768w" '
                       + sizes +
                       f'width="{big["width"]}" height="{big["height"]}" alt="{esc(alt)}" loading="lazy" decoding="async"></figure>')
            elif os.path.isfile(single):
                w, h = webp_size(single) or (768, 960)
                pic = (f'<figure class="portrait"><img src="/{photo}.webp" ' + sizes +
                       f'width="{w}" height="{h}" alt="{esc(alt)}" loading="lazy" decoding="async"></figure>')
            else:
                initial = next((ch.upper() for ch in name if ch.isalpha()), '')
                if not initial: continue
                svg = (
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 768 960" width="768" height="960">'
                    f'<rect width="768" height="960" fill="{navy}"/>'
                    '<text x="420" y="422" text-anchor="middle" dominant-baseline="central" '
                    'font-family="system-ui,Segoe UI,Roboto,Helvetica,Arial,sans-serif" font-size="440" font-weight="700" '
                    f'fill="{letter}">{esc(initial)}</text></svg>'
                )
                src = 'data:image/svg+xml,' + urllib.parse.quote(svg, safe='')
                pic = (f'<figure class="portrait"><img src="{src}" ' + sizes +
                       f'width="768" height="960" alt="{esc(alt)}" loading="lazy" decoding="async"></figure>')
            gap = ' and '.join(w for w, have in (('title', role), ('bio', bio)) if not have)
            ph = ''
            if gap and not is_prod:
                ph = f'<p class="tm-ph">PLACEHOLDER (preview only): {esc(name)}\u2019s {gap} pending</p>'
                any_ph = True
            out.append(f'<section class="wrap pad grid2 tm" id="team-{esc(name.lower())}"><div><h2>{esc(head)}</h2>'
                       + (f'<p class="tm-role">{esc(role)}</p>' if role else '')
                       + ''.join(f'<p>{esc(x)}</p>' for x in bio) + ph + f'</div>{pic}</section>')
        if not out: return ''
        ph_css = ('.tm-ph{border:2px dashed #9a3412;background:#fff7ed;color:#7c2d12;border-radius:8px;padding:14px 16px;font-weight:600}'
                  if any_ph else '')
        return ('<style data-head>.tm{padding-top:0}.tm-role{font-weight:700;color:var(--n);margin:-6px 0 12px}' + ph_css + '</style>'
                '<div id="team">' + ''.join(out) + '</div>')
    shown_markets = [m for m in markets if include_drafts or not m.get('draft')]
    states = '<div class="states">' + ''.join(f'<a href="/{m["slug"]}/">{m["state"]}</a>' for m in shown_markets) + '</div>'

    def shortcodes(body, faq_items, cta_label=None, offer_href='#offer'):
        def rep(m):
            k, _, arg = m.group(1).partition(':')
            if k == 'qualifier': return f'<div class="qual">{S["qualifier"]}</div>'
            if k == 'situations': return sits
            if k == 'steps': return steps
            if k == 'comparison': return comp
            if k == 'videos': return yt_grid(arg or 'home', '/' if (arg or 'home') == 'home' else f'/{arg}/')
            if k == 'yt': return yt_page(arg, '/' if arg == 'home' else f'/{arg}/')
            if k == 'testimonials': return testis(S['testimonials'])
            if k == 'reviews': return reviewsh(S.get('reviews') or [])
            if k == 'trust': return trust
            if k == 'proof_band': return proof_band()
            if k == 'clever_recognition': return clever_recognition()
            if k == 'clever_reviews': return clever_reviews()
            if k == 'proof_review': return proof_quote()
            if k == 'video_lite': return video_lite()
            if k == 'faq': return faqh(faq_items, int(arg) if arg else 99)
            if k == 'faq_page': return render_faq_page(S)
            if k == 'cta': return cta(arg or cta_label or None, offer_href)
            if k == 'states': return states
            if k == 'team': return team_grid()
            if k == 'step2_form': return step2()
            if k == 'qualifier_form': return qualifier_form()
            if k == 'test_intake': return test_intake()
            if k == 'address': return (f'<section class="wrap pad"><h2 class="c">Our office</h2><address class="c" style="font-style:normal;display:block">{address_line(S)}</address></section>' if address_line(S) else '')
            if k == 'next_steps': return next_steps_block()
            if k == 'phone': return PH
            if k == 'tel': return TEL
            raise ValueError(f'unknown shortcode {{{{{k}}}}}')
        return re.sub(r'\{\{([a-z0-9_]+(?::[^}]*)?)\}\}', rep, body)

    def md(body):
        out = []
        for blk in re.split(r'\n\s*\n', body.strip()):
            b = blk.strip()
            if not b: continue
            if b.startswith('<') or b.startswith('{{'): out.append(b); continue
            if b.startswith('#'):
                lvl = len(b) - len(b.lstrip('#')); out.append(f'<h{lvl}>{inline(b[lvl:].strip())}</h{lvl}>'); continue
            lines = b.split('\n')
            if all(l.lstrip().startswith(('- ', '* ')) for l in lines):
                out.append('<ul class="ck">' + ''.join(f'<li>{inline(l.lstrip()[2:])}</li>' for l in lines) + '</ul>'); continue
            out.append(f'<p>{inline(" ".join(lines))}</p>')
        return ''.join(out)
    def inline(t):
        t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
        t = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', t)
        return t

    if os.path.isdir(OUT): shutil.rmtree(OUT)
    os.makedirs(OUT)
    def abs_url(src):
        if not src: return ''
        if src.startswith('http://') or src.startswith('https://'): return src
        if not src.startswith('/'): src = '/' + src
        return S['domain'] + src
    def wholesaler_visit_markup():
        names = ['ip', 'timestamp_utc', 'timestamp_readable', 'gclid', 'gbraid', 'wbraid',
                 'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content', 'utm_id',
                 'landing_path', 'landing_query', 'referrer', 'user_agent']
        inputs = ''.join(f'<input type="hidden" name="{n}">' for n in names)
        form = ('<form name="wholesaler-visits" method="POST" data-netlify="true" netlify-honeypot="bot-field" hidden>'
                '<input type="hidden" name="form-name" value="wholesaler-visits">'
                '<input type="hidden" name="bot-field">' + inputs + '</form>')
        js = open(os.path.join(B, 'wholesaler-log.js'), encoding='utf-8').read().strip().replace('</script', '<\\/script')
        return form + '<script>' + js + '</script>'
    def seller_assign_link():
        js = open(os.path.join(B, 'wholesaler-link.js'), encoding='utf-8').read().strip().replace('</script', '<\\/script')
        return (f'<p class="ws-link"><a id="ws-assign" href="/wholesalers/">{WHOLESALER_LINK}</a></p>'
                '<script>' + js + '</script>')
    def page(path, title, desc, body, noindex, canonical=None, og_title=None, og_image=None, faq_ld=None, file_rel=None, offer_href='#offer', crumbs=None, service=None, late=False, slim=False, seller=False):
        canon = canonical or (S['domain'] + path)
        slug = path.strip('/')
        robots = '<meta name="robots" content="noindex,nofollow">' if (preview or noindex) else ''
        if slug == 'wholesalers':
            robots = '<meta name="robots" content="noindex, nofollow">'
        banner = '<div style="background:#c00;color:#fff;text-align:center;font:700 13px system-ui;padding:4px">PREVIEW: not the live site. Form data is only logged, never sent.</div>' if preview else ''
        title, desc, ot = link_preview(title), link_preview(desc), link_preview(og_title or title)
        site_name = link_preview(S['company'])
        og = [f'<meta property="og:title" content="{esc(ot)}">', f'<meta property="og:description" content="{esc(desc)}">',
              f'<meta property="og:url" content="{esc(canon)}">', '<meta property="og:type" content="website">',
              f'<meta property="og:site_name" content="{esc(site_name)}">']
        card = 'summary'
        if og_image:
            img = abs_url(og_image)
            og += [f'<meta property="og:image" content="{esc(img)}">', f'<meta name="twitter:image" content="{esc(img)}">']
            card = 'summary_large_image'
        og += [f'<meta name="twitter:card" content="{card}">', f'<meta name="twitter:title" content="{esc(ot)}">', f'<meta name="twitter:description" content="{esc(desc)}">']
        # LocalBusiness (also an Organization), not RealEstateAgent: the business buys houses as a
        # principal and is not a licensed brokerage (see the footer). Email and contactPoint
        # use the public phone and offer@ address already published on the site.
        same_as, area_served, address = entity_cfg(S)
        entity = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": site_name, "legalName": S["legal_name"], "telephone": TEL, "email": S["email"], "url": S["domain"] + "/", "logo": S["domain"] + S["logo"], "contactPoint": {"@type": "ContactPoint", "contactType": "customer service", "telephone": TEL, "email": S["email"]}}
        # The /test-intake/ page has a hard 100 KB budget, so it never carries the optional entity facts.
        if path.rstrip('/') == '/test-intake': address, area_served, same_as = {}, [], []
        if path.rstrip('/') != '/test-intake': entity = dict(list(entity.items())[:2], **{"@id": ENTITY_ID}, **dict(list(entity.items())[2:]))
        if address: entity["address"] = dict({"@type": "PostalAddress"}, **address)
        if area_served: entity["areaServed"] = [{"@type": "Place", "name": a} for a in area_served]
        if same_as: entity["sameAs"] = same_as
        ent_cfg = S.get('entity') or {}
        if path.rstrip('/') != '/test-intake' and str(ent_cfg.get('founder') or '').strip():
            entity["founder"] = {"@type": "Person", "name": ent_cfg['founder'].strip()}
        if path.rstrip('/') != '/test-intake' and str(ent_cfg.get('founding_date') or '').strip():
            entity["foundingDate"] = str(ent_cfg['founding_date']).strip()
        if CL_ON and ('data-clever=' in body or path == '/faq/'):  # /faq/ states the ranking in its Legit answer
            entity["award"] = f"Ranked {CL_RANK}, Best Cash Home Buyers in Michigan ({CL['month']}), Clever Real Estate"
        scripts = ld_script(entity) + yt_schema(path, canon, body)
        body = yt_css(body)
        if faq_ld:
            scripts += ld_script({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": html.unescape(f["q"]), "acceptedAnswer": {"@type": "Answer", "text": html.unescape(f["a"])}} for f in faq_ld]})
        # /test-intake/ is the noindex harness, not a public page. Redirect stubs are written later and stay excluded.
        # /wholesalers/ is a disqualification page: keep the site chrome, load zero tracking or conversion tags.
        public = path.rstrip('/') != '/test-intake'
        tracked = public and slug not in NO_TRACK
        if public and not file_rel:
            trail = crumbs or ([('Home', '/')] + ([(short_title(title), path)] if path != '/' else []))
            scripts += ld_script({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": i, "name": n, "item": S['domain'] + u} for i, (n, u) in enumerate(trail, 1)]})
            if service is not None:
                svc = {"@context": "https://schema.org", "@type": "Service", "@id": canon + "#service", "name": "Cash offer for your house", "serviceType": "Cash home offer",
                       "description": desc, "url": canon, "provider": {"@id": ENTITY_ID}}
                where = service or [{"@type": "Place", "name": a} for a in area_served]
                if where: svc["areaServed"] = where
                scripts += ld_script(svc)
        wc = whatconverts_snippet(S) if tracked else ''
        # Form set for $wc_leads.track.form, only on public pages that carry the public form.
        if wc and wc_form_set(S) and 'data-public="1"' in body:
            wc += f'<script>window.FSHO_WC_FORM_SET="{wc_form_set(S)}";</script>'
        # Post-submit next-steps page (SL-39): only pages with the public form, only while that page is built.
        # End of <main>, after the form markup, because the watcher looks up #ts-app when it runs.
        if NS_ON and 'data-public="1"' in body:
            body += '<script>' + open(os.path.join(B, 'next-redirect.js'), encoding='utf-8').read().strip().replace('__NEXT_PATH__', NS['path']).replace('__GTM_ID__', S.get('gtm_id') or 'GTM-TM6JSDLB').replace('</script', '<\\/script') + '</script>'
        if slug == 'wholesalers':
            body += wholesaler_visit_markup()
        # Next-steps page only: the booked-state / PII-strip script runs first in <head>, before WhatConverts and GTM.
        ns_head = inline_head_js('booked-head.js') if (NS_ON and BCV.get('enabled') is True and ns_slug and path.strip('/') == ns_slug) else ''
        extra = approved_head(S, late) if tracked else ''
        gtml = (gtm_loader(S) + ads_remarketing_loader(S)) if tracked else ''
        gtm_ns = gtm_noscript(S) if tracked else ''
        px = pixels_script(S, call_conversion=not (ns_slug and path.strip('/') == ns_slug)) if tracked else ''
        foot_addr = f'<div class="contact"><address style="font-style:normal">{address_line(S)}</address></div>' if address_line(S) and public else ''
        legal_links = ''.join(f'<a href="{n["href"]}">{n["label"]}</a>' for n in S["footer"]["legal"])
        company_extra = ''.join(f'<a href="{n["href"]}">{n["label"]}</a>' for n in S["footer"]["company_extra"])
        if slim:
            header = (f'<header class="top top-slim"><div class="wrap hd"><a href="/" class="logo"><img src="{S["logo"]}" alt="{logo_alt}" fetchpriority="high"></a>'
                      f'<a class="btn btn-o hd-jump" href="{offer_href}">Get your offer</a><a class="btn btn-call" href="tel:{TEL}">📞 {PH}</a></div></header>')
            footer = (f'<footer class="ft ft-slim"><div class="wrap fg"><div><p class="contact"><a href="tel:{TEL}">{PH}</a> · call or text</p>{foot_addr}'
                      f'<a href="/how-it-works/">How It Works</a></div><div><strong>Privacy</strong>{legal_links}</div></div>'
                      f'<p class="wrap copy">{S["footer"]["copyright"]}</p></footer>')
        else:
            header = (f'<header class="top"><div class="wrap hd"><a href="/" class="logo"><img src="{S["logo"]}" alt="{logo_alt}" fetchpriority="high"></a><nav>{navl}</nav>'
                      f'<a class="btn btn-call" href="tel:{TEL}">📞 {PH}</a></div><nav class="mnav" aria-label="Sections"><a href="/how-it-works/">How It Works</a><a href="/reviews/">Reviews</a><a href="/faq/">FAQ</a></nav></header>')
            footer = (f'<footer class="ft"><div class="wrap fg"><div><img src="{S["logo"]}" alt="" class="inv" loading="lazy"><p>{S["footer"]["about"]}</p>'
                      f'<p class="contact"><a href="tel:{TEL}">{PH}</a> · call or text · <a class="mail" href="mailto:{EMAIL}">Email {EMAIL}</a></p>{foot_addr}</div>'
                      f'<div><strong>Company</strong>{navl}{company_extra}</div>'
                      f'<div><strong>Legal</strong>{legal_links}</div></div><p class="wrap copy">{S["footer"]["copyright"]}</p></footer>')
        # Hero/video <style data-head> blocks are emitted next to their markup; hoist them into the head so the
        # rules are in place at first paint (a <style> mid-body re-lays out the hero after paint = layout shift).
        hoisted = ''.join(dict.fromkeys(re.findall(r'<style data-head>.*?</style>', body, re.S)))
        body = re.sub(r'<style data-head>.*?</style>', '', body, flags=re.S)
        hoisted = hoisted.replace('<style data-head>', '<style>')
        if slug == 'wholesalers':
            hoisted += '<style>.mbar{display:none!important}body{padding-bottom:0}</style>'
        assign = seller_assign_link() if seller and slug != 'wholesalers' else ''
        doc = f'''<!doctype html><html lang="en"><head>{robots}<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{ns_head}{wc}{extra}{gtml}<title>{esc(title)}</title><meta name="description" content="{esc(desc)}"><link rel="icon" href="/favicon.png"><link rel="canonical" href="{esc(canon)}">{''.join(og)}<style>{CSS}</style>{hoisted}
{scripts}</head><body>{gtm_ns}{px}{banner}
{header}
<main>{body}</main>
{assign}
{footer}
<div class="mbar" id="mbar"><div class="mbar-b"><a class="sticky" href="tel:{TEL}"><span aria-hidden="true">📞 </span>Call or text<span class="sr-only"> {PH}</span></a><a class="sticky s2b" href="{offer_href}">Get Offer</a></div></div>{MBAR if tracked else ""}
{'' if slug == 'wholesalers' else '<script>' + JS + '</script>'}</body></html>'''
        rel = file_rel or ('index.html' if path == '/' else path.strip('/') + '/index.html')
        dest = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        open(dest, 'w', encoding='utf-8').write(decorate_imgs(doc, media_idx))

    urls, built, skipped, drafts_in = [], 0, 0, 0
    for p in pages:
        if p.get('draft') and not include_drafts:
            skipped += 1; continue
        if p.get('draft'): drafts_in += 1
        path = f'/{p["slug"]}/' if p['slug'] else '/'
        # Home and situation templates render the hero form (id="offer"). Basic pages do not,
        # so the cash-offer button and the sticky Get Offer control go to the homepage form.
        file_rel = None
        offer = '#offer' if p['template'] in ('home', 'situation') else '/#offer'
        if p['slug'] == '404':
            path, file_rel = '/404.html', '404.html'
        faq_items = p.get('faq') or S['faq']
        body = md(shortcodes(p['body'], faq_items, p.get('cta_label'), offer))
        cl = set()
        if CL_ON and p['template'] in ('home', 'situation'):
            cl.add('form')
            if p['slug'] == '': cl.add('badge')
            if p.get('hero_proof') or p.get('hero_proof_lite'): cl.add('pill')
        if p['template'] in ('home', 'situation'):
            body = hero(p['hero_headline'], p['hero_sub'], intake=True, compact=bool(p.get('hero_compact')), rating=bool(p.get('hero_rating')), proof=bool(p.get('hero_proof')), personalize=bool(p.get('personalize')), eyebrow=p.get('hero_eyebrow') or None, lite=bool(p.get('hero_proof_lite')), trust_line=p.get('hero_trust_line') or '', pvideo=p.get('hero_video', True) is not False, review_top=bool(p.get('hero_review_top')), beat=p.get('hero_beat') or '', cl=cl) + body
        page(path, p['title'], (p.get('meta_description') or '').replace('{{phone}}', PH), body, bool(p.get('noindex', False) or p.get('draft')),
             canonical=p.get('canonical') or None, og_title=p.get('og_title') or None, og_image=p.get('og_image') or None,
             faq_ld=faq_ld_items(body, p.get('faq'), p.get('body'), p['slug']), file_rel=file_rel, offer_href=offer, late=bool(p.get('late_third_party')), slim=p['slug'] in PAID_LANDINGS,
             service=[] if (p['template'] in ('home', 'situation') and p['slug'] not in ('contact-us', '404')) else None,
             seller=p['template'] in ('home', 'situation'))
        built += 1
        if p.get('sitemap', True) and not p.get('noindex') and not p.get('draft') and p['slug'] not in SITEMAP_SKIP and p['slug'] != '404':
            urls.append('/' if not p['slug'] else f'/{p["slug"]}/'); lastmods[urls[-1]] = [p['_src']]
    for m in markets:
        if m.get('draft') and not include_drafts:
            skipped += 1; continue
        if m.get('draft'): drafts_in += 1
        s = m['state']; path = f'/{m["slug"]}/'
        cities_txt = ('<p class="c">Cities we buy in: ' + ', '.join(m['cities']) + '</p>') if m.get('cities') else ''
        # Linked city pages for this state. Draft cities show only in preview builds; production shows none until one is published.
        city_links = [c for c in cities if c['state'] == s]
        city_links_html = ('<p class="c">City pages: ' + ' · '.join(f'<a href="/{c["slug"]}/">{c["city"]}</a>' for c in city_links) + '</p>') if city_links else ''
        note = (m.get('local_note') or '').strip()
        if note.startswith('[PLACEHOLDER'): note = ''
        local_html = f'<div class="ph">{note}</div>' if note else ''
        # State-specific section (content/markets/*.json "local"): market notes, common situations, state FAQs (2 situation FAQs + disclosure/probate FAQs, Dec 2026).
        loc = m.get('local') or {}
        loc_faq = [f for f in (loc.get('faq') or []) if isinstance(f, dict) and f.get('q') and f.get('a')]
        loc_html = ''
        if loc.get('market'):
            loc_html = ('<style data-head>.sit-list{padding-left:1.2em}.sit-list li{margin:0 0 .6em}</style>' + f'<section class="wrap pad" id="state-notes"><div style="max-width:860px;margin:0 auto"><h2>Selling a house in {s}: what to know</h2>'
                        + ''.join(f'<p>{x}</p>' for x in loc['market'])
                        + (f'<h3>Common situations for {s} sellers</h3><ul class="sit-list">' + ''.join(f'<li><strong>{a}</strong> {b}</li>' for a, b in loc['situations']) + '</ul>' if loc.get('situations') else '')
                        + (f'<h3>How a sale closes in {s}</h3><ul class="sit-list">' + ''.join(f'<li><strong>{a}</strong> {b}</li>' for a, b in loc['process']) + '</ul>' if loc.get('process') else '')
                        + (f'<h3>{s} seller questions</h3>' + faqh(loc_faq) if loc_faq else '')
                        + '<p class="fine">General information about selling in ' + s + ', not legal advice. Laws and timelines change, so check with a local attorney in ' + s + ' about your situation.</p></div></section>')
        # Quick check sits after the steps, not directly under the form, so Step 1 stays the address on a phone.
        qual = S["qualifier"].replace("from the owner.", "from the owner in " + s + ".")
        mi = CL_ON and m['state'] == 'Michigan'
        body = (hero(m['headline'], m['hero_sub'], intake=True, bias=state_bias(m['state']), cl=('pill', 'form') if mi else ()) + (clever_note() if mi else '') + f'<section class="wrap pad"><h2 class="c">Common reasons {s} homeowners call us</h2>{sit_links(s)}{cities_txt}{city_links_html}</section>'
                + f'<section class="alt"><div class="wrap pad"><h2 class="c">How it works in {s}</h2>{state_steps(s)}<p class="c"><a href="/faq/">Questions about selling in {s}? Read the FAQ.</a></p><p class="c">Weighing a cash sale? See how to <a href="/sell-your-house-for-cash/">sell your house for cash</a> in {s}, or what to look for in <a href="/companies-that-buy-houses/">companies that buy houses</a>.</p></div></section>'
                + f'<section class="wrap pad"><div class="qual">{qual}</div></section>'
                + loc_html
                + yt_page(m['slug'], path)
                + f'<section class="wrap pad">{testis(m.get("testimonials") or S["testimonials"])}{local_html}</section>' + cta(m.get('cta_label'), '#offer'))
        page(path, m['title'], m['meta_description'], body, bool(m.get('noindex', False) or m.get('draft')),
             canonical=m.get('canonical') or None, og_title=m.get('og_title') or None, og_image=m.get('og_image') or None,
             faq_ld=loc_faq or None, offer_href='#offer', crumbs=[('Home', '/'), ('Where We Buy Houses', '/service-areas/'), (s, path)],
             service=[{"@type": "State", "name": s}], seller=True)
        built += 1
        if not m.get('noindex') and not m.get('draft'): urls.append(path); lastmods[path] = [m['_src']]
    for c in cities:
        if c.get('draft'): drafts_in += 1
        st = next((m for m in markets if m['state'] == c['state']), None)
        spath = f'/{st["slug"]}/' if st else '/service-areas/'
        path = f'/{c["slug"]}/'; cname, sname = c['city'], c['state']
        faq_items = c.get('faq') or []
        extra = md(shortcodes(c['body'], faq_items, c.get('cta_label'), '#offer')) if c.get('body', '').strip() else ''
        body = (hero(c['headline'], c['hero_sub'], intake=True, bias=state_bias(sname))
                + f'<section class="wrap pad"><div style="max-width:860px;margin:0 auto"><h2 style="margin-top:0">Selling a house in {cname}, {sname}</h2><p>{c["answer"]}</p></div>{extra}</section>'
                + f'<section class="alt"><div class="wrap pad"><h2 class="c">How it works in {cname}</h2>{steps}</div></section>'
                + (f'<section class="wrap pad"><h2 class="c">Questions from {cname} homeowners</h2>{faqh(faq_items)}</section>' if faq_items else '')
                + f'<section class="wrap pad"><p class="c">More in {sname}: <a href="{spath}">{sname} cash offers</a> · <a href="/service-areas/">All states</a> · <a href="/faq/">Full FAQ</a></p></section>'
                + cta(c.get('cta_label'), '#offer'))
        page(path, c['title'], c['meta_description'], body, bool(c.get('noindex', False) or c.get('draft')),
             canonical=c.get('canonical') or None, og_title=c.get('og_title') or None, og_image=c.get('og_image') or None,
             faq_ld=faq_items or None, offer_href='#offer',
             crumbs=[('Home', '/'), ('Where We Buy Houses', '/service-areas/'), (sname, spath), (cname, path)],
             service=[{"@type": "City", "name": cname}], seller=True)
        built += 1
        if not c.get('noindex') and not c.get('draft'): urls.append(path); lastmods[path] = [c['_src']]

    # redirects: Netlify _redirects + Apache/nginx copies + meta-refresh stubs
    R = [(r['from'], r['to'], r.get('code', 301)) for r in redirects]
    not_found = '/* /404.html 404\n' if os.path.isfile(os.path.join(OUT, '404.html')) else ''
    # Old domain (Dec 18, 2026): fairandsimplehomeoffer.com / www move permanently to fsho.co.
    # Known old pages go to their matching fsho.co page (content/old-domain-redirects.json); everything
    # else on the old domain falls back to the fsho.co homepage via the catch-all rules.
    # Host-specific rules must come first; the trailing ! forces them even when the same path exists on fsho.co.
    # Each mapped path is written with and without its trailing slash. Query strings (gclid, utm_*) carry over.
    old_map = json.load(open(os.path.join(C, 'old-domain-redirects.json'), encoding='utf-8'))['map']
    old_hosts = [f'{scheme}://{host}fairandsimplehomeoffer.com' for host in ('', 'www.') for scheme in ('https', 'http')]
    old_specific = ''
    for a, b in old_map.items():
        target = os.path.join(OUT, b.strip('/'), 'index.html')
        if b != '/' and (not os.path.isfile(target) or 'http-equiv=refresh' in open(target, encoding='utf-8').read()):
            raise SystemExit(f'content/old-domain-redirects.json: {a} -> {b} is not a real built page')
        for h in old_hosts:
            old_specific += f'{h}{a} https://fsho.co{b} 301!\n'
            old_specific += f'{h}{a.rstrip("/")} https://fsho.co{b} 301!\n'
    old_catch = ''.join(f'{h}/* https://fsho.co/ 301!\n' for h in old_hosts)
    old_domain = ('# Old domain: known pages to their matching fsho.co page\n' + old_specific
                  + '# Old domain: everything else to the fsho.co homepage\n' + old_catch)
    open(os.path.join(OUT, '_redirects'), 'w').write(old_domain + '# Netlify / Cloudflare Pages: permanent 301s\n' + ''.join(f'{a} {b} {c}!\n{a.rstrip("/")} {b} {c}!\n' for a, b, c in R) + ('# Unknown paths\n' + not_found if not_found else ''))
    open(os.path.join(OUT, '.htaccess'), 'w').write('# Apache\n' + ''.join(f'Redirect {c} {a} {b}\n' for a, b, c in R) + ('ErrorDocument 404 /404.html\n' if not_found else ''))
    open(os.path.join(OUT, 'redirects.conf'), 'w').write('# nginx (include in server block)\n' + ''.join(f'location = {a} {{ return {c} {b}; }}\n' for a, b, c in R) + ('error_page 404 /404.html;\n' if not_found else ''))
    for a, b, c in R:
        d = OUT + a; os.makedirs(d, exist_ok=True)
        open(d + 'index.html', 'w').write(f'<!doctype html><meta charset=utf-8><title>Moved</title><meta name=robots content=noindex><link rel=canonical href="{b}"><meta http-equiv=refresh content="0;url={b}"><a href="{b}">Moved here</a>')
    order = ['/', '/how-it-works/', '/our-company/', '/reviews/', '/faq/', '/contact-us/', '/stop-foreclosure/', '/service-areas/', '/privacy/', '/terms-conditions/', '/text-messaging-terms/']
    urls = sorted(urls, key=lambda u: (order.index(u) if u in order else len(order)))
    if '/service-areas/' in lastmods: lastmods['/service-areas/'] += [m['_src'] for m in markets if not m.get('draft')]
    def lastmod_tag(u):
        days = [d for d in (git_lastmod(src) for src in lastmods.get(u, [])) if d]
        return f'<lastmod>{max(days)}</lastmod>' if days else ''
    open(os.path.join(OUT, 'sitemap.xml'), 'w').write('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(f'<url><loc>{S["domain"]}{u}</loc>{lastmod_tag(u)}</url>' for u in urls) + '</urlset>')
    # Video sitemap: each video once, on its schema_page (its main page), for indexable pages that show it.
    vurls = []
    for u in urls:
        ks = [k for k in dict.fromkeys(yt_shown.get(u, [])) if YV[k].get('schema_page') == u]
        if not ks: continue
        vx = ''.join('<video:video>' + f'<video:thumbnail_loc>{esc(yt_thumb_url(YV[k]))}</video:thumbnail_loc><video:title>{esc(YV[k]["name"])}</video:title>'
                     f'<video:description>{esc(YV[k]["description"])}</video:description><video:player_loc>https://www.youtube.com/embed/{YV[k]["id"]}</video:player_loc>'
                     f'<video:duration>{int(YV[k]["duration_s"])}</video:duration><video:publication_date>{YV[k]["upload_date"]}</video:publication_date></video:video>' for k in ks)
        vurls.append(f'<url><loc>{S["domain"]}{u}</loc>{vx}</url>')
    if vurls:
        open(os.path.join(OUT, 'video-sitemap.xml'), 'w', encoding='utf-8').write('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:video="http://www.google.com/schemas/sitemap-video/1.1">' + ''.join(vurls) + '</urlset>')
    if preview:
        open(os.path.join(OUT, 'robots.txt'), 'w').write('User-agent: *\nDisallow: /\n')
        open(os.path.join(OUT, '_headers'), 'w').write('/*\n  X-Robots-Tag: noindex, nofollow\n')
    else:
        open(os.path.join(OUT, 'robots.txt'), 'w').write(f'User-agent: *\nDisallow: /step-2/\nDisallow: /thank-you/\nSitemap: {S["domain"]}/sitemap.xml\n' + (f'Sitemap: {S["domain"]}/video-sitemap.xml\n' if vurls else ''))
    open(os.path.join(OUT, 'llms.txt'), 'w', encoding='utf-8').write(llms_text(S, pages, markets, S.get('_cities') or []))
    for fp in glob.glob(os.path.join(C, 'media', '*')):
        if os.path.basename(fp) == 'media.json': continue
        shutil.copy(fp, OUT)
    vdir = os.path.join(C, 'video')
    if os.path.isdir(vdir):
        os.makedirs(os.path.join(OUT, 'video'), exist_ok=True)
        for fp in glob.glob(os.path.join(vdir, '*')):
            if os.path.splitext(fp)[1].lower() in VIDEO_EXT: shutil.copy(fp, os.path.join(OUT, 'video'))
    open(os.path.join(OUT, 'addr.js'), 'w', encoding='utf-8').write(addr_src())
    guard_test_page()
    check_forms()
    return built, skipped, drafts_in

if __name__ == '__main__':
    site, pages, markets, redirects, errs = load_all()
    E, W = check(site, pages, markets, redirects, errs)
    if W: print('\n'.join('WARN ' + w for w in W))
    if E:
        print('\n'.join('ERROR ' + e for e in E)); sys.exit(1)
    if '--check' in sys.argv:
        print(f'OK: {len(pages)} pages, {len(markets)} markets, {len(redirects)} redirects'); sys.exit(0)
    n, skipped, drafts_in = build(site, pages, markets, redirects, '--live' in sys.argv)
    note = '' if '--live' in sys.argv or not site.get('preview', True) else ' (PREVIEW: noindex, banner on)'
    if skipped: note += f' (skipped {skipped} drafts)'
    elif drafts_in: note += f' ({drafts_in} drafts included)'
    print(f'built {n} pages + {len(redirects)} redirects into dist/' + note)
