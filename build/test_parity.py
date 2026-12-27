#!/usr/bin/env python3
"""Regression tests for Carrot parity in build/gen.py.

Uses a temp copy of content/. Does not deploy, merge, or write the repo dist/.
Run: python3 build/test_parity.py
"""
import html as html_mod
import json, os, re, shutil, subprocess, sys, tempfile, unittest, warnings
from pathlib import Path

warnings.filterwarnings('ignore', category=ResourceWarning)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
import gen

DRAFT_PAGE = '''---
title: "Draft page title"
meta_description: "Hidden on live builds."
template: basic
draft: true
---
<section class="wrap pad"><h1>Draft page body</h1></section>
'''

SPECIAL = '''---
title: "Tom & \\"Jerry\\" <b>"
meta_description: "Say \\"hi\\" & bye"
template: basic
og_title: "OG & \\"title\\" <x>"
og_image: "/logo.webp"
canonical: "https://example.com/a?x=1&y=2"
cta_label: "CTA & \\"go\\""
faq:
  - q: "Own question?"
    a: "Own &amp; answer </script><script>alert(1)"
---
<section class="wrap pad">{{faq}}</section>

{{cta}}

{{cta:Explicit & "heading"}}
'''

# Public ad landing pages. Not in the header nav. Indexable, with the homepage form.
def g_text(pf):
    n = pf.get('google_count')
    if isinstance(n, int) and not isinstance(n, bool) and n > 0:
        return f'<b>{pf["google_rating"]}</b> from {n} Google reviews'
    return f'<b>{pf["google_rating"]}</b> rating in Google reviews'


AD_LANDINGS = (
    {
        'slug': 'sell-your-house-as-is',
        # Andrew, Dec 7: keyword headings ("Sell My House As Is", "As Is Home Buyers", "Companies That Buy Houses In Any Condition").
        'h1': 'Sell My House As Is: Fair Cash Offer In 24 Hours',
        'title': 'Sell My House As Is | As Is Home Buyers, Cash Offer',
        'meta': 'Sell my house as is to as is home buyers who buy houses in any condition. Fair cash offer in 24 hours, no repairs or fees. Call (910) 636-6669.',
        'only': 'in any condition: what as-is does not promise',
        'max_faq': 7,
    },
    {
        'slug': 'companies-that-buy-houses',
        # Andrew, Dec 8: main headline.
        # Andrew, Dec 10: the hero lede is a cash-offer line. The old uniqueness token
        # ("what to look for") lived only in that lede, so the marker is the section that stays.
        'h1': 'Cash Home Buyers: Get a Fair Cash Offer in 24 Hours',
        'title': 'Companies Who Buy Houses | Fair & Simple Home Offer',
        'meta': 'Comparing companies that buy houses? See what that sale means, what to look for, and how Fair and Simple works. Call (910) 636-6669.',
        'only': 'What it means to sell to a buying company',
    },
    {
        'slug': 'sell-your-house-fast',
        'h1': 'Sell My House Fast for Cash: Fair Offer in 24 Hours',
        'title': 'Sell My House Fast for Cash | Fair Offer in 24 Hours',
        'meta': 'Sell my house fast for cash: a fair offer in 24 hours, close on your timeline. As-is, no repairs or fees, we cover closing costs. Call (910) 636-6669.',
        # Andrew, Dec 8: the old "not a copy of the homepage" line is gone. This heading is the unique marker.
        'only': 'How fast?',
    },
    {
        'slug': 'selling-a-house-in-pre-foreclosure',
        'h1': 'Selling a house in pre-foreclosure',
        'title': 'Selling in Pre-Foreclosure | Fair & Simple Home Offer',
        'meta': 'Behind on payments, with time to look at options? Read about selling a house in pre-foreclosure. We are not attorneys. Call (910) 636-6669.',
        'only': 'This is the earlier stage',
    },
    {
        'slug': 'selling-a-house-in-divorce',
        'h1': 'Selling a house in a divorce',
        'title': 'Selling a House in Divorce | Fair & Simple Home Offer',
        'meta': 'Selling a house in a divorce can be one way to move on. We do not take sides, and we are not attorneys. Call (910) 636-6669.',
        'only': 'We do not split proceeds',
    },
    {
        # Inherited ad group (Andrew, Nov 2026): keyword-matched H1 + title.
        'slug': 'selling-an-inherited-house',
        # Andrew, Dec 7: "Sell My Inherited House", "Sell Inherited Property", "Sell Inherited Home" across H1 and subheads.
        'h1': 'Sell My Inherited House As-Is',
        'title': 'Sell My Inherited House | Sell Inherited Home As-Is',
        'meta': 'Sell my inherited house as-is: a fair cash offer in 24 hours to sell inherited property with no repairs, no cleanout, no fees. Call (910) 636-6669.',
        'only': 'Selling an inherited home with siblings or co-heirs',
        'max_faq': 9,
    },
    {
        'slug': 'selling-a-house-in-probate',
        'h1': 'Selling a house in probate',
        'title': 'Selling a House in Probate | Fair & Simple Home Offer',
        'meta': 'Probate is the court process. We can talk about the house, and we do not give legal advice. Call (910) 636-6669.',
        'only': 'Probate is the court process',
    },
    {
        'slug': 'selling-a-house-with-tenants',
        'h1': 'Selling a house with tenants',
        'title': 'Selling a House With Tenants | Fair & Simple Home Offer',
        'meta': 'Selling a house with tenants still living there. We do not promise they will leave. Call (910) 636-6669.',
        'only': 'We do not evict tenants',
    },
    {
        # Cash Offer ad group. Headline is the approved keyword copy (Andrew, Nov 28). Title carries
        # "sell my house for cash" once in plain words (Andrew, Dec 1).
        'slug': 'sell-your-house-for-cash',
        # Andrew, Dec 7: H1 starts with the keyword "Sell My House For Cash".
        'h1': 'Sell My House For Cash: Fair Offer In 24 Hours',
        'title': 'Sell My House For Cash? Fair Offer In 24 Hours',
        'meta': 'Sell my house for cash: get a fair offer in 24 hours. We buy as-is with no repairs or fees, cover closing costs, and you close on your timeline.',
        'only': 'Want to sell my house for cash?',
        'max_faq': 6,
    },
    {
        # Andrew, Dec 10: without-a-realtor ad page. Headline, form, two ways to sell, then the comparison.
        'slug': 'sell-your-house-without-a-realtor',
        'h1': 'Sell Your House Without a Realtor',
        'title': 'Sell Your House Without a Realtor | No Commission',
        'meta': 'Sell your house without a realtor. Get a cash offer now, or a market sale with no commission and closing costs covered. Call (910) 636-6669.',
        'only': 'Market sale, no commission',
        'max_faq': 4,
    },
)


def ld_blocks(doc):
    return [json.loads(raw) for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc)]


def faq_pairs(doc):
    return re.findall(r'<summary>(.*?)</summary><p>(.*?)</p>', doc)


class ParityTests(unittest.TestCase):
    def setUp(self):
        self._ctx = os.environ.pop('CONTEXT', None)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(ROOT / 'content', self.root / 'content')
        self._saved = (gen.ROOT, gen.C, gen.OUT, gen.QF)
        gen.ROOT = str(self.root)
        gen.C = str(self.root / 'content')
        gen.OUT = str(self.root / 'dist')
        gen.QF = str(self.root / 'content' / 'forms' / 'qualifier.json')

    def tearDown(self):
        gen.ROOT, gen.C, gen.OUT, gen.QF = self._saved
        if self._ctx is None:
            os.environ.pop('CONTEXT', None)
        else:
            os.environ['CONTEXT'] = self._ctx
        self.tmp.cleanup()

    def assert_unused_test_page(self, page):
        self.assertIn("<title>This page isn't in use | Fair and Simple Home Offer</title>", page)
        self.assertIn("<h1>This page isn't in use.</h1>", page)
        self.assertIn(
            "This page isn't used anymore. Call or text "
            '<a href="tel:+19106366669">(910) 636-6669</a>, or '
            '<a href="/#offer">start the form on the homepage</a>.',
            page,
        )
        self.assertIn('<p class="fine">If you want an offer, use the homepage form or call us.</p>', page)
        self.assertNotIn('not available on the live site', page)
        self.assertNotIn('Two-stage test intake', page)
        self.assertNotIn('The live site does not turn the test form on.', page)

    def assert_ownership_label(self, page):
        # /test-intake/ inlines a whitespace-squeezed copy (js_squeeze), so allow either spacing.
        self.assertRegex(page, r'\["decision_maker", ?"I\'m an heir, executor, or have power of attorney"\]')
        self.assertNotIn("I'm an heir, executor, or POA", page)

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def site(self):
        path = self.root / 'content' / 'site.json'
        return json.loads(path.read_text(encoding='utf-8')), path

    def save_site(self, data, path):
        path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')

    def load(self):
        return gen.load_all()

    def check(self):
        site, pages, markets, redirects, errs = self.load()
        return gen.check(site, pages, markets, redirects, errs)

    def build(self, live=False):
        site, pages, markets, redirects, errs = self.load()
        errors, warns = gen.check(site, pages, markets, redirects, errs)
        self.assertEqual(errors, [], errors)
        return gen.build(site, pages, markets, redirects, live), warns

    def add_drafts(self):
        self.write('content/pages/draft-page.md', DRAFT_PAGE)
        self.write('content/markets/zz-draft.json', json.dumps({
            'state': 'Draftland', 'slug': 'zz-draft-market', 'title': 'Draft market title',
            'meta_description': 'draft market', 'headline': 'Draft headline', 'hero_sub': 'Draft sub',
            'draft': True,
        }))

    def guards(self):
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        return {
            'home': home,
            'banner': 'PREVIEW: not the live site. Form data is only logged, never sent.' in home,
            'noindex': '<meta name="robots" content="noindex,nofollow">' in home,
            'endpoint': 'var FSHO={endpoint:""' in home,
            'alert': 'forms are off' in home,
        'robots': (Path(gen.OUT) / 'robots.txt').read_text(encoding='utf-8'),
        'headers': (Path(gen.OUT) / '_headers').read_text(encoding='utf-8') if (Path(gen.OUT) / '_headers').is_file() else '',
    }

    def test_repo_check_is_public_without_the_live_flag(self):
        env = os.environ.copy()
        env.pop('CONTEXT', None)
        env.pop('FSHO_USE_REAL_ADAPTER', None)
        proc = subprocess.run([sys.executable, 'build/gen.py', '--check'], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('OK: 27 pages, 39 markets, 16 redirects', proc.stdout)
        for name in ('california', 'connecticut', 'massachusetts', 'mississippi', 'north-carolina', 'pennsylvania', 'rhode-island', 'washington'):
            self.assertIn(f'content/markets/{name}.json: title is ', proc.stdout)
        self.assertNotIn('ERROR', proc.stdout)
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        self.assertFalse(site['preview'])
        self.assertFalse(site['lead_form']['enabled'])
        self.assertEqual(site['lead_form']['endpoint'], '')
        toml = (ROOT / 'netlify.toml').read_text(encoding='utf-8')
        self.assertNotIn('--live', toml)
        self.assertIn('python3 build/gen.py', toml)
        joined = '\n'.join([
            (ROOT / 'docs' / 'CARROT_PARITY.md').read_text(encoding='utf-8'),
            (ROOT / 'docs' / 'CONTENT_SCHEMA.md').read_text(encoding='utf-8'),
            (ROOT / 'README.md').read_text(encoding='utf-8'),
            site['lead_form']['_note'],
        ])
        self.assertIn('cursor/carrot-lead-routing-f5f7', joined)
        self.assertIn('verified CRM mapping', joined)
        self.assertIn('intake-producer', joined)
        self.assertNotIn('until the narrow create_lead token exists', joined)
        self.assertNotIn('Blocked on the narrow', joined)
        self.assertNotIn('blocked only on the narrow token', joined)
        self.build(live=False)
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('PREVIEW:', home)
        self.assertNotIn('name="robots" content="noindex,nofollow"', home)
        self.assertIn('id="ts-form"', home)
        self.assertIn('data-public="1"', home)
        self.assertIn('is_test: options.isTest === true', home)
        self.assertIn('chooseAdapter({ isTest: testOn })', home)
        self.assertNotIn('{ is_test: true }', home)
        self.assertIn('window.FSHO_USE_REAL_ADAPTER=""', home)
        self.assertIn('/.netlify/functions/intake-producer', home)
        self.assertIn('GTM-TM6JSDLB', home)
        self.assertIn('pointerdown', home)
        self.assertIsNone(re.search(r'<script[^>]+src="https://www\.googletagmanager\.com/gtm\.js', home))
        self.assertIn('tracking:false', home)
        self.assertIn('clickcease:""', home)
        self.assertIn('https://www.clickcease.com/monitor/stat.js', home)
        self.assertNotIn('<script src="https://www.clickcease.com', home)
        self.assertTrue(site['whatconverts']['enabled'])
        self.assertEqual(site['whatconverts']['profile_id'], '176490')
        self.assertEqual(site['whatconverts']['script_host'], '//s.ksrndkehqnwntyxlhgto.com')
        self.assertEqual(site['clickcease_id'], '')
        self.assertIn('<script src="//s.ksrndkehqnwntyxlhgto.com/176490.js" defer></script>', home)
        self.assertLess(home.index('var $wc_load=function'), home.index('176490.js'))
        self.assertIn('t.id==="ts-form"', home)
        self.assertIn('forms are off', home)
        robots = (Path(gen.OUT) / 'robots.txt').read_text(encoding='utf-8')
        self.assertEqual(site['domain'], 'https://fsho.co')
        self.assertIn('Disallow: /step-2/', robots)
        self.assertIn('Disallow: /thank-you/', robots)
        self.assertIn('Sitemap: https://fsho.co/sitemap.xml\n', robots)
        self.assertNotIn('fairandsimplehomeoffer.com', robots)
        self.assertNotIn('Disallow: /\n', robots)
        self.assertFalse((Path(gen.OUT) / '_headers').exists())
        sitemap = (Path(gen.OUT) / 'sitemap.xml').read_text(encoding='utf-8')
        locs = re.findall(r'<loc>([^<]+)</loc>', sitemap)
        self.assertTrue(locs)
        self.assertTrue(all(loc.startswith('https://fsho.co/') for loc in locs))
        self.assertNotIn('fairandsimplehomeoffer.com', sitemap)
        for path in ('/test-intake/', '/step-2/', '/thank-you/'):
            self.assertNotIn('https://fsho.co' + path, locs)
        test_page = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('noindex,nofollow', test_page)
        self.assertNotIn('data-public="1"', test_page)
        self.assertNotIn('/test-intake/', (Path(gen.OUT) / 'sitemap.xml').read_text(encoding='utf-8'))
        company = (Path(gen.OUT) / 'our-company' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('Meet Andrew', company)
        self.assertIn('Andrew Collier, Owner &amp; Founder', company)
        self.assertIn('/andrew-family-beach-768.webp', company)
        self.assertIn('/andrew-family-beach-400.webp', company)
        self.assertNotIn('PHOTO PLACEHOLDER', company)
        self.assertNotIn('name="robots" content="noindex,nofollow"', company)

    def test_homepage_form_is_on_and_test_page_stays_gated(self):
        os.environ['CONTEXT'] = 'production'
        self.build(live=False)
        page = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('id="ts-form"', page)
        self.assert_unused_test_page(page)
        self.assertIn('tracking:false', page)
        self.assertNotIn('id="fsho-google-gate"', page)
        self.assertIn('noindex,nofollow', page)
        self.assertNotIn('data-public="1"', page)
        self.assertNotIn('/test-intake/', (Path(gen.OUT) / 'sitemap.xml').read_text(encoding='utf-8'))
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertIn('id="ts-form"', home)
        self.assertIn('data-public="1"', home)
        self.assertIn('FSHO_DEPLOY_CONTEXT="production"', home)
        self.assertNotIn('PREVIEW:', home)
        self.assertNotIn('Test mode is off', home)
        self.assertIn('var FSHO={endpoint:""', home)
        os.environ.pop('CONTEXT')
        self.build(live=True)
        live_page = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        live_home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('id="ts-form"', live_page)
        self.assert_unused_test_page(live_page)
        self.assertIn('noindex,nofollow', live_page)
        self.assertIn('data-public="1"', live_home)
        self.assertNotIn('PREVIEW:', live_home)

    def test_production_test_page_stays_noindex_and_homepage_bakes_the_real_flag(self):
        os.environ['CONTEXT'] = 'production'
        os.environ.pop('FSHO_USE_REAL_ADAPTER', None)
        self.build(live=False)
        page = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('id="ts-form"', page)
        self.assertNotIn('window.FSHO_USE_REAL_ADAPTER', page)
        self.assert_unused_test_page(page)
        self.assertIn('noindex,nofollow', page)
        self.assertNotIn('/test-intake/', (Path(gen.OUT) / 'sitemap.xml').read_text(encoding='utf-8'))
        self.assertNotIn('PREVIEW:', home)
        self.assertIn('data-public="1"', home)
        self.assertIn('window.FSHO_USE_REAL_ADAPTER=""', home)
        self.assertIn('var FSHO={endpoint:""', home)
        os.environ['FSHO_USE_REAL_ADAPTER'] = '1'
        self.build(live=False)
        flagged = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        home_flagged = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('id="ts-form"', flagged)
        self.assertNotIn('window.FSHO_USE_REAL_ADAPTER', flagged)
        self.assertIn('noindex,nofollow', flagged)
        self.assertNotIn('PREVIEW:', home_flagged)
        self.assertIn('window.FSHO_USE_REAL_ADAPTER="1"', home_flagged)
        self.assertIn('data-public="1"', home_flagged)
        self.assertIn('var FSHO={endpoint:""', home_flagged)
        os.environ.pop('FSHO_USE_REAL_ADAPTER', None)
        os.environ.pop('CONTEXT', None)

    def test_drafts_preview_included_live_and_production_skipped(self):
        self.add_drafts()
        data, path = self.site()
        data['preview'] = True
        self.save_site(data, path)
        self.build(live=False)
        self.assertTrue((Path(gen.OUT) / 'draft-page' / 'index.html').is_file())
        self.assertTrue((Path(gen.OUT) / 'zz-draft-market' / 'index.html').is_file())
        draft_html = (Path(gen.OUT) / 'draft-page' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('noindex,nofollow', draft_html)
        self.assertIn('Draft page body', draft_html)
        sitemap = (Path(gen.OUT) / 'sitemap.xml').read_text(encoding='utf-8')
        self.assertNotIn('draft-page', sitemap)
        self.assertNotIn('zz-draft-market', sitemap)
        areas = (Path(gen.OUT) / 'service-areas' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('/zz-draft-market/', areas)
        preview_guards = self.guards()

        os.environ['CONTEXT'] = 'production'
        self.build(live=False)
        self.assertFalse((Path(gen.OUT) / 'draft-page').exists())
        self.assertFalse((Path(gen.OUT) / 'zz-draft-market').exists())
        areas = (Path(gen.OUT) / 'service-areas' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('zz-draft-market', areas)
        prod = self.guards()
        self.assertEqual(prod['banner'], preview_guards['banner'])
        self.assertEqual(prod['noindex'], preview_guards['noindex'])
        self.assertEqual(prod['endpoint'], preview_guards['endpoint'])
        self.assertEqual(prod['alert'], preview_guards['alert'])
        self.assertIn('FSHO_DEPLOY_CONTEXT="local"', preview_guards['home'])
        self.assertIn('FSHO_DEPLOY_CONTEXT="production"', prod['home'])
        self.assertEqual(prod['robots'], preview_guards['robots'])
        self.assertEqual(prod['headers'], preview_guards['headers'])
        self.assertTrue(prod['banner'])
        self.assertTrue(prod['noindex'])
        self.assertTrue(prod['endpoint'])
        self.assertFalse(prod['alert'])
        self.assertEqual(prod['robots'], 'User-agent: *\nDisallow: /\n')
        self.assertIn('X-Robots-Tag: noindex, nofollow', prod['headers'])

        os.environ.pop('CONTEXT', None)
        self.build(live=True)
        self.assertFalse((Path(gen.OUT) / 'draft-page').exists())
        self.assertFalse((Path(gen.OUT) / 'zz-draft-market').exists())
        live = self.guards()
        self.assertFalse(live['banner'])
        self.assertNotIn('name="robots" content="noindex,nofollow"', live['home'])
        self.assertTrue(live['alert'])
        self.assertTrue(live['endpoint'])
        self.assertEqual(live['headers'], '')
        self.assertFalse((Path(gen.OUT) / '_headers').exists())
        self.assertIn('Disallow: /step-2/', live['robots'])
        self.assertNotIn('Disallow: /', live['robots'].split('Disallow: /step-2/')[0])

    def test_deploy_preview_includes_drafts_even_if_site_preview_off(self):
        self.add_drafts()
        data, path = self.site()
        data['preview'] = False
        self.save_site(data, path)
        os.environ['CONTEXT'] = 'deploy-preview'
        self.build(live=False)
        self.assertTrue((Path(gen.OUT) / 'draft-page' / 'index.html').is_file())
        self.assertTrue((Path(gen.OUT) / 'zz-draft-market' / 'index.html').is_file())
        # Site preview is off, so the global banner stays off. The draft itself is still noindex.
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        draft = (Path(gen.OUT) / 'draft-page' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('PREVIEW:', home)
        self.assertIn('noindex,nofollow', draft)

    def test_home_draft_and_false_are_refused(self):
        home = self.root / 'content' / 'pages' / 'home.md'
        text = home.read_text(encoding='utf-8')
        home.write_text(text.replace('noindex: false', 'noindex: false\ndraft: true', 1), encoding='utf-8')
        errors, _warns = self.check()
        self.assertTrue(any('home page cannot be draft' in e and 'no index' in e for e in errors), errors)

        home.write_text(text, encoding='utf-8')
        self.write('content/pages/draft-false.md', '''---
title: "Published page"
meta_description: "x"
template: basic
draft: false
---
<p>Hi</p>
''')
        self.write('content/markets/zz-false.json', json.dumps({
            'state': 'Nope', 'slug': 'zz-false', 'title': 'Nope title unique',
            'meta_description': 'nope', 'headline': 'H', 'hero_sub': 'S', 'draft': False,
        }))
        errors, _warns = self.check()
        joined = '\n'.join(errors)
        self.assertIn('draft-false.md', joined)
        self.assertIn('never write draft: false', joined)
        self.assertIn('zz-false.json', joined)
        self.assertNotIn('home page cannot be draft', joined)

    def test_media_manifest_validation_and_dimensions(self):
        self.build(live=False)
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<img src="/logo.webp" alt="Fair &amp; Simple Home Offer" fetchpriority="high" width="320" height="122">', home)
        self.assertIn('<img src="/logo.webp" alt="" class="inv" loading="lazy" width="320" height="122">', home)
        self.assertTrue((Path(gen.OUT) / 'logo.webp').is_file())
        self.assertTrue((Path(gen.OUT) / 'favicon.png').is_file())
        self.assertFalse((Path(gen.OUT) / 'media.json').exists())
        # Seeded dimensions match the WebP header (VP8X canvas size).
        blob = (self.root / 'content' / 'media' / 'logo.webp').read_bytes()
        self.assertEqual(blob[12:16], b'VP8X')
        width = 1 + int.from_bytes(blob[24:27], 'little')
        height = 1 + int.from_bytes(blob[27:30], 'little')
        manifest = [m for m in json.loads((self.root / 'content' / 'media' / 'media.json').read_text(encoding='utf-8')) if not m['file'].startswith('yt-')]  # yt-*: video thumbnails (test_videos.py)
        self.assertEqual(manifest, [
            {'file': 'logo.webp', 'alt': 'Fair & Simple Home Offer', 'width': width, 'height': height},
            {'file': 'andrew-family-beach-768.webp', 'alt': 'Andrew Collier with his wife and two children on a beach bluff at sunset', 'width': 768, 'height': 960},
            {'file': 'andrew-family-beach-400.webp', 'alt': 'Andrew Collier with his wife and two children on a beach bluff at sunset', 'width': 400, 'height': 500},
            {'file': 'koa-family-768.webp', 'alt': 'Koa with his wife and their three children', 'width': 768, 'height': 960},
            {'file': 'koa-family-400.webp', 'alt': 'Koa with his wife and their three children', 'width': 400, 'height': 500},
            {'file': 'google-ratings.webp', 'alt': '5-star rated on Google', 'width': 195, 'height': 91},
            {'file': 'bbb-white.webp', 'alt': 'A+ BBB rating', 'width': 160, 'height': 112},
            {'file': 'fb-white.webp', 'alt': '5-star rated on Facebook', 'width': 100, 'height': 46},
            {'file': 'video-veteran-480.webp', 'alt': 'Seller video thumbnail: a Veteran tells how we helped him sell his home', 'width': 480, 'height': 270},
            {'file': 'video-veteran-960.webp', 'alt': 'Seller video thumbnail: a Veteran tells how we helped him sell his home', 'width': 960, 'height': 540},
            {'file': 'sarah-next-steps-poster-v2.webp', 'alt': "Sarah, Fair and Simple Home Offer's AI assistant: thanks for reaching out", 'width': 1280, 'height': 720},
            {'file': 'kalyn-headshot-768.webp', 'alt': 'Kalyn, smiling, in a gray sweater and a navy floral head wrap', 'width': 768, 'height': 960},
            {'file': 'kalyn-headshot-400.webp', 'alt': 'Kalyn, smiling, in a gray sweater and a navy floral head wrap', 'width': 400, 'height': 500},
            {'file': 'before-your-call-poster-v2.webp', 'alt': "Before your call: Sarah, Fair and Simple Home Offer's AI assistant", 'width': 1280, 'height': 720},
        ])
        self.assertEqual((width, height), (320, 122))

        manifest[0].pop('alt')
        self.write('content/media/media.json', json.dumps(manifest))
        errors, warns = self.check()
        self.assertEqual(errors, [], errors)
        self.assertTrue(any('logo.webp is missing alt' in w for w in warns), warns)

        manifest[0]['alt'] = 'Fair & Simple Home Offer'
        manifest[0]['width'] = True
        self.write('content/media/media.json', json.dumps(manifest))
        errors, _warns = self.check()
        self.assertTrue(any('positive integer width' in e for e in errors), errors)

        manifest[0]['width'] = 320
        manifest[0]['file'] = 'notes.png'
        self.write('content/media/media.json', json.dumps(manifest))
        errors, _warns = self.check()
        self.assertTrue(any('webp' in e.lower() for e in errors), errors)

        self.write('content/media/media.json', json.dumps([{'file': 'logo.webp', 'alt': 'Fair & Simple Home Offer', 'width': 320, 'height': 122}]))
        self.write('content/pages/extra-img.md', '''---
title: "Extra image"
meta_description: "x"
template: basic
og_image: "/missing.webp"
---
<img src="/missing.webp" alt="missing">
''')
        errors, _warns = self.check()
        self.assertTrue(any('missing.webp' in e and 'missing entry' in e for e in errors), errors)

    def test_faq_schema_matches_rendered_items(self):
        self.write('content/pages/own-faq.md', '''---
title: "Own FAQ page"
meta_description: "own"
template: basic
faq:
  - q: "Own question?"
    a: "Own &amp; answer"
  - q: "Second?"
    a: "Two"
---
<section class="wrap pad">{{faq:1}}</section>
''')
        self.build(live=False)
        site, _pages, _markets, _redirects, _errs = self.load()
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        faq = (Path(gen.OUT) / 'faq' / 'index.html').read_text(encoding='utf-8')
        how = (Path(gen.OUT) / 'how-it-works' / 'index.html').read_text(encoding='utf-8')
        contact = (Path(gen.OUT) / 'contact-us' / 'index.html').read_text(encoding='utf-8')
        own = (Path(gen.OUT) / 'own-faq' / 'index.html').read_text(encoding='utf-8')

        def faq_page_blocks(doc):
            return [b for b in ld_blocks(doc) if b.get('@type') == 'FAQPage']

        self.assertEqual(faq_page_blocks(contact), [], 'contact')
        # Andrew, Dec 3: home and how-it-works carry their own short Q&A (front matter faq) with
        # matching FAQPage schema. The shared /faq/ list is still never repeated on them.
        shared_qs = {html_mod.unescape(q) for q in re.findall(r'<summary>(.*?)</summary>', faq)}
        for doc, name in ((home, 'home'), (how, 'how')):
            blocks = faq_page_blocks(doc)
            self.assertEqual(len(blocks), 1, name)
            names = [item['name'] for item in blocks[0]['mainEntity']]
            self.assertEqual(names, [html_mod.unescape(q) for q in re.findall(r'<summary>(.*?)</summary>', doc)], name)
            self.assertFalse(set(names) & shared_qs, name)
        self.assertNotIn('Frequently asked questions', home)
        self.assertIn('href="/faq/"', how)
        # A page with its own faq still renders that block and its FAQPage schema.
        self.assertEqual(faq_pairs(own), [('Own question?', 'Own &amp; answer')])
        own_blocks = faq_page_blocks(own)
        self.assertEqual(len(own_blocks), 1)
        self.assertEqual([item['name'] for item in own_blocks[0]['mainEntity']], ['Own question?'])
        self.assertEqual(own_blocks[0]['mainEntity'][0]['acceptedAnswer']['text'], 'Own & answer')
        self.assertTrue(any(b.get('@type') == 'LocalBusiness' for b in ld_blocks(home)))
        self.assertTrue(any(b.get('@type') == 'LocalBusiness' for b in ld_blocks(faq)))
        blocks = faq_page_blocks(faq)
        self.assertEqual(len(blocks), 1)
        main = blocks[0]['mainEntity']
        summaries = re.findall(r'<summary>(.*?)</summary>', faq)
        self.assertEqual([item['name'] for item in main], [html_mod.unescape(q) for q in summaries])
        self.assertIn('What types of properties do you buy?', summaries)
        self.assertIn('Will you show me how you got to your number?', summaries)
        self.assertIn('Do you need to see the inside of the house?', summaries)
        self.assertNotIn('Placeholder, waiting', faq)
        self.assertNotIn('10–14 business days', faq)
        for item in main:
            self.assertEqual(item['@type'], 'Question')
            self.assertEqual(item['acceptedAnswer']['@type'], 'Answer')
            self.assertNotIn('5-star', item['acceptedAnswer']['text'])
            self.assertNotIn('close on the date you choose', item['acceptedAnswer']['text'])
            self.assertNotIn('10–14', item['acceptedAnswer']['text'])
            self.assertNotIn('Placeholder', item['acceptedAnswer']['text'])
        legit = next(q for q in main if q['name'].startswith('How can I tell a legitimate'))
        self.assertIn('Fair & Simple', legit['acceptedAnswer']['text'])
        self.assertNotIn('&amp;', legit['acceptedAnswer']['text'])
        self.assertEqual(site['faq'], [])

    def test_placeholder_answers_stay_out_of_the_production_build(self):
        markers = (
            'Placeholder, waiting',
            'Not confirmed:',
            '[F]',
            '[C]',
            '[F/C]',
            'class="ph"',
            '10–14 business days',
            'We close on the date you choose',
            '5-star on Google and Facebook',
        )
        self.build(live=True)
        out = Path(gen.OUT)
        html_files = list(out.rglob('*.html'))
        self.assertGreater(len(html_files), 20)
        for path in html_files:
            text = path.read_text(encoding='utf-8')
            for marker in markers:
                self.assertNotIn(marker, text, '%s in %s' % (marker, path.name))
        faq = (out / 'faq' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('Will you show me how you got to your number?', faq)
        self.assertIn('Yes. Your offer comes in writing.', faq)
        self.assertIn("What's the difference between your cash offer and your market-sale option?", faq)
        self.assertIn('a licensed real estate partner in your market lists the house', faq)
        self.assertNotIn('who lists the house', faq)
        fast = (out / 'sell-your-house-fast' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('We send a fair cash offer within 24 hours, and you pick the closing date that works for you. If you need more time, say so.', fast)
        self.assertIn('You pick the closing date. If you need a later date, say so.', fast)
        self.assertTrue(any(b.get('@type') == 'FAQPage' for b in ld_blocks(fast)))

        data, path = self.site()
        data['faq_answers']['faq_show_price_math'] = 'We show the price math in writing before you decide.'
        self.save_site(data, path)
        self.build(live=True)
        faq = (Path(gen.OUT) / 'faq' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('Will you show me how you got to your number?', faq)
        self.assertIn('We show the price math in writing before you decide.', faq)
        block = next(b for b in ld_blocks(faq) if b.get('@type') == 'FAQPage')
        names = [item['name'] for item in block['mainEntity']]
        self.assertIn('Will you show me how you got to your number?', names)
        filled = next(item for item in block['mainEntity'] if item['name'].startswith('Will you show me'))
        self.assertIn('price math in writing', filled['acceptedAnswer']['text'])

        data['faq_answers']['faq_show_price_math'] = ''
        self.save_site(data, path)
        self.build(live=True)
        faq = (Path(gen.OUT) / 'faq' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('Will you show me how you got to your number?', faq)
        block = next(b for b in ld_blocks(faq) if b.get('@type') == 'FAQPage')
        self.assertFalse(any(item['name'].startswith('Will you show me') for item in block['mainEntity']))

    def test_canonical_and_og_are_escaped(self):
        self.write('content/pages/special.md', SPECIAL)
        self.build(live=False)
        doc = (Path(gen.OUT) / 'special' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<title>Tom and &quot;Jerry&quot; &lt;b&gt;</title>', doc)
        self.assertIn('<meta name="description" content="Say &quot;hi&quot; and bye">', doc)
        self.assertIn('<link rel="canonical" href="https://example.com/a?x=1&amp;y=2">', doc)
        self.assertIn('<meta property="og:title" content="OG and &quot;title&quot; &lt;x&gt;">', doc)
        self.assertIn('<meta property="og:description" content="Say &quot;hi&quot; and bye">', doc)
        self.assertIn('<meta property="og:url" content="https://example.com/a?x=1&amp;y=2">', doc)
        self.assertIn('<meta property="og:image" content="https://fsho.co/logo.webp">', doc)
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', doc)
        self.assertIn('<meta name="twitter:title" content="OG and &quot;title&quot; &lt;x&gt;">', doc)
        self.assertNotIn('content="Tom & "Jerry"', doc)
        blocks = ld_blocks(doc)
        faq = next(b for b in blocks if b['@type'] == 'FAQPage')
        self.assertEqual(faq['mainEntity'][0]['acceptedAnswer']['text'], 'Own & answer </script><script>alert(1)')
        raw = re.search(r'<script type="application/ld\+json">(\{"@context":"https://schema.org","@type":"FAQPage".*?)</script>', doc).group(1)
        self.assertNotIn('</script>', raw)
        self.assertIn('<\\/script>', raw)
        # Default page with no og_image uses summary and the title, still escaped.
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertIn('twitter:card" content="summary"', home)
        self.assertIn('og:title" content="Sell My House Fast for Cash | Fair and Simple Home Offer"', home)
        self.assertIn('og:site_name" content="Fair and Simple Home Offer"', home)
        self.assertIn('"name":"Fair and Simple Home Offer"', home)
        self.assertNotIn('property="og:image"', home)

    def test_404_path(self):
        self.build(live=False)
        page = Path(gen.OUT) / '404.html'
        self.assertTrue(page.is_file())
        self.assertFalse((Path(gen.OUT) / '404' / 'index.html').exists())
        doc = page.read_text(encoding='utf-8')
        self.assertIn('noindex,nofollow', doc)
        self.assertIn('href="/"', doc)
        self.assertIn('href="/#offer"', doc)
        self.assertIn('Get My Fair Cash Offer', doc)
        self.assertIn('Back to home', doc)
        self.assertIn('canonical" href="https://fsho.co/404.html"', doc)
        sitemap = (Path(gen.OUT) / 'sitemap.xml').read_text(encoding='utf-8')
        self.assertNotIn('404', sitemap)
        redirects = (Path(gen.OUT) / '_redirects').read_text(encoding='utf-8')
        self.assertTrue(redirects.rstrip().endswith('/* /404.html 404'), redirects[-80:])
        self.assertIn('ErrorDocument 404 /404.html', (Path(gen.OUT) / '.htaccess').read_text(encoding='utf-8'))
        self.assertIn('error_page 404 /404.html;', (Path(gen.OUT) / 'redirects.conf').read_text(encoding='utf-8'))

    def test_form1_schema_and_per_page_cta(self):
        data, path = self.site()
        address = next(f for f in data['form1_fields'] if f['name'] == 'address')
        address['label'] = 'House address'
        self.save_site(data, path)
        self.write('content/pages/cta-page.md', '''---
title: "CTA page"
meta_description: "cta"
template: basic
cta_label: "Page specific heading"
---
{{cta}}

{{cta:Explicit heading}}
''')
        self.build(live=False)
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertIn('id="ts-form"', home)
        self.assertIn('<label>Name<input name="name" autocomplete="name" required></label>', home)
        self.assertIn('<label>Address of the property you want to sell<input name="address" autocomplete="address-line1" required></label>', home)
        self.assertNotIn('autocomplete="street-address"', home)
        self.assertIn('<label>Phone<input name="phone" type="tel" autocomplete="tel" inputmode="tel" required></label>', home)
        self.assertIn('<label>Email<input name="email" type="email" autocomplete="email" required></label>', home)
        self.assertNotIn('name="form_id" value="1"', home)
        self.assertNotIn('House address', home)
        self.assertIn('var FSHO={endpoint:""', home)
        ohio_form = (Path(gen.OUT) / 'sell-your-house-fast-in-ohio' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('data-public="1"', ohio_form)
        self.assertIn('id="ts-form"', ohio_form)
        self.assertNotIn('action="/step-2/"', ohio_form)
        self.assertNotIn('name="form_id" value="1"', ohio_form)
        self.assertNotIn('House address', ohio_form)
        cta = (Path(gen.OUT) / 'cta-page' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<h2>Page specific heading</h2>', cta)
        self.assertIn('<h2>Explicit heading</h2>', cta)
        ohio = (Path(gen.OUT) / 'sell-your-house-fast-in-ohio' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<h2>Get your Ohio cash offer</h2>', ohio)
        plain = (Path(gen.OUT) / 'how-it-works' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<h2>Ready to see your options?</h2>', plain)

        original = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))

        data = json.loads(json.dumps(original))
        data['form1_fields'] = [f for f in data['form1_fields'] if f['name'] != 'phone']
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('missing "phone"' in e for e in errors), errors)

        data = json.loads(json.dumps(original))
        for field in data['form1_fields']:
            if field['name'] == 'email':
                field['required'] = 'yes'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('email' in e and 'required must be true or false' in e for e in errors), errors)

        data = json.loads(json.dumps(original))
        for field in data['form1_fields']:
            if field['name'] in ('first', 'last', 'phone'):
                field['pair'] = 'broken'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('pair "broken" must be exactly two consecutive fields' in e for e in errors), errors)


    def test_consent_guard_fails_a_form_without_required_consent(self):
        good = ('<form id="x"><label class="consent" data-consent-size="12"><input type="checkbox" name="consent" required aria-describedby="consent-err">'
                '<small>Text. Address suggestions are powered by Google Maps; <a href="https://policies.google.com/terms">T</a> <a href="https://policies.google.com/privacy">P</a></small></label>'
                '<p class="consent-err" id="consent-err" role="alert"></p></form>')
        self.assertEqual(gen.form_consent_problems(good), [])
        self.assertTrue(gen.form_consent_problems('<form id="y"><input name="email"></form>'))
        self.assertTrue(gen.form_consent_problems(good.replace(' required', '')))
        self.assertTrue(gen.form_consent_problems(good.replace(' required', ' required checked')))
        self.assertTrue(gen.form_consent_problems(good.replace('https://policies.google.com/privacy', '/privacy/')))
        self.assertTrue(gen.consent_font_problems('<style>label.consent{font-size:8px}</style>'))
        self.assertTrue(gen.consent_font_problems('<style>#ts-form label.consent small{font-size:.5rem}</style>'))
        self.assertEqual(gen.consent_font_problems('<style>label.consent{font-size:.75rem}label.consent small{font-size:1em}</style>'), [])
        self.build(live=False)
        for fp in Path(gen.OUT).rglob('*.html'):
            self.assertEqual(gen.form_consent_problems(fp.read_text(encoding='utf-8')), [], str(fp))

    def test_public_two_stage_consent_profiles_and_sotellus(self):
        google = 'https://share.google/xhED38I3oGqYAQE21'
        facebook = 'https://www.facebook.com/profile.php?id=61581144807978'
        bbb = 'https://www.bbb.org/us/mi/grand-rapids/profile/real-estate-investing/fair-and-simple-home-offer-0372-38321834'
        bbb_reviews = bbb + '/customer-reviews'
        link = 'target="_blank" rel="noopener noreferrer"'
        disclosure = 'Reply STOP to opt out, HELP for help.'
        removed = 'required to buy or sell'
        self.build(live=False)
        pages = {
            'index.html': Path(gen.OUT) / 'index.html',
            'how-it-works': Path(gen.OUT) / 'how-it-works' / 'index.html',
            'contact-us': Path(gen.OUT) / 'contact-us' / 'index.html',
            'stop-foreclosure': Path(gen.OUT) / 'stop-foreclosure' / 'index.html',
            'north-carolina': Path(gen.OUT) / 'sell-your-house-fast-in-north-carolina' / 'index.html',
            'sell-your-house-as-is': Path(gen.OUT) / 'sell-your-house-as-is' / 'index.html',
            'companies-that-buy-houses': Path(gen.OUT) / 'companies-that-buy-houses' / 'index.html',
            'sell-your-house-for-cash': Path(gen.OUT) / 'sell-your-house-for-cash' / 'index.html',
            'sell-your-house-fast': Path(gen.OUT) / 'sell-your-house-fast' / 'index.html',
            'sell-your-house-without-a-realtor': Path(gen.OUT) / 'sell-your-house-without-a-realtor' / 'index.html',
            'selling-a-house-in-pre-foreclosure': Path(gen.OUT) / 'selling-a-house-in-pre-foreclosure' / 'index.html',
            'selling-a-house-in-divorce': Path(gen.OUT) / 'selling-a-house-in-divorce' / 'index.html',
            'selling-an-inherited-house': Path(gen.OUT) / 'selling-an-inherited-house' / 'index.html',
            'selling-a-house-in-probate': Path(gen.OUT) / 'selling-a-house-in-probate' / 'index.html',
            'selling-a-house-with-tenants': Path(gen.OUT) / 'selling-a-house-with-tenants' / 'index.html',
        }
        markets = list((self.root / 'content' / 'markets').glob('*.json'))
        self.assertEqual(len(markets), 39)
        for market in markets:
            slug = json.loads(market.read_text(encoding='utf-8'))['slug']
            pages[slug] = Path(gen.OUT) / slug / 'index.html'
        phone = 'tel:+19106366669'
        for name, path in pages.items():
            html = path.read_text(encoding='utf-8')
            self.assertIn('data-public="1"', html, name)
            self.assertIn('id="ts-form"', html, name)
            self.assertIn('["decision_maker", "I\'m an heir, executor, or have power of attorney"]', html, name)
            self.assertNotIn("I'm an heir, executor, or POA", html, name)
            self.assertIn('is_test: options.isTest === true', html, name)
            self.assertIn('chooseAdapter({ isTest: testOn })', html, name)
            self.assertNotIn('FSHO_CONSENT_PREVIEW', html, name)
            self.assertNotIn('action="/step-2/"', html, name)
            self.assertNotIn('?consent-size', html, name)
            self.assertNotIn('consent-sizes', html, name)
            self.assertNotIn('[PLACEHOLDER:', html, name)
            self.assertNotIn('homes listed with an agent', html, name)
            self.assertNotIn('less than 7 years', html, name)
            if name in {spec['slug'] for spec in AD_LANDINGS}:
                self.assertNotIn('class="mnav"', html, name)
                self.assertIn('class="top top-slim"', html, name)
            else:
                self.assertIn('class="mnav"', html, name)
            self.assertIn(phone, html, name)
            # Taylor, Nov 22, 2026: the consent box is required on every form, never pre-checked, and names Google Maps.
            box = re.search(r'<label class="consent" data-consent-size="12"><input type="checkbox" name="consent" required aria-describedby="consent-err">(.*?)</label>', html)
            self.assertIsNotNone(box, name)
            self.assertNotIn('checked', box.group(0).split('<small>')[0], name)
            self.assertIn('Address search by Google Maps', box.group(0), name)
            self.assertIn('href="https://policies.google.com/terms" target="_blank" rel="noopener noreferrer"', box.group(0), name)
            self.assertIn('href="https://policies.google.com/privacy" target="_blank" rel="noopener noreferrer"', box.group(0), name)
            self.assertIn('<p class="consent-err" id="consent-err" role="alert"></p>', html, name)
            self.assertIn(disclosure, box.group(0), name)
            self.assertNotIn(removed, html, name)
            self.assertIn('href="/text-messaging-terms/"', box.group(0), name)
            self.assertIn('href="/privacy/"', box.group(0), name)
            self.assertNotIn('font-size:7px', html, name)
            self.assertNotIn('font-size:7.5px', html, name)
            self.assertIn('font-size:.75rem;line-height:1.45', html, name)
            self.assertNotIn('font-size:8px', html, name)
            self.assertEqual(gen.consent_font_problems(html), [], name)
            self.assertIn('<title>', html, name)
            self.assertNotIn('&amp;', re.search(r'<title>.*?</title>', html).group(0), name)
            self.assertNotIn('&amp;', re.search(r'property="og:title" content="[^"]*"', html).group(0), name)
            self.assertNotIn('&amp;', re.search(r'property="og:site_name" content="[^"]*"', html).group(0), name)
            self.assertNotIn('&amp;', re.search(r'name="twitter:title" content="[^"]*"', html).group(0), name)
            self.assertIn(f'href="{google}" {link}', html, name)
            self.assertIn(f'href="{bbb}" {link}', html, name)
            # Compact-trust heroes (cash + companies) keep the Facebook profile in LocalBusiness sameAs
            # but drop the Facebook badge from the form hero so the offer button fits on a small phone.
            if name in ('companies-that-buy-houses', 'sell-your-house-for-cash') or html.find('class="hero hasproof hlite"') != -1:
                self.assertIn(facebook, html, name)
                self.assertNotIn('fb-white.webp', html.split('<main>',1)[1].split('</main>',1)[0], name)
            else:
                self.assertIn(f'href="{facebook}" {link}', html, name)
        quiet = {
            'faq': Path(gen.OUT) / 'faq' / 'index.html',
            'our-company': Path(gen.OUT) / 'our-company' / 'index.html',
            'privacy': Path(gen.OUT) / 'privacy' / 'index.html',
            'step-2': Path(gen.OUT) / 'step-2' / 'index.html',
        }
        for name, path in quiet.items():
            html = path.read_text(encoding='utf-8')
            self.assertNotIn('data-public="1"', html, name)
            self.assertNotIn('id="ts-form"', html, name)
        faq = quiet['faq'].read_text(encoding='utf-8')
        company = quiet['our-company'].read_text(encoding='utf-8')
        self.assertIn(f'href="{google}" {link}', company)
        self.assertIn(f'href="{facebook}" {link}', company)
        self.assertIn(f'href="{bbb}" {link}', company)
        self.assertNotIn('5-star', faq)
        self.assertIn('<a href="mailto:offer@fsho.co">offer@fsho.co</a>', faq)
        self.assertNotIn('offer@fairandsimplehomeoffer.com', faq)
        self.assertIn('tel:+19106366669', faq)
        step2 = quiet['step-2'].read_text(encoding='utf-8')
        self.assertNotIn('id="qf"', step2)
        self.assertNotIn('We got your info', step2)
        self.assertIn('does not mean we received your information', step2)
        self.assertIn('tel:+19106366669', step2)
        thanks = (Path(gen.OUT) / 'thank-you' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('Local demo', thanks)
        self.assertNotIn('Expect a call', thanks)
        self.assertIn('does not confirm a request', thanks)
        self.assertIn('tel:+19106366669', thanks)
        privacy = quiet['privacy'].read_text(encoding='utf-8')
        terms = (Path(gen.OUT) / 'terms-conditions' / 'index.html').read_text(encoding='utf-8')
        sms = (Path(gen.OUT) / 'text-messaging-terms' / 'index.html').read_text(encoding='utf-8')
        help_line = 'email offer@fsho.co.'
        for html in (privacy, terms, sms):
            self.assertNotIn('PLACEHOLDER', html)
            self.assertNotIn('(888) 892-3602', html)
            self.assertNotIn('info@fairandsimplehomeoffer.com', html)
            self.assertNotIn('andrew@fairandsimplehomeoffer.com', html)
            self.assertNotIn('offer@fairandsimplehomeoffer.com', html)
            self.assertIn(help_line, html)
            self.assertIn('href="/privacy/"', html)
            self.assertIn('Google Analytics', html) if html is privacy else None
        self.assertEqual(privacy.count(help_line), 1)
        self.assertEqual(terms.count(help_line), 2)
        self.assertEqual(sms.count(help_line), 2)
        self.assertIn('using Google Analytics', privacy)
        self.assertIn('Google Adwords tracking cookie', privacy)
        self.assertIn('Google AdWords remarketing service', privacy)
        self.assertIn('href="/contact-us/"', privacy)
        self.assertIn('https://fsho.co/', terms)
        self.assertNotIn('fairandsimplehomeoffer.com/', terms)
        self.assertIn('href="tel:+19106366669">(910) 636-6669</a>', terms)
        self.assertIn('Text Messaging Terms/ SMS Terms', sms)
        self.assertNotIn('tel:+1888', terms)
        reviews = (Path(gen.OUT) / 'reviews' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('id="ts-form"', reviews)
        self.assertIn(f'href="{google}" {link}', reviews)
        self.assertIn(f'href="{facebook}" {link}', reviews)
        self.assertIn(f'href="{bbb}" {link}', reviews)
        self.assertIn(f'href="{bbb_reviews}" {link}', reviews)
        self.assertIn('fair-and-simple-home-offer', reviews)
        self.assertEqual(len(re.findall(r'<iframe\b[^>]*sotellus\.com/widgets/stu-react-reviews-header', reviews)), 1)
        self.assertEqual(len(re.findall(r'<iframe\b[^>]*sotellus\.com/widgets/stu-react-reviews-slider', reviews)), 1)
        self.assertIn('title="Fair and Simple Home Offer review summary"', reviews)
        self.assertIn('title="Fair and Simple Home Offer reviews"', reviews)
        self.assertIn('loading="lazy"', reviews)
        self.assertIn('height="480"', reviews)
        self.assertIn('style="border:0"', reviews)
        self.assertIsNone(re.search(r'<script[^>]+sotellus\.com', reviews))
        self.assertIsNone(re.search(r'<script[^>]+src="https://www\.googletagmanager\.com/gtm\.js', reviews))
        home = pages['index.html'].read_text(encoding='utf-8')
        nc_html = pages['north-carolina'].read_text(encoding='utf-8')
        self.assertNotIn('sotellus.com', home)
        self.assertIn('alt="5-star rated on Google"', home)
        self.assertIn('alt="A+ BBB rating"', home)
        self.assertIn('alt="5-star rated on Facebook"', home)
        self.assertIn('Sell your house as-is · No fees · No repairs', home)
        self.assertNotIn('Family-owned since 2017', home)
        self.assertNotIn('No fees or commissions', home)
        self.assertNotIn('.trust li{background:#ffffff1f;border-radius:99px', home)
        self.assertIn('.trust{list-style:none;padding:0;margin:16px 0 0;display:flex;flex-direction:column;align-items:center;gap:10px}', home)
        self.assertIn('.trust li:has(a.badge){background:none;padding:0;display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:10px 12px;max-width:100%}', home)
        for html, name in ((home, 'home'), (reviews, 'reviews'), (nc_html, 'north-carolina')):
            trust_html = re.search(r'<ul class="trust">(.*?)</ul>', html).group(1)
            self.assertIn('<li class="trust-logos">', trust_html, name)
            self.assertEqual(trust_html.count('<li'), 1, name)
            self.assertEqual(trust_html.count('class="badge"'), 3, name)
            self.assertIn('google-ratings.webp', trust_html, name)
            self.assertIn('bbb-white.webp', trust_html, name)
            self.assertIn('fb-white.webp', trust_html, name)
            self.assertNotIn('Family-owned since 2017', trust_html, name)
            self.assertNotIn('No fees or commissions', trust_html, name)
        for html in (home, nc_html):
            self.assertIn('multi-family properties (2–4 units)', html)
            self.assertNotIn('class="ph"', html)
        test_page = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('data-public="1"', test_page)
        test_box = re.search(r'<label class="consent" data-consent-size="12"><input type="checkbox" name="consent" required aria-describedby="consent-err">', test_page)
        self.assertIsNotNone(test_box)
        self.assertNotIn('checked', test_box.group(0))
        self.assertIn(disclosure, test_page)

        os.environ['CONTEXT'] = 'deploy-preview'
        self.build(live=False)
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        preview_test = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('?consent-size', home)
        self.assertNotIn('consent-sizes', home)
        self.assertIn('data-consent-size="12"', home)
        self.assertIn('data-public="1"', home)
        self.assertIn('id="ts-form"', preview_test)
        self.assertIn("<title>This page isn't in use | Fair and Simple Home Offer</title>", preview_test)
        self.assertIn("<h1>This page isn't in use.</h1>", preview_test)
        self.assertIn('Test mode only. Needs ?test=1. This page stays noindex.', preview_test)
        self.assertNotIn("This page isn't used anymore.", preview_test)
        self.assertNotIn('not available on the live site', preview_test)
        self.assertIn('noindex,nofollow', preview_test)
        self.assert_ownership_label(home)
        self.assert_ownership_label(preview_test)
        os.environ['CONTEXT'] = 'production'
        self.build(live=False)
        prod = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        prod_test = (Path(gen.OUT) / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('?consent-size', prod)
        self.assertNotIn('consent-sizes', prod)
        self.assertIn('data-public="1"', prod)
        self.assertIn('data-consent-size="12"', prod)
        self.assert_ownership_label(prod)
        self.assertNotIn('id="ts-form"', prod_test)
        self.assert_unused_test_page(prod_test)
        self.assertIn('Fair and Simple Home Offer</title>', prod)
        self.assertNotIn('&amp;', re.search(r'<title>.*?</title>', prod).group(0))

    def test_offer_href_follows_the_hero_form(self):
        self.build(live=False)
        out = Path(gen.OUT)
        form_pages = [
            out / 'index.html',
            out / 'how-it-works' / 'index.html',
            out / 'contact-us' / 'index.html',
            out / 'stop-foreclosure' / 'index.html',
        ]
        for spec in AD_LANDINGS:
            form_pages.append(out / spec['slug'] / 'index.html')
        for market in (self.root / 'content' / 'markets').glob('*.json'):
            slug = json.loads(market.read_text(encoding='utf-8'))['slug']
            form_pages.append(out / slug / 'index.html')
        self.assertEqual(len(form_pages), 53)
        cash = re.compile(r'<a class="btn btn-o" href="([^"]+)">Get My Fair Cash Offer</a>')
        sticky = re.compile(r'<a class="sticky s2b" href="([^"]+)">Get Offer</a>')
        for path in form_pages:
            html = path.read_text(encoding='utf-8')
            self.assertEqual(html.count('id="offer"'), 1, path)
            self.assertEqual(html.count('id="ts-form"'), 1, path)
            self.assertEqual(sticky.findall(html), ['#offer'], path)
            self.assertEqual(cash.findall(html), ['#offer'], path)
            self.assertNotIn('href="/#offer"', html, path)
            # The inherited lander carries its own eyebrow (Andrew's "no repairs, no cleanout, no fees" line).
            eyebrow = 'No repairs · No cleanout · No fees' if 'selling-an-inherited-house' in str(path) else 'Sell your house as-is · No fees · No repairs'
            self.assertIn(f'<p class="eyebrow">{eyebrow}</p>', html, path)
        home = (out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<h1>Sell your house fast, for a fair cash offer, on your timeline.</h1>', home)
        self.assertNotIn('Brett C.', home)
        self.assertNotIn('Sale price', home)
        self.assertIn('<td class="us">On your timeline</td>', home)
        self.assertIn('Fair &amp; Simple Cash Offer', home)
        self.assertIn('Our Market-Sale Option', home)
        self.assertIn('Traditional Listing', home)
        no_form = {
            'faq': out / 'faq' / 'index.html',
            'our-company': out / 'our-company' / 'index.html',
            'reviews': out / 'reviews' / 'index.html',
            'service-areas': out / 'service-areas' / 'index.html',
            'privacy': out / 'privacy' / 'index.html',
            'terms': out / 'terms-conditions' / 'index.html',
            'sms': out / 'text-messaging-terms' / 'index.html',
            'thank-you': out / 'thank-you' / 'index.html',
            'step-2': out / 'step-2' / 'index.html',
            '404': out / '404.html',
            'test-intake': out / 'test-intake' / 'index.html',
        }
        band_pages = {'faq', 'our-company', 'reviews', 'service-areas', '404'}
        for name, path in no_form.items():
            html = path.read_text(encoding='utf-8')
            self.assertNotIn('id="offer"', html, name)
            self.assertNotIn('data-public="1"', html, name)
            self.assertEqual(sticky.findall(html), ['/#offer'], name)
            self.assertNotIn('href="#offer"', html, name)
            if name == 'test-intake':
                continue
            self.assertNotIn('id="ts-form"', html, name)
            if name in band_pages:
                self.assertEqual(cash.findall(html), ['/#offer'], name)
            else:
                self.assertEqual(cash.findall(html), [], name)
        faq = no_form['faq'].read_text(encoding='utf-8')
        reviews = no_form['reviews'].read_text(encoding='utf-8')
        self.assertIn('What types of properties do you buy?', faq)
        self.assertIn('<h1>Straight answers before you decide.</h1>', faq)
        self.assertNotIn('Brett C.', reviews)
        self.assertNotIn('Brett C.', faq)
        ohio = (out / 'sell-your-house-fast-in-ohio' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('Questions about selling in Ohio? Read the FAQ.', ohio)
        self.assertNotIn('Brett C.', ohio)
        # State pages carry only their own state FAQ (content/markets "local"), never the shared site FAQ.
        faq_blocks = [b for b in ld_blocks(ohio) if b.get('@type') == 'FAQPage']
        self.assertEqual(len(faq_blocks), 1)
        qs = [q['name'] for q in faq_blocks[0]['mainEntity']]
        self.assertEqual(qs, ['How does foreclosure work in Ohio?', 'What is a point-of-sale inspection in Ohio?', 'Do Ohio sellers have to fill out a disclosure form?', 'How does probate work for an Ohio house?'])
        self.assertIn('href="/sell-your-house-for-cash/"', ohio.split('<main>', 1)[1].split('</main>', 1)[0])
        self.assertIn('href="/companies-that-buy-houses/"', ohio.split('<main>', 1)[1].split('</main>', 1)[0])
        for q in qs:
            self.assertIn(f'<summary>{q}</summary>', ohio)
        self.assertNotIn('What types of properties do you buy?', ohio)

    def test_seo_pass_zip_reviews_links_states_and_team_slots(self):
        os.environ.pop('CONTEXT', None)
        self.build(live=True)
        out = Path(gen.OUT)
        home = (out / 'index.html').read_text(encoding='utf-8')
        biz = next(b for b in ld_blocks(home) if b.get('@type') == 'LocalBusiness')
        self.assertEqual(biz['address']['postalCode'], '49525')
        for rel in ('index.html', 'our-company/index.html', 'sell-your-house-fast-in-ohio/index.html', 'faq/index.html'):
            html = (out / rel).read_text(encoding='utf-8')
            self.assertNotIn('49505', html, rel)
            foot = html.split('<footer', 1)[1]
            self.assertIn('href="/sell-your-house-for-cash/"', foot, rel)
            self.assertIn('href="/companies-that-buy-houses/"', foot, rel)
        main = home.split('<main>', 1)[1].split('</main>', 1)[0]
        self.assertIn('href="/sell-your-house-for-cash/"', main)
        self.assertIn('href="/companies-that-buy-houses/"', main)
        areas = (out / 'service-areas' / 'index.html').read_text(encoding='utf-8').split('<main>', 1)[1].split('</main>', 1)[0]
        self.assertIn('href="/sell-your-house-for-cash/"', areas)
        self.assertIn('href="/companies-that-buy-houses/"', areas)
        # Every state page has its own notes section with a state FAQ.
        for d in sorted(out.glob('sell-your-house-fast-in-*')):
            html = (d / 'index.html').read_text(encoding='utf-8')
            if 'http-equiv="refresh"' in html or '</main>' not in html:
                continue
            self.assertIn('id="state-notes"', html, d.name)
        # Team: only real people with a full bio (plus Sarah). Koa, Kalyn, Jordan, Connor, and Sarah each have a photo.
        # The hidden internal "Step trace" heading is gone from every built page.
        for f in out.rglob('*.html'):
            self.assertNotIn('Step trace', f.read_text(encoding='utf-8'), str(f))
        koa = [
            'I’m Koa, Head of Acquisitions at Fair and Simple Home Offer. I lead the team that works directly with homeowners, and we have one goal: to help people sell without stress, hidden fees, or a runaround.',
            'Many sellers who reach out to us are dealing with something big, like an inherited home, a move, or a house that needs more work than they can take on. We listen first. Then we lay out every option plainly, whether that’s a fast cash offer or our RetailMax program, which aims for top dollar. You’ll know your numbers up front, and if another path is better for you, we’ll tell you.',
            'Outside of work, my faith and my family come first. I’m a husband and a dad of three, and I bring the same values to every conversation with a seller: honesty, respect, and treating people the way I’d want my own family treated.',
        ]
        jordan = [
            "As an Acquisition Manager, I'm passionate about helping homeowners simplify the home-selling process and find solutions tailored to their unique circumstances. I take pride in building genuine relationships, understanding each homeowner's needs, and providing a straightforward, transparent, and stress-free experience.",
            "I believe selling a home doesn't have to be complicated. My goal is to help homeowners confidently navigate their options and find a solution that allows them to move forward on their own terms.",
            "Outside of work, I enjoy spending time with my wife and three children. I love being actively involved in my kids' youth sports and supporting their growth and development both on and off the field.",
        ]
        connor = [
            "Connor runs Fair and Simple Home Offer's marketing from start to finish. Once we're working on your property, he builds the plan, manages the contractors and agents involved, pulls together the photos and details, and keeps every step on track through closing. Nothing gets tossed out there and forgotten, because Connor owns the whole process.",
            "He's a family guy at heart. When he's not working, you'll find him with his family and his fiancée, Kaylen, or chasing golf balls on the course (and watching it when he can't get out to play). He brings that same down-to-earth, honest approach to his work, so you'll always know exactly where things stand.",
        ]
        def team_cards(about, preview=False):
            self.assertEqual(about.count('id="team"'), 1)
            team = about.split('<div id="team">', 1)[1].split('</figure></section></div>', 1)[0]
            self.assertEqual(team.count('<section '), 5)
            self.assertIn('<h2>Meet Koa</h2><p class="tm-role">Head of Acquisitions</p>', team)
            for para in koa:
                self.assertIn(f'<p>{para}</p>', team)
            self.assertIn('<img src="/koa-family-768.webp" srcset="/koa-family-400.webp 400w, /koa-family-768.webp 768w"', team)
            self.assertIn('width="768" height="960" alt="Koa with his wife and their three children" loading="lazy" decoding="async"', team)
            # Kalyn (Dec 7): her own bio word for word and her headshot, right after Koa.
            self.assertIn('<h2>Meet Kalyn</h2>', team)
            self.assertIn('<p>With 10 years of experience in real estate, Kalyn has worked across residential, commercial, and investment real estate', team)
            self.assertIn('<img src="/kalyn-headshot-768.webp" srcset="/kalyn-headshot-400.webp 400w, /kalyn-headshot-768.webp 768w"', team)
            # Jordan (Dec 2026): bio word for word, card after Kalyn, with his family photo.
            self.assertIn('<h2>Meet Jordan</h2><p class="tm-role">Acquisition Manager</p>', team)
            self.assertEqual(team.count('Meet Jordan'), 1)
            for para in jordan:
                self.assertIn(f'<p>{para}</p>', team)
            jordan_card = team.split('id="team-jordan"', 1)[1]
            self.assertIn('<img src="/jordan-headshot.webp"', jordan_card)
            self.assertIn('width="768" height="960" alt="Jordan with his wife and their three children"', jordan_card)
            self.assertNotIn('data:image/svg+xml,', jordan_card.split('</figure>', 1)[0])
            self.assertNotIn('src=""', jordan_card)
            self.assertLess(team.index('Meet Koa'), team.index('Meet Kalyn'))
            self.assertLess(team.index('Meet Kalyn'), team.index('Meet Jordan'))
            self.assertNotIn('Kaylin', about)
            self.assertNotIn('Kaylin', (out / 'faq' / 'index.html').read_text(encoding='utf-8'))
            # Connor (Taylor, 2026-12-11): title and bio word for word as Connor approved them, after Jordan.
            # His fiancée is Kaylen (her spelling, kept on purpose; not the FAQ's Kalyn, and never Kaylin).
            self.assertEqual(team.count('Meet Connor'), 1)
            connor_card = team.split('id="team-connor"', 1)[1].split('</section>', 1)[0]
            self.assertIn('<h2>Meet Connor</h2><p class="tm-role">Marketing Coordinator</p>', connor_card)
            self.assertEqual(connor_card.count('<p>'), 2)
            for para in connor:
                self.assertIn(f'<p>{para}</p>', connor_card)
            self.assertIn('Kaylen', connor_card)
            self.assertIn('<img src="/connor-headshot.webp" ', connor_card)
            self.assertIn('width="768" height="960" alt="Connor, smiling, in a blue suit, white shirt, and blue bow tie"', connor_card)
            self.assertNotIn('data:image/svg+xml,', connor_card)
            self.assertLess(team.index('Meet Jordan'), team.index('Meet Connor'))
            # Sarah, the AI assistant, last (Taylor, 2026-12-11): role and bio word for word.
            self.assertLess(team.index('Meet Connor'), team.index('Meet Sarah'))
            self.assertEqual(team.count('Meet Sarah'), 1)
            sarah_card = team.split('id="team-sarah"', 1)[1]
            self.assertIn('<h2>Meet Sarah</h2><p class="tm-role">Our AI Assistant</p>', sarah_card)
            self.assertEqual(sarah_card.count('<p>'), 1)
            self.assertIn("<p>Sarah is Fair and Simple Home Offer's AI assistant. She's often the first voice you'll hear from us. She follows up when you reach out, answers your quick questions, and gets you on the phone with one of our acquisition specialists, live or at a time that works for you. Sarah works around the clock so no call or message slips through the cracks. Every offer and every decision comes from a real person on our team. If you'd rather talk to a human, just tell Sarah and she'll connect you.</p>", sarah_card)
            self.assertIn('<img src="/sarah-headshot.webp" ', sarah_card)
            self.assertIn('width="768" height="960"', sarah_card)
            self.assertNotIn('data:image/svg+xml,', sarah_card)
            self.assertTrue(about.index('id="team-jordan"') < about.index('id="team-connor"') < about.index('id="team-sarah"'))
            self.assertEqual(re.findall(r'id="team-([a-z]+)"', team), ['koa', 'kalyn', 'jordan', 'connor', 'sarah'])
            self.assertNotIn('Taylor', team)
            self.assertNotIn('tm-ph', about)
            self.assertNotIn('PLACEHOLDER', about)
            self.assertNotIn('placeholder', team.lower())
            # Koa sits right under Meet Andrew, and Andrew's section is untouched.
            self.assertLess(about.index('Meet Andrew'), about.index('Meet Koa'))
            self.assertIn('/andrew-family-beach-768.webp', about.split('id="team"', 1)[0])
            # No team employee list in JSON-LD. The only Person is the founder, Andrew.
            biz = next(b for b in ld_blocks(about) if b.get('@type') == 'LocalBusiness')
            self.assertEqual(biz.get('founder'), {'@type': 'Person', 'name': 'Andrew Collier'})
            self.assertNotIn('employee', biz)
        about = (out / 'our-company' / 'index.html').read_text(encoding='utf-8')
        team_cards(about)
        self.assertTrue((out / 'koa-family-400.webp').is_file())
        self.assertTrue((out / 'koa-family-768.webp').is_file())
        self.assertTrue((out / 'jordan-headshot.webp').is_file())
        self.assertTrue((out / 'connor-headshot.webp').is_file())
        # Taking the one file away brings the monogram back. Putting the same file back
        # is the whole change: the photo returns, with no other edit.
        photo = self.root / 'content' / 'media' / 'jordan-headshot.webp'
        held = photo.read_bytes()
        photo.unlink()
        try:
            _, warns = self.build(live=False)
            self.assertFalse(any('jordan-headshot.webp' in w for w in warns), warns)
            missing = (out / 'our-company' / 'index.html').read_text(encoding='utf-8')
            card = missing.split('id="team-jordan"', 1)[1].split('</section>', 1)[0]
            self.assertIn('data:image/svg+xml,', card)
            self.assertNotIn('/jordan-headshot.webp', card)
            self.assertIn("I'm passionate about helping homeowners", card)
        finally:
            photo.write_bytes(held)
        self.build(live=False)
        team_cards((out / 'our-company' / 'index.html').read_text(encoding='utf-8'), preview=True)
        os.environ['CONTEXT'] = 'production'
        try:
            self.build(live=False)
            team_cards((out / 'our-company' / 'index.html').read_text(encoding='utf-8'))
        finally:
            os.environ.pop('CONTEXT', None)
        os.environ['CONTEXT'] = 'deploy-preview'
        try:
            # Previews show what production shows, plus the dashed placeholder where words are pending.
            self.build(live=False)
            team_cards((out / 'our-company' / 'index.html').read_text(encoding='utf-8'), preview=True)
            site = json.loads((self.root / 'content' / 'site.json').read_text(encoding='utf-8'))
            # A member missing any field (here: the photo) is never shown, not even as a placeholder.
            site['team']['members'].append({'name': 'Jordan', 'heading': 'Meet Jordan', 'role': 'Role', 'bio': ['Bio.'], 'photo': '', 'photo_alt': 'x'})
            self.write('content/site.json', json.dumps(site))
            self.build(live=False)
            team_cards((out / 'our-company' / 'index.html').read_text(encoding='utf-8'), preview=True)
            # The master switch hides the whole section.
            site['team']['show'] = False
            self.write('content/site.json', json.dumps(site))
            self.build(live=False)
            about = (out / 'our-company' / 'index.html').read_text(encoding='utf-8')
            self.assertNotIn('id="team"', about)
            self.assertNotIn('Meet Koa', about)
        finally:
            os.environ.pop('CONTEXT', None)

    def test_team_role_and_bio_are_optional_with_a_preview_only_placeholder(self):
        out = Path(gen.OUT)
        def about_html():
            return (out / 'our-company' / 'index.html').read_text(encoding='utf-8')
        def connor_card(h):
            return h.split('id="team-connor"', 1)[1].split('</section>', 1)[0]
        def build_ctx(ctx, live=False):
            os.environ.pop('CONTEXT', None)
            if ctx: os.environ['CONTEXT'] = ctx
            try:
                self.build(live=live)
            finally:
                os.environ.pop('CONTEXT', None)
        site = json.loads((self.root / 'content' / 'site.json').read_text(encoding='utf-8'))
        # Test-only copy: take Connor's role and bio off his real card (photo only) to exercise optional role and bio.
        c = next(m for m in site['team']['members'] if m['name'] == 'Connor')
        c.pop('role', None)
        c.pop('bio', None)
        self.write('content/site.json', json.dumps(site))
        # Production, via Netlify CONTEXT or --live: name and photo only. No empty elements, no schema entry.
        for ctx, live in (('production', False), (None, True)):
            build_ctx(ctx, live)
            h = about_html()
            card = connor_card(h)
            self.assertNotIn('tm-role', card)
            self.assertNotIn('tm-ph', h)
            self.assertNotIn('PLACEHOLDER', h)
            self.assertNotIn('<p></p>', card)
            self.assertNotIn('jobTitle', h)
        # Every non-production build shows the dashed placeholder, and only on the card with a gap.
        for ctx in (None, 'deploy-preview', 'branch-deploy'):
            build_ctx(ctx)
            h = about_html()
            self.assertEqual(h.count('PLACEHOLDER (preview only)'), 1, ctx)
            self.assertIn('PLACEHOLDER (preview only): Connor\u2019s title and bio pending', connor_card(h))
            self.assertNotIn('tm-role', connor_card(h))
            self.assertNotIn('jobTitle', h)
        # A role alone: the role shows and the placeholder asks only for the bio. A bio alone: only for the title.
        for field, val, want in (('role', 'Acquisition Manager', 'Connor\u2019s bio pending'), ('bio', ['One real paragraph.'], 'Connor\u2019s title pending')):
            s2 = json.loads(json.dumps(site))
            next(m for m in s2['team']['members'] if m['name'] == 'Connor')[field] = val
            self.write('content/site.json', json.dumps(s2))
            build_ctx(None)
            card = connor_card(about_html())
            self.assertIn(want, card)
            self.assertEqual(('tm-role' in card), field == 'role')
            build_ctx('production')
            self.assertNotIn('tm-ph', about_html())
            self.assertNotIn('PLACEHOLDER', about_html())

    def test_andrew_fixes_faq_meta_email_and_idle_gtm(self):
        self.build(live=False)
        out = Path(gen.OUT)
        want = 'Cash offer or market sale: how our 24-hour offer works, selling as-is with no repairs or fees, and closing on your timeline. Call (910) 636-6669.'
        faq = (out / 'faq' / 'index.html').read_text(encoding='utf-8')
        self.assertIn(f'<meta name="description" content="{want}">', faq)
        self.assertIn(f'<meta property="og:description" content="{want}">', faq)
        self.assertIn(f'<meta name="twitter:description" content="{want}">', faq)
        self.assertNotIn('what we still need Andrew or Taylor to confirm', faq)
        for p in out.rglob('*.html'):
            doc = p.read_text(encoding='utf-8')
            self.assertNotIn('offer@fairandsimplehomeoffer.com', doc, str(p))
            self.assertNotIn('GTM-WWPBQGDZ', doc, str(p))
        self.assertIn('<a href="mailto:offer@fsho.co">offer@fsho.co</a>', faq)
        test_page = (out / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('requestIdleCallback(go', test_page)
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        self.assertIn('"GTM-TM6JSDLB"', gen.gtm_loader(site))
        bad = dict(site, gtm_id='GTM-PLACEHOLDER')
        self.assertEqual(gen.gtm_loader(bad), '')

    def test_whatconverts_form_set_is_on_public_form_pages_only(self):
        self.build(live=False)
        out = Path(gen.OUT)
        home = (out / 'index.html').read_text(encoding='utf-8')
        probate = (out / 'selling-a-house-in-probate' / 'index.html').read_text(encoding='utf-8')
        faq = (out / 'faq' / 'index.html').read_text(encoding='utf-8')
        test_page = (out / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        tag = '<script>window.FSHO_WC_FORM_SET="209270";</script>'
        self.assertEqual(home.count(tag), 1)
        self.assertEqual(probate.count(tag), 1)
        self.assertNotIn('<script>window.FSHO_WC_FORM_SET=', faq)
        self.assertNotIn('<script>window.FSHO_WC_FORM_SET=', test_page)
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        self.assertEqual(gen.wc_form_set(site), '209270')
        self.assertEqual(gen.wc_form_set(dict(site, whatconverts=dict(site['whatconverts'], form_set_id=''))), '')
        self.assertEqual(gen.wc_form_set(dict(site, whatconverts=dict(site['whatconverts'], enabled=False))), '')
        errs = []
        gen.check_whatconverts(dict(site, whatconverts=dict(site['whatconverts'], form_set_id='12a')), errs)
        self.assertTrue(any('form_set_id' in e for e in errs), errs)

    def test_whatconverts_profile_is_enabled_on_public_pages(self):
        init = (
            '<script>var $wc_load=function(a){return JSON.parse(JSON.stringify(a))},'
            '$wc_leads=$wc_leads||{doc:{url:$wc_load(document.URL),ref:$wc_load(document.referrer),'
            'search:$wc_load(location.search),hash:$wc_load(location.hash)}};</script>'
        )
        tag = '<script src="//s.ksrndkehqnwntyxlhgto.com/176490.js" defer></script>'
        pair = init + tag
        self.build(live=False)
        out = Path(gen.OUT)
        pages, redirects = [], []
        for path in out.rglob('*.html'):
            text = path.read_text(encoding='utf-8')
            rel = str(path.relative_to(out))
            if 'class="sticky"' in text:
                pages.append((rel, text))
            else:
                redirects.append((rel, text))
        self.assertEqual(len(pages), 66)  # + /wholesalers/ (noindex DQ page, still has the sticky bar markup)
        self.assertEqual(len(redirects), 16)
        for rel, text in pages:
            if rel in ('test-intake/index.html', 'wholesalers/index.html'):
                self.assertNotIn('$wc_load', text, rel)
                self.assertNotIn('176490', text, rel)
                self.assertNotIn('ksrndkehqnwntyxlhgto', text, rel)
                continue
            self.assertEqual(text.count(pair), 1, rel)
            self.assertLess(text.index(pair), text.index('<style>'), rel)
            self.assertLess(text.index(init), text.index(tag), rel)
            self.assertNotIn('<script src="//s.ksrndkehqnwntyxlhgto.com/176490.js"></script>', text, rel)
            self.assertNotIn('https://s.ksrndkehqnwntyxlhgto.com', text, rel)
            self.assertIn('tracking:false', text, rel)
            self.assertIn('clickcease:""', text, rel)
            self.assertIn('https://www.clickcease.com/monitor/stat.js', text, rel)
            self.assertNotIn('<script src="https://www.clickcease.com/monitor/cccontrack.js"', text, rel)
            self.assertIsNone(re.search(r'<script[^>]+src="https://www\.googletagmanager\.com/gtm\.js', text), rel)
        for rel, text in redirects:
            self.assertIn('Moved here', text, rel)
            self.assertNotIn('$wc_load', text, rel)
            self.assertNotIn('176490', text, rel)
            self.assertNotIn('ksrndkehqnwntyxlhgto', text, rel)

        original = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        data, path = self.site()
        data['whatconverts']['enabled'] = False
        self.save_site(data, path)
        self.build(live=False)
        home = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        faq = (Path(gen.OUT) / 'faq' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('$wc_load', home)
        self.assertNotIn('176490', home)
        self.assertNotIn('176490', faq)
        self.assertIn('href="#offer"', home)
        self.assertIn('href="/#offer"', faq)
        self.assertIn('tracking:false', home)
        self.assertFalse(data['lead_form']['enabled'])

        data = json.loads(json.dumps(original))
        data['whatconverts']['profile_id'] = '999999'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('profile_id must be 176490' in e for e in errors), errors)

        data = json.loads(json.dumps(original))
        data['whatconverts']['script_host'] = 'https://s.ksrndkehqnwntyxlhgto.com'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('script_host must be //s.ksrndkehqnwntyxlhgto.com' in e for e in errors), errors)

        data = json.loads(json.dumps(original))
        data['whatconverts']['enabled'] = 'yes'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('whatconverts.enabled must be true or false' in e for e in errors), errors)

    def test_approved_pixels_are_on_public_pages_and_conversions_wait_for_reserve(self):
        curly = re.compile('[\u2018\u2019\u201c\u201d\u2013\u2014]')
        gtm_ns = (
            '<noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-TM6JSDLB" '
            'height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
        )
        self.build(live=False)
        out = Path(gen.OUT)
        home = (out / 'index.html').read_text(encoding='utf-8')
        faq = (out / 'faq' / 'index.html').read_text(encoding='utf-8')
        step2 = (out / 'step-2' / 'index.html').read_text(encoding='utf-8')
        thanks = (out / 'thank-you' / 'index.html').read_text(encoding='utf-8')
        test_page = (out / 'test-intake' / 'index.html').read_text(encoding='utf-8')
        pixels_js = (ROOT / 'build' / 'pixels.js').read_text(encoding='utf-8')
        two_stage = (ROOT / 'build' / 'two-stage.js').read_text(encoding='utf-8')
        self.assertIsNone(curly.search(pixels_js))
        self.assertIsNone(curly.search(two_stage[two_stage.index('function notifyReservedPixels'):two_stage.index('function fireExit')]))
        self.assertIn('<h1>Sell your house fast, for a fair cash offer, on your timeline.</h1>', home)
        self.assertIn('Fair &amp; Simple Cash Offer', home)
        self.assertNotIn('Brett C.', home)
        self.assertIn('og:site_name" content="Fair and Simple Home Offer"', home)
        agent = next(b for b in ld_blocks(home) if b['@type'] == 'LocalBusiness')
        self.assertEqual(agent['name'], 'Fair and Simple Home Offer')
        self.assertNotIn('aggregateRating', json.dumps(ld_blocks(home)))
        self.assertNotIn('google-site-verification', home)
        self.assertNotIn('fairandsimplehomeoffer.com', home.split('<footer', 1)[0])
        for doc, name in ((home, 'home'), (faq, 'faq'), (step2, 'step-2'), (thanks, 'thank-you')):
            head, rest = doc.split('</head>', 1)
            body_open = rest.split('<body>', 1)[1].split('<header', 1)[0]
            self.assertIsNone(curly.search(head[head.index('<meta name="viewport"'):head.index('<title>')]), name)
            self.assertIsNone(curly.search(body_open), name)
            self.assertIn('<body>' + gtm_ns, doc, name)
            # app.js demo (tracking off), the head idle loader, and armGtm on form pages.
            self.assertEqual(doc.count('https://www.googletagmanager.com/gtm.js?id='), 3 if 'function armGtm' in doc else 2, name)
            self.assertEqual(head.count('<script>window.dataLayer=window.dataLayer||[];(function(w,d,id){'), 1, name)
            self.assertIn('requestIdleCallback(go,{timeout:2000})', head, name)
            self.assertIn('setTimeout(go,1500)', head, name)
            self.assertIn('})(window,document,"GTM-TM6JSDLB")</script>', head, name)
            self.assertNotIn('GTM-WWPBQGDZ', doc, name)
            self.assertEqual(doc.count('ns.html?id=GTM-TM6JSDLB'), 1, name)
            # The only gtag.js is the Ads remarketing loader (shared dataLayer, AW-16781895992). See test_ads_remarketing_*.
            self.assertEqual(doc.count('googletagmanager.com/gtag/js?id='), 1, name)
            self.assertNotIn("gtag('config'", doc, name)
            self.assertNotIn('gtag("config"', doc, name)
            self.assertNotIn('G-M60CT888RJ', doc, name)
            self.assertNotIn('rel="preconnect" href="https://www.googletagmanager.com"', doc, name)
            # stat.js and fbevents.js wait 4s after load. No preconnect, so the phone does not open those connections during first paint.
            self.assertNotIn('rel="preconnect" href="https://www.clickcease.com"', head, name)
            self.assertNotIn('dns-prefetch" href="//www.clickcease.com"', head, name)
            self.assertIn('__fshoDelay=function', head, name)
            self.assertIn('setTimeout(run,4000)', head, name)
            self.assertIn('window.__fshoDelay(function(){script.src=target', head, name)
            self.assertIn('window.__fshoDelay(function(){t.src=v;', head, name)
            self.assertIn('https://www.clickcease.com/monitor/stat.js', head, name)
            self.assertIn('src="https://monitor.clickcease.com/stats/stats.aspx"', head, name)
            self.assertNotIn('cccontrack.js', head, name)
            self.assertNotIn('conversions.aspx', head, name)
            self.assertIn('https://www.clickcease.com/monitor/cccontrack.js', body_open, name)
            self.assertIn('https://monitor.clickcease.com/conversions/conversions.aspx?value=0', body_open, name)
            self.assertNotIn('src="https://monitor.clickcease.com/conversions/', doc, name)
            self.assertIn("fbq('init', '959620977142967');", head, name)
            self.assertIn("fbq('track', 'PageView');", head, name)
            self.assertNotIn("fbq('track', 'Lead'", head, name)
            self.assertNotIn('fbq("track", "Lead"', head, name)
            self.assertIn('fbq("track", "Lead"', body_open, name)
            self.assertIn('https://connect.facebook.net/en_US/fbevents.js', head, name)
            self.assertIn('oaiq("init", { pixelId: "AMsRexCaeaxScDiV9SGJcP" });', head, name)
            self.assertIn('https://bzrcdn.openai.com/sdk/oaiq.min.js', head, name)
            self.assertNotIn('oaiq("measure"', head, name)
            self.assertIn('oaiq("measure", "lead_created"', body_open, name)
            self.assertIn('custom_event_name: "seller_form_completed"', body_open, name)
            self.assertIn('window.FSHO_PIXELS=', body_open, name)
            self.assertIn('AW-16781895992/YrLzCKa9g4sdELjSncI-', body_open, name)
            self.assertIn('tracking:false', doc, name)
            self.assertIn('clickcease:""', doc, name)
            self.assertLess(head.index('var $wc_load=function'), head.index('176490.js'), name)
            self.assertLess(head.index('176490.js'), head.index('__fshoDelay'), name)
            gtm = head.split('window.dataLayer=window.dataLayer', 1)[1].split('</script>', 1)[0]
            self.assertNotIn('__fshoDelay', gtm, name)
        self.assertIn('publicForm: publicForm', home)
        self.assertIn('data-public="1"', home)
        self.assertIn('href="#offer"', home)
        self.assertNotIn('href="/#offer"', home)
        self.assertIn('href="/#offer"', faq)
        self.assertNotIn('id="ts-form"', faq)
        self.assertNotIn('id="offer"', step2)
        self.assertNotIn('id="offer"', thanks)
        self.assertNotIn('data-public="1"', step2)
        self.assertNotIn('data-public="1"', thanks)
        for src in (pixels_js, two_stage[two_stage.index('function notifyReservedPixels'):two_stage.index('function fireExit')]):
            self.assertNotIn('/step-2', src)
            self.assertNotIn('/thank-you', src)
            self.assertNotIn('pagePath', src)
            self.assertNotIn('location.pathname', src)
        self.assertIn('config.publicForm', two_stage[two_stage.index('function fireConversion'):two_stage.index('function fireExit')])
        self.assertNotIn('googletagmanager.com/gtag/js', pixels_js)
        self.assertIn('transport_type: "beacon"', pixels_js)
        self.assertIn('click_to_call', pixels_js)
        self.assertIn('value: 1.0', pixels_js)
        self.assertIn('currency: "USD"', pixels_js)
        self.assertIn('clickcease:""', test_page)
        self.assertIn('tracking:false', test_page)
        self.assertNotIn('data-public="1"', test_page)
        for needle in (
            '176490', '__fshoDelay',
            'monitor.clickcease.com/stats', 'fbevents', 'oaiq', 'ns.html',
            'FSHO_PIXELS', 'cccontrack', "fbq(", 'fbq("',
        ):
            self.assertNotIn(needle, test_page, needle)
        self.assertNotIn('data-public="1"', test_page)
        moved = [p for p in out.rglob('*.html') if 'Moved here' in p.read_text(encoding='utf-8')]
        self.assertEqual(len(moved), 16)
        for path in moved:
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('176490', text)
            self.assertNotIn('clickcease', text.lower())
            self.assertNotIn('fbq', text)
            self.assertNotIn('oaiq', text)
            self.assertNotIn('ns.html', text)
        original = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        data, path = self.site()
        data['pixels']['enabled'] = False
        self.save_site(data, path)
        self.build(live=False)
        quiet = (Path(gen.OUT) / 'index.html').read_text(encoding='utf-8')
        self.assertIn('176490.js', quiet)
        self.assertIn('clickcease:""', quiet)
        self.assertNotIn('rel="preconnect" href="https://www.clickcease.com"', quiet)
        self.assertNotIn('__fshoDelay', quiet)
        self.assertNotIn('monitor.clickcease.com/stats', quiet)
        self.assertNotIn('fbevents.js', quiet)
        self.assertNotIn('oaiq.min.js', quiet)
        self.assertNotIn('ns.html', quiet)
        self.assertNotIn('FSHO_PIXELS', quiet)
        self.assertIn('href="#offer"', quiet)
        data = json.loads(json.dumps(original))
        data['pixels']['meta_pixel_id'] = '1'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('meta_pixel_id must be 959620977142967' in e for e in errors), errors)
        data = json.loads(json.dumps(original))
        data['pixels']['openai_pixel_id'] = 'other'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('openai_pixel_id must be AMsRexCaeaxScDiV9SGJcP' in e for e in errors), errors)
        data = json.loads(json.dumps(original))
        data['pixels']['ads_call_send_to'] = 'AW-1/label'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('ads_call_send_to must be AW-16781895992/YrLzCKa9g4sdELjSncI-' in e for e in errors), errors)
        data = json.loads(json.dumps(original))
        data['gtm_id'] = 'GTM-OTHER'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('gtm_id must be GTM-TM6JSDLB' in e for e in errors), errors)

    def ads_remarketing_pages(self):
        """Every built page except the redirect stubs and the noindex test harness."""
        self.build(live=False)
        out = Path(gen.OUT)
        pages = {}
        for f in sorted(out.rglob('*.html')):
            rel = f.relative_to(out).as_posix()
            doc = f.read_text(encoding='utf-8')
            if re.search(r'http-equiv="?refresh', doc):
                continue
            pages[rel] = doc
        return pages

    def test_ads_remarketing_loads_on_every_public_page_type_without_touching_gtm(self):
        pages = self.ads_remarketing_pages()
        # Landing pages, state pages, situation pages, /next-steps/, /privacy/, forms, 404, the homepage.
        for rel in ('index.html', 'privacy/index.html', 'next-steps/index.html', 'sell-your-house-for-cash/index.html',
                    'companies-that-buy-houses/index.html', 'selling-a-house-in-probate/index.html',
                    'sell-your-house-fast-in-ohio/index.html', 'faq/index.html', 'step-2/index.html',
                    'thank-you/index.html', 'our-company/index.html', '404.html'):
            self.assertIn(rel, pages, rel)
        public = {r: d for r, d in pages.items() if r not in ('test-intake/index.html', 'wholesalers/index.html')}
        self.assertGreater(len(public), 50)
        for rel, doc in public.items():
            head = doc.split('</head>', 1)[0]
            self.assertEqual(doc.count('__fshoAds'), 2, rel)
            self.assertEqual(head.count('<script>(function(w,d,id){function go(){if(w.__fshoAds)return;w.__fshoAds=1;'), 1, rel)
            self.assertIn('var L=w.dataLayer=w.dataLayer||[];function g(){L.push(arguments)}g("js",new Date());g("config",id);', head, rel)
            self.assertIn('})(window,document,"AW-16781895992")</script>', head, rel)
            # One gtag.js request for the Ads tag, on the shared dataLayer (no &l=: a separate layer stops the GTM call tag).
            self.assertEqual(doc.count('googletagmanager.com/gtag/js?id='), 1, rel)
            self.assertIn('s.src="https://www.googletagmanager.com/gtag/js?id="+encodeURIComponent(id);', head, rel)
            self.assertNotIn('&l=', head, rel)
            # Same timing as the GTM loader: idle after load, or the first tap or key press. Never on parse.
            self.assertIn('requestIdleCallback(go,{timeout:2000})', head, rel)
            self.assertIn('w.addEventListener("load",idle,{once:true})', head, rel)
            loader = head.split('<script>(function(w,d,id){function go(){if(w.__fshoAds)', 1)[1].split('</script>', 1)[0]
            # Only the two setup commands are pushed, once, and never an event or a conversion.
            self.assertEqual(loader.count('g("'), 2, rel)
            self.assertNotIn('.push({', loader, rel)
            self.assertNotIn('"event"', loader, rel)
            self.assertNotIn('conversion', loader, rel)
            self.assertNotIn('YrLzCKa9g4sdELjSncI-', loader, rel)
            self.assertNotIn('click_to_call', loader, rel)
            # gtag stays a local function: no window.gtag, or pixels.js would add a direct call conversion next to GTM's.
            self.assertNotIn('window.gtag', doc, rel)
            self.assertNotIn('w.gtag', loader, rel)
            self.assertNotIn('function gtag', doc, rel)
            # GTM still loads once from its own loader, before ours, and WhatConverts once.
            self.assertEqual(head.count('<script>window.dataLayer=window.dataLayer||[];(function(w,d,id){'), 1, rel)
            self.assertEqual(head.count('176490.js'), 1, rel)
            self.assertLess(head.index('window.dataLayer=window.dataLayer'), head.index('__fshoAds'), rel)
            self.assertNotIn('__fshoDelay', loader, rel)
        self.assertNotIn('__fshoAds', pages['test-intake/index.html'])
        self.assertNotIn('googletagmanager.com/gtag/js', pages['test-intake/index.html'])
        self.assertNotIn('__fshoAds', pages['wholesalers/index.html'])
        self.assertNotIn('googletagmanager.com/gtag/js', pages['wholesalers/index.html'])

    def test_ads_remarketing_is_locked_and_can_be_switched_off(self):
        data, path = self.site()
        original = json.loads(json.dumps(data))
        data['pixels']['ads_remarketing_id'] = 'AW-1'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('ads_remarketing_id must be AW-16781895992' in e for e in errors), errors)
        data = json.loads(json.dumps(original))
        data['pixels']['ads_remarketing'] = 'yes'
        self.save_site(data, path)
        errors, _warns = self.check()
        self.assertTrue(any('ads_remarketing must be true or false' in e for e in errors), errors)
        data = json.loads(json.dumps(original))
        data['pixels']['ads_remarketing'] = False
        self.save_site(data, path)
        pages = self.ads_remarketing_pages()
        for rel, doc in pages.items():
            self.assertNotIn('__fshoAds', doc, rel)
            self.assertNotIn('googletagmanager.com/gtag/js', doc, rel)
            if rel not in ('test-intake/index.html', 'wholesalers/index.html'):
                self.assertIn('GTM-TM6JSDLB', doc, rel)
                self.assertEqual(doc.split('</head>', 1)[0].count('176490.js'), 1, rel)
        data = json.loads(json.dumps(original))
        data['pixels']['enabled'] = False
        self.save_site(data, path)
        pages = self.ads_remarketing_pages()
        self.assertTrue(all('__fshoAds' not in d for d in pages.values()))

    def test_pixels_js_still_has_no_gtag_so_calls_stay_gtm_only(self):
        src = (ROOT / 'build' / 'pixels.js').read_text(encoding='utf-8')
        code = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
        self.assertNotIn('gtag/js', code)
        self.assertNotIn('__fshoAds', code)
        self.assertIsNone(re.search(r'\b(window|win|globalThis|self)\.gtag\s*=(?!=)', code))
        self.assertIsNone(re.search(r'function\s+gtag\b', code))

    def test_ad_landing_pages_are_unique_indexable_and_public(self):
        self.build(live=False)
        out = Path(gen.OUT)
        home = (out / 'index.html').read_text(encoding='utf-8')
        stop = (out / 'stop-foreclosure' / 'index.html').read_text(encoding='utf-8')
        sitemap = (out / 'sitemap.xml').read_text(encoding='utf-8')
        nav_hrefs = {item['href'] for item in json.loads((self.root / 'content' / 'site.json').read_text(encoding='utf-8'))['nav']}
        self.assertIn('<h1>Stop Foreclosure</h1>', stop)
        self.assertIn('If you are behind, you still have choices', stop)
        self.assertIn('href="/selling-a-house-in-pre-foreclosure/"', stop)
        self.assertIn('<h1>Sell your house fast, for a fair cash offer, on your timeline.</h1>', home)
        self.assertNotIn('<h1>Sell your house fast, for a fair price, on your timeline.</h1>', home)
        self.assertNotIn('Brett C.', home)
        header = re.search(r'<header class="top">.*?</header>', home, re.S).group(0)
        mains = {}
        titles, metas, h1s = [], [], []
        form = '<div id="ts-app" data-public="1"><form id="ts-form" action="#" method="post">'
        gtm_ns = (
            '<noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-TM6JSDLB" '
            'height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
        )
        for spec in AD_LANDINGS:
            slug = spec['slug']
            href = f'/{slug}/'
            self.assertNotIn(href, nav_hrefs, slug)
            self.assertNotIn(f'href="{href}"', header, slug)
            html = (out / slug / 'index.html').read_text(encoding='utf-8')
            mains[slug] = re.search(r'<main>(.*)</main>', html, re.S).group(1)
            self.assertNotIn('name="robots" content="noindex,nofollow"', html, slug)
            self.assertIn(f'<loc>https://fsho.co{href}</loc>', sitemap, slug)
            self.assertIn(f'<link rel="canonical" href="https://fsho.co{href}">', html, slug)
            self.assertEqual(re.findall(r'<h1>(.*?)</h1>', html), [spec['h1']], slug)
            title = re.search(r'<title>(.*?)</title>', html).group(1)
            desc = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
            self.assertEqual(title, gen.link_preview(spec['title']), slug)
            self.assertEqual(html_mod.unescape(desc), gen.link_preview(spec['meta']), slug)
            self.assertLessEqual(len(spec['title']), spec.get('max_title', 60), slug)
            self.assertLessEqual(len(spec['meta']), 155, slug)
            self.assertNotIn('&amp;', title, slug)
            titles.append(title)
            metas.append(html_mod.unescape(desc))
            h1s.append(spec['h1'])
            self.assertIn(form, html, slug)
            self.assertEqual(html.count('id="offer"'), 1, slug)
            self.assertEqual(html.count('id="two-stage"'), 1, slug)
            self.assertEqual(html.count('id="ts-form"'), 1, slug)
            self.assertIn('>Get My Offer &rarr;</button>', html, slug)
            self.assertIn('href="#offer">Get Offer</a>', html, slug)
            self.assertIn('tel:+19106366669', html, slug)
            self.assertIn('(910) 636-6669', html, slug)
            self.assertIn('/.netlify/functions/intake-producer', html, slug)
            self.assertIn('data-public="1"', html, slug)
            self.assertNotIn('action="/step-2/"', html, slug)
            self.assertNotIn('name="form_id" value="1"', html, slug)
            self.assertNotIn('name="gclid"', html, slug)
            self.assertNotIn('Test mode only', html, slug)
            visible = re.sub(r'<script\b[^>]*>.*?</script>', '', mains[slug], flags=re.S)
            visible = re.sub(r'<style\b[^>]*>.*?</style>', '', visible, flags=re.S)
            self.assertNotIn('Brett C.', visible, slug)
            self.assertNotIn('Sell your house fast, for a fair cash offer', html, slug)
            self.assertIn('More answers are on the FAQ page.', html, slug)
            if slug in ('companies-that-buy-houses', 'sell-your-house-fast', 'sell-your-house-without-a-realtor'):
                self.assertIn('3–6 months+', html, slug)
                self.assertNotIn('Sale price', html, slug)
            else:
                self.assertNotIn('3–6 months', html, slug)
            for bad in ('lorem', 'tbd', 'placeholder', 'todo', 'fixme'):
                self.assertNotIn(bad, visible.lower(), '%s %s' % (slug, bad))
            self.assertIn('<body>' + gtm_ns, html, slug)
            self.assertEqual(html.count('ns.html?id=GTM-TM6JSDLB'), 1, slug)
            self.assertEqual(html.count('googletagmanager.com/gtag/js?id='), 1, slug)
            self.assertNotIn("gtag('config'", html, slug)
            self.assertNotIn('google-site-verification', html, slug)
            self.assertNotIn('fairandsimplehomeoffer.com', html, slug)
            self.assertIn('https://www.clickcease.com/monitor/stat.js', html, slug)
            self.assertNotIn('<script src="https://www.clickcease.com/monitor/cccontrack.js"', html, slug)
            self.assertIn("fbq('track', 'PageView');", html, slug)
            self.assertIn('oaiq("init", { pixelId: "AMsRexCaeaxScDiV9SGJcP" });', html, slug)
            self.assertIn('window.FSHO_PIXELS=', html, slug)
            self.assertIn('<script src="//s.ksrndkehqnwntyxlhgto.com/176490.js" defer></script>', html, slug)
            self.assertIn('class="top top-slim"', html, slug)
            self.assertIn('class="btn btn-o hd-jump" href="#offer">Get your offer</a>', html, slug)
            self.assertNotIn('class="mnav"', html, slug)
            self.assertIn('class="ft ft-slim"', html, slug)
            foot = html.split('<footer', 1)[1]
            self.assertIn('href="/how-it-works/">How It Works</a>', foot, slug)
            self.assertIn('href="/privacy/"', foot, slug)
            self.assertIn('1971 E Beltline Ave NE Ste 106, Grand Rapids, MI 49525', foot, slug)
            self.assertNotIn('Email offer@fsho.co', foot, slug)
            self.assertNotIn('<nav>', html.split('<header', 1)[1].split('</header>', 1)[0], slug)
            self.assertIn('tracking:false', html, slug)
            self.assertIn('clickcease:""', html, slug)
            agent = next(b for b in ld_blocks(html) if b.get('@type') == 'LocalBusiness')
            self.assertEqual(agent['url'], 'https://fsho.co/', slug)
            self.assertEqual(agent['name'], 'Fair and Simple Home Offer', slug)
            faqs = faq_pairs(html)
            self.assertGreaterEqual(len(faqs), 2, slug)
            self.assertLessEqual(len(faqs), spec.get('max_faq', 6), slug)
            self.assertTrue(any(b.get('@type') == 'FAQPage' for b in ld_blocks(html)), slug)
            self.assertEqual(len(faqs), len(next(b for b in ld_blocks(html) if b.get('@type') == 'FAQPage')['mainEntity']), slug)
        self.assertEqual(len(set(titles)), len(AD_LANDINGS))
        self.assertEqual(len(set(metas)), len(AD_LANDINGS))
        self.assertEqual(len(set(h1s)), len(AD_LANDINGS))
        self.assertNotIn(home_h1(home), h1s)
        self.assertNotIn('Stop Foreclosure', h1s)
        for spec in AD_LANDINGS:
            for other, main in mains.items():
                if other == spec['slug']:
                    self.assertIn(spec['only'], main, spec['slug'])
                else:
                    self.assertNotIn(spec['only'], main, '%s leaked into %s' % (spec['slug'], other))
        pre = mains['selling-a-house-in-pre-foreclosure']
        divorce = mains['selling-a-house-in-divorce']
        probate = mains['selling-a-house-in-probate']
        inherited = mains['selling-an-inherited-house']
        tenants = mains['selling-a-house-with-tenants']
        for main in (pre, divorce, probate):
            self.assertIn('We are not attorneys', main)
        self.assertIn('hud.gov/counseling', pre)
        self.assertIn('href="/stop-foreclosure/"', pre)
        self.assertNotIn('<h1>Stop Foreclosure</h1>', pre)
        self.assertIn('href="/selling-a-house-in-probate/"', inherited)
        self.assertIn('href="/selling-an-inherited-house/"', probate)
        self.assertIn('We do not evict tenants', tenants)
        self.assertIn('do not promise the tenants will leave', tenants)
        self.assertNotIn('we will evict', tenants.lower())
        self.assertNotIn('<h1>Sell your house fast, for a fair price, on your timeline.</h1>', mains['sell-your-house-fast'])


    def test_offer_email_is_in_footer_schema_and_llms(self):
        self.build(live=False)
        out = Path(gen.OUT)
        email = 'offer@fsho.co'
        footer_bit = (
            '<p class="contact"><a href="tel:+19106366669">(910) 636-6669</a> · call or text · '
            f'<a class="mail" href="mailto:{email}">Email {email}</a></p>'
        )
        pages = list(out.rglob('*.html'))
        self.assertGreater(len(pages), 10)
        footed = 0
        for path in pages:
            doc = path.read_text(encoding='utf-8')
            self.assertNotIn('GTM-WWPBQGDZ', doc, str(path))
            if '<footer' not in doc:
                continue
            footed += 1
            if 'class="ft ft-slim"' in doc:
                self.assertIn(
                    '<p class="contact"><a href="tel:+19106366669">(910) 636-6669</a> · call or text</p>',
                    doc, str(path))
                self.assertNotIn('Email offer@fsho.co', doc.split('<footer', 1)[1], str(path))
            else:
                self.assertIn(footer_bit, doc, str(path))
            blocks = ld_blocks(doc)
            agent = next(b for b in blocks if b.get('@type') == 'LocalBusiness')
            self.assertEqual(agent['email'], email, str(path))
            self.assertEqual(agent['contactPoint']['@type'], 'ContactPoint', str(path))
            self.assertEqual(agent['contactPoint']['email'], email, str(path))
            self.assertEqual(agent['contactPoint']['telephone'], '+19106366669', str(path))
            self.assertEqual(agent['contactPoint']['contactType'], 'customer service', str(path))
            raw = re.search(r'<script type="application/ld\+json">(.*?)</script>', doc).group(1)
            json.loads(raw)
        self.assertGreater(footed, 10)
        llms = (out / 'llms.txt').read_text(encoding='utf-8')
        self.assertIn('# Fair & Simple Home Offer', llms)
        self.assertIn('https://fsho.co/', llms)
        self.assertIn('real estate solutions and investment firm that helps homeowners sell burdensome houses.', llms)
        self.assertIn('Contact: offer@fsho.co', llms)
        for rel in ('contact-us/index.html', 'our-company/index.html', 'privacy/index.html', 'terms-conditions/index.html', 'text-messaging-terms/index.html', '404.html'):
            self.assertIn(f'href="mailto:{email}"', (out / rel).read_text(encoding='utf-8'), rel)
        home = (out / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(home.count('ns.html?id=GTM-TM6JSDLB'), 1)
        self.assertIn('/.netlify/functions/intake-producer', home)

    # ---- GEO technical batch ----
    CITY = """---
state: North Carolina
city: Testville
slug: sell-your-house-fast-in-testville-nc
title: "Sell a House in Testville | Fair & Simple Home Offer"
meta_description: "Test meta."
headline: "Test headline"
hero_sub: "Test sub"
answer: "Direct answer here."
%s
faq:
  - q: "First local question?"
    a: "First local answer."
  - q: "Second local question?"
    a: "Second local answer."
---
"""

    def test_geo_schema_defaults_omit_empty_entity_fields(self):
        sj = self.root / 'content' / 'site.json'
        site = json.loads(sj.read_text(encoding='utf-8'))
        site['entity'] = {'same_as': [], 'area_served': [], 'address': {}}
        sj.write_text(json.dumps(site), encoding='utf-8')
        self.build(live=False)
        out = Path(gen.OUT)
        home = ld_blocks((out / 'index.html').read_text(encoding='utf-8'))
        agent = next(b for b in home if b['@type'] == 'LocalBusiness')
        self.assertEqual(agent['@id'], 'https://fsho.co/#business')
        for k in ('sameAs', 'areaServed', 'address'):
            self.assertNotIn(k, agent)
        svc = next(b for b in home if b['@type'] == 'Service')
        self.assertEqual(svc['provider'], {'@id': 'https://fsho.co/#business'})
        self.assertNotIn('areaServed', svc)
        crumbs = next(b for b in home if b['@type'] == 'BreadcrumbList')
        self.assertEqual([i['name'] for i in crumbs['itemListElement']], ['Home'])
        nc = ld_blocks((out / 'sell-your-house-fast-in-north-carolina/index.html').read_text(encoding='utf-8'))
        crumbs = next(b for b in nc if b['@type'] == 'BreadcrumbList')
        self.assertEqual([i['position'] for i in crumbs['itemListElement']], [1, 2, 3])
        self.assertEqual(next(b for b in nc if b['@type'] == 'Service')['areaServed'], [{'@type': 'State', 'name': 'North Carolina'}])
        contact = ld_blocks((out / 'contact-us/index.html').read_text(encoding='utf-8'))
        self.assertFalse([b for b in contact if b['@type'] == 'Service'])
        self.assertTrue([b for b in contact if b['@type'] == 'BreadcrumbList'])
        ti = (out / 'test-intake/index.html').read_text(encoding='utf-8')
        self.assertNotIn('BreadcrumbList', ti)

    def test_entity_fields_are_wired_when_set(self):
        sj = self.root / 'content' / 'site.json'
        site = json.loads(sj.read_text(encoding='utf-8'))
        site['entity'] = {'same_as': ['https://example.com/profile'], 'area_served': ['Wake County'], 'address': {'addressLocality': 'Raleigh', 'addressRegion': 'NC'}}
        sj.write_text(json.dumps(site), encoding='utf-8')
        self.build(live=False)
        home = ld_blocks((Path(gen.OUT) / 'index.html').read_text(encoding='utf-8'))
        agent = next(b for b in home if b['@type'] == 'LocalBusiness')
        self.assertEqual(agent['sameAs'], ['https://example.com/profile'])
        self.assertEqual(agent['areaServed'], [{'@type': 'Place', 'name': 'Wake County'}])
        self.assertEqual(agent['address'], {'@type': 'PostalAddress', 'addressLocality': 'Raleigh', 'addressRegion': 'NC'})
        self.assertEqual(next(b for b in home if b['@type'] == 'Service')['areaServed'], [{'@type': 'Place', 'name': 'Wake County'}])

    def test_site_entity_is_wired_and_address_is_visible(self):
        self.build(live=False)
        out = Path(gen.OUT)
        agent = next(b for b in ld_blocks((out / 'index.html').read_text(encoding='utf-8')) if b['@type'] == 'LocalBusiness')
        self.assertEqual(agent['address']['postalCode'], '49525')
        self.assertEqual(len(agent['sameAs']), 4)
        self.assertEqual(agent['sameAs'][3], 'https://www.youtube.com/@FairandSimpleHomeOffer')
        self.assertEqual(agent['sameAs'][2], 'https://share.google/xhED38I3oGqYAQE21')
        line = '1971 E Beltline Ave NE Ste 106, Grand Rapids, MI 49525'
        for rel in ('index.html', 'contact-us/index.html', 'reviews/index.html'):
            self.assertIn(line, (out / rel).read_text(encoding='utf-8'), rel)
        self.assertIn('Our office', (out / 'contact-us/index.html').read_text(encoding='utf-8'))
        self.assertNotIn('<address', (out / 'test-intake/index.html').read_text(encoding='utf-8'))
        for f in out.rglob('*.html'):
            self.assertNotIn('/mi/rockford/', f.read_text(encoding='utf-8'), str(f))

    def test_guard_blocks_copy_that_says_consent_is_optional(self):
        for bad in ('You do not have to check it.', 'It does not block the form.', 'Consent is not required to get an offer.', 'The consent box is optional.', 'Leaving it blank is fine.'):
            self.assertTrue(gen.consent_optional_hits(f'<p>{bad}</p>'), bad)
        for ok in ('Consent is not a condition of purchase.', 'The consent box starts unchecked, and it has to be checked before the form will send.'):
            self.assertEqual(gen.consent_optional_hits(ok), [], ok)
        sj = self.root / 'content' / 'site.json'
        raw = sj.read_text(encoding='utf-8').replace('it has to be checked before the form will send', 'You do not have to check it, and leaving it blank does not block the form')
        sj.write_text(raw, encoding='utf-8')
        errors, _ = self.check()
        self.assertTrue(any('consent is optional' in e for e in errors), errors)

    def test_entity_fields_reject_bad_values(self):
        sj = self.root / 'content' / 'site.json'
        site = json.loads(sj.read_text(encoding='utf-8'))
        site['entity'] = {'same_as': ['http://insecure.example'], 'address': {'streetAddress': '1 Main St'}}
        sj.write_text(json.dumps(site), encoding='utf-8')
        site, pages, markets, redirects, errs = self.load()
        errors, _ = gen.check(site, pages, markets, redirects, errs)
        self.assertTrue(any('same_as' in e for e in errors), errors)
        self.assertTrue(any('addressLocality' in e for e in errors), errors)

    def test_sitemap_is_valid_xml_with_lastmod_and_no_invented_dates(self):
        import xml.etree.ElementTree as ET
        orig = gen.git_lastmod
        try:
            gen.git_lastmod = lambda rel: '2026-01-02'
            self.build(live=False)
            ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
            root = ET.parse(Path(gen.OUT) / 'sitemap.xml').getroot()
            rows = root.findall('s:url', ns)
            self.assertGreater(len(rows), 10)
            for r in rows:
                self.assertEqual(r.find('s:lastmod', ns).text, '2026-01-02')
            gen.git_lastmod = lambda rel: None
            self.build(live=False)
            root = ET.parse(Path(gen.OUT) / 'sitemap.xml').getroot()
            self.assertEqual(root.findall('.//s:lastmod', ns), [])
        finally:
            gen.git_lastmod = orig

    def test_city_template_draft_is_hidden_live_and_published_city_is_complete(self):
        self.write('content/cities/testville.md', self.CITY % 'draft: true')
        self.build(live=True)
        out = Path(gen.OUT)
        self.assertFalse((out / 'sell-your-house-fast-in-testville-nc').exists())
        self.assertNotIn('testville', (out / 'sitemap.xml').read_text(encoding='utf-8'))
        self.assertNotIn('Testville', (out / 'sell-your-house-fast-in-north-carolina/index.html').read_text(encoding='utf-8'))
        self.write('content/cities/testville.md', self.CITY % '')
        self.build(live=True)
        doc = (out / 'sell-your-house-fast-in-testville-nc/index.html').read_text(encoding='utf-8')
        self.assertEqual(gen.form_consent_problems(doc), [])
        self.assertIn('id="ts-form"', doc)
        self.assertIn('Direct answer here.', doc)
        self.assertNotIn('noindex', doc)
        blocks = ld_blocks(doc)
        faq = next(b for b in blocks if b['@type'] == 'FAQPage')
        self.assertEqual(len(faq['mainEntity']), 2)
        crumbs = next(b for b in blocks if b['@type'] == 'BreadcrumbList')
        self.assertEqual([i['name'] for i in crumbs['itemListElement']], ['Home', 'Where We Buy Houses', 'North Carolina', 'Testville'])
        self.assertIn('/sell-your-house-fast-in-testville-nc/', (out / 'sitemap.xml').read_text(encoding='utf-8'))
        nc = (out / 'sell-your-house-fast-in-north-carolina/index.html').read_text(encoding='utf-8')
        self.assertIn('<a href="/sell-your-house-fast-in-testville-nc/">Testville</a>', nc)
        self.assertEqual(doc.count('ns.html?id=GTM-TM6JSDLB'), 1)
        self.assertNotIn('GTM-WWPBQGDZ', doc)
        self.assertEqual(doc.count('176490'), 1)

    def test_published_city_with_placeholder_or_thin_faq_fails_the_build_check(self):
        self.write('content/cities/testville.md', (self.CITY % '').replace('Direct answer here.', '[PLACEHOLDER] answer'))
        site, pages, markets, redirects, errs = self.load()
        errors, _ = gen.check(site, pages, markets, redirects, errs)
        self.assertTrue(any('PLACEHOLDER' in e for e in errors), errors)
        self.write('content/cities/testville.md', (self.CITY % '').replace('North Carolina', 'Narnia'))
        site, pages, markets, redirects, errs = self.load()
        errors, _ = gen.check(site, pages, markets, redirects, errs)
        self.assertTrue(any('no page in content/markets' in e for e in errors), errors)

    def test_llms_txt_lists_key_pages_without_drafts(self):
        self.build(live=True)
        llms = (Path(gen.OUT) / 'llms.txt').read_text(encoding='utf-8')
        for frag in ('## Key pages', 'https://fsho.co/faq/', 'https://fsho.co/how-it-works/', 'Phone: (910) 636-6669', 'Sitemap: https://fsho.co/sitemap.xml'):
            self.assertIn(frag, llms)
        self.assertNotIn('example-city', llms)


    def test_address_first_three_step_form(self):
        """Andrew + Taylor, Nov 23, 2026: Step 1 address only, Step 2 contact + required consent, Step 3 questions."""
        self.build(live=True)
        pages = [p for p in Path(gen.OUT).rglob('index.html') if 'data-public="1"' in p.read_text(encoding='utf-8')]
        self.assertGreater(len(pages), 5)
        for fp in pages:
            html = fp.read_text(encoding='utf-8')
            name = str(fp.relative_to(gen.OUT))
            form = re.search(r'<form id="ts-form"[^>]*>(.*?)</form>', html, re.S)
            self.assertIsNotNone(form, name)
            body = form.group(1)
            s1 = re.search(r'<fieldset class="ts-step" id="ts-s1" data-step="1">(.*?)</fieldset>', body, re.S)
            s2 = re.search(r'<fieldset class="ts-step" id="ts-s2" data-step="2" hidden disabled>(.*?)</fieldset>', body, re.S)
            self.assertIsNotNone(s1, name)
            self.assertIsNotNone(s2, name)
            # Step 1: the address and a button. No name, phone, email, or consent wall.
            self.assertEqual(re.findall(r'<input\b[^>]*name="([^"]+)"', s1.group(1)), ['address'], name)
            self.assertIn('autocomplete="address-line1"', s1.group(1), name)
            self.assertNotIn('street-address', html, name)
            self.assertNotIn('consent', s1.group(1), name)
            # Step 2: name, phone, email, then the one required, unchecked consent box right above the button.
            self.assertEqual(re.findall(r'<input\b[^>]*name="([^"]+)"', s2.group(1)), ['name', 'phone', 'email', 'consent'], name)
            box = re.search(r'<input type="checkbox" name="consent" required aria-describedby="consent-err">', s2.group(1))
            self.assertIsNotNone(box, name)
            self.assertLess(s2.group(1).index('class="consent"'), s2.group(1).rindex('type="submit"'), name)
            self.assertIn('Google Maps', s2.group(1), name)
            self.assertEqual(body.count('name="consent"'), 1, name)
            self.assertIn('id="ts-prog"', body, name)
            self.assertIn('id="ts-back"', s2.group(1), name)
            self.assertEqual(html.count('GTM-TM6JSDLB') >= 1, True, name)
            self.assertNotIn('GTM-WWPBQGDZ', html, name)
            self.assertLessEqual(html.count('176490.js'), 1, name)
        css = (Path(__file__).resolve().parent / 'style.css').read_text(encoding='utf-8')
        self.assertIn('min-height:44px;min-width:44px', re.search(r'\.ts-back\{[^}]*\}', css).group(0))
        self.assertIn('#ts-form fieldset.ts-step[hidden]{display:none}', css)

    def test_js_squeeze_keeps_strings_regexes_and_newlines(self):
        src = 'var a = "x // y /* z */"; // gone\n/* gone */\nvar r = /a\\/b[/]c/g.test(a) ? 1 : 2;\nvar b = a - -1, c = a + +1;\nreturn  typeof a\n'
        out = gen.js_squeeze(src)
        self.assertIn('"x // y /* z */"', out)
        self.assertIn('/a\\/b[/]c/g.test(a)', out)
        self.assertIn('a- -1', out)
        self.assertIn('a+ +1', out)
        self.assertNotIn('gone', out)
        self.assertEqual(out.count('\n'), src.count('\n') - 1)
        self.assertEqual(gen.js_squeeze(out), out)

    def test_hero_proof_pages_and_non_brokerage_schema(self):
        self.build()
        out = Path(gen.OUT)
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        pf = site['proof']
        for slug in ('sell-your-house-as-is',):
            doc = (out / slug / 'index.html').read_text(encoding='utf-8')
            hero = doc.split('<section class="hero', 1)[1].split('</section>', 1)[0]
            self.assertIn('hasproof', hero, slug)
            self.assertIn(g_text(pf), hero, slug)
            self.assertIn(pf['bbb_url'], hero, slug)
            self.assertIn('alt="BBB Accredited Business, A+ rating"', hero, slug)
            # The review is quoted word for word (only HTML-escaped).
            self.assertIn(gen.esc(pf['review']['quote']), hero, slug)
            self.assertNotIn('<iframe', hero, slug)
        home = (out / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('hproof', home.split('<section class="hero', 1)[1].split('</section>', 1)[0])
        for f in out.rglob('*.html'):
            self.assertNotIn('RealEstateAgent', f.read_text(encoding='utf-8'), str(f))
        probate = (out / 'selling-a-house-in-probate' / 'index.html').read_text(encoding='utf-8')
        self.assertIn(g_text(pf).split('</b> ', 1)[1], probate)
        phead, pbody = probate.split('</head>', 1)
        self.assertIn('.hrate{min-height:50px', phead)
        self.assertIn('.hero.compact{padding:36px 0}', phead)
        self.assertNotIn('.hrate{', pbody)
        self.assertNotIn('.hero.compact{padding', pbody)


    def test_inherited_landing_matches_the_ad_group(self):
        self.build()
        out = Path(gen.OUT)
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        pf = site['proof']
        doc = (out / 'selling-an-inherited-house' / 'index.html').read_text(encoding='utf-8')
        head = doc.split('</head>', 1)[0]
        main = doc.split('<main>', 1)[1].split('</main>', 1)[0]
        hero, below = main.split('</section>', 1)
        self.assertIn('<title>Sell My Inherited House | Sell Inherited Home As-Is</title>', head)
        self.assertIn('<h1>Sell My Inherited House As-Is</h1>', hero)
        # Andrew, Dec 7: the $2,000 line sits near the top (hero lede), not in the title or meta.
        self.assertIn('We beat any cash offer by $2,000.', hero)
        self.assertNotIn('$2,000', head.split('<title>', 1)[1].split('<link rel="icon"', 1)[0])
        self.assertIn('No repairs · No cleanout · No fees', hero)
        # Same address-first public form, in the hero (right under the headline), not below.
        self.assertIn('<div id="ts-app" data-public="1"><form id="ts-form" action="#" method="post">', hero)
        self.assertNotIn('id="ts-form"', below)
        self.assertNotIn('data-b=', hero)
        page = (self.root / 'content' / 'pages' / 'selling-an-inherited-house.md').read_text(encoding='utf-8')
        self.assertNotIn('personalize: true', page)
        low = re.sub(r'<[^>]+>', ' ', below).lower()
        self.assertIn('sell my inherited house', re.sub(r'<[^>]+>', ' ', hero).lower())
        for kw in ('sell inherited property', 'sell inherited home', 'selling an inherited home', 'sell an inherited house'):
            self.assertIn(kw, low, kw)
        first_p = re.search(r'<p>(.*?)</p>', below, re.S).group(1).lower()
        self.assertIn('sell inherited property', first_p)
        self.assertIn('no repairs, no cleanout, no fees.', low)
        for topic in ('before probate is finished', 'siblings or co-heirs', 'belongings still inside', 'back taxes, liens'):
            self.assertIn(topic, low, topic)
        self.assertIn('we are not attorneys', low)
        self.assertNotIn('7 days', low)
        # Trust: verified Google figures, BBB seal, review word for word, phone, office address.
        self.assertIn(g_text(pf), below)
        self.assertIn(pf['bbb_url'], below)
        self.assertIn(gen.esc(pf['review']['quote']), below)
        self.assertIn('href="tel:+19106366669"', below)
        self.assertIn('1971 E Beltline Ave NE Ste 106, Grand Rapids, MI 49525', below)
        self.assertNotIn('<iframe', main)
        for img in re.findall(r'<img\b[^>]*>', below):
            self.assertIn('loading="lazy"', img)
            self.assertRegex(img, r'width="\d+"')
        # Links, indexability, sitemap, FAQ schema.
        self.assertIn('href="/selling-a-house-in-probate/"', below)
        self.assertIn('href="/"', below)
        self.assertNotIn('noindex', head)
        self.assertIn('<link rel="canonical" href="https://fsho.co/selling-an-inherited-house/">', head)
        sitemap = (out / 'sitemap.xml').read_text(encoding='utf-8')
        self.assertIn('<loc>https://fsho.co/selling-an-inherited-house/</loc>', sitemap)
        faq = next(b for b in ld_blocks(doc) if b['@type'] == 'FAQPage')
        names = [q['name'] for q in faq['mainEntity']]
        self.assertEqual(names, [html_mod.unescape(q) for q, _ in faq_pairs(below)])
        joined = ' '.join(names).lower()
        for topic in ('probate', 'siblings', 'belongings', 'back taxes'):
            self.assertIn(topic, joined, topic)

    def test_cash_and_companies_quality_score_pages(self):
        self.build()
        out = Path(gen.OUT)
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        pf = site['proof']
        for slug in ('sell-your-house-for-cash', 'companies-that-buy-houses'):
            doc = (out / slug / 'index.html').read_text(encoding='utf-8')
            head = doc.split('</head>', 1)[0]
            main = doc.split('<main>', 1)[1].split('</main>', 1)[0]
            hero = main.split('</section>', 1)[0]
            # Form markup is identical to the other public landers.
            self.assertIn('<div id="ts-app" data-public="1"><form id="ts-form" action="#" method="post">', hero, slug)
            # Late third-party loaders: queue/init calls stay in the head, only the vendor file waits.
            self.assertIn('w.__fshoLate=function', head, slug)
            self.assertIn("fbq('init', '959620977142967');fbq('track', 'PageView');", head, slug)
            self.assertIn('oaiq("init", { pixelId: "AMsRexCaeaxScDiV9SGJcP" });', head, slug)
            self.assertIn('window.__fshoDelay(function(){t.src=v;', head, slug)
            self.assertIn('w.__fshoLate(function(){var f=d.getElementsByTagName(s)[0];', head, slug)
            self.assertIn('https://www.clickcease.com/monitor/stat.js', head, slug)
            # GTM loader and WhatConverts are untouched.
            self.assertIn('GTM-TM6JSDLB', head, slug)
            self.assertIn('176490.js', head, slug)
            gtm = head.split('window.dataLayer=window.dataLayer', 1)[1].split('</script>', 1)[0]
            self.assertNotIn('__fshoLate', gtm, slug)
            # Video: lite facade below the form, no iframe and no YouTube/ytimg URL as a resource.
            self.assertNotIn('<iframe', main, slug)
            # Cash page: the cash-offers long video (content/videos.json) is its video; the Veteran facade is not on it.
            # Companies page: the Veteran facade from the earlier lander stays, plus the cash-offers video.
            first = 'rc5rfDZgO2A' if slug == 'sell-your-house-for-cash' else 'k3iyV-hwVSs'
            self.assertIn(f'class="vid" data-yt="{first}"', main, slug)
            if slug == 'sell-your-house-for-cash': self.assertNotIn('k3iyV-hwVSs', main, slug)
            self.assertIn('aria-label="Play video:', main, slug)
            self.assertNotIn('ytimg.com', main, slug)
            self.assertNotIn('youtube.com/watch', hero, slug)
            self.assertLess(doc.index('id="ts-form"'), doc.index(f'data-yt="{first}"'), slug)
        for slug in ('sell-your-house-for-cash', 'companies-that-buy-houses'):
            page = (out / slug / 'index.html').read_text(encoding='utf-8')
            hero = page.split('<section class="hero', 1)[1].split('</section>', 1)[0]
            self.assertIn(g_text(pf), hero, slug)
            self.assertIn('alt="BBB Accredited Business, A+ rating"', hero, slug)
            self.assertIn('As-is, no repairs or fees, close on your timeline.', hero, slug)
            self.assertIn(gen.esc(pf['review']['quote']), hero, slug)
            # The rating line and the same review sit in the headline column, before the form.
            # Andrew, Dec 8: companies matches the cash page (the review is no longer below the form).
            # One rating and one review each.
            self.assertLess(hero.index('class="hq hq-top"'), hero.index('id="ts-form"'), slug)
            self.assertLess(hero.index('Google reviews'), hero.index('class="hq hq-top"'), slug)
            main_only = page.split('<main>', 1)[1].split('</main>', 1)[0]
            self.assertEqual(main_only.count(g_text(pf).split('</b> ', 1)[1]), 1, slug)
            self.assertEqual(main_only.count(gen.esc(pf['review']['quote'])), 1, slug)
            self.assertNotIn('$2k', hero, slug)
            # Cash page (Andrew, Dec 7): the $2,000 line sits in the lede (never the H1 or trust line).
            # Companies page (Andrew, Dec 8): the same sentence is its own line under the lede, so a
            # keyword swap of .lede cannot remove it. It is still above the form.
            if slug == 'sell-your-house-for-cash':
                self.assertIn('We beat any cash offer by $2,000.', hero.split('<p class="lede">', 1)[1].split('</p>', 1)[0], slug)
                self.assertNotIn('$2,000', hero.split('<p class="lede">', 1)[0], slug)
            else:
                lede = hero.split('<p class="lede">', 1)[1].split('</p>', 1)[0]
                self.assertNotIn('$2,000', lede, slug)
                # Andrew, Dec 10: ready-to-sell subhead. The $2,000 line stays in .hbeat, not here.
                self.assertEqual(lede, "We buy houses for cash, as-is. Get your fair cash offer in 24 hours, and we'll cover the closing costs.")
                self.assertIn('<p class="hbeat"><strong>We beat any cash offer by $2,000.</strong></p>', hero, slug)
                self.assertLess(hero.index('class="hbeat"'), hero.index('id="ts-form"'), slug)
                self.assertLess(hero.index('</h1>'), hero.index('class="hbeat"'), slug)
            self.assertNotIn('7–14 days', page, slug)
            self.assertNotIn('7-14 days', page, slug)
        cash = (out / 'sell-your-house-for-cash' / 'index.html').read_text(encoding='utf-8')
        hero = cash.split('<section class="hero', 1)[1].split('</section>', 1)[0]
        lede = cash.split('<p class="lede">', 1)[1].split('</p>', 1)[0].lower()
        # Andrew, Dec 1: exact first sentence, and "sell my house for cash" once each in title and first body H2.
        self.assertEqual(re.sub(r'<[^>]+>', '', lede), 'want to sell my house for cash? get a fair cash offer in 24 hours, as-is, with no repairs and no fees. we beat any cash offer by $2,000.')
        self.assertEqual(re.search(r'<title>(.*?)</title>', cash).group(1).lower().count('sell my house for cash'), 1)
        body_h2 = re.search(r'<h2[^>]*>(.*?)</h2>', cash.split('<main>', 1)[1].split('</section>', 1)[1]).group(1)
        self.assertEqual(body_h2.lower().count('sell my house for cash'), 1)
        # Andrew, Dec 7 (replaces the Dec 1 keep-it-out-of-the-H1 rule): the H1 starts with the keyword.
        self.assertTrue(re.search(r'<h1>(.*?)</h1>', hero).group(1).startswith('Sell My House For Cash'))
        fast = (out / 'sell-your-house-fast' / 'index.html').read_text(encoding='utf-8')
        fast_lede = re.sub(r'<[^>]+>', '', fast.split('<p class="lede">', 1)[1].split('</p>', 1)[0])
        self.assertTrue(fast_lede.startswith('Want to sell my house fast? Get a fair cash offer in 24 hours and close on your timeline.'), fast_lede)
        fast_main = fast.split('<main>', 1)[1].split('</main>', 1)[0]
        self.assertEqual(fast_main.count('I want to sell my house'), 1)
        fast_ld = next(b for b in ld_blocks(fast) if b.get('@type') == 'FAQPage')
        self.assertIn('I want to sell my house fast. What do I have to do to start?', [e['name'] for e in fast_ld['mainEntity']])
        for doc in (cash, fast):
            self.assertNotIn('7–14 days', doc)
            self.assertNotIn('7-14 days', doc)
        # Andrew, Nov 28: restore the $2k claim in Why Sell + FAQ (and FAQPage schema) so the page matches the ads.
        # Keep it out of H1, title, meta, and the form trust line.
        self.assertIn("<li>We beat any cash offer by $2,000</li>", cash)
        self.assertIn('What if I already have another cash offer?', cash)
        self.assertIn("We beat any cash offer by $2,000.", cash)
        title = re.search(r'<title>(.*?)</title>', cash).group(1)
        meta = re.search(r'name="description" content="([^"]*)"', cash).group(1)
        self.assertNotIn('$2k', title)
        self.assertNotIn('$2k', meta)
        self.assertNotIn('$2,000', title)
        self.assertNotIn('$2,000', meta)
        faq_ld = next(b for b in ld_blocks(cash) if b.get('@type') == 'FAQPage')
        qa = {e['name']: e['acceptedAnswer']['text'] for e in faq_ld['mainEntity']}
        self.assertEqual(qa['What if I already have another cash offer?'], "We beat any cash offer by $2,000.")
        # Other pages delay Facebook and ClickCease the same way, and do not use the OpenAI late scheduler.
        home = (out / 'index.html').read_text(encoding='utf-8').split('</head>', 1)[0]
        self.assertNotIn('__fshoLate', home)
        self.assertIn('__fshoDelay', home)
        self.assertIn('setTimeout(run,4000)', home)
        self.assertNotIn('rel="preconnect" href="https://www.clickcease.com"', home)
        # Companies page: the "Watch a seller's story" link left the hero.
        comp = (out / 'companies-that-buy-houses' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn("Watch a seller", comp)
        self.assertNotIn("We'll beat any cash offer by $2k", comp)
        self.assertNotIn('$2k', comp)
        self.assertIn('<h1>Cash Home Buyers: Get a Fair Cash Offer in 24 Hours</h1>', comp)
        self.assertIn('<li>We beat any cash offer by $2,000</li>', comp)
        self.assertIn('<li>We cover closing costs</li>', comp)
        self.assertIn('<li>Cash offer in 24 hours</li>', comp)
        self.assertIn('<li>Pick your closing date</li>', comp)
        self.assertIn('<li>A+ BBB and 5-star Google rating</li>', comp)
        comp_main = comp.split('<main>', 1)[1].split('</main>', 1)[0]
        self.assertLess(comp_main.index('Why homeowners choose us'), comp_main.index('Our two options next to a traditional listing'))
        self.assertLess(comp_main.index('Our two options next to a traditional listing'), comp_main.index('not automatically the best price'))
        self.assertLess(comp_main.index('Our two options next to a traditional listing'), comp_main.index('What to look for'))
        fast_main = fast.split('<main>', 1)[1].split('</main>', 1)[0]
        self.assertNotIn('not a copy of the homepage', fast_main)
        self.assertNotIn('it is not a timer', fast_main.lower())
        self.assertNotIn('We do not promise every house closes on a set day', fast_main)
        self.assertNotIn('Fast and fair are a tradeoff', fast_main)
        self.assertIn('<h2>How fast?</h2>', fast_main)
        self.assertIn('We send a fair cash offer within 24 hours. You pick the closing date. We cover closing costs.', fast_main)
        self.assertIn('Cash offer vs. listing with an agent', fast_main)
        self.assertIn('Speed and price trade off.', fast_main)
        self.assertLess(fast_main.index('class="hbeat"'), fast_main.index('id="ts-form"'))
        self.assertLess(fast_main.index('class="hq hq-top"'), fast_main.index('id="ts-form"'))
        how = (out / 'how-it-works' / 'index.html').read_text(encoding='utf-8')
        how_hero = how.split('<section class="hero', 1)[1].split('id="ts-form"', 1)[0]
        self.assertIn('<p class="hbeat"><strong>We beat any cash offer by $2,000.</strong></p>', how_hero)
        self.assertIn(gen.esc(pf['review']['quote']), how_hero)
        self.assertNotIn('personalize: true', (self.root / 'content' / 'pages' / 'how-it-works.md').read_text(encoding='utf-8'))
        as_is = (out / 'sell-your-house-as-is' / 'index.html').read_text(encoding='utf-8')
        self.assertIn("Watch a seller", as_is)


def home_h1(html):
    return re.search(r'<h1>(.*?)</h1>', html).group(1)


if __name__ == '__main__':
    unittest.main(verbosity=2, warnings='ignore')
