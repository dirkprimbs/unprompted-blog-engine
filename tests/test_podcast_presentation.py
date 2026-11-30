"""Offline checks for the optional podcast presentation: frame captions
(podcast.fields), the `visual:` key, season contact sheets (podcast.seasons),
the tray (podcast.stage), the persistent player's hooks
(podcast.persistent_player) and the site's own stylesheet and script
(theme.stylesheet / theme.script). And, above all, that a site configuring
none of them renders exactly what it rendered before."""
import os
from pathlib import Path
import re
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


def podcast(**overrides):
    cfg = {
        'title': 'Show', 'subtitle': '', 'description': 'A show.', 'summary': 'A show.',
        'cover': '/cover.jpg', 'links': {}, 'language': 'en', 'homepage': False,
        'seasons': None, 'year_key': '', 'fields': [],
        'visual_labels': {'withheld': 'Not printed', 'stand-in': 'Stand-in'},
        'persistent_player': False, 'stage': False,
    }
    cfg.update(overrides)
    return cfg


def episode(n, season=1, year=None, visual=None, image='assets/p.jpg', **extra):
    post = {
        'slug': f'ep{n}.html', 'title': f'Episode {n}', 'date': f'2026-11-{n:02d}',
        'summary': 'About it.', 'season': season, 'episode_number': n,
        'episode': {'url': f'/audio/ep{n}.mp3', 'seconds': 600, 'bytes': 1000,
                    'image': '' if visual == 'withheld' else image},
    }
    if year is not None:
        post['year'] = year
    if visual is not None:
        post['visual'] = visual
    post.update(extra)
    return post


class Config(unittest.TestCase):
    def test_seasons(self):
        self.assertIsNone(config._podcast_seasons(None))
        self.assertEqual(config._podcast_seasons(True),
                         {'size': 10, 'label': 'Season', 'position': 'bottom'})
        self.assertEqual(config._podcast_seasons({'size': 6, 'label': 'Staffel', 'position': 'top'}),
                         {'size': 6, 'label': 'Staffel', 'position': 'top'})
        for bad in ({'size': 0}, {'size': '10'}, {'size': True}, ['size'], {'position': 'left'}):
            with self.assertRaises(SystemExit, msg=bad):
                config._podcast_seasons(bad)

    def test_year_key(self):
        self.assertEqual(config._podcast_year_key(None), '')
        self.assertEqual(config._podcast_year_key('year'), 'year')
        with self.assertRaises(SystemExit):
            config._podcast_year_key('the year')

    def test_fields(self):
        self.assertEqual(config._podcast_fields(['year', 'place_name']),
                         [('year', 'Year'), ('place_name', 'Place Name')])
        self.assertEqual(config._podcast_fields({'subject': 'In the frame'}),
                         [('subject', 'In the frame')])
        for bad in ('year', ['two words'], {'1x': 'y'}):
            with self.assertRaises(SystemExit, msg=bad):
                config._podcast_fields(bad)

    def test_switches_want_real_booleans(self):
        self.assertFalse(config._bool_setting(None, 'x'))
        self.assertTrue(config._bool_setting(True, 'x'))
        with self.assertRaises(SystemExit):
            config._bool_setting('false', 'x')   # truthy in Python: refused
        with self.assertRaises(SystemExit):
            config._podcast_visual_labels({'witheld': 'x'})


class Visual(unittest.TestCase):
    def test_unknown_visual_stops_the_build(self):
        self.assertEqual(build_blog.episode_visual({}), 'photo')
        self.assertEqual(build_blog.episode_visual({'visual': 'Withheld'}), 'withheld')
        with self.assertRaises(SystemExit):
            build_blog.episode_visual({'slug': 'x', 'visual': 'witheld'})

    def test_withheld_picture_is_not_the_episode_artwork(self):
        meta = {'title': 'T', 'image': 'assets/photo.jpg', 'audio_bytes': 10}
        line = '[Listen](https://cdn.example/ep.mp3)'
        with patch.object(build_blog, 'PODCAST', podcast()):
            _, shown = build_blog.embed_audio(line, dict(meta))
            _, withheld = build_blog.embed_audio(line, dict(meta, visual='withheld'))
        self.assertEqual(shown['image'], 'assets/photo.jpg')
        self.assertEqual(withheld['image'], '')


class Sheets(unittest.TestCase):
    def render(self, posts, **cfg):
        with patch.object(build_blog, 'PODCAST',
                          podcast(seasons={'size': 10, 'label': 'Season', 'position': 'bottom'}, **cfg)):
            return build_blog._season_sheet_html(1, posts)

    def test_released_frames_then_unexposed_ones(self):
        html = self.render([episode(1), episode(2), episode(3)])
        self.assertEqual(html.count('<li class="frame"'), 3)
        self.assertEqual(html.count('frame-unexposed'), 7)
        self.assertIn('<dd>3 / 10</dd>', html)
        self.assertIn('<dd>30m</dd>', html)
        # Blank frames carry their number and nothing of what is scheduled.
        blanks = re.findall(r'<li class="frame frame-unexposed".*?</li>', html)
        self.assertTrue(all('Episode' not in b and 'href' not in b for b in blanks))
        self.assertIn('<span class="frame-number">10</span>', blanks[-1])

    def test_withheld_and_stand_in_frames(self):
        # The year on an unprinted frame is podcast.year_key's.
        html = self.render([episode(1, year=1932, visual='withheld'),
                            episode(2, visual='stand-in')],
                           year_key='year')
        withheld = re.search(r'data-visual="withheld".*?</li>', html).group(0)
        self.assertNotIn('<img', withheld)
        self.assertIn('Not printed', withheld)
        self.assertIn('1932', withheld)
        self.assertIn('<span class="frame-note">Stand-in</span>', html)

    def test_season_is_required_and_orders_frames(self):
        with patch.object(build_blog, 'PODCAST', podcast(seasons={'size': 10, 'label': 'Season', 'position': 'bottom'})):
            seasons = build_blog._seasons_of([episode(3), episode(1), episode(12, season=2)])
            self.assertEqual(list(seasons), [1, 2])
            self.assertEqual([p['slug'] for p in seasons[1]], ['ep1.html', 'ep3.html'])
            with self.assertRaises(SystemExit):
                build_blog._seasons_of([episode(1, season=None)])

    def test_dock_hooks_only_when_switched_on(self):
        self.assertNotIn('data-dock-src', self.render([episode(1)]))
        self.assertIn('data-dock-src="/audio/ep1.mp3"',
                      self.render([episode(1)], persistent_player=True))


class Stage(unittest.TestCase):
    def cfg(self):
        return podcast(seasons={'size': 10, 'label': 'Season', 'position': 'bottom'},
                       stage=True, fields=[('year', 'Year')], year_key='year')

    def test_episode_page_tray(self):
        post = episode(2, year=1875)
        with patch.object(build_blog, 'PODCAST', self.cfg()):
            html = build_blog.episode_stage_html(post, '<p>The story.</p>', '<a>Tag</a>')
        self.assertIn('<h1>Episode 2</h1>', html)
        self.assertIn('<div class="article-content"><p>The story.</p></div>', html)
        self.assertIn('<dt>Year</dt><dd>1875</dd>', html)
        self.assertIn('<span class="stage-episode">2</span>', html)
        self.assertNotIn('loading="lazy"', html)     # the plate is above the fold

    def test_list_page_tray_links_and_leads(self):
        post = episode(3, html_body='<div class="episode-player"><audio></audio></div>'
                                    '<p>Short.</p><p>' + 'A long opening paragraph. ' * 5 + '</p>')
        with patch.object(build_blog, 'PODCAST', self.cfg()):
            html = build_blog.episode_stage_html(post)
        self.assertIn('<h2><a href="/posts/ep3.html">Episode 3</a></h2>', html)
        self.assertIn('class="stage-lead">A long opening paragraph.', html)
        self.assertIn('class="stage-listen" href="/posts/ep3.html">Listen', html)
        self.assertNotIn('data-dock-play', html)     # no dock configured
        with patch.object(build_blog, 'PODCAST', dict(self.cfg(), persistent_player=True)):
            self.assertIn('data-dock-play', build_blog.episode_stage_html(post))

    def test_current_frame_is_marked(self):
        with patch.object(build_blog, 'PODCAST', self.cfg()):
            html = build_blog._season_sheet_html(1, [episode(1), episode(2)], current='ep2.html')
        self.assertEqual(html.count('is-current'), 1)
        self.assertIn('<li class="frame is-current"', html)
        self.assertIn('href="/posts/ep2.html" aria-current="page"', html)


class ScheduledEpisodes(unittest.TestCase):
    """A withheld post is never rendered, so what would fail its release-day
    build is caught by scan_releases() instead."""

    def scan(self, files, **cfg):
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as content:
            for name, text in files.items():
                Path(content, name).write_text(text)
            with patch.object(build_blog, 'CONTENT_DIR', content), \
                    patch.object(build_blog, 'PODCAST', podcast(**cfg)), \
                    patch.object(build_blog, 'PODCAST_ENABLED', True):
                return build_blog.scan_releases(datetime(2026, 12, 1, tzinfo=timezone.utc))

    LATER = 'published: "2026-12-04 07:00:00+01:00"\n'

    def test_episode_without_season_stops_the_build(self):
        episode_text = f'---\ntitle: "E"\n{self.LATER}---\n[Listen](audio/e.mp3)\n'
        companion = f'---\ntitle: "C"\n{self.LATER}---\nNo audio here.\n'
        seasons = {'seasons': {'size': 10, 'label': 'Season'}}
        self.scan({'c.md': companion}, **seasons)                    # fine
        self.scan({'e.md': episode_text})                            # seasons off: fine
        with self.assertRaises(SystemExit) as caught:
            self.scan({'e.md': episode_text}, **seasons)
        self.assertIn('e.md', str(caught.exception))

    def test_misspelt_visual_stops_the_build(self):
        with self.assertRaises(SystemExit):
            self.scan({'w.md': f'---\ntitle: "W"\n{self.LATER}visual: witheld\n---\nx\n'})


class NothingConfigured(unittest.TestCase):
    """A site with none of the new settings renders what it rendered before."""

    def test_episode_row_and_page_hooks_are_absent(self):
        with patch.object(build_blog, 'PODCAST', podcast()):
            row = build_blog._episode_row_html(episode(1))
            self.assertEqual(build_blog._fields_list_html(episode(1, year=1900)), '')
        self.assertNotIn('data-', row)
        self.assertNotIn('episode-fields', row)

    def test_scripts_and_styles(self):
        template = '%PODCAST_SCRIPT%|%THEME_OVERRIDES%'
        with patch.object(build_blog, 'PODCAST', podcast()), \
                patch.object(build_blog, 'PODCAST_ENABLED', True), \
                patch.object(build_blog, 'THEME', None):
            page = build_blog.safe_render(template, {})
        self.assertNotIn('player-dock.js', page)
        self.assertTrue(page.endswith('|'))   # no theme overrides at all
        with patch.object(build_blog, 'PODCAST', podcast(persistent_player=True)), \
                patch.object(build_blog, 'PODCAST_ENABLED', True):
            page = build_blog.safe_render(template, {})
        self.assertLess(page.index('player-dock.js'), page.index('podcast.js'))


class SiteFiles(unittest.TestCase):
    def theme(self, **files):
        return {'accent': '#123456', 'accent_fg': '#FFFFFF', 'accent_dark': '#345678',
                'accent_dark_fg': '#FFFFFF', 'masthead': 'plain',
                'stylesheet': files.get('stylesheet', ''), 'script': files.get('script', '')}

    def test_versioned_by_content_and_must_exist(self):
        with tempfile.TemporaryDirectory() as static:
            Path(static, 'site.css').write_text('a{}')
            with patch.object(build_blog, 'STATIC_SOURCE_DIRS', (static,)), \
                    patch.object(build_blog, 'THEME', self.theme(stylesheet='/site.css',
                                                                 script='/site.js')):
                self.assertRegex(build_blog._site_stylesheet_html(),
                                 r'^<link rel="stylesheet" href="/site\.css\?v=[0-9a-f]{8}">$')
                with self.assertRaises(SystemExit):
                    build_blog._site_script_html()      # site.js does not exist

    def test_paths_are_validated(self):
        raw = {'theme': {'accent': '#123456', 'stylesheet': 'site.css'}}
        with patch.object(config, '_cfg', raw), self.assertRaises(SystemExit):
            config._theme()


if __name__ == '__main__':
    unittest.main()
