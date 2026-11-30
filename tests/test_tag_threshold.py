"""display.tag_min_posts: tags below it get no page, so nothing may link one.

Plus the upload side of the same problem: publish.sh mirrors several files at
once (FTP_PARALLEL), checked against a stand-in lftp so no server is involved.
"""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import paths

# Tests also work in a fresh clone without a personal site.yaml.
with patch.object(paths, 'SITE_CONFIG_PATH', paths.SITE_CONFIG_EXAMPLE_PATH):
    import build_blog
    import config

SITE = build_blog.SITE_URL


class TagBadges(unittest.TestCase):
    def test_outside_a_build_every_tag_links(self):
        with patch.object(build_blog, 'LINKED_TAGS', None):
            out = build_blog.tag_badges_html(['One', 'Two'])
        self.assertEqual(out.count('href="/tags/'), 2)

    def test_tag_without_a_page_is_shown_but_not_linked(self):
        with patch.object(build_blog, 'LINKED_TAGS', {'Common'}):
            out = build_blog.tag_badges_html(['Common', 'Rare <b>'])
        self.assertIn('<a href="/tags/common.html" class="tag-badge">Common</a>', out)
        self.assertIn('<a class="tag-badge">Rare &lt;b&gt;</a>', out)
        self.assertEqual(out.count('href='), 1)

    def test_markdown_copy_links_only_tags_with_a_page(self):
        post = {'title': 'T', 'slug': 'a.html', 'date': '2026-01-02',
                'tags': ['Common', 'Rare'], 'markdown_body': 'Body'}
        with patch.object(build_blog, 'LINKED_TAGS', {'Common'}):
            out = build_blog._post_markdown(post, set())
        self.assertIn(f'- Tags: [Common]({SITE}/tags/common.md), Rare\n', out)


class TagMinPostsSetting(unittest.TestCase):
    def check(self, display):
        with patch.object(config, '_cfg', {'display': display}):
            return config._tag_min_posts()

    def test_defaults_to_every_tag(self):
        self.assertEqual(self.check({}), 1)

    def test_reads_the_setting(self):
        self.assertEqual(self.check({'tag_min_posts': 2}), 2)

    def test_rejects_nonsense(self):
        for bad in (0, -1, 'two', None):
            with self.subTest(bad=bad), patch('builtins.print'), \
                 self.assertRaises(SystemExit):
                self.check({'tag_min_posts': bad})


class ParallelUpload(unittest.TestCase):
    """--deploy hands lftp a script on stdin; a fake lftp records it."""

    def deploy(self, extra_config=''):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(ROOT / 'publish.sh', root / 'publish.sh')
            (root / '.setup_done').touch()
            (root / 'public').mkdir()
            (root / 'public' / 'index.html').write_text('<html></html>')
            (root / 'publish.local.sh').write_text(
                'FTP_HOST="ftp.invalid"\nFTP_USER="u"\nFTP_PASS="p"\n'
                'FTP_REMOTE_DIR="/"\n' + extra_config)
            bin_dir = root / 'bin'
            bin_dir.mkdir()
            fake = bin_dir / 'lftp'
            fake.write_text(f'#!/bin/sh\ncat > "{root}/lftp-script"\n')
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            env = dict(os.environ, PATH=f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
            result = subprocess.run(['bash', str(root / 'publish.sh'), '--deploy'],
                                    cwd=root, text=True, capture_output=True, env=env)
            script = root / 'lftp-script'
            return result, script.read_text() if script.exists() else None

    def test_four_at_a_time_by_default(self):
        _, script = self.deploy()
        self.assertIn('mirror -R public/ . --delete --verbose --parallel=4', script)

    def test_publish_local_sets_it(self):
        _, script = self.deploy('FTP_PARALLEL=1\n')
        self.assertIn('--parallel=1\n', script)

    def test_nonsense_stops_before_connecting(self):
        result, script = self.deploy('FTP_PARALLEL=lots\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(script)
        self.assertIn('FTP_PARALLEL', result.stderr)


if __name__ == '__main__':
    unittest.main()
