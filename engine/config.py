"""Site configuration: who this blog belongs to and how it presents itself.

Reads site.yaml from the repo root and exposes it as plain module constants, so
consumers just `from config import SITE_NAME` and never see the YAML. Nothing
reader-facing is hardcoded in the engine or the template - the site's name, the
author, the URL, the contact and social links, the footer, and the pagination
and feed sizes all come from here.

Why this is a file rather than constants in the code: the values a new owner
must change are not all visible in a browser. The JSON-LD `author.name` and the
`og:image:alt` text never render on screen, but they are exactly what search
engines and social scrapers attribute the writing to. Scattered across two
modules and a template, they get missed, and the fork silently keeps
publishing under someone else's name.

site.yaml is gitignored and seeded from the tracked site.example.yaml by
publish.sh, matching how VOICE.md and publish.local.sh already work.

Loading is eager and fails loudly: a missing or malformed config should stop
the build immediately with a message naming the problem, rather than letting a
page render with an empty title or the word "None" in a meta tag.
"""

import os
import re
import sys

import yaml

from paths import REPO_ROOT, SITE_CONFIG_PATH, SITE_CONFIG_EXAMPLE_PATH


def _rel(path):
    """Path as the user would type it from the repo root - which is where they
    run publish.sh from. Relative to the current directory instead would print
    a stack of '../..' whenever a script is invoked from elsewhere."""
    try:
        return os.path.relpath(path, REPO_ROOT)
    except ValueError:      # different drive on Windows
        return path

# section -> keys the engine reads. Used both to validate and to describe what
# is missing, so a half-filled config names every gap at once instead of
# failing on one key per run.
_REQUIRED = {
    'site': ('name', 'url', 'description', 'feed_description'),
    'author': ('name', 'email'),
    'links': ('about',),
    'footer': ('ai_label', 'ai_explainer', 'ai_explainer_url'),
    'display': ('page_size', 'feed_items', 'visible_tags', 'words_per_minute'),
}


def _fail(*lines):
    for line in lines:
        print(line)
    sys.exit(1)


def _warn(*lines):
    """Say something is wrong and carry on.

    The counterpart of _fail, for a configuration that is contradictory rather
    than unusable. _fail exists because a bad page size or a missing site URL
    would corrupt the build; a site that names its Mastodon account twice and
    disagrees with itself still builds a correct site around one of the two
    answers - it just publishes the wrong one silently, which is precisely the
    class of mistake nobody discovers by looking at the result."""
    for line in lines:
        print(line)


def _load():
    if not os.path.exists(SITE_CONFIG_PATH):
        _fail(f"❌ Site configuration not found at '{SITE_CONFIG_PATH}'.",
              f"💡 Copy the template and make it yours:",
              f"     cp {_rel(SITE_CONFIG_EXAMPLE_PATH)} {_rel(SITE_CONFIG_PATH)}",
              f"   ./publish.sh does this for you automatically.")
    try:
        with open(SITE_CONFIG_PATH, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        _fail(f"❌ Could not parse '{SITE_CONFIG_PATH}': {exc}")

    if not isinstance(data, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}' did not parse to a mapping of settings.")

    missing = []
    for section, keys in _REQUIRED.items():
        block = data.get(section)
        if not isinstance(block, dict):
            missing.append(f"{section}: (whole section)")
            continue
        missing += [f"{section}.{k}" for k in keys if block.get(k) is None]
    if missing:
        _fail(f"❌ '{SITE_CONFIG_PATH}' is missing: {', '.join(missing)}",
              f"💡 Compare it against {_rel(SITE_CONFIG_EXAMPLE_PATH)}, "
              f"which lists every setting the engine reads.")
    return data


_cfg = _load()


def _int(section, key):
    """A display setting that must be a positive whole number. A page size of 0
    would divide by zero and a negative one would silently produce no pages, so
    both are rejected here rather than surfacing deep inside the build."""
    value = _cfg[section][key]
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 0
    if number < 1:
        _fail(f"❌ '{SITE_CONFIG_PATH}': {section}.{key} must be a whole number "
              f"of at least 1 (got {value!r}).")
    return number


# --- Identity ---
SITE_NAME = str(_cfg['site']['name'])
# Trailing slashes are stripped: every URL in the engine is built as
# SITE_URL + "/path", so keeping one here would produce '//path' throughout the
# sitemap and both feeds.
SITE_URL = str(_cfg['site']['url']).rstrip('/')
SITE_DESCRIPTION = str(_cfg['site']['description'])
FEED_DESCRIPTION = str(_cfg['site']['feed_description'])

AUTHOR_NAME = str(_cfg['author']['name'])
AUTHOR_EMAIL = str(_cfg['author']['email'])

LINK_ABOUT = str(_cfg['links']['about'])

# Optional second line under the site name in the header. Setting it switches
# the header to its two-tier form (a branding band above the sticky nav row);
# leaving it out keeps the compact single-row header, which is what every
# site.yaml written before this key existed gets. See base.html's
# %SITE_BRANDING%.
SITE_TAGLINE = str(_cfg['site'].get('tagline') or '').strip()

# The language the site is written in, as a BCP 47 tag. Not in _REQUIRED: every
# site.yaml written before this key existed means English, which is what it
# defaults to.
#
# It is not decoration. It sets <html lang>, which tells a screen reader how to
# pronounce the page, and it decides which language the engine writes alt text
# in - alt text in the wrong language is read aloud with the wrong phonetics,
# which is worse than terse alt text in the right one.
SITE_LANGUAGE = str(_cfg['site'].get('language') or 'en').strip()


def _timezone():
    """site.timezone: the IANA zone release times are typed in (e.g.
    "Europe/Berlin"), or None for the build machine's own.

    Optional and only read by scheduling: `ingest.py --release "2026-12-04
    07:00"` means 07:00 here, and the build report shows release times here. It
    matters when the author and the audience live in different zones - the
    show's 07:00 is the audience's. Frontmatter always carries an explicit
    offset, so changing this later never moves a post that is already
    scheduled."""
    raw = _cfg['site'].get('timezone')
    if raw in (None, ''):
        return None
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(str(raw).strip())
    except Exception:
        _fail(f"❌ '{SITE_CONFIG_PATH}': site.timezone {raw!r} is not an IANA "
              f"time zone (write it like \"Europe/Berlin\").")


SITE_TIMEZONE = _timezone()


def _llms_txt():
    """site.llms_txt: publish /llms.txt and a Markdown copy of every page.

    Off unless set, because inviting AI agents in is the site's decision rather
    than the engine's - and every site.yaml written before the key existed
    builds exactly as it did. A real YAML boolean only: 'no' quoted into a
    string is truthy, and this is not a switch to get backwards silently."""
    raw = _cfg['site'].get('llms_txt', False)
    if not isinstance(raw, bool):
        _fail(f"❌ '{SITE_CONFIG_PATH}': site.llms_txt must be true or false "
              f"(got {raw!r}).")
    return raw


LLMS_TXT = _llms_txt()


def _optional_link(key):
    """One optional links.* string, empty when unset.

    Deliberately not in _REQUIRED: Bluesky arrived after this config existed, so
    every site.yaml already written predates these keys and must keep working
    untouched. Empty is the honest "not configured" value here - unlike the
    numbers in _int(), a blank link disables a feature rather than corrupting
    one, so there is nothing to fail loudly about.

    Mastodon is optional on the same terms, for the opposite reason: a site that
    announces nowhere and carries no comment thread would otherwise be forced to
    advertise a network it does not use. Empty means the header link and the
    fediverse:creator meta are not rendered at all - see build_blog.py's
    %LINK_MASTODON_ITEM%. Every site.yaml that already sets these is unaffected;
    a required key that becomes optional never invalidates an existing file."""
    value = _cfg['links'].get(key)
    return '' if value is None else str(value).strip()


def _mastodon_profile_url(handle):
    """The profile URL a fediverse handle points at, or '' if it is not one.

    '@user@instance' (or 'user@instance') -> 'https://instance/@user', which is
    the canonical shape of a Mastodon profile URL and therefore the exact string
    a rel="me" link has to carry for the profile at the other end to verify this
    domain (see _rel_me_links_html in build_blog.py).

    Returns '' rather than guessing for anything that is not a two-part handle.
    A bare '@user' has no instance to point at, and a value that is already a
    URL is a URL in the wrong key rather than a handle to rewrite - inventing a
    link from either produces one that fails verification for no visible
    reason, which is worse than rendering no link at all."""
    value = str(handle or '').strip().lstrip('@')
    if not value or '/' in value:
        return ''
    parts = value.split('@')
    if len(parts) != 2:
        return ''
    user, instance = parts[0].strip(), parts[1].strip().lower()
    # A hostname, not a word. 'https://mastodon/@me' is a link to nowhere.
    if not user or '.' not in instance or ' ' in instance:
        return ''
    return f'https://{instance}/@{user}'


def same_profile_url(a, b):
    """True when two profile URLs address the same account.

    Compared case-insensitively and without a trailing slash: Mastodon
    usernames are case-insensitive and hostnames certainly are, so '@DrkPrmbs'
    and '@drkprmbs' are one account and must not be reported as a mismatch.

    Only ever used to COMPARE. What goes into the page is whatever site.yaml
    says, verbatim - link verification matches the profile URL exactly, so
    normalising the href itself would be the one transformation that breaks the
    feature it exists to serve."""
    return (str(a or '').strip().rstrip('/').lower()
            == str(b or '').strip().rstrip('/').lower())


# Mastodon, the first comment provider. LINK_MASTODON is the header link;
# FEDIVERSE_CREATOR is the handle used to badge the author's own replies and to
# set <meta name="fediverse:creator">.
FEDIVERSE_CREATOR = _optional_link('fediverse_creator')

# links.mastodon may now be left out when fediverse_creator already says who you
# are: a profile URL is a pure function of the handle, so asking for both was
# asking the same question twice. Both are still accepted, the explicit one
# wins, and disagreement is reported rather than resolved - the engine has no
# way to know which of two accounts is the author, and picking one silently is
# how a site ends up advertising one person and linking to another.
_CONFIGURED_MASTODON = _optional_link('mastodon')
_DERIVED_MASTODON = _mastodon_profile_url(FEDIVERSE_CREATOR)
LINK_MASTODON = _CONFIGURED_MASTODON or _DERIVED_MASTODON

if (_CONFIGURED_MASTODON and _DERIVED_MASTODON
        and not same_profile_url(_CONFIGURED_MASTODON, _DERIVED_MASTODON)):
    _warn(f"⚠️  '{SITE_CONFIG_PATH}': links.mastodon and "
          f"links.fediverse_creator name different accounts "
          f"({_CONFIGURED_MASTODON} vs. {FEDIVERSE_CREATOR}, which is "
          f"{_DERIVED_MASTODON}).",
          "   Using links.mastodon. The fediverse:creator meta tag and the "
          "comment thread's author badge will follow the other one, and the "
          "rel=\"me\" link will not verify against it.")

# Bluesky, the second comment provider. LINK_BLUESKY is the header link (shown
# only when set); BLUESKY_CREATOR is the handle or DID used to badge the
# author's own replies, the counterpart of FEDIVERSE_CREATOR.
LINK_BLUESKY = _optional_link('bluesky')
BLUESKY_CREATOR = _optional_link('bluesky_creator')

def _localized_label(value, language, where):
    """One label out of a shared links file, in the site's language.

    A label there is either a plain string or a mapping of language tag to
    string ({en: "Talks", de: "Vorträge"}), because the same file feeds sites
    written in different languages. The match is the full tag first ('de-DE'),
    then its primary subtag ('de'), then 'en', then whatever comes first - a
    link with a label in the wrong language is still a link, and a missing one
    is not."""
    if isinstance(value, dict):
        labels = {str(k).strip().lower(): str(v or '').strip()
                  for k, v in value.items()}
        labels = {k: v for k, v in labels.items() if v}
        tag = str(language or '').strip().lower()
        for key in (tag, tag.split('-')[0], 'en'):
            if labels.get(key):
                return labels[key]
        if labels:
            return next(iter(labels.values()))
        _fail(f"❌ {where} has a 'label' with no text in any language.")
    return str(value or '').strip()


def _link_entry(item, where, allow_children, network=None, language='en'):
    """One validated menu entry: {'label': str, 'href': str, 'items': [...]}.

    The shape every link list in this file shares - `nav:`, `footer.links` and
    the entries of a shared links file - so they are validated by one function
    and cannot drift into three slightly different schemas.

    `network` is the already-loaded shared links file (see _network), or None
    while that file itself is being read: an entry there cannot point at
    another one. With it, an entry may be written as `network: <key>` instead
    of spelling out label and href, optionally with a `label` of its own to
    rename it on this site."""
    if not isinstance(item, dict):
        _fail(f"❌ {where} must be a mapping with 'label' and 'href' "
              f"(got {type(item).__name__}).")

    key = item.get('network')
    if key is not None:
        if network is None:
            _fail(f"❌ {where} uses 'network:', which is only available in "
                  f"site.yaml - a shared links file cannot refer to itself.")
        if not network:
            _fail(f"❌ {where} refers to the shared link {key!r}, but "
                  f"site.yaml names no shared links file.",
                  f"💡 Add a top-level   network: \"path/to/file\"   key.")
        key = str(key).strip()
        if key not in network:
            _fail(f"❌ {where} refers to the shared link {key!r}, which the "
                  f"shared links file does not define.",
                  f"💡 It defines: {', '.join(sorted(network)) or '(nothing)'}")
        extra = sorted(set(item) - {'network', 'label'})
        if extra:
            _fail(f"❌ {where} (shared link {key!r}) also sets "
                  f"{', '.join(extra)}. A shared link takes its target from "
                  f"the shared file; only 'label' can be overridden here.")
        shared = network[key]
        if shared['items'] and not allow_children:
            _fail(f"❌ {where}: the shared link {key!r} carries a submenu, "
                  f"but submenus are only one level deep.")
        label = _localized_label(item.get('label'), language, where)
        return {'label': label or shared['label'], 'href': shared['href'],
                'items': [dict(c) for c in shared['items']]}

    label = _localized_label(item.get('label'), language, where)
    if not label:
        _fail(f"❌ {where} is missing 'label'.")
    href = str(item.get('href') or '').strip()
    children = item.get('items')
    if children is not None and not allow_children:
        _fail(f"❌ {where} ({label!r}) has 'items', "
              f"but submenus are only one level deep.")
    if children is None:
        children = []
    elif not isinstance(children, list):
        _fail(f"❌ {where} ({label!r}) has 'items' "
              f"that is not a list (got {type(children).__name__}).")
    else:
        children = [_link_entry(c, f"{where} ({label!r}) -> items[{i}]", False,
                                network, language)
                    for i, c in enumerate(children)]
    if not href and not children:
        _fail(f"❌ {where} ({label!r}) needs an "
              f"'href', 'items', or both - it currently links nowhere.")
    return {'label': label, 'href': href, 'items': children}


def _load_network(path, language):
    """Read a shared links file into {key: entry}.

    The file is a mapping of names to entries of the same shape `nav:` takes,
    except that a label may be given per language. It is parsed as YAML, which
    makes plain JSON equally valid - useful when something other than this
    engine has to read the same file with nothing but a JSON parser."""
    if not os.path.exists(path):
        _fail(f"❌ '{SITE_CONFIG_PATH}': network points at '{path}', "
              f"which does not exist.")
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        _fail(f"❌ Could not parse '{path}': {exc}")
    if not isinstance(data, dict):
        _fail(f"❌ '{path}' must be a mapping of names to links "
              f"(got {type(data).__name__}).")
    return {str(key).strip(): _link_entry(item, f"'{path}': {key!r}", True,
                                          None, language)
            for key, item in data.items()}


def _network():
    """site.yaml `network:` - a file of links several sites share.

    Optional, and absent is the normal case. It exists for an author who runs
    more than one site and wants the links between them written down once: each
    site.yaml then says `network: blog` in its `nav:` or `footer.links` instead
    of repeating a label and a URL that have to be kept identical by hand in
    every copy - which is the kind of consistency that lasts until the first
    site is renamed.

    The path is relative to site.yaml, so a file one directory up is shared by
    every site checked out beside this one."""
    raw = _cfg.get('network')
    if raw is None:
        return {}
    if not isinstance(raw, str) or not raw.strip():
        _fail(f"❌ '{SITE_CONFIG_PATH}': network must be the path of a shared "
              f"links file (got {raw!r}).")
    path = os.path.expanduser(raw.strip())
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(SITE_CONFIG_PATH), path)
    return _load_network(os.path.normpath(path), SITE_LANGUAGE)


NETWORK = _network()


def _nav():
    """The header's link list, as an ordered list of entries:

        [{'label': str, 'href': str, 'items': [{'label','href'}, ...]}, ...]

    Optional, and absent is the normal case: with no `nav:` section the engine
    keeps emitting its built-in header (About, the social links, Contact), so
    every site.yaml written before this key existed renders exactly as before.
    A site that sets one replaces that list wholesale - the RSS link, the search
    box and the theme toggle are engine furniture and stay either way.

    An entry may carry `href`, `items`, or both: a top-level link that also
    opens a submenu is the common shape for a section that has a landing page of
    its own. Submenus are one level deep on purpose; anything deeper wants a
    page, not a hover target that cannot be reached on a touchscreen.

    An entry, or an item inside one, may instead be `network: <key>`, which
    pulls it from the shared links file (see _network).

    Validation is loud rather than lenient, matching the rest of this file. A
    mistyped key here does not corrupt anything, but it silently drops a link
    from every page of the site - and a missing menu entry is exactly the kind
    of thing an author does not notice on their own site, because they navigate
    it from memory."""
    raw = _cfg.get('nav')
    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail(f"❌ '{SITE_CONFIG_PATH}': nav must be a list of menu entries "
              f"(got {type(raw).__name__}).")
    return [_link_entry(item, f"'{SITE_CONFIG_PATH}': nav[{i}]", True,
                        NETWORK, SITE_LANGUAGE)
            for i, item in enumerate(raw)]


NAV = _nav()


def _footer_links():
    """footer.links: a row of plain links above the footer's label.

    Optional. The header menu is for getting around the site; this is the place
    for what every page should offer but no reader navigates by - contact, the
    author's profiles elsewhere, the legal notice. Entries are the same shape
    as `nav:` ones (including `network: <key>`), minus submenus: a footer has
    nowhere to open one."""
    raw = _cfg['footer'].get('links')
    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail(f"❌ '{SITE_CONFIG_PATH}': footer.links must be a list of links "
              f"(got {type(raw).__name__}).")
    links = [_link_entry(item, f"'{SITE_CONFIG_PATH}': footer.links[{i}]",
                         False, NETWORK, SITE_LANGUAGE)
             for i, item in enumerate(raw)]
    for link in links:
        if not link['href']:
            _fail(f"❌ '{SITE_CONFIG_PATH}': footer link {link['label']!r} "
                  f"needs an 'href'.")
    return links


FOOTER_LINKS = _footer_links()

AI_LABEL = str(_cfg['footer']['ai_label'])
AI_EXPLAINER = str(_cfg['footer']['ai_explainer'])
AI_EXPLAINER_URL = str(_cfg['footer']['ai_explainer_url'])

# --- Presentation ---
PAGE_SIZE = _int('display', 'page_size')
FEED_ITEMS = _int('display', 'feed_items')
VISIBLE_TAGS = _int('display', 'visible_tags')
WORDS_PER_MINUTE = _int('display', 'words_per_minute')


def _tag_min_posts():
    """display.tag_min_posts: how many posts a tag needs before it gets a page.

    Optional, default 1: every tag gets a page and a feed, as always. A podcast
    that tags each episode with its people and places ends up with hundreds of
    tags that only one episode will ever carry, and each one is a page that
    lists that same episode again - and a page every site-wide change (a menu
    entry, a new stylesheet) re-uploads. Below the threshold a tag has no page
    and no feed, and its badge is shown but not linked. It is still a tag:
    ingestion still offers it, so the second episode to use it brings its page.
    """
    value = (_cfg.get('display') or {}).get('tag_min_posts', 1)
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 0
    if number < 1:
        _fail(f"❌ '{SITE_CONFIG_PATH}': display.tag_min_posts must be a whole "
              f"number of at least 1 (got {value!r}).")
    return number


TAG_MIN_POSTS = _tag_min_posts()


def _header():
    """The `header:` section: which pieces of engine furniture the header shows.

    Only the RSS link so far, and only because two sites wanted it gone for the
    same reason - a landing page has no stream to follow, and on a podcast-only
    site the blog feed sits next to the podcast feed and invites the wrong
    subscription. A variation that recurs is config; a variation that does not
    is what templates/base.html is for.

    The feed is still built and still advertised by <link rel="alternate"> in
    the head, so turning the link off hides a menu item, it does not hide the
    feed.
    """
    raw = _cfg.get('header') or {}
    if not isinstance(raw, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': header must be a mapping of settings "
              f"(got {type(raw).__name__}).")
    return {
        'rss': str(raw.get('rss', True)).strip().lower()
               not in ('false', 'no', '0', 'off'),
    }


HEADER = _header()


def _tag_emoji():
    """Optional decoration: an emoji shown beside a tag wherever it is rendered.

    Deliberately a lookup table rather than part of the tag itself. The tag text
    is the identity used for slugs, feed categories, the search index and the
    tag ledger, so putting an emoji in it would change URLs and make 'Photography'
    and '📷 Photography' two different topics. Here it stays presentation, and
    removing an entry removes the decoration with nothing else moving.

    Absent or empty is normal - the whole feature is opt-in - so this is not in
    _REQUIRED. Matching is case-insensitive on the exact tag name."""
    raw = _cfg['display'].get('tag_emoji')
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': display.tag_emoji must be a mapping of "
              f"tag name to emoji (got {type(raw).__name__}).")
    return {
        str(tag).strip().lower(): str(emoji).strip()
        for tag, emoji in raw.items()
        if str(emoji).strip()
    }


TAG_EMOJI = _tag_emoji()


def _image_setting(key, default, allow_zero=False):
    """One optional images.* number, with the engine's default when unset.

    The whole `images:` section is optional and not in _REQUIRED, so a site.yaml
    written before image optimisation existed keeps working untouched - it just
    gets the defaults. A present-but-nonsensical value is still fatal, on the
    same principle as _int(): a negative width would silently disable a step the
    author clearly meant to configure.
    """
    raw = (_cfg.get('images') or {})
    if not isinstance(raw, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': images must be a mapping of settings "
              f"(got {type(raw).__name__}).")
    value = raw.get(key)
    if value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = -1
    if number < (0 if allow_zero else 1):
        _fail(f"❌ '{SITE_CONFIG_PATH}': images.{key} must be a whole number "
              f"{'of at least 0' if allow_zero else 'of at least 1'} "
              f"(got {value!r}).")
    return number



# --- Podcast (wholly optional) -----------------------------------------------

# The iTunes categories Apple accepts. Validated against this list because a
# typo here is not a broken page you would notice - the feed still builds, and
# Apple rejects or silently miscategorises the show days later. Subcategories
# are not enumerated: they are numerous, they change, and a wrong one is
# survivable in a way a wrong top-level category is not.
_ITUNES_CATEGORIES = (
    'Arts', 'Business', 'Comedy', 'Education', 'Fiction', 'Government',
    'History', 'Health & Fitness', 'Kids & Family', 'Leisure', 'Music',
    'News', 'Religion & Spirituality', 'Science', 'Society & Culture',
    'Sports', 'Technology', 'True Crime', 'TV & Film',
)


def _podcast():
    """The `podcast:` section, or None when the site has no podcast.

    Absent is the normal case and costs nothing: with no section the engine
    emits no podcast feed, no /podcast.html and no player, and every site.yaml
    written before this key existed is untouched.

    Present means validated hard, and harder than the rest of this file. The
    reason is the failure mode: a blog with a bad config renders wrong and you
    see it. A podcast with a bad config builds a feed that looks fine, gets
    submitted to Apple, and is rejected - or worse, accepted with the wrong
    owner, at which point you cannot claim your own show. Everything Apple
    requires is therefore required here too, spelled out rather than defaulted
    to something plausible.

    The exceptions are the four keys the blog already knows - author, owner
    name, owner email, language - which default to the site's own values. Making
    someone write their own name twice in one file is not validation, it is
    friction.
    """
    raw = _cfg.get('podcast')
    if raw is None:
        return None
    if not isinstance(raw, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast must be a mapping of settings "
              f"(got {type(raw).__name__}).")

    def _need(key):
        value = str(raw.get(key) or '').strip()
        if not value:
            _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.{key} is required once a "
                  f"podcast: section exists.",
                  f"   Remove the whole section to publish without a podcast.")
        return value

    def _opt(key, default=''):
        value = raw.get(key)
        return default if value is None else str(value).strip()

    category = _need('category')
    if category not in _ITUNES_CATEGORIES:
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.category must be one of "
              f"Apple's categories (got {category!r}).",
              f"   Valid: {', '.join(_ITUNES_CATEGORIES)}")

    cover = _need('cover')
    if not cover.startswith('/'):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.cover must be a root-absolute "
              f"path to a file the site serves, e.g. '/podcast-cover.png' "
              f"(got {cover!r}).")

    # Apple wants a literal 'true'/'false' string. A YAML boolean, the strings
    # 'yes'/'no', and the words themselves all mean the same thing to an author
    # and none of them are what the feed needs, so normalise all of them.
    explicit = raw.get('explicit')
    if explicit is None:
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.explicit is required - Apple "
              f"rejects a feed without it. Use true or false.")
    explicit = str(explicit).strip().lower() in ('true', 'yes', '1', 'on')

    show_type = _opt('type', 'episodic').lower()
    if show_type not in ('episodic', 'serial'):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.type must be 'episodic' or "
              f"'serial' (got {show_type!r}).")

    links = raw.get('links') or {}
    if not isinstance(links, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.links must be a mapping of "
              f"directory name to URL (got {type(links).__name__}).")

    return {
        'title': _need('title'),
        'subtitle': _opt('subtitle'),
        'description': _need('description'),
        # <itunes:summary>, the longer blurb Apple shows under the short one.
        # Optional and defaulting to the description, because most shows have
        # only one - but a migrated feed usually has both, and the point of
        # having the slot is that the show's own words go in it rather than
        # being condensed into one field by whoever does the import.
        'summary': _opt('summary') or _need('description'),
        'cover': cover,
        'category': category,
        'subcategory': _opt('subcategory'),
        'explicit': explicit,
        'type': show_type,
        # These four fall back to the blog's own identity rather than being
        # required again. owner_email is what Apple mails to verify ownership,
        # so it defaults to the address the site already publishes.
        'author': _opt('author') or AUTHOR_NAME,
        'owner_name': _opt('owner_name') or AUTHOR_NAME,
        'owner_email': _opt('owner_email') or AUTHOR_EMAIL,
        'language': _opt('language') or SITE_LANGUAGE,
        'copyright': _opt('copyright'),
        # Set this ONLY while moving the show to a different feed URL: it tells
        # every subscribed app to follow the new address permanently, and an
        # accidental value points your listeners somewhere you did not mean.
        'new_feed_url': _opt('new_feed_url'),
        # <podcast:locked> - 'yes' stops a hosting platform importing this feed
        # and claiming the show. Defaults to locked, since the safe answer is
        # the one that does nothing until you ask for it.
        'locked': str(raw.get('locked', True)).strip().lower()
                  in ('true', 'yes', '1', 'on'),
        'links': {str(k): str(v) for k, v in links.items() if v},
        # Fill colour for the Podlove subscribe button. It renders inside an
        # iframe and so cannot read the theme's custom properties - it has to be
        # told. Left empty here and resolved at render time against theme.accent
        # (see _podlove_button_html), because THEME is built after this and
        # because the answer should follow the site's colour without being
        # repeated in two places.
        'button_color': _opt('button_color'),
        # <podcast:guid> is normally derived from the feed URL, but the spec is
        # explicit that it must NOT change if the feed later moves - so a show
        # migrating here has to keep the one its old feed published, or the
        # directories that follow Podcast Index treat it as a different show.
        # Empty means "derive it", which is right for a new podcast.
        'guid': _opt('guid'),
        # True makes the show the site's front page: '/' becomes the episode
        # list and the written archive moves to /articles.html, carrying only
        # the posts that are not episodes. For a site that is a podcast first
        # and a blog second, which is a different thing from a blog that
        # happens to have a podcast.
        'homepage': str(raw.get('homepage', False)).strip().lower()
                    in ('true', 'yes', '1', 'on'),
        # The four presentation keys below are all optional and all off when
        # absent, so every podcast: section written before them builds exactly
        # as it did. See engine/docs/podcast-presentation.md.
        'seasons': _podcast_seasons(raw.get('seasons')),
        # The frontmatter key holding an episode's year (e.g. the year the
        # photograph was taken): printed on a withheld episode's blank frame
        # and summed up as the span of a season. Empty means none.
        'year_key': _podcast_year_key(raw.get('year_key')),
        'fields': _podcast_fields(raw.get('fields')),
        'visual_labels': _podcast_visual_labels(raw.get('visual_labels')),
        'persistent_player': _bool_setting(raw.get('persistent_player'),
                                           'podcast.persistent_player'),
        # Episode pages as an inspection tray: the episode's picture and
        # captions beside its story, the season's sheet underneath; the list
        # page opens with the newest episode on the tray.
        'stage': _bool_setting(raw.get('stage'), 'podcast.stage'),
    }


def _bool_setting(value, where):
    """A real YAML boolean, or absent (False). The strings 'true'/'false' are
    refused rather than guessed at: a quoted "false" is truthy in Python, and a
    switch that silently turns on is worse than a build that names the line."""
    if value is None:
        return False
    if not isinstance(value, bool):
        _fail(f"❌ '{SITE_CONFIG_PATH}': {where} must be true or false "
              f"(got {value!r}).")
    return value


def _podcast_seasons(raw):
    """podcast.seasons: the episode list as one contact sheet per season.

    {size: 10, label: "Season", position: top}. `size` is how many frames a sheet has: the
    released episodes of the season fill the first ones and the rest are drawn
    blank, so a season that is still being released looks like one."""
    if raw is None or raw is False:
        return None
    if raw is True:
        raw = {}
    if not isinstance(raw, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.seasons must be a mapping "
              f"such as {{size: 10}} (got {type(raw).__name__}).")
    size = raw.get('size', 10)
    if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 100:
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.seasons.size must be a whole "
              f"number from 1 to 100 (got {size!r}).")
    label = str(raw.get('label') or 'Season').strip()
    # Where the sheet sits on the list page and, with podcast.stage, on an
    # episode page: under the rest (bottom, the default) or first (top).
    position = str(raw.get('position') or 'bottom').strip().lower()
    if position not in ('top', 'bottom'):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.seasons.position must be "
              f"'top' or 'bottom' (got {position!r}).")
    return {'size': size, 'label': label, 'position': position}


def _podcast_year_key(raw):
    if raw is None:
        return ''
    key = str(raw).strip()
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', key):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.year_key must be a frontmatter "
              f"key such as year (got {raw!r}).")
    return key


def _podcast_fields(raw):
    """podcast.fields: frontmatter keys shown with each episode - on its frame
    or row in the list, and labelled on the episode page.

    A list of keys ([year, place]) labels each with its key, title-cased; a
    mapping ({year: "Year", photographer: "Photographer"}) names the labels.
    Order is kept: it is the order the reader sees them in."""
    if raw is None:
        return []
    if isinstance(raw, list):
        pairs = [(item, str(item).replace('_', ' ').title()) for item in raw]
    elif isinstance(raw, dict):
        pairs = list(raw.items())
    else:
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.fields must be a list of "
              f"frontmatter keys or a mapping of key to label "
              f"(got {type(raw).__name__}).")
    fields = []
    for key, label in pairs:
        key = str(key).strip()
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', key):
            _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.fields: {key!r} is not a "
                  f"frontmatter key.")
        fields.append((key, str(label).strip()))
    return fields


# What a frame says when the episode's own picture is not shown (`visual:` in
# the frontmatter). English defaults; a site in another language, or one with
# its own voice, sets podcast.visual_labels.
VISUAL_MODES = ('photo', 'withheld', 'stand-in')


def _podcast_visual_labels(raw):
    labels = {'withheld': 'Not shown', 'stand-in': 'Stand-in'}
    if raw is None:
        return labels
    if not isinstance(raw, dict) or set(raw) - set(labels):
        _fail(f"❌ '{SITE_CONFIG_PATH}': podcast.visual_labels takes "
              f"'withheld' and 'stand-in' (got {raw!r}).")
    labels.update({k: str(v).strip() for k, v in raw.items()})
    return labels


PODCAST = _podcast()
PODCAST_ENABLED = PODCAST is not None


def _redirects():
    """Optional `redirects:` - old path to new path, emitted as 301s.

    A list of single-key mappings rather than one mapping, because order
    matters in Apache and YAML mappings do not promise to keep theirs:

        redirects:
          - "/feed/mp3/": "/podcast.xml"
          - "/feed/":     "/feed.xml"

    This exists for migrations. Moving a site onto this engine changes its URL
    shape, and the one URL that absolutely cannot 404 afterwards is the podcast
    feed - it is in every subscriber's app and in every directory listing, and
    nobody re-subscribes. Redirecting it is the difference between a migration
    and losing the audience.

    Sources are matched as prefixes without their leading slash, so both
    '/feed/mp3/' and '/feed/mp3/index.xml' land on the target.
    """
    raw = _cfg.get('redirects')
    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail(f"❌ '{SITE_CONFIG_PATH}': redirects must be a list of "
              f"'old: new' pairs (got {type(raw).__name__}).",
              "   A list, not a mapping, because the order they are applied in "
              "matters.")
    pairs = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict) or len(entry) != 1:
            _fail(f"❌ '{SITE_CONFIG_PATH}': redirects[{index}] must be a "
                  f"single 'old: new' pair.")
        (source, target), = entry.items()
        source, target = str(source).strip(), str(target).strip()
        if not source.startswith('/') or not target.startswith('/'):
            _fail(f"❌ '{SITE_CONFIG_PATH}': redirects[{index}] needs "
                  f"root-absolute paths on both sides "
                  f"(got {source!r} -> {target!r}).")
        if source == target:
            _fail(f"❌ '{SITE_CONFIG_PATH}': redirects[{index}] points "
                  f"{source!r} at itself, which Apache resolves as a loop.")
        pairs.append((source, target))
    return pairs


REDIRECTS = _redirects()

# --- Announcements -----------------------------------------------------------

def _announce_prefix(key, default):
    """One announcement prefix, falling back to the engine's own default.

    The tag that opens every announcement (see announce.py's
    build_announcement). Two of them, because an episode announced as '#blog'
    is filed under the wrong thing by everyone who follows the hashtag - and
    the split only works if a site can name both: this engine runs shows in
    German as well as English, and a hardcoded English tag would be visibly the
    engine's word rather than the author's.

    Not in _REQUIRED, and empty is not a valid value: every site.yaml written
    before this key existed means the defaults, and a blank prefix would post
    announcements opening with a bare ': '. A missing leading '#' is added
    rather than rejected, since 'podcast' and '#podcast' are the same
    intention and only one of them is a hashtag."""
    value = str((_cfg.get('announce') or {}).get(key) or '').strip()
    if not value:
        return default
    return value if value.startswith('#') else '#' + value


# Both are used by announce.py alone; the build never sees them.
ANNOUNCE_PREFIX = _announce_prefix('prefix', '#blog')
ANNOUNCE_PODCAST_PREFIX = _announce_prefix('podcast_prefix', '#podcast')


def _announce_language(key, default):
    """The BCP 47 tag an announcement is posted under, or the default.

    An announcement is not written in the engine's language, it is written in
    the author's: the title and summary are lifted verbatim out of the post. A
    hardcoded 'en' therefore mislabels every German post - it puts the toot in
    the wrong language timeline, offers a translate button that translates
    German into German, and hides it from anyone filtering by language.

    Two of them, on the same reasoning as the two prefixes: a site can write in
    one language and record in another, and this engine runs exactly that
    arrangement. The podcast value defaults to podcast.language (which itself
    defaults to site.language), so a show that already declares German in its
    feed announces in German without saying so twice.

    Not in _REQUIRED: every site.yaml written before this key existed means
    site.language, which is the right answer for a single-language site."""
    value = str((_cfg.get('announce') or {}).get(key) or '').strip()
    return value or default


# Used by announce.py alone, like the prefixes above.
ANNOUNCE_LANGUAGE = _announce_language('language', SITE_LANGUAGE)
ANNOUNCE_PODCAST_LANGUAGE = _announce_language(
    'podcast_language', (PODCAST or {}).get('language') or ANNOUNCE_LANGUAGE)



# The heading over the written archive. Configurable because a podcast-first
# site names it in the navigation too, and a page headed "Articles" under a menu
# item reading "Artikel" is visibly two people's work. Deliberately NOT the start
# of an i18n system: the rest of the chrome ("Newer", "min read", "Page 1 of 2")
# is still English, and pretending otherwise with one key would be worse than
# leaving it alone.
ARCHIVE_HEADING = str((_cfg.get('display') or {}).get('archive_heading')
                      or '').strip()

# The heading a transcript starts with, e.g. 'Transkript'. Set it and the build
# folds everything from that heading to the end of a post into a collapsed
# <details> (see _collapse_transcript in build_blog.py); leave it out and posts
# render exactly as they always have, which is what every site.yaml written
# before this key existed means.
#
# It is the author's word rather than a fixed one because the engine runs shows
# in more than one language, and a German show's transcripts are not going to be
# introduced by the English word for it.
TRANSCRIPT_HEADING = str((_cfg.get('display') or {}).get('transcript_heading')
                         or '').strip()



# --- Theme (wholly optional) -------------------------------------------------

def _hex_colour(value, where):
    """A #rgb or #rrggbb string, normalised to #rrggbb."""
    text = str(value).strip()
    if not re.fullmatch(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})', text):
        _fail(f"❌ '{SITE_CONFIG_PATH}': {where} must be a hex colour like "
              f"'#C8482B' (got {value!r}).")
    if len(text) == 4:
        text = '#' + ''.join(c * 2 for c in text[1:])
    return text.upper()


def _lighten(hex_colour, amount=0.35):
    """Mix a colour towards white. Used to derive a dark-mode accent when the
    author gave only one: the theme uses --accent as a fill with contrasting
    text on it, and a colour chosen against a white page is usually too dark to
    carry that on a near-black one."""
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    mix = lambda c: round(c + (255 - c) * amount)
    return f"#{mix(r):02X}{mix(g):02X}{mix(b):02X}"


def contrasting_ink(hex_colour):
    """Black or white, whichever is readable on this colour.

    Derived rather than configured. An author picking a brand colour should not
    also have to work out whether their own button needs white or black text -
    and getting it wrong is the difference between a legible control and an
    unreadable one. Relative luminance per WCAG, with the usual 0.5 cut.
    """
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
    return '#181818' if luminance > 0.45 else '#FFFFFF'


def _theme():
    """The `theme:` section: this site's brand colour, and how the masthead
    wears it.

    Absent is the normal case and means the engine's own palette. Present, it
    overrides two custom properties and optionally paints the branding band -
    which is as far as this goes on purpose. A site that wants a different
    layout wants a different stylesheet, not thirty more config keys; a site
    migrating a show that has had one colour for years just wants that colour.
    """
    raw = _cfg.get('theme')
    if raw is None:
        return None
    if not isinstance(raw, dict):
        _fail(f"❌ '{SITE_CONFIG_PATH}': theme must be a mapping of settings "
              f"(got {type(raw).__name__}).")

    accent = raw.get('accent')
    if not accent:
        _fail(f"❌ '{SITE_CONFIG_PATH}': theme.accent is required once a theme: "
              f"section exists. Remove the section to use the engine's palette.")
    accent = _hex_colour(accent, 'theme.accent')
    accent_dark = (_hex_colour(raw['accent_dark'], 'theme.accent_dark')
                   if raw.get('accent_dark') else _lighten(accent))

    masthead = str(raw.get('masthead') or 'plain').strip().lower()
    if masthead not in ('plain', 'accent'):
        _fail(f"❌ '{SITE_CONFIG_PATH}': theme.masthead must be 'plain' or "
              f"'accent' (got {masthead!r}).")

    def _site_file(key, suffix):
        # A file of the site's own, served from public_static/, loaded after the
        # engine's theme so it can add to it without replacing it. Replacing
        # the theme's style.css outright is still possible - a same-named file
        # in public_static/ shadows it - but then every future engine change to
        # the stylesheet is lost on this site, silently.
        value = str(raw.get(key) or '').strip()
        if not value:
            return ''
        if not (value.startswith('/') and value.endswith(suffix)) or '..' in value:
            _fail(f"❌ '{SITE_CONFIG_PATH}': theme.{key} must be a root-absolute "
                  f"path to a {suffix} file in public_static/, e.g. "
                  f"'/site{suffix}' (got {value!r}).")
        return value

    return {
        'accent': accent,
        'accent_fg': contrasting_ink(accent),
        'accent_dark': accent_dark,
        'accent_dark_fg': contrasting_ink(accent_dark),
        'masthead': masthead,
        'stylesheet': _site_file('stylesheet', '.css'),
        'script': _site_file('script', '.js'),
    }


THEME = _theme()

# --- Images (all optional; see engine/images.py for what they gate) ---
# max_width 0 means "never downscale" - conversion still applies.
IMAGE_MAX_WIDTH = _image_setting('max_width', 1600, allow_zero=True)
IMAGE_JPEG_QUALITY = _image_setting('jpeg_quality', 82)
IMAGE_MIN_BYTES = _image_setting('min_bytes', 200_000)
