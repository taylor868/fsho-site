"""SL-39 /next-steps/ page: published in production and previews, noindex and off the sitemap,
watcher only on public form pages."""
import json, os, re, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / 'dist'


def build(context):
    env = os.environ.copy()
    env.pop('FSHO_USE_REAL_ADAPTER', None)
    if context: env['CONTEXT'] = context
    else: env.pop('CONTEXT', None)
    proc = subprocess.run([sys.executable, 'build/gen.py'], cwd=ROOT, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc


def read(rel):
    return (DIST / rel).read_text(encoding='utf-8')


class NextStepsTests(unittest.TestCase):
    def test_production_has_the_published_page_and_watcher(self):
        # Published Dec 4, 2026 (Taylor: "ship all changes"). Production now builds the page, still
        # noindex and off the sitemap, and arms the watcher on public form pages only.
        build('production')
        self.assertTrue((DIST / 'next-steps' / 'index.html').exists())
        html = read('next-steps/index.html')
        self.assertIn('<meta name="robots" content="noindex,nofollow">', html)
        self.assertIn('https://calendly.com/d/d2tm-z29-hvg/fsho-offer-consultation', html)
        self.assertNotIn('utm_content', html.split('<main>', 1)[1])
        self.assertNotIn('next-steps', read('sitemap.xml'))
        for rel in ('index.html', 'sell-your-house-fast/index.html', 'sell-your-house-fast-in-michigan/index.html'):
            self.assertIn('SL-39 post-submit', read(rel), rel)
            self.assertIn('location.assign(path)', read(rel), rel)
        for rel in ('our-company/index.html', 'faq/index.html', 'test-intake/index.html', 'next-steps/index.html', 'thank-you/index.html'):
            self.assertNotIn('SL-39 post-submit', read(rel), rel)

    def test_preview_page_is_noindex_and_off_the_sitemap(self):
        build('deploy-preview')
        html = read('next-steps/index.html')
        self.assertIn('<meta name="robots" content="noindex,nofollow">', html)
        self.assertNotIn('next-steps', read('sitemap.xml'))
        self.assertNotIn('Disallow: /next-steps', read('robots.txt'))  # crawlers must be able to see the noindex
        toml = (ROOT / 'netlify.toml').read_text(encoding='utf-8')
        self.assertRegex(toml, r'for = "/next-steps/\*"\s*\[headers.values\]\s*X-Robots-Tag = "noindex, nofollow"')

    def test_preview_page_video_call_line_and_booking(self):
        build('deploy-preview')
        html = read('next-steps/index.html')
        site = json.loads((ROOT / 'content' / 'site.json').read_text(encoding='utf-8'))['next_steps']
        self.assertIn('<video id="ns-v" controls playsinline preload="metadata"', html)  # works with JS off
        self.assertNotIn(' autoplay', html.split('<video', 1)[1].split('>', 1)[0])  # JS starts it, so reduced motion can opt out
        self.assertIn('poster="/sarah-next-steps-poster-v2.webp"', html)
        self.assertIn('<track kind="captions" srclang="en" label="English" src="/video/sarah-next-steps-v2.vtt"', html)
        self.assertIn('Watch for our call or text from</p><a class="ns-tel" href="tel:+19109945565">(910) 994-5565</a>', html)
        self.assertIn('href="tel:+19109945565">Call Now (910) 994-5565</a>', html)
        self.assertGreaterEqual(html.count('Call Now (910) 994-5565'), 2)
        self.assertIn('href="' + site['booking_url'] + '?utm_source=fsho.co&amp;utm_medium=website&amp;utm_campaign=next-steps"', html)
        self.assertNotIn('utm_content', html.split('<main>', 1)[1])
        self.assertIn('"booking_url":"' + site['booking_url'] + '"', html)
        self.assertTrue((DIST / 'video' / 'sarah-next-steps-v2-720.mp4').is_file())
        self.assertTrue((DIST / 'video' / 'sarah-next-steps-v2.vtt').is_file())
        # The page carries no form, so no conversion code path exists here.
        self.assertNotIn('<form', html.split('<main>', 1)[1].split('</main>', 1)[0])
        self.assertNotIn('seller_form_completed', html.split('<main>', 1)[1].split('</main>', 1)[0])

    def test_preview_watcher_only_on_public_form_pages(self):
        build('deploy-preview')
        self.assertIn('SL-39 post-submit', read('index.html'))
        self.assertIn('location.assign(path)', read('sell-your-house-fast/index.html'))
        for rel in ('our-company/index.html', 'faq/index.html', 'test-intake/index.html', 'next-steps/index.html', 'thank-you/index.html'):
            self.assertNotIn('SL-39 post-submit', read(rel), rel)

    def test_call_taps_on_next_steps_are_not_ads_conversions(self):
        # SL-44: the visitor on /next-steps/ is already a lead, so a tel: tap there is not a new Ads call
        # conversion. Every other public page keeps the click_to_call push and the direct call conversion.
        build('production')
        px = re.compile(r'window\.FSHO_PIXELS=(\{.*?\});')
        ns = json.loads(px.search(read('next-steps/index.html')).group(1))
        self.assertIs(ns.get('callConversion'), False)
        self.assertIn('href="tel:+19109945565"', read('next-steps/index.html'))
        for rel in ('index.html', 'faq/index.html', 'sell-your-house-for-cash/index.html', 'sell-your-house-fast-in-michigan/index.html', 'our-company/index.html'):
            cfg = json.loads(px.search(read(rel)).group(1))
            self.assertNotIn('callConversion', cfg, rel)
            self.assertEqual(cfg['adsCallSendTo'], 'AW-16781895992/YrLzCKa9g4sdELjSncI-', rel)

    def test_transcript_keeps_fsho_co_inside_its_sentence(self):
        build('production')
        tx = read('next-steps/index.html').split('<details class="ns-tx">', 1)[1].split('</details>', 1)[0]
        self.assertIn('<p>You may also get an email from your rep at an fsho.co address.</p>', tx)
        self.assertNotIn('<p>co address.</p>', tx)
        self.assertIn('<p>Talk soon!</p>', tx)

    def test_watcher_never_pushes_to_the_data_layer(self):
        src = (ROOT / 'build' / 'next-redirect.js').read_text(encoding='utf-8')
        code = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
        self.assertNotIn('.push(', code)
        self.assertNotIn('gtag(', code)
        self.assertNotIn('$wc_leads', code)

    @classmethod
    def tearDownClass(cls):
        build('')


if __name__ == '__main__':
    unittest.main()
