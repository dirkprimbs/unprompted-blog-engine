"""Announce newly published posts on Mastodon and Bluesky, once each.

Run at publish time, after the site is already live (so the announcement's link
resolves and Mastodon can render a link-preview card). For every post in
content/ whose frontmatter carries 'announce: pending', this:

  1. Posts to each configured network ('<prefix>: <title>' + summary +
     canonical URL + one hashtag per article tag). The prefix is '#blog' for an
     article and '#podcast' for an episode, both overridable per site under
     'announce:' in site.yaml - a listener following the podcast hashtag should
     not have to filter the writing out of it, and vice versa. The same split
     decides the language the status is tagged with (announce.language /
     announce.podcast_language, defaulting to site.language and
     podcast.language), because the announcement is the post's own title and
     summary and a site can write in one language and record in another.
  2. Bookmarks the post, so it survives any auto-cleanup of old statuses.
  3. Writes the resulting coordinates into the frontmatter - 'mastodon_host' +
     'mastodon_id' and/or 'bluesky_uri' - which the site build turns into the
     comment thread for that article. Replies from both networks are blended
     into one thread (see engine/templates/static/comments.js).

Eligibility is per provider: a post is announced on a given network when it is
marked pending AND has no coordinates for that network yet, and the marker is
removed only once every *enabled* network has them. That makes the whole thing
re-runnable and survives partial failure - if Bluesky is down but Mastodon is
not, the toot goes out, the post stays pending, and the next run posts only the
missing half. Posts predating this feature carry no marker and are never
touched, so enabling a new network does not retro-announce the archive.

Configuration comes from the environment (sourced from publish.local.sh). Each
network is optional and independently skipped when unset:

  MASTODON_SERVER       e.g. mastodon.social   (host of your instance)
  MASTODON_TOKEN        access token with write:statuses + write:bookmarks
  MASTODON_ID           your @handle, used only for logging

  BLUESKY_HANDLE        e.g. you.bsky.social
  BLUESKY_APP_PASSWORD  an app password (bsky.app -> Settings -> App Passwords),
                        NOT your account password
  BLUESKY_PDS           optional; defaults to bsky.social

With nothing configured, announcing is skipped with a warning - the build and
deploy still succeed. Exit code is 2 when any frontmatter changed (so publish.sh
knows a rebuild + re-sync is needed), 0 otherwise.
"""

import os
import re
import sys
import json
import time
import datetime
import fcntl
import hashlib
import http.client
import secrets
import tempfile
import uuid
import urllib.error
import urllib.parse
import urllib.request

import yaml

# Imported from urls.py rather than hard-coded so the canonical URL in the
# announcement always matches the site's own links.
# No hardcoded fallback for these. There used to be one, holding a duplicate
# copy of the site URL - which meant a broken import was undetectable while the
# two happened to agree, and would have silently announced a wrong link once they
# did not. An announcement cannot be un-published, so failing here is the safer
# outcome.
from urls import SITE_URL, POSTS_DIR

# Deliberately NOT inside the try/except above: that fallback exists so a broken
# import can't stop an announcement going out with the right URL, but a
# filesystem layout we can't resolve means we'd scan the wrong directory and
# silently announce nothing. Better to fail loudly at import time.
from paths import CONTENT_DIR, PUBLIC_DIR, STATIC_SOURCE_DIRS
# The release gate, shared with the build so a post is announced exactly when
# its page exists. Stdlib-only, so importing it drags nothing else in.
import release

# The two announcement prefixes, so which hashtag opens a post is the site's
# decision rather than this file's, and the two languages they are posted under
# (see config._announce_prefix / config._announce_language).
from config import (ANNOUNCE_PREFIX, ANNOUNCE_PODCAST_PREFIX,
                    ANNOUNCE_LANGUAGE, ANNOUNCE_PODCAST_LANGUAGE, PODCAST)

# Only for is_audio(): deciding whether a post is an episode uses exactly the
# same list of extensions the build does, so the hashtag can never disagree
# with what actually ends up in the podcast feed.
import audio

# Only for card_thumbnail(): Bluesky's link card needs its picture uploaded.
# The module imports Pillow defensively, so this costs nothing without it.
import images

REQUEST_TIMEOUT = 30
MAX_RETRIES = 3

# Seconds to wait between two successive announcements. Neither network's hard
# rate limit needs this - Mastodon allows 300 statuses per 3 hours and Bluesky
# far more - but posting a backlog back-to-back looks like spam rather than like
# a person, and an account with no posting history behind it has no reputation
# to absorb that. The pause only ever applies *between* posts, so the common
# case of one new post per publish is unaffected. Set ANNOUNCE_DELAY_SECONDS=0
# to disable.
ANNOUNCE_DELAY_SECONDS = float(os.environ.get("ANNOUNCE_DELAY_SECONDS", "15"))

# Bluesky's post text is capped at 300 grapheme clusters AND 3000 UTF-8 bytes,
# both enforced server-side. The stdlib cannot count graphemes, so the budget is
# measured in codepoints instead: a codepoint count is never lower than a
# grapheme count (combining marks and emoji ZWJ sequences only ever collapse
# several codepoints into one grapheme), so staying under this is always safe.
BLUESKY_MAX_CHARS = 300
BLUESKY_MAX_BYTES = 3000

# A link card's thumbnail is an uploaded blob, and the lexicon caps it at
# 1,000,000 bytes. Kept a little under so a borderline file is resized here
# rather than rejected there.
BLUESKY_THUMB_MAX_BYTES = 950_000

# Mastodon's default status limit. This used to be treated as "generous enough
# not to need trimming", which held right up until a post with 17 tags produced
# a 549-character announcement and the instance answered 422. The hashtag list
# scales with the article's tags, so the ceiling is reachable by ordinary posts.
# Instances may configure a different limit (some allow far more); 500 is the
# default and the safe assumption, and ANNOUNCE_MASTODON_MAX_CHARS overrides it
# for an instance that is known to differ.
MASTODON_MAX_CHARS = int(os.environ.get("ANNOUNCE_MASTODON_MAX_CHARS", "500"))

# Mastodon substitutes a fixed weight for every URL when it measures a status,
# so a long canonical link costs no more than a short one. Counting the raw
# string instead would under-estimate the room available and trim posts that fit.
MASTODON_URL_WEIGHT = 23


def _request(url, data=None, headers=None, retry_until=None):
    """Send a request and return the parsed JSON response.

    Transient failures are retried with backoff. Raises on final failure so the
    caller can leave the post pending and move on to the next one."""
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        if retry_until is not None and time.time() >= retry_until:
            raise RuntimeError("Mastodon attempt is too old to retry safely. "
                               "See engine/docs/announcement-recovery.md.")
        try:
            req = urllib.request.Request(url, data=data, headers=headers or {})
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                body = resp.read().decode("utf-8")
                # createBookmark and friends answer 200 with an empty body.
                return json.loads(body) if body.strip() else {}
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                http.client.HTTPException) as e:
            if isinstance(e, urllib.error.HTTPError) and not (
                    e.code in (408, 429) or 500 <= e.code < 600):
                raise
            last_error = e
            if attempt < MAX_RETRIES:
                backoff = 2 ** attempt
                print(f"   ⚠️  Request failed (attempt "
                      f"{attempt}/{MAX_RETRIES}): {e} - retrying in {backoff}s...")
                time.sleep(backoff)
    raise last_error


def _atomic_write(path, text):
    """Checkpoint before sending, without risking a truncated article."""
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.announce-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            os.fchmod(out.fileno(), os.stat(path).st_mode & 0o777)
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
        directory = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class _Attempt:
    """One provider's durable request and response inside the post frontmatter."""

    def __init__(self, state, save):
        if not isinstance(state, dict):
            raise ValueError("Invalid announcement_state; refusing to reset an attempt")
        self.state, self.save = state, save

    def prepare(self, identity, payload, key):
        if not self.state:
            self.state.update(identity=identity, payload=payload, key=key,
                              started=time.time())
            self.save()
        if self.state.get('identity') != identity:
            raise ValueError("Announcement account changed during a pending attempt. "
                             "See engine/docs/announcement-recovery.md.")
        if not all(k in self.state for k in ('payload', 'key', 'started')):
            raise ValueError("Incomplete announcement_state; refusing to reset an attempt")
        return self.state

    def complete(self, response):
        self.state['response'] = response
        self.save()


def _record_key():
    # app.bsky.feed.post requires a TID, not a UUID. Its 53-bit microsecond
    # timestamp and 10-bit random clock ID use AT Protocol's sortable base32.
    number = ((time.time_ns() // 1000) << 10) | secrets.randbits(10)
    alphabet = '234567abcdefghijklmnopqrstuvwxyz'
    return ''.join(alphabet[(number >> shift) & 31]
                   for shift in range(60, -1, -5))


def parse_frontmatter(text):
    """Split into (frontmatter_str, body). Returns (None, text) when absent.
    Mirrors ingest.parse_frontmatter so both tools treat posts identically."""
    match = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)', text, re.DOTALL)
    if match:
        return match.group(1), match.group(2)
    return None, text


def _fm_value(fm, key):
    """Read a scalar frontmatter value (handles optional surrounding quotes)."""
    m = re.search(rf'^{key}:\s*(.+?)\s*$', fm, re.MULTILINE)
    if not m:
        return None
    return m.group(1).strip().strip('"').strip("'")


def _fm_tags(fm):
    """Parse the 'tags:' line, which ingest.py writes as a JSON array."""
    m = re.search(r'^tags:\s*(.+?)\s*$', fm, re.MULTILINE)
    if not m:
        return []
    try:
        val = json.loads(m.group(1))
        return val if isinstance(val, list) else [val]
    except Exception:
        return []


def _standalone_link(line):
    """The link target of a line that is *nothing but* a link, else None.

    A deliberate copy of build_blog._standalone_link rather than an import:
    announce.py runs against the markdown on disk and must not drag the whole
    build (and its config validation) in behind a hashtag. The rule it encodes
    is six lines long and has not changed since audio embedding was added; if
    it ever does, these two must be changed together."""
    stripped = line.strip()
    md_link = re.fullmatch(r'\[[^\]]*\]\(\s*(\S+?)\s*\)', stripped)
    if md_link:
        return md_link.group(1)
    if re.fullmatch(r'https?://\S+', stripped):
        return stripped
    return None


def is_episode(fm, body):
    """True when this post is a podcast episode.

    Mirrors build_blog.embed_audio's rule - a standalone audio link on its own
    line makes a post an episode, the first one wins - because that is what
    decides whether the post gets an <enclosure> in the podcast feed. Announcing
    by a different rule would eventually tag something '#podcast' that no
    podcast app can subscribe to.

    'podcast: false' opts an episode out of the show while keeping its player,
    so such a post is announced as an article: the hashtag follows the feed, not
    the audio file.

    Not derived from 'episode_number': that key is optional and author-written
    (nothing in ingest.py or fetch_podlove.py sets it), so an episode without
    one would silently announce as an article."""
    if str(_fm_value(fm, "podcast") or "").strip().lower() == "false":
        return False
    for line in body.split("\n"):
        src = _standalone_link(line)
        if src and audio.is_audio(src):
            return True
    return False


def _served_file(src):
    """The file on disk behind a root-relative URL of this site, or None.

    'assets/...' is a hosted image and lives in content/assets/. Anything else
    at the root comes from a static source directory - the site's own uploads
    win over the theme, as they do in publish.sh's copy order - with public/ as
    the last resort for something only the build produced."""
    src = str(src or "").strip().lstrip("/")
    if not src or re.match(r"[a-z][a-z0-9+.-]*:", src, re.IGNORECASE):
        return None
    roots = ((CONTENT_DIR,) if src.startswith("assets/")
             else (*reversed(STATIC_SOURCE_DIRS), PUBLIC_DIR))
    for root in roots:
        path = os.path.join(root, src)
        if os.path.isfile(path):
            return path
    return None


def card_image_path(fm, body, episode=False):
    """The local file behind a post's social card, or None.

    The same order build_blog._card_image() uses for og:image - the first
    hosted image in the body (Markdown or raw HTML), then the frontmatter
    'feed_image' and 'image' (unless 'visual: withheld'), then for an episode
    the show's cover - so the card Bluesky is
    handed shows the picture every crawling network finds for itself. Remote
    images are skipped: the build never hosts them, so there is no file to
    upload.

    The cover fallback is episodes-only for the reason given there: a written
    post without a picture has nothing of its own to show, while an episode
    always has at least the artwork of its show."""
    candidates = re.findall(r'!\[.*?\]\(\s*(assets/[^)\s"]+)', body)
    candidates += re.findall(r'src="(assets/[^"]+)"', body)
    if str(_fm_value(fm, "visual") or "").strip().lower() != "withheld":
        candidates.append(_fm_value(fm, "feed_image"))
        candidates.append(_fm_value(fm, "image"))
    if episode and PODCAST:
        candidates.append(PODCAST.get("cover"))
    for src in candidates:
        path = _served_file(src)
        if path:
            return path
    return None


def hashtagify(tag):
    """Turn an article tag into a valid hashtag.

    Hashtags can't contain spaces or punctuation on either network, so
    'AI Ethics' becomes '#AIEthics' - the words are joined in CamelCase, which
    also keeps them readable and screen-reader friendly. Returns '' for tags
    that reduce to nothing (so they can be filtered out)."""
    words = re.findall(r'[A-Za-z0-9]+', tag)
    if not words:
        return ""
    # Preserve an already-capitalised word (AI, API); otherwise title-case it.
    cased = [w if w[:1].isupper() else w.capitalize() for w in words]
    return "#" + "".join(cased)


def build_announcement(title, summary, url, tags, limit=None,
                       prefix=ANNOUNCE_PREFIX):
    """Compose the announcement text: the prefix hashtag, title, summary, the
    canonical link, then one hashtag per tag.

    `prefix` is ANNOUNCE_PREFIX for an article and ANNOUNCE_PODCAST_PREFIX for
    an episode; the caller decides which (see is_episode). It is counted against
    `limit` like any other text, so a longer prefix costs hashtags at the margin
    rather than overflowing the post.

    Both networks pass a `limit` - Bluesky's 300 and Mastodon's 500 are both
    reachable, the latter by nothing more exotic than an article carrying a lot
    of tags. The text is trimmed to fit in priority order: hashtags go first,
    then the summary is truncated, and only if the title alone still overflows
    is it cut. The title and the URL are what the announcement is *for*, so they
    are the last things sacrificed. Callers measure the limit the way their
    network does (see MASTODON_URL_WEIGHT); here it is a plain character count."""
    hashtags = " ".join(h for h in (hashtagify(t) for t in tags) if h)

    def assemble(summary_text, tag_text):
        parts = [f"{prefix}: {title}"]
        if summary_text:
            parts.append(summary_text)
        parts.append(url)
        if tag_text:
            parts.append(tag_text)
        return "\n\n".join(parts)

    text = assemble(summary, hashtags)
    if limit is None or len(text) <= limit:
        return text

    text = assemble(summary, "")
    if len(text) <= limit:
        return text

    # Trim the summary to whatever room is left, on a word boundary.
    overflow = len(text) - limit + 1      # +1 for the ellipsis
    if summary and overflow < len(summary):
        trimmed = summary[:len(summary) - overflow].rstrip()
        trimmed = trimmed.rsplit(" ", 1)[0] if " " in trimmed else trimmed
        text = assemble(trimmed + "…", "")
        if len(text) <= limit:
            return text

    # No summary left to give: the title itself is too long.
    text = assemble("", "")
    if len(text) > limit:
        room = limit - len(assemble("", "")) + len(title) - 1
        text = assemble("", "").replace(title, title[:max(room, 0)].rstrip() + "…")
    return text


# --- Mastodon ---------------------------------------------------------------

def _mastodon_server():
    """Return the Mastodon instance host without scheme or trailing slash."""
    raw = (os.environ.get("MASTODON_SERVER") or "").strip()
    raw = re.sub(r"^https?://", "", raw).rstrip("/")
    return raw


def _mastodon_enabled():
    return bool(os.environ.get("MASTODON_TOKEN")) and bool(_mastodon_server())


def _mastodon_post(path, fields, key=None, retry_until=None):
    """POST form-encoded fields to the Mastodon API and return parsed JSON."""
    return _request(
        f"https://{_mastodon_server()}{path}",
        data=urllib.parse.urlencode(fields).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {os.environ['MASTODON_TOKEN']}",
            "Content-Type": "application/x-www-form-urlencoded",
            **({"Idempotency-Key": key} if key else {}),
        },
        retry_until=retry_until,
    )


def _mastodon_language(tag):
    """A BCP 47 tag reduced to what Mastodon will accept for a status.

    Mastodon validates the status language against a list of ISO 639 codes and
    answers 422 for anything not on it, so a perfectly good tag like 'de-DE'
    would fail the whole post rather than the field. The primary subtag is
    always on the list and always means the same language, so drop the region.
    An empty or unusable value returns '' and the field is left off entirely -
    Mastodon then guesses, which is what it did before this existed."""
    primary = re.split(r'[-_]', str(tag or '').strip())[0].lower()
    return primary if re.fullmatch(r'[a-z]{2,3}', primary) else ""


def announce_mastodon(title, summary, url, tags, prefix=ANNOUNCE_PREFIX,
                      language=ANNOUNCE_LANGUAGE, *, attempt, image=None):
    """Toot the post and return its frontmatter coordinates.

    `image` is unused: Mastodon builds its preview card by crawling the page,
    og:image included."""
    host = _mastodon_server()
    # Mastodon counts every link as a flat MASTODON_URL_WEIGHT characters however
    # long it really is, so the raw string may exceed the limit by exactly what
    # the link over-measures. Handing build_announcement the plain limit would
    # trim posts that were never actually too long - and since trimming drops the
    # whole hashtag block first, that costs every hashtag for nothing.
    allowance = MASTODON_MAX_CHARS + max(0, len(url) - MASTODON_URL_WEIGHT)
    fields = {
        "status": build_announcement(title, summary, url, tags,
                                     limit=allowance, prefix=prefix),
        "visibility": "public",
    }
    # The announcement quotes the post's own title and summary, so it is in the
    # site's language, not the engine's. Omitted rather than guessed when the
    # configured tag is unusable (see _mastodon_language).
    lang = _mastodon_language(language)
    if lang:
        fields["language"] = lang
    # Bind retries to this host and credential, without storing a secret.
    # A rotated token needs manual reconciliation rather than risking posting
    # to a different account with the same key.
    identity = host + ':' + hashlib.sha256(
        os.environ['MASTODON_TOKEN'].encode()).hexdigest()
    state = attempt.prepare(identity, fields, uuid.uuid4().hex)
    status = state.get('response')
    if status is None:
        if time.time() < state['started']:
            raise RuntimeError("Clock moved backwards; cannot safely retry Mastodon")
        # Mastodon retains keys for up to an hour. Leave a ten-minute margin;
        # after that, an uncertain attempt needs manual reconciliation.
        status = _mastodon_post('/api/v1/statuses', state['payload'],
                                key=state['key'], retry_until=state['started'] + 3000)
        attempt.complete(status)
    status_id = str(status["id"])
    # Bookmark so the toot survives any future cleanup of old statuses.
    try:
        _mastodon_post(f"/api/v1/statuses/{status_id}/bookmark", {})
    except Exception as e:
        print(f"   ⚠️  Posted, but bookmarking failed ({e}). Continuing.")
    handle = (os.environ.get("MASTODON_ID") or "").strip()
    link = status.get("url") or f"https://{host}/@{handle}/{status_id}"
    return {"mastodon_host": host, "mastodon_id": f'"{status_id}"'}, link


# --- Bluesky ----------------------------------------------------------------

def _bluesky_pds():
    """The host that holds the account. For accounts on Bluesky's own
    infrastructure this is bsky.social, which routes to the real PDS. Note this
    is NOT public.api.bsky.app - that host serves unauthenticated reads only and
    ignores credentials entirely."""
    raw = (os.environ.get("BLUESKY_PDS") or "bsky.social").strip()
    return re.sub(r"^https?://", "", raw).rstrip("/")


def _bluesky_enabled():
    return bool(os.environ.get("BLUESKY_HANDLE")) and \
        bool(os.environ.get("BLUESKY_APP_PASSWORD"))


_BLUESKY_SESSION = None


def _bluesky_session():
    """Log in once per run and reuse the token.

    createSession is rate-limited to 30 per five minutes per account, and this
    script announces a whole batch in one go, so re-authenticating per post
    would be both wasteful and a real ceiling on a large backfill. The access
    token is short-lived, but a single publish run finishes well inside its
    lifetime, so there is no refresh path to maintain."""
    global _BLUESKY_SESSION
    if _BLUESKY_SESSION is None:
        _BLUESKY_SESSION = _bluesky_call("com.atproto.server.createSession", {
            "identifier": os.environ["BLUESKY_HANDLE"].strip(),
            "password": os.environ["BLUESKY_APP_PASSWORD"].strip(),
        })
    return _BLUESKY_SESSION


def _bluesky_call(nsid, payload, token=None):
    """POST a JSON body to an XRPC endpoint on the account's PDS."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return _request(
        f"https://{_bluesky_pds()}/xrpc/{nsid}",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )


def build_facets(text, url):
    """Rich-text facets for the link and every hashtag in `text`.

    Bluesky auto-links nothing: a bare URL renders as inert text and a '#tag' is
    just characters unless the post carries a facet saying otherwise. So both
    have to be described explicitly here.

    Facet offsets are UTF-8 BYTE offsets, not character offsets - the lexicon is
    explicit about it. Every offset below is therefore derived by encoding the
    text *up to* the match and taking its length, which stays correct when the
    title or summary contains an em-dash, a curly quote, or an emoji. Computing
    them with str.index() would be right only for pure ASCII."""
    def byte_offset(char_index):
        return len(text[:char_index].encode("utf-8"))

    facets = []
    at = text.find(url)
    if at != -1:
        start = byte_offset(at)
        facets.append({
            "index": {"byteStart": start,
                      "byteEnd": start + len(url.encode("utf-8"))},
            "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}],
        })
    for match in re.finditer(r'#([A-Za-z0-9]+)', text):
        start = byte_offset(match.start())
        facets.append({
            # The byte range covers the '#' but the tag value must not include
            # it - getting that backwards is the usual reason a hashtag posts
            # as dead text.
            "index": {"byteStart": start,
                      "byteEnd": start + len(match.group(0).encode("utf-8"))},
            "features": [{"$type": "app.bsky.richtext.facet#tag",
                          "tag": match.group(1)}],
        })
    facets.sort(key=lambda f: f["index"]["byteStart"])
    return facets


def _bluesky_thumb(image, session):
    """Upload `image` as a card thumbnail and return its blob, or None.

    Best-effort from end to end: no image, one that cannot be brought under the
    size cap, or a failed upload all mean a card without a picture - never a
    lost announcement."""
    if not image:
        return None
    thumb = images.card_thumbnail(image, BLUESKY_THUMB_MAX_BYTES)
    if thumb is None:
        print(f"   ⚠️  No Bluesky thumbnail: {os.path.basename(image)} is over "
              f"{BLUESKY_THUMB_MAX_BYTES // 1000} KB and could not be resized"
              f"{'' if images.AVAILABLE else ' (Pillow is not installed)'}.")
        return None
    data, mime = thumb
    try:
        return _request(
            f"https://{_bluesky_pds()}/xrpc/com.atproto.repo.uploadBlob",
            data=data,
            headers={"Content-Type": mime,
                     "Authorization": f"Bearer {session['accessJwt']}"},
        )["blob"]
    except Exception as e:
        print(f"   ⚠️  Thumbnail upload failed ({e}). Posting without it.")
        return None


def announce_bluesky(title, summary, url, tags, prefix=ANNOUNCE_PREFIX,
                     language=ANNOUNCE_LANGUAGE, *, attempt, image=None):
    """Post to Bluesky and return its frontmatter coordinates."""
    session = _bluesky_session()
    # Uploaded before the record is prepared, because the record names the blob.
    # Also on a retry of an attempt that never got its answer: the PDS discards
    # blobs no record refers to, and the same bytes upload to the same CID, so
    # this puts back exactly the blob the checkpointed record expects. Only an
    # attempt that already has its response has nothing left to send.
    thumb = (_bluesky_thumb(image, session)
             if attempt.state.get('response') is None else None)
    text = build_announcement(title, summary, url, tags,
                              limit=BLUESKY_MAX_CHARS, prefix=prefix)
    if len(text.encode("utf-8")) > BLUESKY_MAX_BYTES:
        # Only reachable with text that averages ten bytes per character, which
        # prose does not. Refuse rather than let the server reject it.
        raise ValueError("announcement exceeds Bluesky's 3000-byte limit")

    record = {
        "$type": "app.bsky.feed.post",
        "text": text,
        "createdAt": datetime.datetime.now(datetime.timezone.utc)
                             .isoformat().replace("+00:00", "Z"),
        # Same reasoning as the Mastodon status language: the text is the
        # post's own words. Unlike Mastodon, Bluesky takes a full BCP 47 tag,
        # so a regional variant is kept as written; an empty setting leaves the
        # field out and the app falls back to guessing.
        **({"langs": [str(language).strip()]} if str(language).strip() else {}),
        "facets": build_facets(text, url),
        # Bluesky does no link crawling, so a post with a URL in it shows no
        # preview unless the card is supplied. Title only, deliberately: the
        # summary is already the body of the post above it, and repeating it in
        # the card made every announcement read twice. An empty 'description'
        # renders the card as a compact title + domain chip, which is the point
        # of keeping it at all - a real tap target instead of bare blue text.
        # 'thumb' is there when the post has a picture of its own (see
        # card_image_path) and absent otherwise - the same rule og:image
        # follows, so a post without one keeps the compact chip.
        "embed": {
            "$type": "app.bsky.embed.external",
            "external": {
                "uri": url,
                "title": title[:300],
                "description": "",
                **({"thumb": thumb} if thumb else {}),
            },
        },
    }
    state = attempt.prepare(session['did'], record, _record_key())
    params = {'repo': session['did'], 'collection': 'app.bsky.feed.post',
              'rkey': state['key']}

    def recover():
        try:
            existing = _request(
                f'https://{_bluesky_pds()}/xrpc/com.atproto.repo.getRecord?'
                + urllib.parse.urlencode(params),
                headers={'Authorization': f"Bearer {session['accessJwt']}"})
        except urllib.error.HTTPError as exc:
            # A missing record is an XRPC 400, not necessarily an HTTP 404.
            # No other read failure is evidence that it is safe to create.
            if exc.code in (400, 404) and json.loads(exc.read()).get('error') == 'RecordNotFound':
                return None
            raise
        if existing.get('value') != state['payload']:
            raise ValueError('Bluesky record key belongs to different content; refusing to overwrite')
        return existing

    created = state.get('response')
    if created is None:
        created = recover()
        if created is None:
            try:
                created = _bluesky_call('com.atproto.repo.createRecord', {
                    **params, 'record': state['payload'],
                }, token=session['accessJwt'])
            except (urllib.error.URLError, TimeoutError, ConnectionError,
                    http.client.HTTPException):
                # A lost response followed by a retry may answer "already
                # exists". Read our exact key back instead of minting another.
                created = recover()
                if created is None:
                    raise
        attempt.complete(created)

    uri = created["uri"]
    # Bookmark so the post survives any future cleanup, mirroring the Mastodon
    # side. Best-effort on purpose: bookmarks live outside the repo and it is
    # not documented whether an app password may write them, so a refusal here
    # must not cost us an announcement that already succeeded.
    try:
        _bluesky_call("app.bsky.bookmark.createBookmark", {
            "uri": uri, "cid": created["cid"],
        }, token=session["accessJwt"])
    except Exception as e:
        print(f"   ⚠️  Posted, but bookmarking failed ({e}). Continuing.")

    parts = uri.split("/")
    link = (f"https://bsky.app/profile/{parts[2]}/post/{parts[4]}"
            if len(parts) == 5 else uri)
    return {"bluesky_uri": f'"{uri}"'}, link


# --- The provider registry --------------------------------------------------
# Shaped like engine/llm.py's provider split: each entry says what it needs, how
# to tell whether it is configured, and how to announce - so announce_all()
# below never mentions a specific network.
PROVIDERS = (
    {
        "name": "Mastodon",
        "keys": ("mastodon_host", "mastodon_id"),
        "enabled": _mastodon_enabled,
        "announce": announce_mastodon,
    },
    {
        "name": "Bluesky",
        "keys": ("bluesky_uri",),
        "enabled": _bluesky_enabled,
        "announce": announce_bluesky,
    },
)

_PENDING_RE = re.compile(r'^announce:\s*pending\s*$', re.MULTILINE)


def _has_coordinates(fm, provider):
    """True when this post already carries every key the provider writes."""
    return all(_fm_value(fm, key) for key in provider["keys"])


def _merge_frontmatter(fm, new_lines, keep_pending):
    """Write coordinate lines in, and settle the 'announce: pending' marker.

    New lines take the marker's place, which keeps them where the author expects
    and avoids growing the frontmatter in a different spot each run. The marker
    survives when some enabled network still has nothing, so the next run
    retries only what is missing."""
    out = []
    replaced = False
    for line in fm.split("\n"):
        if _PENDING_RE.match(line):
            out.extend(new_lines)
            if keep_pending:
                out.append("announce: pending")
            replaced = True
            continue
        out.append(line)
    if not replaced:
        out.extend(new_lines)
    return "\n".join(out)


def announce_all():
    """Serialize publishers so they cannot reserve separate keys for one post."""
    if not os.path.isdir(CONTENT_DIR):
        return 0
    directory = os.open(CONTENT_DIR, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        return _announce_all()
    finally:
        os.close(directory)


def _announce_all():
    """Announce every pending post on every configured network, then rewrite
    its frontmatter. Returns the number of posts whose frontmatter changed."""
    enabled = [p for p in PROVIDERS if p["enabled"]()]
    if not enabled:
        print("   ⚠️  No social credentials set - skipping announcements. "
              "(Posts stay 'announce: pending' and will post next time.)")
        return 0
    if not os.path.isdir(CONTENT_DIR):
        return 0

    print(f"   Announcing on: {', '.join(p['name'] for p in enabled)}")
    # Read from this module's CONTENT_DIR rather than paths.py's constant, so
    # the ledger and the posts it describes always come from the same folder.
    built_live = release.built_live_slugs(os.path.join(
        CONTENT_DIR, os.path.basename(release.RELEASE_STATE_PATH)))
    changed = 0
    # Whether any network write has happened yet in this run; gates the pause so
    # the first announcement goes out immediately.
    posted_any = False

    for filename in sorted(os.listdir(CONTENT_DIR)):
        if not filename.endswith(".md") or filename in ("index.md", "changelog.md"):
            continue
        path = os.path.join(CONTENT_DIR, filename)
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        fm, body = parse_frontmatter(text)
        if fm is None:
            continue
        # Only posts explicitly marked pending are eligible.
        if not _PENDING_RE.search(fm):
            continue

        metadata = yaml.safe_load(fm)
        # A scheduled post is announced when it goes live, not when it is
        # written: until then its page does not exist, so the link would 404
        # and the toot would announce something nobody can read. It stays
        # pending, and the release run that publishes it announces it. An
        # unreadable release time is skipped rather than guessed - the build
        # refuses it too, so it cannot be live either.
        try:
            if not release.is_released(metadata, where=f"{filename}: published"):
                print(f"   ⏳ '{filename}' is scheduled - announcing on release.")
                continue
        except release.ReleaseError as exc:
            print(f"   ⚠️  Not announcing - {exc}")
            continue
        states = metadata.get('announcement_state', {})
        if not isinstance(states, dict):
            raise ValueError(f'Invalid announcement_state in {path}')
        if 'announcement_state' in metadata:
            lines = re.findall(r'^announcement_state: (.+)$', fm, re.MULTILINE)
            if len(lines) != 1 or json.loads(lines[0]) != states:
                raise ValueError(f'Keep announcement_state as one JSON line in {path}')

        def checkpoint():
            nonlocal fm
            # This engine-owned value is a single JSON line (also valid YAML),
            # keeping the author's other frontmatter and prose byte-for-byte.
            line = 'announcement_state: ' + json.dumps(states, ensure_ascii=False)
            if re.search(r'^announcement_state:', fm, re.MULTILINE):
                fm = re.sub(r'^announcement_state:.*$', lambda _: line, fm,
                            flags=re.MULTILINE)
            else:
                fm += '\n' + line
            _atomic_write(path, f'---\n{fm}\n---\n{body}')

        title = _fm_value(fm, "title") or "New post"
        summary = _fm_value(fm, "summary") or ""
        tags = _fm_tags(fm)
        # Which hashtag opens the announcement, and which language it is
        # posted under. Both decided once per post rather than per network, so
        # the two never disagree about what a post is - and both follow the
        # same is_episode() call, so a show recorded in another language than
        # the site is written in cannot be tagged '#podcast' in one place and
        # announced as English in another.
        episode = is_episode(fm, body)
        prefix = ANNOUNCE_PODCAST_PREFIX if episode else ANNOUNCE_PREFIX
        language = ANNOUNCE_PODCAST_LANGUAGE if episode else ANNOUNCE_LANGUAGE
        # Prefer the explicit slug (URL) so the announced link matches the site;
        # older posts without one fall back to the filename, as before.
        slug = _fm_value(fm, "slug") or filename[:-3]
        if not slug.endswith(".html"):
            slug += ".html"
        url = f"{SITE_URL}/{POSTS_DIR}/{slug}"
        # The clock alone is not enough: deploy uploads what the last build
        # wrote, and a post whose release time passed between that build and
        # this run has no page online yet. Announce only what was built live.
        # (No recorded build - a site that has not built since upgrading -
        # falls back to the time check above, as before.)
        if built_live is not None and slug not in built_live:
            print(f"   ⏳ '{filename}' is not in the last build yet - "
                  f"announcing after the next one.")
            continue
        image = card_image_path(fm, body, episode)

        todo = [p for p in enabled if not _has_coordinates(fm, p)]
        new_lines = []
        failed = False
        for provider in todo:
            # Pause between posts, never before the first one (see
            # ANNOUNCE_DELAY_SECONDS). Counted per network write rather than per
            # post, because that is what the receiving side actually sees.
            if posted_any and ANNOUNCE_DELAY_SECONDS > 0:
                print(f"   ⏳ Waiting {ANNOUNCE_DELAY_SECONDS:g}s before the "
                      f"next announcement...")
                time.sleep(ANNOUNCE_DELAY_SECONDS)
            print(f"📣 Announcing '{title}' on {provider['name']}...")
            posted_any = True
            try:
                attempt = _Attempt(states.setdefault(provider['name'], {}), checkpoint)
                coordinates, link = provider["announce"](title, summary, url,
                                                        tags, prefix, language,
                                                        attempt=attempt,
                                                        image=image)
            except Exception as e:
                print(f"   ⚠️  Failed to announce '{filename}' on "
                      f"{provider['name']} ({e}). Left pending; will retry "
                      f"next publish.")
                failed = True
                continue
            new_lines += [f"{key}: {value}" for key, value in coordinates.items()]
            print(f"   ✅ Posted and bookmarked: {link}")

        # Nothing accomplished and nothing to tidy - leave the file untouched so
        # the marker survives for the next run.
        if not new_lines and failed:
            continue

        new_fm = _merge_frontmatter(fm, new_lines, keep_pending=failed)
        if not failed:
            new_fm = re.sub(r'^announcement_state:.*\n?', '', new_fm,
                            flags=re.MULTILINE)
        new_text = f"---\n{new_fm.strip(chr(10))}\n---\n\n{body.lstrip(chr(10))}"
        _atomic_write(path, new_text)
        changed += 1

    if changed:
        print(f"📣 Updated {changed} post(s).")
    else:
        print("   No pending posts to announce.")
    return changed


if __name__ == "__main__":
    count = announce_all()
    # Exit 2 signals publish.sh that frontmatter changed and the site needs a
    # rebuild + re-sync so the new comment threads appear.
    sys.exit(2 if count else 0)
