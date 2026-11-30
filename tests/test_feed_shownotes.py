"""Offline checks for what the podcast feed carries for an episode: shownotes
that stop at the transcript (Apple cuts descriptions at 4000 characters), the
feed-only square artwork (`feed_image:`), and the --check warning for artwork
podcast apps would refuse."""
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


if __name__ == '__main__':
    unittest.main()
