"""Wholesaler DQ page, seller-landing footer link, sitemap exclusion, and zero tracking."""
import os, re, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / 'dist'
LINK = 'Wholesalers — Click Here to Assign a Contract'
TRACKERS = (
    'AW-16781895992', 'GTM-TM6JSDLB', 'googletagmanager.com', 'gtag/js',
    'google-analytics.com',
    'fbq(', 'fbevents.js', '959620977142967',
    '176490.js', 'ksrndkehqnwntyxlhgto', '$wc_load',
    'oaiq', 'AMsRexCaeaxScDiV9SGJcP', 'bzrcdn.openai.com',
    'clickcease.com', 'cccontrack', 'seller_form_completed',
    'FSHO_PIXELS', '__fshoAds', '__fshoGtm',
)


def build(context='production'):
    env = os.environ.copy()
    env.pop('FSHO_USE_REAL_ADAPTER', None)
    if context:
        env['CONTEXT'] = context
    else:
        env.pop('CONTEXT', None)
    proc = subprocess.run([sys.executable, 'build/gen.py'], cwd=ROOT, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc


def read(rel):
    return (DIST / rel).read_text(encoding='utf-8')


class WholesalerTests(unittest.TestCase):
    def test_dq_page_is_noindex_untracked_and_off_the_sitemap(self):
        build('production')
        html = read('wholesalers/index.html')
        self.assertIn('<meta name="robots" content="noindex, nofollow">', html)
        self.assertIn('We buy directly from homeowners', html)
        self.assertIn('does not buy wholesaler contract assignments', html)
        self.assertNotIn('/wholesalers/', read('sitemap.xml'))
        self.assertNotIn('wholesalers', read('llms.txt'))
        self.assertNotIn(LINK, html)
        for needle in TRACKERS:
            self.assertNotIn(needle, html, needle)
        self.assertIn('name="wholesaler-visits"', html)
        self.assertTrue('data-netlify="true"' in html or 'netlify' in html)
        self.assertIn('/.netlify/functions/wholesaler-visit', html)
        toml = (ROOT / 'netlify.toml').read_text(encoding='utf-8')
        self.assertRegex(toml, r'for = "/wholesalers/\*"\s*\[headers.values\]\s*X-Robots-Tag = "noindex, nofollow"')
        src = (ROOT / 'build' / 'gen.py').read_text(encoding='utf-8')
        self.assertIn("'wholesalers'", src)
        self.assertIn('SITEMAP_SKIP', src)

    def test_seller_landing_pages_have_the_quiet_footer_link(self):
        build('production')
        seller = [
            'index.html',
            'how-it-works/index.html',
            'contact-us/index.html',
            'stop-foreclosure/index.html',
            'sell-your-house-fast/index.html',
            'sell-your-house-for-cash/index.html',
            'sell-your-house-as-is/index.html',
            'sell-your-house-without-a-realtor/index.html',
            'companies-that-buy-houses/index.html',
            'selling-a-house-in-divorce/index.html',
            'selling-a-house-in-pre-foreclosure/index.html',
            'selling-a-house-in-probate/index.html',
            'selling-a-house-with-tenants/index.html',
            'selling-an-inherited-house/index.html',
            'sell-your-house-fast-in-michigan/index.html',
            'sell-your-house-fast-in-ohio/index.html',
        ]
        for rel in seller:
            html = read(rel)
            self.assertIn(LINK, html, rel)
            self.assertIn('id="ws-assign"', html, rel)
            self.assertIn('href="/wholesalers/"', html, rel)
            self.assertIn('fsho_ts_attr', html, rel)
            # Link sits after </main> and before the footer.
            self.assertLess(html.index('</main>'), html.index(LINK), rel)
            self.assertLess(html.index(LINK), html.index('<footer'), rel)
        for rel in ('faq/index.html', 'privacy/index.html', 'our-company/index.html',
                    'next-steps/index.html', 'thank-you/index.html', 'wholesalers/index.html'):
            self.assertNotIn(LINK, read(rel), rel)

    @classmethod
    def tearDownClass(cls):
        build('')


if __name__ == '__main__':
    unittest.main()
