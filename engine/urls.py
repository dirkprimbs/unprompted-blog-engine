"""URL and output-layout layer. Owns the site's base URL, the sectioned-layout
directory scheme, the root-absolute link builders, the tag/post slug helpers,
and the generated .htaccess. Imported by build_blog.py (to build every link,
feed, and sitemap entry) and announce.py (for the tooted post URL). Change the
layout here and every consumer follows."""

import re
from html import escape
from urllib.parse import quote, urlsplit, urlunsplit
import yaml

# The site's base URL is configuration, not code - it lives in site.yaml (see
# config.py). Re-exported here because this module is the URL layer, so every
# consumer that already imports SITE_URL from urls keeps working unchanged.
from config import SITE_URL

# --- OUTPUT LAYOUT ---
# The compiled site is sectioned into subdirectories: posts, tag pages, and
# per-tag feeds each get their own folder, while index.html, feed.xml and
# sitemap.xml stay at the root. Every internal link is built ROOT-ABSOLUTE (a
# leading '/') through the helpers below, so a page that lives one level deep
# (e.g. /posts/foo.html) still links correctly and a future layout change only
# has to touch these few functions.
POSTS_DIR = "posts"
TAGS_DIR = "tags"
FEEDS_DIR = "feeds"
AUDIO_DIR = "audio"

# Standalone player pages and their oEmbed payloads. Their own directory because
# they are machine surfaces, not reader pages: nothing links to them, they are
# kept out of the sitemap, and an iframe pointed at /posts/ would load a whole
# article - header, comments and all - inside a card two hundred pixels tall.
EMBED_DIR = "embed"

# The podcast feed sits at the root beside feed.xml rather than under FEEDS_DIR,
# which holds per-tag feeds. This one is a site-level feed, and more to the
# point it is the URL people paste into podcast apps and directories submit to -
# so it wants to be short, memorable and never reorganised.
PODCAST_FEED_NAME = "podcast.xml"
PODCAST_PAGE_NAME = "podcast.html"

# Where the written archive lives on a podcast-first site, since '/' is then the
# episode list. Named for what it holds rather than 'blog' or 'index': a reader
# looking for the writing is looking for articles.
ARCHIVE_PAGE_NAME = "articles.html"

# podcast.seasons: one contact sheet per season, under /seasons/<n>.html. A
# season's URL never changes once it exists - the front page shows the newest
# sheet as well, but links to a season always go here, so they keep working
# after the next season starts.
SEASONS_DIR = "seasons"

def post_href(slug):
    """Root-absolute URL path for a post page. `slug` already ends in '.html'."""
    return f"/{POSTS_DIR}/{slug}"

def tag_page_name(tag_slug, page=1):
    """Bare filename for a tag page (page 1) or a pagination page (page > 1)."""
    return f"{tag_slug}.html" if page == 1 else f"{tag_slug}-{page}.html"

def tag_href(tag_slug, page=1):
    """Root-absolute URL path for a tag page / its pagination."""
    return f"/{TAGS_DIR}/{tag_page_name(tag_slug, page)}"

def tag_feed_name(tag_slug):
    """Bare filename for a per-tag RSS feed."""
    return f"{tag_slug}.xml"

def tag_feed_href(tag_slug):
    """Root-absolute URL path for a per-tag RSS feed."""
    return f"/{FEEDS_DIR}/{tag_feed_name(tag_slug)}"

def home_href(page=1):
    """Root-absolute URL path for the homepage / its pagination."""
    return "/index.html" if page == 1 else f"/index-{page}.html"

def audio_href(name):
    """Root-absolute URL path for a hosted episode file.

    `name` is the bare filename, kept exactly as the author named it - see
    process_content_media(). That is what makes an old-host redirect a single
    rewrite rule instead of a table with one line per episode.
    """
    return f"/{AUDIO_DIR}/{name}"

def embed_href(slug):
    """Root-absolute URL path for an episode's standalone player page.
    `slug` is the post's own and already ends in '.html'."""
    return f"/{EMBED_DIR}/{slug}"


def oembed_href(slug):
    """Root-absolute URL path for an episode's oEmbed payload.

    This is the URL an episode page advertises in its
    `<link rel="alternate" type="application/json+oembed">`, and it is a plain
    static file rather than a `?url=`-parameterised endpoint.

    That is allowed: link-tag discovery hands the consumer a complete URL to
    GET. It is also verified rather than assumed - two episodes were published
    with only their own payload advertised, and Mastodon fetched the right one
    for each, so it re-reads the tag per page rather than caching one endpoint
    per host and re-parameterising it. Had it done the latter, every episode
    would have shown the first one's card. That is the symptom to watch for if
    this ever regresses; the fix would be a real endpoint, which needs an Apache
    rewrite to turn the query string back into a filename.
    """
    stem = slug[:-len('.html')] if slug.endswith('.html') else slug
    return f"/{EMBED_DIR}/{stem}.json"


def podcast_feed_href():
    """Root-absolute URL path for the podcast (iTunes) feed."""
    return f"/{PODCAST_FEED_NAME}"

def podcast_href(page=1):
    """Root-absolute URL path for the podcast index / its pagination.

    Note that on a podcast-first site the episode list is the homepage, so its
    pagination is home_href()'s, not this. Callers go through
    build_blog.podcast_is_home() rather than choosing here, because this module
    knows about URL shapes and nothing about configuration.
    """
    if page == 1:
        return f"/{PODCAST_PAGE_NAME}"
    stem = PODCAST_PAGE_NAME[:-len('.html')]
    return f"/{stem}-{page}.html"

def season_href(number):
    """Root-absolute URL path of one season's contact sheet."""
    return f"/{SEASONS_DIR}/{number}.html"


def archive_href(page=1):
    """Root-absolute URL path for the written archive / its pagination.

    Only used when the podcast has taken over '/' - see podcast.homepage. On a
    normal site the archive IS the homepage and home_href() covers it.
    """
    if page == 1:
        return f"/{ARCHIVE_PAGE_NAME}"
    stem = ARCHIVE_PAGE_NAME[:-len('.html')]
    return f"/{stem}-{page}.html"

def slugify_tag(tag):
    """URL/filename-safe slug for a tag. Only affects links and filenames -
    the human-readable tag (e.g. 'hm...') is shown via esc(tag) elsewhere and
    keeps its punctuation. Lowercases, drops characters that aren't letters,
    digits, or spaces (Unicode letters like German umlauts are kept), then
    collapses whitespace/underscores to single hyphens. Falls back to 'tag'
    if a tag is nothing but punctuation, so we never emit an empty filename."""
    s = tag.lower()
    # Strip anything that isn't a Unicode word char (letters/digits/_) or space.
    s = re.sub(r'[^\w\s-]', '', s, flags=re.UNICODE)
    # Collapse runs of spaces/underscores/hyphens into a single hyphen.
    s = re.sub(r'[\s_-]+', '-', s)
    s = s.strip('-')
    return s or 'tag'

def slug_for(filename, frontmatter):
    """A post's public URL (with .html). Prefer the explicit 'slug' frontmatter
    field so the on-disk filename (dated) can differ from the URL (short/clean);
    fall back to the filename for older posts that predate the field."""
    slug = (frontmatter or {}).get('slug')
    if slug:
        slug = str(slug).strip()
        return slug if slug.endswith('.html') else f"{slug}.html"
    return filename.replace('.md', '.html')

def read_slug(filepath, filename):
    """Cheap slug lookup for the link-validity pre-pass: read only the
    frontmatter block (not the whole post) and apply slug_for. Falls back to the
    filename if the file can't be read or has no frontmatter."""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            text = f.read()
        m = re.match(r'^---\s*\n(.*?)\n---\s*\n', text, re.DOTALL)
        fm = yaml.safe_load(m.group(1)) if m else None
        if not isinstance(fm, dict):
            fm = None
        return slug_for(filename, fm)
    except Exception:
        return filename.replace('.md', '.html')

# The llms.txt proposal (https://llmstxt.org): one Markdown map of the site at
# the root, plus a clean Markdown copy of each page beside it. The spec allows
# appending '.md' or replacing the extension; this replaces it, so
# /posts/foo.html has its copy at /posts/foo.md. A 'foo.html.md' would name a
# format the file does not contain.
LLMS_TXT_NAME = "llms.txt"

def llms_txt_href():
    """Root-absolute URL path for the site's llms.txt."""
    return f"/{LLMS_TXT_NAME}"

def markdown_href(page_href):
    """Root-absolute URL path for a page's Markdown copy: '.html' becomes '.md'."""
    stem = page_href[:-len('.html')] if page_href.endswith('.html') else page_href
    return f"{stem}.md"

def markdown_link_url(url):
    """A URL as a Markdown link target may carry it: percent-encoded path.

    A space or a bracket in a tag or slug would otherwise end the link early -
    the Markdown counterpart of the escaping sitemap_loc() does for XML."""
    parts = urlsplit(url)
    path = quote(parts.path, safe="/-._~!$&'*+,;=:@%")
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query,
                       parts.fragment))

def sitemap_loc(url):
    """A URL as a <loc> may carry it: percent-encoded, then XML-escaped.

    Tag slugs keep their umlauts on purpose - see slugify_tag - so a German
    site has URLs like /tags/hören.html. Browsers encode those on the way out
    and the server serves them either way, but the sitemaps protocol requires
    the entry itself to be escaped, and a sitemap that is merely tolerated by
    one crawler is not a sitemap you want to rely on.
    """
    parts = urlsplit(url)
    path = quote(parts.path, safe="/-._~!$&'()*+,;=:@")
    rebuilt = urlunsplit((parts.scheme, parts.netloc, path, parts.query,
                          parts.fragment))
    return escape(rebuilt, quote=False)


# What a URI may carry literally in a path: RFC 3986's unreserved and
# sub-delims, plus ':' '@' and the separator itself. Anything outside this set
# reaches the server percent-encoded.
_URI_SAFE = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    "-._~!$&'()*+,;=:@/"
)


def _uri_pattern(path):
    """A regex matching `path` against %{REQUEST_URI}, in either encoding.

    %{REQUEST_URI} is the URI as the client sent it, so a path containing an
    umlaut arrives percent-encoded - `schla011_elchd%C3%A4mmerung.mp3`, not
    `schla011_elchdämmerung.mp3`. A rule written with the literal character
    therefore never matches, and the failure is silent: the request falls
    through to whatever more general rule follows, which sends it somewhere
    almost right.

    **A space does this too, and it is the likelier case.** `wrap up.mp3`
    arrives as `wrap%20up.mp3`, and a space is ASCII - so testing for non-ASCII
    was not enough, and the one file that needed rescuing was the one the rule
    missed. Every character that is not URI-safe becomes an alternation of both
    forms, whatever its codepoint, so the rule works whichever way the client
    spells it - and old links in the wild spell it both ways.
    """
    out = []
    for char in path:
        if char in _URI_SAFE:
            out.append(re.escape(char))
        else:
            encoded = ''.join(f'%{byte:02X}' for byte in char.encode('utf-8'))
            out.append(f'(?:{re.escape(char)}|{encoded})')
    return ''.join(out)


def htaccess_content(redirects=()):
    """The generated public/.htaccess: legacy-URL redirects plus text
    compression and cache headers. Every block is wrapped in an <IfModule> guard
    so a missing module is a no-op rather than a 500. Needs an Apache host that
    honors .htaccess.

    Redirects: 301 the old flat-root URLs to the sectioned layout so historical
    links (bookmarks, search results, the URLs in already-published Mastodon
    toots, and feed subscriptions) keep working - one file instead of a stub per
    URL. The post rule is existence-checked (RewriteCond -f) so it covers every
    post without enumeration and never touches a real root file like index.html.

    Compression: gzip text responses, which matters most for the lazy-loaded
    full-text search index (see the search-index.json build step).

    Deliberately absent: X-Frame-Options and any frame-ancestors CSP. The
    episode player pages under /embed/ exist to be framed by Mastodon and other
    oEmbed consumers, so a framing header added here would blank every shared
    player without breaking anything a test would notice.

    Caching: three tiers, and the tier depends entirely on whether a file's URL
    changes when its bytes do. Fonts and the theme's CSS/JS are immutable for a
    year because they are versioned - the fonts by fetch_fonts.py, the CSS/JS by
    the ?v= content hash the template stamps on every link to them. Images get a
    long but revalidating month, because re-exporting a photo under the same
    name reuses its URL. HTML, feeds and the search index stay short, because
    they change in place. Block order matters here; see the note inline."""
    # Configured redirects come first: they are the migration ones, they name
    # exact old paths, and a later engine rule must never get to a URL one of
    # these was written to rescue.
    configured = ""
    if redirects:
        lines = ["\n    # --- From site.yaml's redirects: ---\n"]
        # Matched against %{REQUEST_URI}, the URI as the client sent it,
        # rather than against the per-directory path RewriteRule normally sees.
        #
        # That is not belt-and-braces, it is required on any host with
        # MultiViews enabled - which is most shared hosting. With MultiViews,
        # Apache resolves '/feed' to the real file 'feed.xml' before the
        # per-directory rules run, and a rule written as '^feed/' then never
        # matches a request for '/feed/mp3/'. The failure is beautifully
        # confusing: every redirect on the site works except the ones whose
        # prefix happens to collide with a filename, and that collision is
        # exactly what a feed redirect is made of. REQUEST_URI is the original
        # request and negotiation cannot have touched it.
        for source, target in redirects:
            escaped = _uri_pattern('/' + source.lstrip('/'))
            # '/' is a destination, not a directory move: appending the
            # remainder there would turn /podcast.htmlfoo into /foo.
            if target.endswith('/') and target != '/':
                # A directory move: carry the rest of the path across, or
                # /episoden/x.mp3 -> /audio/ would drop the filename and land
                # every old episode URL on an empty directory. The remainder is
                # captured by the condition, so it is %1 here and not $1.
                lines.append(f"    RewriteCond %{{REQUEST_URI}} ^{escaped}(.*)$\n")
                lines.append(f"    RewriteRule ^ {target}%1 [R=301,L]\n")
            else:
                # A single destination: everything under the prefix goes to the
                # one page, which is what /feed/mp3/index.xml -> /podcast.xml
                # needs.
                lines.append(f"    RewriteCond %{{REQUEST_URI}} ^{escaped}\n")
                lines.append(f"    RewriteRule ^ {target} [R=301,L]\n")
        configured = "".join(lines)

    return (
        "# Generated by build_blog.py - do not edit by hand.\n"
        "\n"
        "# --- Legacy URL redirects (flat root -> sectioned layout) ---\n"
        "<IfModule mod_rewrite.c>\n"
        "    RewriteEngine On\n"
        f"{configured}"
        "\n"
        "    # Old per-tag pages: /tag-<slug>.html -> /tags/<slug>.html\n"
        "    RewriteRule ^tag-(.+)\\.html$ /tags/$1.html [R=301,L]\n"
        "\n"
        "    # Old per-tag feeds: /feed-tag-<slug>.xml -> /feeds/<slug>.xml\n"
        "    RewriteRule ^feed-tag-(.+)\\.xml$ /feeds/$1.xml [R=301,L]\n"
        "\n"
        "    # Old flat post URLs: /<slug>.html -> /posts/<slug>.html, but only\n"
        "    # when that post exists, so real root files (index.html, any hand-\n"
        "    # uploaded pages) are never redirected.\n"
        "    RewriteCond %{DOCUMENT_ROOT}/posts/$1.html -f\n"
        "    RewriteRule ^([^/]+)\\.html$ /posts/$1.html [R=301,L]\n"
        "\n"
        "    # WordPress-shaped post URLs: /<slug>/ -> /posts/<slug>.html. The\n"
        "    # shape a migrated site arrives with, and the one search engines\n"
        "    # already have indexed. Existence-checked like the rule above, so a\n"
        "    # single-segment directory that is not a post - /audio/, /tags/,\n"
        "    # /feeds/ - falls straight through untouched.\n"
        "    RewriteCond %{DOCUMENT_ROOT}/posts/$1.html -f\n"
        "    RewriteRule ^([^/]+)/$ /posts/$1.html [R=301,L]\n"
        "</IfModule>\n"
        "\n"
        "# --- Compression ---\n"
        "<IfModule mod_mime.c>\n"
        "    AddType application/json .json\n"
        "    # The Markdown copies of pages (llms.txt), and llms.txt itself.\n"
        "    # UTF-8 for both, or umlauts in a German post reach an agent as\n"
        "    # mojibake under a default Latin-1.\n"
        "    AddType text/markdown .md\n"
        "    AddCharset UTF-8 .md .txt\n"
        "</IfModule>\n"
        "<IfModule mod_deflate.c>\n"
        "    AddOutputFilterByType DEFLATE text/html text/css text/xml \\\n"
        "        application/xml application/rss+xml application/json \\\n"
        "        application/javascript text/javascript image/svg+xml \\\n"
        "        text/markdown text/plain\n"
        "</IfModule>\n"
        "\n"
        "# --- Caching ---\n"
        "<IfModule mod_headers.c>\n"
        "    # Fonts and the theme's CSS/JS never change under a given URL: the\n"
        "    # font files are vendored and versioned by fetch_fonts.py, and every\n"
        "    # link to the CSS/JS carries a ?v= content hash (see _asset_version\n"
        "    # in build_blog.py), so a change ships as a new URL. That is what\n"
        "    # makes 'immutable' honest here rather than a way to strand readers\n"
        "    # on last month's stylesheet.\n"
        '    <FilesMatch "\\.(woff2|ttf|otf)$">\n'
        '        Header set Cache-Control "public, max-age=31536000, immutable"\n'
        "    </FilesMatch>\n"
        '    <FilesMatch "^(style|fonts)\\.css$">\n'
        '        Header set Cache-Control "public, max-age=31536000, immutable"\n'
        "    </FilesMatch>\n"
        '    <FilesMatch "^(comments|podcast|dompurify\\.min)\\.js$">\n'
        '        Header set Cache-Control "public, max-age=31536000, immutable"\n'
        "    </FilesMatch>\n"
        "\n"
        "    # The vendored Podlove subscribe button. Not content-addressed, but\n"
        "    # it only changes when fetch_podlove.py is re-run, which is roughly\n"
        "    # never - and it is 190KB of JavaScript, so leaving it to the\n"
        "    # browser default would cost a fresh download on every podcast page.\n"
        "    # Matched by filename because .htaccess cannot scope by directory;\n"
        "    # if you ever add your own app.js to public_static/, rename it.\n"
        '    <FilesMatch "^app\\.(js|css)$">\n'
        '        Header set Cache-Control "public, max-age=2592000"\n'
        "    </FilesMatch>\n"
        "\n"
        "    # Episode audio. A month rather than immutable: an enclosure URL is\n"
        "    # forever, but the bytes behind it are not quite - a re-cut episode\n"
        "    # is re-uploaded under the same name so the feed stays valid. Not in\n"
        "    # the DEFLATE list above either; compressed audio does not compress.\n"
        '    <FilesMatch "\\.(mp3|m4a|mp4|ogg|opus|wav|aac)$">\n'
        '        Header set Cache-Control "public, max-age=2592000"\n'
        "    </FilesMatch>\n"
        "\n"
        "    # Images and icons are not content-addressed - re-exporting a photo\n"
        "    # under the same name reuses its URL - so they get a long cache but\n"
        "    # not an immutable one. Thirty days, then revalidate.\n"
        '    <FilesMatch "\\.(jpg|jpeg|png|gif|webp|avif|svg|ico)$">\n'
        '        Header set Cache-Control "public, max-age=2592000"\n'
        "    </FilesMatch>\n"
        "\n"
        "    # HTML itself must not be cached hard: a post's page changes when a\n"
        "    # comment thread or a backlink does, under the same URL. The same\n"
        "    # goes for the Markdown copies and llms.txt, which follow it.\n"
        '    <FilesMatch "\\.(html|xml|json|md|txt)$">\n'
        '        Header set Cache-Control "max-age=600, must-revalidate"\n'
        "    </FilesMatch>\n"
        "\n"
        "    # Deliberately last. Apache applies matching FilesMatch blocks in\n"
        "    # order and a later 'Header set' replaces an earlier one, so this\n"
        "    # has to follow the .json rule above or search-index.json would be\n"
        "    # caught by it and silently get the shorter HTML lifetime.\n"
        "    #\n"
        "    # An hour, then revalidate: long enough that searching twice does\n"
        "    # not re-download the index, short enough that a new post becomes\n"
        "    # findable the same day. search.js keeps the same lifetime despite\n"
        "    # carrying a ?v= - it is fetched together with the index it drives,\n"
        "    # and matching their lifetimes keeps the pair consistent.\n"
        '    <FilesMatch "^(search-index\\.json|search\\.js)$">\n'
        '        Header set Cache-Control "max-age=3600, must-revalidate"\n'
        "    </FilesMatch>\n"
        "</IfModule>\n"
    )
