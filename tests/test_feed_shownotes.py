"""Offline checks for what feeds and link cards carry for an episode: shownotes
that stop at the transcript (Apple cuts descriptions at 4000 characters), the
feed-only square artwork (`feed_image:`), and the --check warning for artwork
podcast apps would refuse, and the social-card picture (og:image) of episodes
and of the other pages of a podcast site."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import paths

with patch.object(paths, 'SITE_CONFIG_PATH', paths.SITE_CONFIG_EXAMPLE_PATH):
    import config
    import build_blog
    import check_content
    import images

BODY = ('<p>The story.</p>\n<h2>Links</h2>\n<ul><li>a</li></ul>\n'
        '<h2>Transcript</h2>\n<p>Every word.</p>\n<h3>Part two</h3>\n<p>More.</p>')


def item(**episode):
    post = {'slug': 'ep1.html', 'title': 'Episode 1', 'date': '2026-11-01', 'summary': 'About it.',
            'guid': 'g-1', 'html_body': BODY,
            'episode': {'url': '/audio/ep1.mp3', 'seconds': 600, 'bytes': 1000, 'mime': 'audio/mpeg',
                        'image': '', 'feed_image': ''}}
    post['episode'].update(episode)
    with patch.object(build_blog, 'TRANSCRIPT_HEADING', 'Transcript'), \
            patch.object(build_blog, 'PODCAST', {'explicit': False}):
        return build_blog.podcast_item_xml(post)


class Shownotes(unittest.TestCase):
    def test_cut_at_the_transcript(self):
        with patch.object(build_blog, 'TRANSCRIPT_HEADING', 'Transcript'):
            out = build_blog._feed_shownotes(BODY, 'https://x.test/posts/ep1.html')
        self.assertIn('<h2>Links</h2>', out)
        self.assertNotIn('Every word', out)
        self.assertNotIn('Part two', out)
        self.assertTrue(out.endswith('<p><a href="https://x.test/posts/ep1.html#transcript">Transcript</a></p>'))

    def test_unchanged_without_a_heading_setting_or_a_marker(self):
        with patch.object(build_blog, 'TRANSCRIPT_HEADING', ''):
            self.assertEqual(build_blog._feed_shownotes(BODY, 'u'), BODY)
        with patch.object(build_blog, 'TRANSCRIPT_HEADING', 'Transkript'):
            body = '<p>Transkriptionsdienste sind teuer.</p><p>Rest.</p>'
            self.assertEqual(build_blog._feed_shownotes(body, 'u'), body)

    def test_page_and_feed_agree_on_the_marker(self):
        with patch.object(build_blog, 'TRANSCRIPT_HEADING', 'Transcript'):
            page = build_blog._collapse_transcript(BODY)
        self.assertIn('<details class="transcript" id="transcript"><summary>Transcript</summary>', page)
        self.assertIn('Every word', page)

    def test_feed_item(self):
        xml = item()
        self.assertNotIn('Every word', xml)
        self.assertIn('#transcript">Transcript</a>', xml)


class FeedArtwork(unittest.TestCase):
    def test_feed_image_wins_in_the_feed(self):
        self.assertIn('/assets/square.jpg"', item(image='assets/tall.jpg', feed_image='assets/square.jpg'))
        self.assertIn('/assets/tall.jpg"', item(image='assets/tall.jpg'))
        self.assertNotIn('<itunes:image', item())

    def test_withheld_has_neither(self):
        meta = {'visual': 'withheld', 'image': 'assets/a.jpg', 'feed_image': 'assets/b.jpg', 'audio_bytes': 1000}
        with patch.object(build_blog.audio, 'probe', return_value=(1000, 600, 'audio/mpeg')):
            _, episode = build_blog.embed_audio('[Listen](https://cdn.test/a.mp3)', meta)
        self.assertEqual((episode['image'], episode['feed_image']), ('', ''))
        meta['visual'] = 'photo'
        with patch.object(build_blog.audio, 'probe', return_value=(1000, 600, 'audio/mpeg')):
            _, episode = build_blog.embed_audio('[Listen](https://cdn.test/a.mp3)', meta)
        self.assertEqual((episode['image'], episode['feed_image']), ('assets/a.jpg', 'assets/b.jpg'))


@unittest.skipUnless(images.AVAILABLE, 'needs Pillow')
class CheckWarnings(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.dir = tempfile.TemporaryDirectory()
        for name, size in (('square.jpg', (1600, 1600)), ('tall.jpg', (1600, 2100)), ('small.jpg', (600, 600))):
            Image.new('RGB', size).save(os.path.join(self.dir.name, name))

    def tearDown(self):
        self.dir.cleanup()

    def problems(self, **fm):
        with patch.object(check_content, 'CONTENT_DIR', self.dir.name):
            return check_content.feed_artwork_problems(fm)

    def test_square_in_range_is_fine(self):
        self.assertEqual(self.problems(image='square.jpg'), [])
        self.assertEqual(self.problems(image='tall.jpg', feed_image='square.jpg'), [])

    def test_wrong_shape_or_size(self):
        self.assertIn("add a square 'feed_image:'", self.problems(image='tall.jpg')[0])
        self.assertIn('600x600', self.problems(feed_image='small.jpg')[0])
        self.assertIn('not found', self.problems(feed_image='missing.jpg')[0])

    def test_withheld_and_remote_are_not_checked(self):
        self.assertEqual(self.problems(visual='withheld', image='tall.jpg'), [])
        self.assertEqual(self.problems(image='https://cdn.test/a.jpg'), [])


class CardImage(unittest.TestCase):
    def card(self, **meta):
        with patch.object(build_blog, 'PODCAST_ENABLED', True), \
                patch.object(build_blog, 'PODCAST', {'cover': '/cover.jpg', 'explicit': False}), \
                patch.object(build_blog, 'SITE_URL', 'https://x.test'):
            return build_blog._card_image(meta)

    def test_order(self):
        ep = {'url': '/audio/a.mp3'}
        self.assertEqual(self.card(first_image='assets/body.jpg', image='assets/i.jpg', episode=ep),
                         'https://x.test/assets/body.jpg')
        self.assertEqual(self.card(image='assets/i.jpg', feed_image='assets/sq.jpg', episode=ep),
                         'https://x.test/assets/sq.jpg')
        self.assertEqual(self.card(image='assets/i.jpg', episode=ep), 'https://x.test/assets/i.jpg')
        self.assertEqual(self.card(episode=ep), 'https://x.test/cover.jpg')

    def test_withheld_falls_back_to_the_cover(self):
        self.assertEqual(self.card(visual='withheld', image='assets/i.jpg', feed_image='assets/sq.jpg',
                                   episode={'url': '/audio/a.mp3'}), 'https://x.test/cover.jpg')

    def test_written_post_without_a_picture_has_none(self):
        self.assertIsNone(self.card())
        self.assertEqual(self.card(image='assets/i.jpg'), 'https://x.test/assets/i.jpg')

    def test_other_pages_of_a_podcast_site_get_the_cover(self):
        tpl = '<head>%OG_IMAGE_TAGS%</head><main>%MAIN_CONTENT%</main>'
        with patch.object(build_blog, '_subscribe_item_html', return_value=''), \
                patch.object(build_blog, 'PODCAST_ENABLED', True), \
                patch.object(build_blog, 'PODCAST', {'cover': '/cover.jpg', 'explicit': False}), \
                patch.object(build_blog, 'SITE_URL', 'https://x.test'):
            out = build_blog.safe_render(tpl, {'%MAIN_CONTENT%': 'x', '%SUBSCRIBE_ITEM%': ''})
        self.assertIn('og:image" content="https://x.test/cover.jpg"', out)
        with patch.object(build_blog, '_subscribe_item_html', return_value=''), \
                patch.object(build_blog, 'PODCAST_ENABLED', False):
            out = build_blog.safe_render(tpl, {'%MAIN_CONTENT%': 'x', '%SUBSCRIBE_ITEM%': ''})
        self.assertNotIn('og:image', out)



class Order(unittest.TestCase):
    def test_same_day_releases_are_ordered_by_moment_then_number(self):
        posts = [{'date': '2026-11-30', 'published': '2026-11-30 14:01:00-05:00', 'episode_number': 2},
                 {'date': '2026-11-30', 'published': '2026-11-30 14:02:00-05:00', 'episode_number': 3},
                 {'date': '2026-11-29'},
                 {'date': '2026-11-30', 'published': '2026-11-30 14:00:00-05:00', 'episode_number': 1}]
        posts.sort(key=build_blog._newest_first_key, reverse=True)
        self.assertEqual([p.get('episode_number') for p in posts], [3, 2, 1, None])
        same = [{'date': '2026-11-30', 'episode_number': 1}, {'date': '2026-11-30', 'episode_number': 2}]
        same.sort(key=build_blog._newest_first_key, reverse=True)
        self.assertEqual(same[0]['episode_number'], 2)


if __name__ == '__main__':
    unittest.main()
