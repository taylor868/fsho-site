"""Seller personalization guards: python3 build/test_personalize.py"""
import json, os, re, subprocess, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
PZ = json.loads((ROOT / 'content' / 'personalize.json').read_text(encoding='utf-8'))
PERSONALIZED = ('', 'sell-your-house-fast', 'sell-your-house-for-cash', 'companies-that-buy-houses', 'sell-your-house-as-is')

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
        for slug in ('sell-your-house-fast', 'companies-that-buy-houses', 'how-it-works'):
            hero = self.html(slug).split('<section class="hero', 1)[1].split('id="ts-form"', 1)[0]
            lede = hero.split('<p class="lede">', 1)[1].split('</p>', 1)[0]
            self.assertNotIn('$2,000', lede, slug)
            self.assertLess(hero.index('</h1>'), hero.index('class="hbeat"'), slug)
            self.assertLess(hero.index('class="hbeat"'), hero.index('class="hq hq-top"'), slug)
            self.assertIn('<p class="hbeat"><strong>We beat any cash offer by $2,000.</strong></p>', hero, slug)

    def test_mobile_bar_and_resume_slots(self):
        home = self.html('')
        self.assertEqual(home.count('<div class="mbar" id="mbar">'), 1)
        # Default number on purpose: WhatConverts DNI (176490.js) swaps every (910) 636-6669 href and text node.
        self.assertIn('<a class="sticky" href="tel:+19106366669"><span aria-hidden="true">📞 </span>Call or text<span class="sr-only"> (910) 636-6669</span></a>', home)
        self.assertIn('class="ts-resume"', home)
        self.assertIn('class="tbl" tabindex="0" role="region" aria-label=', home)
        self.assertNotIn('Mobile Call / Get Offer bar', self.html('test-intake'))

if __name__ == '__main__':
    unittest.main(verbosity=1)
