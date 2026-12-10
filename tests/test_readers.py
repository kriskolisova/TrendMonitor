import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from collector import readers


class ReaderTests(unittest.TestCase):
    def test_listing_scope_and_duplicate_tracking_links(self):
        cases = [
            ("markswebb", "https://www.markswebb.ru/blog/", '/blog/new-feature/', '<a class="b-article" href="{url}"><div class="b-article__title">Новый сценарий</div></a>'),
            ("pymnts", "https://www.pymnts.com/trendscapes/consumer-sentiment-financial-resilience/", '/report/study/new-behaviour/', '<h3 class="pymnts-trendscapes-card__title"><a href="{url}">New behaviour</a></h3>'),
            ("springwise", "https://springwise.com/content/blog/", '/clean-energy/new-material/', '<a title="New material" href="{url}"><h4>New material</h4></a>'),
            ("finextra", "https://www.finextra.com/keywords/mobile", '/newsarticle/123/new-app', '<a href="{url}"><h3>New app</h3></a>'),
            ("trendhunter", "https://www.trendhunter.com/", '/trends/new-art', '<a href="{url}"><h3>New art</h3></a>'),
        ]
        for kind, base, path, template in cases:
            with self.subTest(kind=kind):
                html = template.format(url=path) + template.format(url=path + '?utm_source=test#top')
                html += template.format(url='https://elsewhere.example' + path)
                html += '<nav><a href="/about/">About</a><a href="/category/health/">Category</a></nav>'
                items = readers.parse_listing(kind, base, html)
                self.assertEqual(len(items), 1)
                self.assertTrue(items[0]['url'].endswith(path))
                self.assertNotIn('utm_', items[0]['url'])

    def test_empty_and_challenge_pages_are_errors(self):
        for kind in readers.PUBLISHERS:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                readers.parse_listing(kind, 'https://example.com/', '<h1>Please sign in</h1>')

    def test_springwise_does_not_follow_category_or_membership_links(self):
        html = ''.join('<a title="Link" href="' + path + '"><h4>Link</h4></a>' for path in (
            '/category/health/', '/content/feature/', '/my-springwise/my-digests/', '/healthy-society/public-idea/'
        ))
        items = readers.parse_listing('springwise', 'https://springwise.com/content/blog/', html)
        self.assertEqual([i['url'] for i in items], ['https://springwise.com/healthy-society/public-idea/'])

    def test_article_uses_main_text_and_real_publication_date(self):
        html = '''<nav>Ignore navigation</nav><article><h1>New solution</h1>
          <script type="application/ld+json">{"@graph":[{"@type":"Article","datePublished":"2026-12-01T12:00:00Z"}]}</script>
          <div class="entry-content"><header><p>Important public introduction.</p></header>
          <p>''' + 'Evidence about a new solution. ' * 10 + '''</p></div>
          <aside>Ignore related links</aside></article>'''
        item = {'url': 'https://www.pymnts.com/report/study/test/', 'title': 'Old title', 'text': '', 'published_at': None}
        result = readers.parse_article('pymnts', item, html)
        self.assertEqual(result['title'], 'New solution')
        self.assertEqual(result['published_at'], '2026-12-01T12:00:00+00:00')
        self.assertIn('Important public introduction.', result['text'])
        self.assertNotIn('Ignore', result['text'])
        self.assertIsNone(item['published_at'])

    def test_springwise_prefers_public_article_body_to_wrapper(self):
        text = 'Public innovation evidence. ' * 10
        html = '<div class="post-main-content"><p>Follow Sectors Save</p><div class="paywall-content"><p>' + text + '</p></div></div>'
        item = {'url': 'https://springwise.com/health/test/', 'title': 'Test', 'text': '', 'published_at': None}
        result = readers.parse_article('springwise', item, html)
        self.assertNotIn('Follow Sectors', result['text'])

    def test_paid_or_empty_article_is_not_analysed(self):
        item = {'url': 'https://www.pymnts.com/report/study/test/', 'title': 'Test', 'text': '', 'published_at': None}
        for html in (
            '<script type="application/ld+json">{"@type":"Article","isAccessibleForFree":false,"articleBody":"' + 'Private text. ' * 30 + '"}</script>',
            '<article><h1>Sign in</h1><p>Subscribe to read.</p></article>',
        ):
            with self.assertRaises(ValueError):
                readers.parse_article('pymnts', item, html)

    def test_paid_article_uses_only_the_public_announcement(self):
        item = {'url': 'https://www.pymnts.com/report/study/test/', 'title': 'Old', 'text': '', 'published_at': None}
        html = (
            '<meta property="og:description" content="PYMNTS Intelligence examines how multiple BNPL plans affect repayment risk.">'
            '<h1>Five Plans, One Paycheck</h1>'
            '<script type="application/ld+json">{"@type":"Report","isAccessibleForFree":"False","datePublished":"2026-12-09T09:03:00+00:00",'
            '"articleBody":"SECRET paid body ' + 'x ' * 100 + '"}</script>'
        )
        result = readers.parse_article('pymnts', item, html)
        self.assertEqual(result['title'], 'Five Plans, One Paycheck')
        self.assertIn('BNPL plans affect repayment risk', result['text'])
        self.assertIn('только анонс', result['text'])
        self.assertNotIn('SECRET', result['text'])

    def test_feed_fallback_is_the_same_source_and_keeps_dates(self):
        feed = b'''<rss><channel><item><title>New bank app</title>
        <link>https://www.finextra.com/newsarticle/123/app?utm_source=rss</link>
        <pubDate>Tue, 01 Dec 2026 12:00:00 GMT</pubDate><description>Public summary</description>
        </item></channel></rss>'''
        blocked = HTTPError('url', 403, 'Forbidden', {}, None)
        self.addCleanup(blocked.close)
        with patch.object(readers, 'fetch', side_effect=[blocked, feed]) as fetch:
            items = readers.discover('finextra', 'https://www.finextra.com/keywords/mobile')
        self.assertEqual(fetch.call_args_list[1].args, (readers.FEEDS['finextra'],))
        self.assertEqual(items[0]['published_at'], '2026-12-01T12:00:00+00:00')
        self.assertNotIn('utm_', items[0]['url'])

    def test_html_returned_instead_of_rss_is_error(self):
        with self.assertRaises((ValueError, readers.ET.ParseError)):
            readers.parse_feed('https://example.com/', b'<html><body>Login</body></html>')

    def test_unknown_date_is_not_invented(self):
        self.assertIsNone(readers.parse_date('3 декабря'))
        self.assertIsNone(readers.parse_date(None))
        self.assertIsNone(readers.canonical_url('javascript:alert(1)', 'https://example.com/'))


if __name__ == '__main__':
    unittest.main()
