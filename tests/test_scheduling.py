"""Offline checks for scheduled publishing: the release gate, feed dates, media
hold-back, announcing on release, and the publish.sh guards."""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import paths

# Tests also work in a fresh clone without a personal site.yaml.
with patch.object(paths, 'SITE_CONFIG_PATH', paths.SITE_CONFIG_EXAMPLE_PATH):
    import release
    import build_blog
    import announce

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class ReleaseGate(unittest.TestCase):
    def test_no_published_is_always_live(self):
        # date: is never a gate, however far in the future it is.
        self.assertTrue(release.is_released({'date': '2099-01-01'}, NOW))
        self.assertTrue(release.is_released({'date': date(2099, 1, 1)}, NOW))
        self.assertTrue(release.is_released({}, NOW))
        self.assertTrue(release.is_released({'published': ''}, NOW))

    def test_past_and_future_published(self):
        self.assertTrue(release.is_released({'published': '2023-03-16 18:27:15'}, NOW))
        self.assertFalse(release.is_released({'published': '2026-12-04 07:00:00+01:00'}, NOW))

    def test_naive_is_utc_and_offsets_are_honoured(self):
        self.assertEqual(release.parse_timestamp('2026-12-01 12:00:00'), NOW)
        self.assertEqual(release.parse_timestamp('2026-12-01 13:00:00+01:00'), NOW)
        self.assertEqual(release.parse_timestamp('2026-12-01T13:00+0100'), NOW)
        self.assertEqual(release.parse_timestamp('2026-12-01T12:00:00Z'), NOW)
        # What YAML hands over for unquoted values.
        self.assertEqual(release.parse_timestamp(datetime(2026, 12, 1, 12)), NOW)
        self.assertEqual(release.parse_timestamp(date(2026, 12, 1)),
                         datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_unreadable_published_is_an_error_not_a_guess(self):
        for bad in ('2026-12-4 7:00', 'next friday', '2026-13-01 07:00', 42):
            with self.assertRaises(release.ReleaseError):
                release.is_released({'published': bad}, NOW)

    def test_release_input_is_read_in_the_site_zone(self):
        berlin = ZoneInfo('Europe/Berlin')
        winter = release.parse_release_input('2026-12-04 07:00', berlin)
        summer = release.parse_release_input('2026-07-03 07:00', berlin)
        self.assertEqual(release.format_published(winter), '2026-12-04 07:00:00+01:00')
        self.assertEqual(release.format_published(summer), '2026-07-03 07:00:00+02:00')
        given = release.parse_release_input('2026-12-04 07:00-05:00', berlin)
        self.assertEqual(release.format_published(given), '2026-12-04 07:00:00-05:00')
        with self.assertRaises(release.ReleaseError):
            release.parse_release_input('2026-12-04', berlin)  # a day is not a time


class FeedDates(unittest.TestCase):
    def test_legacy_values_keep_their_exact_pubdate(self):
        self.assertEqual(build_blog.item_pubdate({'published': '2023-03-16 18:27:15'}),
                         'Thu, 16 Mar 2023 18:27:15 GMT')
        self.assertEqual(build_blog.item_pubdate({'date': date(2026, 11, 28)}),
                         'Sat, 28 Nov 2026 00:00:00 GMT')
        self.assertEqual(build_blog.item_pubdate({'date': '2026-11-28'}),
                         'Sat, 28 Nov 2026 00:00:00 GMT')

    def test_scheduled_value_is_the_release_moment(self):
        self.assertEqual(
            build_blog.item_pubdate({'published': '2026-12-04 07:00:00+01:00',
                                     'date': '2026-12-04'}),
            'Fri, 04 Dec 2026 06:00:00 GMT')


class BuildHoldBack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        patcher = patch.object(build_blog, 'CONTENT_DIR', self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, frontmatter):
        (self.dir / name).write_text(f'---\n{frontmatter}\n---\nBody\n')

    def test_scan_splits_live_from_scheduled(self):
        self.write('a.md', 'title: "Old"\nslug: "old"\ndate: 2020-01-01')
        self.write('b.md', 'title: "Due"\nslug: "due"\npublished: "2026-12-01 11:00:00"')
        self.write('c.md', 'title: "Later"\nslug: "later"\npublished: "2026-12-04 07:00:00+01:00"')
        scan = build_blog.scan_releases(NOW)
        self.assertTrue(scan['a.md'][2])
        self.assertTrue(scan['b.md'][2])
        self.assertFalse(scan['c.md'][2])
        self.assertEqual(scan['c.md'][0], 'later.html')

    def test_unreadable_release_time_stops_the_build(self):
        self.write('a.md', 'title: "Typo"\npublished: "2026-12-4 7:00"')
        with self.assertRaises(SystemExit) as caught:
            build_blog.scan_releases(NOW)
        self.assertIn('a.md', str(caught.exception))

    def test_withheld_media_is_not_mirrored_to_public(self):
        src = self.dir / 'episode.mp3'
        src.write_bytes(b'ID3')
        dest = self.dir / 'public' / 'episode.mp3'
        with patch.object(build_blog, 'WITHHELD_FILES', {'later.md'}):
            build_blog._mirror_public('later.md', str(src), str(dest))
            self.assertFalse(dest.exists())
            build_blog._mirror_public('live.md', str(src), str(dest))
            self.assertTrue(dest.exists())


class Ledgers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        built = os.path.join(self.tmp.name, 'release_state.json')
        shipped = os.path.join(self.tmp.name, 'deployed_state.json')
        for name, value in (('RELEASE_STATE_PATH', built), ('DEPLOYED_STATE_PATH', shipped)):
            patcher = patch.object(release, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_release_is_due_only_when_the_live_set_changes(self):
        self.assertTrue(release.release_due())  # nothing recorded yet
        release.write_state(['a.html'], [('b.html', NOW)])
        self.assertTrue(release.release_due())  # never deployed
        self.assertTrue(release.mark_deployed())
        self.assertFalse(release.release_due())
        release.write_state(['a.html', 'b.html'], [])
        self.assertTrue(release.release_due())

    def test_a_preview_is_never_recorded_as_deployed(self):
        release.write_state(['a.html', 'b.html'], [], preview=True)
        self.assertFalse(release.mark_deployed())
        self.assertIsNone(release.built_live_slugs())


class AnnounceOnRelease(unittest.TestCase):
    def run_announce(self, directory, frontmatter, live=None):
        path = Path(directory) / 'post.md'
        path.write_text(f'---\ntitle: Test\nslug: "post"\n{frontmatter}announce: pending\n---\nBody\n')
        if live is not None:
            (Path(directory) / 'release_state.json').write_text(
                json.dumps({'preview': False, 'live': live}))
        sent = []

        def provider(*args, attempt, image=None):
            sent.append(args[0])
            return {'mastodon_id': '"1"'}, 'link'

        providers = ({'name': 'Mastodon', 'keys': ('mastodon_id',),
                      'enabled': lambda: True, 'announce': provider},)
        with patch.object(announce, 'CONTENT_DIR', directory), \
                patch.object(announce, 'PROVIDERS', providers):
            announce.announce_all()
        return sent, path.read_text()

    def test_scheduled_post_stays_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            sent, text = self.run_announce(directory, 'published: "2099-01-01 07:00:00+01:00"\n')
        self.assertEqual(sent, [])
        self.assertIn('announce: pending', text)

    def test_due_post_waits_for_the_build_that_published_it(self):
        # Released by the clock, but the last build ran before its time.
        with tempfile.TemporaryDirectory() as directory:
            sent, text = self.run_announce(directory, 'published: "2020-01-01 07:00:00"\n',
                                           live=['other.html'])
        self.assertEqual(sent, [])
        self.assertIn('announce: pending', text)

    def test_built_post_is_announced(self):
        with tempfile.TemporaryDirectory() as directory:
            sent, text = self.run_announce(directory, 'published: "2020-01-01 07:00:00"\n',
                                           live=['post.html'])
        self.assertEqual(sent, ['Test'])
        self.assertNotIn('announce: pending', text)


class PublishGuards(unittest.TestCase):
    def site(self, root):
        shutil.copy(ROOT / 'publish.sh', root / 'publish.sh')
        shutil.copy(ROOT / 'site.example.yaml', root / 'site.example.yaml')
        shutil.copytree(ROOT / 'content_pipeline', root / 'content_pipeline',
                        ignore=lambda _, names: [n for n in names if n not in ('TEMPLATE.md', 'VOICE.example.md')])
        (root / '.setup_done').touch()

    def run_publish(self, root, *args):
        return subprocess.run(['bash', str(root / 'publish.sh'), *args],
                              text=True, capture_output=True)

    def test_a_scheduled_preview_cannot_be_deployed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.site(root)
            (root / 'publish.local.sh').write_text('FTP_HOST=x\n')
            (root / 'public').mkdir()
            (root / 'public' / 'index.html').write_text('built')
            (root / 'public' / '.scheduled-preview').write_text('preview')
            result = self.run_publish(root, '--deploy')
            self.assertEqual(result.returncode, 1)
            self.assertIn('--scheduled preview', result.stdout)

    def test_bad_flags_are_rejected_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.site(root)
            for args in (('--build', '--schedule'), ('--ingest', '--release'),
                         ('--ingest', '--later', 'x')):
                result = self.run_publish(root, *args)
                self.assertEqual(result.returncode, 1, args)
                self.assertIn('Usage', result.stdout, args)

    def test_release_needs_deploy_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.site(root)
            result = self.run_publish(root, '--release')
            self.assertEqual(result.returncode, 1)
            self.assertIn('Missing', result.stdout)


if __name__ == '__main__':
    unittest.main()
