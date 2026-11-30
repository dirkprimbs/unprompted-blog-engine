"""Check content_pipeline/content/ before building: `./publish.sh --check`.

Written for posts that reach content/ WITHOUT ingest.py - by hand, or by an
agent following engine/docs/writing-content-directly.md. Ingest does a post's
bookkeeping (frontmatter shape, quoting, tags reconciled with the taxonomy,
`announce: pending`); a post written straight into content/ has to get all of
that right itself, and most of what it can get wrong fails silently in the
build - a post that is never announced, a tag page for a misspelling, a post
skipped with one warning line among hundreds.

Two levels:

  ❌ errors - the build would refuse the post, skip it, or publish it wrong:
     unparseable frontmatter, no title, an unreadable `published:`, two posts
     with one slug, an episode whose audio file does not exist. Exit status 1.
  ⚠️  warnings - things the conventions ask for, checked only on NEW posts.

A post is NEW when it is scheduled, or when it is not in the live set the last
deploy recorded (content/deployed_state.json). Without that ledger - a site
that has not deployed since scheduling arrived - only scheduled posts count as
new, so years of legacy posts that predate today's conventions are never
flagged. Files named on the command line are always treated as new:

    python3 engine/check_content.py                  # everything in content/
    python3 engine/check_content.py content_pipeline/content/2026-12-04_X.md
"""

import json
import os
import re
import sys

import yaml

import audio
import images
import release
from build_blog import _standalone_link, IMG_RE
from config import SITE_TIMEZONE, PODCAST, VISUAL_MODES
from paths import CONTENT_DIR, CONTENT_AUDIO_DIR, DEPLOYED_STATE_PATH
from urls import slug_for

# Keys only the engine writes. One of these on a post that has never been
# deployed was invented by whoever wrote the post, and an invented episode GUID
# or comment coordinate is wrong in a way that is hard to undo later.
ENGINE_OWNED = ('mastodon_host', 'mastodon_id', 'bluesky_uri',
                'announcement_state', 'audio_bytes')

QUOTED = ('title', 'summary', 'themes')


def _deployed_live():
    try:
        with open(DEPLOYED_STATE_PATH, encoding='utf-8') as f:
            return set(json.load(f).get('live', []))
    except (OSError, ValueError, AttributeError):
        return None


def _split(text):
    m = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)', text, re.DOTALL)
    return (m.group(1), m.group(2)) if m else (None, text)


def _tags(fm):
    tags = fm.get('tags') or []
    return [str(t) for t in (tags if isinstance(tags, list) else [tags])]


def feed_artwork_problems(fm):
    """What podcast apps would object to in an episode's <itunes:image>.

    Apple wants a square of 1400 to 3000 pixels and ignores, or crops, anything
    else; Spotify follows the same rule. The picture in the feed is
    `feed_image:` if there is one, else `image:`. A withheld episode has none
    (the show cover stands in), and without Pillow the size cannot be read, so
    neither is checked.
    """
    if str(fm.get('visual') or '').strip().lower() == 'withheld':
        return []
    key = 'feed_image' if fm.get('feed_image') else 'image'
    src = str(fm.get(key) or '').strip()
    if not src or src.startswith(('http://', 'https://')):
        return []
    path = os.path.abspath(os.path.join(CONTENT_DIR, src.lstrip('/')))
    if not os.path.exists(path):
        return [f"{key} not found: {src}"]
    size = images.dimensions(path)
    if not size:
        return []
    w, h = size
    if w != h or not 1400 <= w <= 3000:
        hint = "" if key == 'feed_image' else " - add a square 'feed_image:' for the feed"
        return [f"{key} is {w}x{h}; podcast apps want a square of 1400 to 3000 px{hint}"]
    return []


def check(paths_named=()):
    named = {os.path.abspath(p) for p in paths_named}
    files = sorted(f for f in os.listdir(CONTENT_DIR)
                   if f.endswith('.md') and f not in ('index.md', 'changelog.md'))
    deployed = _deployed_live()
    now = release.now_utc()

    posts = {}          # filename -> (frontmatter, raw frontmatter, body)
    errors, warnings = [], []
    for filename in files:
        with open(os.path.join(CONTENT_DIR, filename), encoding='utf-8') as f:
            raw, body = _split(f.read())
        if raw is None:
            errors.append((filename, "no frontmatter block (--- ... ---) at the top"))
            continue
        try:
            fm = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            mark = getattr(exc, 'problem_mark', None)
            where = f" (line {mark.line + 2})" if mark else ""
            errors.append((filename, f"frontmatter is not valid YAML{where} - "
                                     f"usually an unquoted ':' or '\"'"))
            continue
        if not isinstance(fm, dict):
            errors.append((filename, "frontmatter is not a mapping of keys"))
            continue
        posts[filename] = (fm, raw, body)

    # Errors that apply to every post, old or new.
    by_slug = {}
    released = {}
    episodes = set()
    seasons_cfg = (PODCAST or {}).get('seasons')
    for filename, (fm, raw, body) in posts.items():
        by_slug.setdefault(slug_for(filename, fm), []).append(filename)
        if not str(fm.get('title') or '').strip():
            errors.append((filename, "no title"))
        try:
            when = release.release_time(fm, "published")
            released[filename] = (when, when is None or when <= now)
        except release.ReleaseError as exc:
            errors.append((filename, str(exc)))
            released[filename] = (None, True)
        for line in body.split('\n'):
            src = _standalone_link(line)
            if not src or not audio.is_audio(src) or src.startswith(('http://', 'https://')):
                continue
            disk = (os.path.join(CONTENT_AUDIO_DIR, os.path.basename(src))
                    if src.startswith('audio/')
                    else os.path.abspath(os.path.join(CONTENT_DIR, src)))
            if not os.path.exists(disk):
                errors.append((filename, f"episode audio not found: {src}"))
            episodes.add(filename)
        # Checked on scheduled posts too: a build skips those, so a typo here
        # would otherwise surface only in the timer's run on release morning.
        visual = fm.get('visual')
        if visual is not None and str(visual).strip().lower() not in VISUAL_MODES:
            errors.append((filename, f"visual must be one of {', '.join(VISUAL_MODES)} "
                                     f"(got {visual!r})"))
        if (seasons_cfg and filename in episodes and fm.get('podcast') is not False):
            raw = fm.get('season')
            if isinstance(raw, bool) or not str(raw or '').strip().isdigit() or int(raw) < 1:
                errors.append((filename, f"podcast.seasons is on, so an episode needs "
                                         f"season: <number> (got {raw!r})"))
    for slug, owners in by_slug.items():
        if len(owners) > 1:
            errors.append((owners[0], f"slug '{slug[:-5]}' is also used by "
                                      f"{', '.join(owners[1:])}"))

    # The taxonomy as it stands without each post: a tag nobody else uses is
    # new, and a new tag that differs from an existing one only in case or
    # spacing is almost certainly a misspelling of it.
    tag_users = {}
    for filename, (fm, _, _) in posts.items():
        for tag in _tags(fm):
            tag_users.setdefault(tag, set()).add(filename)

    def is_new(filename, fm):
        if os.path.join(CONTENT_DIR, filename) in named:
            return True
        when, out = released[filename]
        if not out:
            return True
        return deployed is not None and slug_for(filename, fm) not in deployed

    new_posts = [f for f, (fm, _, _) in posts.items() if is_new(f, fm)]

    # A season with more episodes than a sheet has frames: the sheet grows to
    # fit, but that is rarely what was planned.
    if seasons_cfg:
        per_season = {}
        for filename in episodes:
            raw = posts[filename][0].get('season')
            if str(raw or '').strip().isdigit():
                per_season.setdefault(int(raw), []).append(filename)
        for number, members in sorted(per_season.items()):
            if len(members) > seasons_cfg['size']:
                warnings.append((sorted(members)[-1],
                                 f"season {number} has {len(members)} episodes, more "
                                 f"than podcast.seasons.size ({seasons_cfg['size']})"))
    for filename in new_posts:
        fm, raw, body = posts[filename]
        when, out = released[filename]
        warn = lambda msg: warnings.append((filename, msg))
        for key in ('slug', 'date', 'tags', 'summary', 'themes'):
            if not fm.get(key):
                warn(f"no '{key}'")
        for key in QUOTED:
            if key in fm and not re.search(rf'^{key}:\s*"', raw, re.MULTILINE):
                warn(f"'{key}' is not double-quoted")
            if re.search(r'[—–]', str(fm.get(key) or '')):
                warn(f"'{key}' contains an en/em dash - use a plain hyphen")
        if not re.search(r'^announce:\s*pending\s*$', raw, re.MULTILINE):
            warn("no 'announce: pending' - it will never be announced")
        for key in ENGINE_OWNED:
            if key in fm:
                warn(f"'{key}' is written by the engine, not by hand")
        if when is not None and not out:
            day = when.astimezone(SITE_TIMEZONE).strftime('%Y-%m-%d')
            if str(fm.get('date')) != day:
                warn(f"date {fm.get('date')} is not the release day {day}")
        existing = {t for t, users in tag_users.items() if users - {filename}}
        folded = {re.sub(r'\s+', '', t.casefold()): t for t in existing}
        for tag in _tags(fm):
            if tag in existing:
                continue
            twin = folded.get(re.sub(r'\s+', '', tag.casefold()))
            if twin:
                warn(f"tag '{tag}' looks like the existing tag '{twin}'")
            else:
                warn(f"tag '{tag}' is new - no other post uses it")
        year_key = (PODCAST or {}).get('year_key')
        if year_key and filename in episodes and not re.fullmatch(
                r'-?\d{1,4}', str(fm.get(year_key, '')).strip()):
            warn(f"no '{year_key}' as a year (podcast.year_key)")
        if filename in episodes:
            for problem in feed_artwork_problems(fm):
                warn(problem)
        for m in IMG_RE.finditer(body):
            src = m.group(2).strip()
            if src.startswith(('http://', 'https://')):
                continue
            if not os.path.exists(os.path.abspath(os.path.join(CONTENT_DIR, src))):
                warn(f"image not found: {src}")

    scheduled = sorted((released[f][0], f) for f in posts if not released[f][1])
    for filename, msg in sorted(errors):
        print(f"❌ {filename}: {msg}")
    for filename, msg in sorted(warnings):
        print(f"⚠️  {filename}: {msg}")
    print(f"🔎 Checked {len(posts)} post(s), {len(new_posts)} as new; "
          f"{len(scheduled)} scheduled, {len(errors)} error(s), "
          f"{len(warnings)} warning(s).")
    for when, filename in scheduled:
        print(f"   ⏳ {release.describe(when, SITE_TIMEZONE)}  {filename}")
    if deployed is None:
        print("   (No deploy recorded yet, so only scheduled posts were "
              "checked as new.)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(check(sys.argv[1:]))
