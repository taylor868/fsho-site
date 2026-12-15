"""Seller personalization guards: python3 build/test_personalize.py"""
import json, os, re, subprocess, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
PZ = json.loads((ROOT / 'content' / 'personalize.json').read_text(encoding='utf-8'))
PERSONALIZED = ('', 'sell-your-house-as-is')
# Taylor, Dec 14, 2026: these two pages keep their own tuned H1 and lede even when a search term matches.
# Dec 14, 2026 (Andrew's Google Ads landing-page ask): /sell-your-house-fast/ joins them. Its H1 must read "Sell My House Fast for Cash" for the
# priciest keywords, and no search term may swap it.
KEEP_OWN_H1 = {'sell-your-house-for-cash': 'Sell My House For Cash: Fair Offer In 24 Hours', 'companies-that-buy-houses': 'Cash Home Buyers: Get a Fair Cash Offer', 'sell-your-house-fast': 'Sell My House Fast for Cash'}

class PersonalizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, str(ROOT / 'build' / 'gen.py')], cwd=ROOT, check=True, capture_output=True)
        cls.out = ROOT / 'dist'

    def html(self, slug):
        return (self.out / (slug + '/index.html' if slug else 'index.html')).read_text(encoding='utf-8')

    def test_bucket_copy_keeps_the_site_claims(self):
        ids = [b['id'] for b in PZ['buckets']]
        self.assertEqual(ids, ['foreclosure', 'probate', 'divorce', 'landlord', 'repairs', 'no-realtor', 'buyers', 'fast', 'cash'])
        by = {b['id']: re.compile(b['match'], re.I) for b in PZ['buckets']}
        for phrase, bucket in (
            ('without a realtor', 'no-realtor'),
            ('without an agent', 'no-realtor'),
            ('cash home buyers', 'buyers'),
            ('companies that buy houses', 'buyers'),
            ('we buy houses', 'buyers'),
            ('sell for cash', 'cash'),
            ('sell my house for cash', 'cash'),
        ):
            self.assertRegex(phrase, by[bucket])
        self.assertIsNone(by['no-realtor'].search('behind on payments'))
        self.assertIsNone(by['cash'].search('sell my house fast'))
        self.assertIsNotNone(by['fast'].search('sell my house fast'))
        for b in PZ['buckets']:
            re.compile(b['match'])
            self.assertTrue(b['sub'].startswith('Get a fair cash offer in 24 hours'), b['id'])
            self.assertIn('we cover closing costs', b['sub'], b['id'])
            for banned in ('guarantee', 'stop foreclosure', 'within days', 'highest', 'best price', 'any condition', '%'):
                self.assertNotIn(banned, (b['h1'] + ' ' + b['sub']).lower(), b['id'])

    def test_buckets_ship_only_on_personalized_pages_and_server_h1_is_unchanged(self):
        for slug in PERSONALIZED:
            t = self.html(slug)
            self.assertIn('"b":[{"id":"foreclosure"', t, slug)
        self.assertIn('<h1>Sell your house fast, for a fair cash offer, on your timeline.</h1>', self.html(''))
        for slug in ('selling-a-house-in-probate', 'selling-a-house-in-divorce', 'stop-foreclosure', 'contact-us'):
            self.assertNotIn('"b":[{"id"', self.html(slug), slug)
        self.assertNotIn('"b":[{"id"', self.html('faq'))

    def test_city_rule_and_text_only_rendering(self):
        for name in ('hero-pre.js', 'mbar.js'):
            src = (ROOT / 'build' / name).read_text(encoding='utf-8')
            self.assertIn('/^[A-Za-z][A-Za-z -]*$/', src, name)
            self.assertIn('v.length > 30', src, name)
            self.assertNotIn('innerHTML', src, name)
            self.assertNotIn('fetch(', src, name)
            self.assertNotIn('sendBeacon', src, name)
            self.assertNotIn('dataLayer', src, name)

    def test_no_after_hours_display_anywhere(self):
        # Taylor 11/24 10:08 PM ET: no after-hours / closed messaging on the site at any time.
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))
        self.assertNotIn('phone_hours', site)
        self.assertNotIn('after_hours_text', site)
        srcs = [(ROOT / 'build' / n).read_text(encoding='utf-8') for n in ('hero-pre.js', 'mbar.js', 'style.css', 'gen.py')]
        srcs.append((ROOT / 'content' / 'personalize.json').read_text(encoding='utf-8'))
        for t in srcs:
            for bad in ('fsho_ah', 'ah-note', 'mbar-ah', 'after-hours', 'offHours', 'Intl.DateTimeFormat'):
                self.assertNotIn(bad, t)
        for page in self.out.rglob('*.html'):
            t = page.read_text(encoding='utf-8').lower()
            for bad in ("it's after hours", 'after-hours', 'ah-note', 'mbar-ah', 'fsho_ah', "we're closed", 'first thing in the morning'):
                self.assertNotIn(bad, t, str(page))

    def test_beat_line_is_outside_the_lede(self):
        # Andrew, Dec 8: a keyword swap replaces .lede textContent. The $2,000 sentence has to be a sibling.
        # Andrew, Dec 10: the homepage gets that same sibling, plus the Google review, above the form.
        src = (ROOT / 'build' / 'hero-pre.js').read_text(encoding='utf-8')
        self.assertIn('lede.textContent = hit.s', src)
        self.assertNotIn('hbeat', src)
        home = self.html('')
        home_hero = home.split('<section class="hero', 1)[1].split('id="ts-form"', 1)[0]
        home_lede = home_hero.split('<p class="lede">', 1)[1].split('</p>', 1)[0]
        self.assertNotIn('$2,000', home_lede)
        self.assertLess(home_hero.index('</h1>'), home_hero.index('class="hbeat"'))
        self.assertLess(home_hero.index('class="hbeat"'), home_hero.index('class="hq hq-top"'))
        self.assertIn('<p class="hbeat"><strong>We beat any cash offer by $2,000.</strong></p>', home_hero)
        self.assertIn('Eryn Galloway', home_hero)
        main = home.split('<main>', 1)[1].split('</main>', 1)[0]
        self.assertEqual(main.count('Facing foreclosure'), 1)
        self.assertLess(main.index('Two ways to sell'), main.index('Quick check before you start'))
        step1 = main.split('id="ts-s1"', 1)[1].split('</fieldset>', 1)[0]
        self.assertNotIn('Quick check', step1)
        self.assertNotIn('condo', step1)
        for slug in ('sell-your-house-fast', 'companies-that-buy-houses', 'how-it-works', 'sell-your-house-without-a-realtor'):
            hero = self.html(slug).split('<section class="hero', 1)[1].split('id="ts-form"', 1)[0]
            lede = hero.split('<p class="lede">', 1)[1].split('</p>', 1)[0]
            self.assertNotIn('$2,000', lede, slug)
            self.assertLess(hero.index('</h1>'), hero.index('class="hbeat"'), slug)
            self.assertLess(hero.index('class="hbeat"'), hero.index('class="hq hq-top"'), slug)
            self.assertIn('<p class="hbeat"><strong>We beat any cash offer by $2,000.</strong></p>', hero, slug)

    def test_without_realtor_beat_line(self):
        # Andrew, Dec 14: the Sell Without a Realtor Google ads move to this page, so it carries the
        # homepage's exact $2,000 line, in the same .hbeat sibling, under the H1 and above the form.
        home = self.html('').split('<section class="hero', 1)[1].split('id="ts-form"', 1)[0]
        beat = home.split('<p class="hbeat">', 1)[1].split('</p>', 1)[0]
        self.assertEqual(beat, '<strong>We beat any cash offer by $2,000.</strong>')
        page = self.html('sell-your-house-without-a-realtor')
        hero = page.split('<section class="hero', 1)[1].split('id="ts-form"', 1)[0]
        self.assertEqual(hero.count('<p class="hbeat">' + beat + '</p>'), 1)
        self.assertLess(hero.index('</h1>'), hero.index('class="hbeat"'))
        self.assertLess(hero.index('class="hbeat"'), hero.index('class="hq hq-top"'))
        lede = hero.split('<p class="lede">', 1)[1].split('</p>', 1)[0]
        self.assertNotIn('$2,000', lede)
        self.assertNotIn('$2,000', hero.split('</h1>', 1)[0])
        self.assertNotIn('$2k', page)

    def test_mobile_bar_and_resume_slots(self):
        home = self.html('')
        self.assertEqual(home.count('<div class="mbar" id="mbar">'), 1)
        # Default number on purpose: WhatConverts DNI (176490.js) swaps every (910) 636-6669 href and text node.
        self.assertIn('<a class="sticky" href="tel:+19106366669"><span aria-hidden="true">📞 </span>Call or text<span class="sr-only"> (910) 636-6669</span></a>', home)
        self.assertIn('class="ts-resume"', home)
        self.assertIn('class="tbl" tabindex="0" role="region" aria-label=', home)
        self.assertNotIn('Mobile Call / Get Offer bar', self.html('test-intake'))

    def test_city_headline_reads_city_or_utm_city_on_every_intake_hero_page(self):
        # The "Selling a house in {city}?" line is driven only by the URL (city= or utm_city=), a city already typed
        # in this browser session, or the saved resume prompt. Nothing reads an IP address: no edge function, no fetch.
        self.assertEqual(PZ['city_params'], ['city', 'utm_city'])
        self.assertEqual(PZ['city_line'], 'Selling a house in {city}? Ask for a no-obligation cash offer.')
        n = 0
        for f in sorted(self.out.rglob('index.html')):
            t = f.read_text(encoding='utf-8')
            if 'id="ts-app"' not in t or 'class="hcity" hidden' not in t:
                continue
            n += 1
            self.assertIn('"cp":["city","utm_city"]', t, str(f))
            self.assertIn('"ct":"Selling a house in {city}? Ask for a no-obligation cash offer."', t, str(f))
        self.assertGreater(n, 40)
        src = (ROOT / 'build' / 'hero-pre.js').read_text(encoding='utf-8')
        for needle in ('geo', 'ipapi', 'fetch(', 'XMLHttpRequest', 'x-nf-geo', 'navigator.geolocation'):
            self.assertNotIn(needle, src, needle)
        self.assertFalse((ROOT / 'netlify' / 'edge-functions').exists())

    def test_privacy_policy_describes_approximate_location_accurately(self):
        t = self.html('privacy')
        self.assertEqual(t.count('<strong>Approximate location</strong>'), 1)
        para = re.search(r'<p><strong>Approximate location</strong><br>(.*?)</p>', t, re.S).group(1)
        self.assertIn('we may use your approximate location', para)
        self.assertIn('from your IP address', para)
        self.assertIn('personalize content like a headline', para)
        self.assertIn('We do not store a location taken from your IP address, we do not set cookies for it, and we do not use it to identify you.', para)
        # It sits before the Remarketing section and nothing else in the policy changed order.
        self.assertLess(t.index('Approximate location'), t.index('<strong>Remarketing</strong>'))

    def test_probate_rating_pill_space_is_reserved_in_the_first_stylesheet(self):
        t = self.html('selling-a-house-in-probate')
        head = t.split('</head>', 1)[0]
        body = t.split('</head>', 1)[1]
        self.assertIn('.hrate{min-height:50px', head)
        self.assertIn('.hrate{min-height:42px', head)
        # No late <style> in the body may restyle the pill after paint.
        for block in re.findall(r'<style[^>]*>.*?</style>', body, re.S):
            self.assertNotIn('.hrate', block)
        self.assertIn('<div class="hrate"><a href="', t)
        self.assertLess(t.index('class="hrate"'), t.index('id="ts-app"'))

    def test_condo_box_is_below_the_hero_and_only_on_form_pages(self):
        with_box = without_box = 0
        for f in sorted(self.out.rglob('index.html')):
            t = f.read_text(encoding='utf-8')
            if 'Quick check before you start' not in t:
                without_box += 1
                continue
            with_box += 1
            main = t.split('<main>', 1)[1]
            self.assertEqual(main.count('class="qual"'), 1, str(f))
            hero_end = main.index('</section>', main.index('id="offer"'))
            self.assertGreater(main.index('class="qual"'), hero_end, str(f))
            between = main[hero_end:main.index('class="qual"')]
            self.assertGreater(between.count('<h2'), 0, str(f))
            # Not "right under the form": the first thing after the hero is real page content.
            self.assertNotIn('class="qual"', main[:hero_end + 400], str(f))
        self.assertGreater(with_box, 40)
        for slug in ('privacy', 'faq', 'contact-us', 'how-it-works', 'reviews', 'our-company', 'terms-conditions', 'next-steps', 'thank-you', 'step-2'):
            self.assertNotIn('Quick check before you start', self.html(slug), slug)

    def test_cash_and_companies_pages_keep_their_own_h1_when_a_keyword_matches(self):
        for slug, h1_start in KEEP_OWN_H1.items():
            t = self.html(slug)
            fm = (ROOT / 'content' / 'pages' / (slug + '.md')).read_text(encoding='utf-8').split('---', 2)[1]
            self.assertNotIn('personalize: true', fm, slug)
            # No keyword buckets ship, so hero-pre.js has nothing to swap in; the city line and resume prompt still work.
            self.assertNotIn('"b":[{"id"', t, slug)
            self.assertNotIn('"src":["utm_term"', t, slug)
            self.assertIn('"cp":["city","utm_city"]', t, slug)
            self.assertRegex(t, r'<h1>' + re.escape(h1_start), slug)
        # The other keyword pages still swap.
        for slug in PERSONALIZED:
            self.assertIn('"b":[{"id":"foreclosure"', self.html(slug), slug)

    def test_sell_fast_landing_page_for_google_ads(self):
        t = self.html('sell-your-house-fast')
        title = re.search(r'<title>(.*?)</title>', t).group(1)
        self.assertTrue(title.startswith('Sell My House Fast for Cash'), title)
        self.assertLessEqual(len(title), 60)
        meta = re.search(r'<meta name="description" content="(.*?)"', t).group(1)
        self.assertIn('sell my house fast for cash', meta.lower())
        h1 = re.search(r'<h1>(.*?)</h1>', t).group(1)
        self.assertTrue(h1.startswith('Sell My House Fast for Cash'), h1)
        # Nothing client-side may rewrite that H1: no keyword buckets and no search-term sources ship on this page.
        self.assertNotIn('"b":[{"id"', t)
        self.assertNotIn('"src":["utm_term"', t)
        # Trust points Andrew asked for, in the page's own list (no review count: proof.google_count is null on purpose).
        ck = t.split('<ul class="ck">', 1)[1].split('</ul>', 1)[0]
        for pt in ('A+ BBB rating', '5-star rated on Google', 'We beat any cash offer by $2,000', 'We cover closing costs', 'Cash offer in 24 hours'):
            self.assertIn(pt, ck)
        self.assertNotRegex(t.split('<main>', 1)[1], r'\b\d{2,}\s+(five-star\s+|5-star\s+)?(google\s+)?reviews', 'no invented review count')
        ld = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S)]
        faq = next(b for b in ld if b.get('@type') == 'FAQPage')
        self.assertTrue(4 <= len(faq['mainEntity']) <= 6, len(faq['mainEntity']))
        # Form above the fold on phones: the hero review quote (still above the form on desktop) is hidden on phones, the jump button leaves the header.
        self.assertIn('.hero .hq-top{display:none}', t)
        self.assertIn('.top-slim .hd-jump{display:none}', t)

if __name__ == '__main__':
    unittest.main(verbosity=1)
