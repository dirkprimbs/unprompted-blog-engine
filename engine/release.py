"""When a post goes live: the release gate, shared by the build, announce.py,
ingest.py and the publish.sh release mode.

THE RULE. A post is withheld when, and only when, its frontmatter carries a
`published:` timestamp that lies after the moment of the build. Everything else
is live - and that is what keeps every site that predates scheduling building
byte-for-byte as before:

  - no `published:` at all (the common case: day-precision `date:` only) - live.
    `date:` is NEVER a gate. Ingest writes today's *local* date and the feed reads
    a bare date as midnight UTC, so gating on it would hide a post ingested just
    after local midnight for an hour, on a site that never asked for scheduling.
  - `published:` in the past (every imported Podlove archive) - live.
  - `published:` that cannot be read - a hard error (ReleaseError). The feed
    used to fall back to "now" for such a value; for a gate that fallback would
    mean a typo in a release time publishes the post early, which is the one
    failure scheduling exists to prevent.

TIMEZONES. A timestamp with an offset ("2026-12-04 07:00:00+01:00") means what
it says. One without ("2023-03-16 18:27:15", which is what every migrated archive
carries) is read as UTC - the reading the RSS builder has always used, so feed
dates for existing posts do not move. Ingest's --release writes the offset
explicitly, so a scheduled post means local time without anyone doing sums.

THE LEDGERS. A normal build writes RELEASE_STATE_PATH (which posts are live,
which are waiting, and when the next one is due); a successful deploy copies its
live list to DEPLOYED_STATE_PATH. `./publish.sh --release` uploads only when the
two differ, so a timer that fires every week does nothing in a week with
nothing due. Run this file directly for that comparison and for a status list:

    python3 engine/release.py status         # what is scheduled, and when
    python3 engine/release.py changed        # exit 0 if a release is due, 1 if not
    python3 engine/release.py mark-deployed  # record the current live set as shipped
    python3 engine/release.py parse "2026-12-04 07:00"   # check a --release value

Stdlib only, plus paths.py: announce.py must be able to import it without
dragging the build (or site.yaml validation) in.
"""

import json
import os
import re
import sys
from datetime import date, datetime, timezone, timedelta

from paths import CONTENT_DIR, PUBLIC_DIR, RELEASE_STATE_PATH, DEPLOYED_STATE_PATH

# Present in public/ after a `--build --scheduled` preview, which includes posts
# that are not released yet. deploy refuses to upload while it exists, and the
# next normal build removes it - so a preview can be looked at but never shipped.
PREVIEW_MARKER_NAME = ".scheduled-preview"
PREVIEW_MARKER_PATH = os.path.join(PUBLIC_DIR, PREVIEW_MARKER_NAME)


class ReleaseError(ValueError):
    """A `published:` value that cannot be read as a timestamp."""


# Whole-value shape check before fromisoformat, which is more permissive than
# frontmatter should be (it accepts week dates, compact forms, a 'T' or not,
# depending on the Python version). Date, optional time, optional offset.
_TIMESTAMP_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}'
    r'(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?)?'
    r'(?:Z|[+-]\d{2}:?\d{2})?$')


def parse_timestamp(raw, where="published"):
    """An aware UTC datetime for a frontmatter timestamp, or None when unset.

    Accepts what YAML hands over: a datetime (unquoted timestamp), a date
    (unquoted day), or a string. Naive values are UTC (see module docstring).
    Anything else raises ReleaseError naming `where`.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, datetime):
        value = raw
    elif isinstance(raw, date):
        value = datetime(raw.year, raw.month, raw.day)
    elif isinstance(raw, str):
        text = raw.strip()
        if not _TIMESTAMP_RE.match(text):
            raise ReleaseError(f"{where}: {raw!r} is not a timestamp - write it "
                               f"as \"YYYY-MM-DD HH:MM:SS+01:00\" (the offset is "
                               f"optional; without one it is read as UTC).")
        if text.endswith('Z'):
            text = text[:-1] + '+00:00'
        # fromisoformat wants +HH:MM; accept +HHMM too.
        text = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', text)
        try:
            value = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ReleaseError(f"{where}: {raw!r} is not a valid date or time "
                               f"({exc}).") from None
    else:
        raise ReleaseError(f"{where}: {raw!r} is not a timestamp.")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def release_time(meta, where="published"):
    """When this post goes live, or None if it carries no release time."""
    return parse_timestamp((meta or {}).get('published'), where)


def now_utc():
    return datetime.now(timezone.utc)


def is_released(meta, now=None, where="published"):
    """True unless the post's `published:` lies in the future. Raises
    ReleaseError for an unreadable value rather than guessing."""
    when = release_time(meta, where)
    return when is None or when <= (now or now_utc())


def describe(when, tz=None):
    """A release time for humans: in `tz` (the site's timezone) or the build
    machine's local time, with the offset, so the report reads the way the
    author thinks about the schedule."""
    return when.astimezone(tz).strftime('%Y-%m-%d %H:%M %z')


def _site_timezone():
    """site.timezone, for this file's own command line only. The library
    functions take it as an argument so announce.py and the tests never need a
    site.yaml just to ask whether a post is out."""
    try:
        import config
        return config.SITE_TIMEZONE
    except BaseException:
        return None


# --- Writing release times (ingest.py --release) ---------------------------

def parse_release_input(text, tz=None):
    """Read a --release value the author typed. A value with an offset is taken
    as given; one without is read in `tz` (a tzinfo - the site's timezone) or,
    without one, in the build machine's local time. That is deliberately NOT the
    frontmatter rule (naive = UTC): a person typing "07:00" means their 07:00,
    and the offset written into frontmatter records which one it was."""
    text = str(text).strip()
    if not _TIMESTAMP_RE.match(text) or len(text) <= 10:
        raise ReleaseError(f"--release: {text!r} is not a date and time - "
                           f"write it as \"YYYY-MM-DD HH:MM\".")
    probe = text[:-1] + '+00:00' if text.endswith('Z') else text
    probe = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', probe)
    try:
        value = datetime.fromisoformat(probe)
    except ValueError as exc:
        raise ReleaseError(f"--release: {text!r} is not a valid date or time "
                           f"({exc}).") from None
    if value.tzinfo is None:
        value = value.replace(tzinfo=tz) if tz else value.astimezone()
    return value


def format_published(value):
    """The frontmatter form: '2026-12-04 07:00:00+01:00', offset always present."""
    stamp = value.strftime('%Y-%m-%d %H:%M:%S%z')
    return stamp[:-2] + ':' + stamp[-2:]


# --- Ledgers -----------------------------------------------------------------

def write_state(live_slugs, scheduled, preview=False):
    """Record what a build published. `scheduled` is [(slug, aware datetime)].
    Written only when it changed, like everything else the build writes."""
    scheduled = sorted(scheduled, key=lambda item: item[1])
    state = {
        "preview": bool(preview),
        "live": sorted(live_slugs),
        "scheduled": [{"slug": slug, "published": when.isoformat()}
                      for slug, when in scheduled],
        "next_release": scheduled[0][1].isoformat() if scheduled else None,
    }
    text = json.dumps(state, indent=2) + "\n"
    try:
        with open(RELEASE_STATE_PATH, encoding="utf-8") as f:
            if f.read() == text:
                return state
    except OSError:
        pass
    os.makedirs(os.path.dirname(RELEASE_STATE_PATH), exist_ok=True)
    with open(RELEASE_STATE_PATH, "w", encoding="utf-8") as f:
        f.write(text)
    return state


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def built_live_slugs(path=None):
    """The slugs ('foo.html') the last normal build made live, or None when no
    build has recorded them (or the last one was a preview, which cannot be
    deployed and so says nothing about what is online)."""
    built = _read(path or RELEASE_STATE_PATH)
    if not built or built.get("preview"):
        return None
    return set(built.get("live", []))


def release_due():
    """True when the last build's live set differs from the last deploy's - or
    when either ledger is missing, because then nothing can be ruled out."""
    built, deployed = _read(RELEASE_STATE_PATH), _read(DEPLOYED_STATE_PATH)
    if not built or not deployed:
        return True
    return sorted(built.get("live", [])) != sorted(deployed.get("live", []))


def mark_deployed():
    built = _read(RELEASE_STATE_PATH)
    if not built or built.get("preview"):
        return False
    with open(DEPLOYED_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"live": built.get("live", [])}, f, indent=2)
        f.write("\n")
    return True


def _status():
    built = _read(RELEASE_STATE_PATH)
    if not built:
        print("No release state yet - run ./publish.sh --build first.")
        return
    if built.get("preview"):
        print("⚠️  The last build was a --scheduled preview; run ./publish.sh --build.")
    tz = _site_timezone()
    print(f"Live posts: {len(built.get('live', []))}")
    if not built.get("scheduled"):
        print("Nothing scheduled.")
    for item in built.get("scheduled", []):
        when = datetime.fromisoformat(item["published"])
        print(f"⏳ {describe(when, tz)}  {item['slug']}")
    print("A release is due." if release_due() else "Nothing new since the last deploy.")


def main(argv):
    command = argv[1] if len(argv) > 1 else "status"
    if command == "status":
        _status()
        return 0
    if command == "changed":
        return 0 if release_due() else 1
    if command == "mark-deployed":
        return 0 if mark_deployed() else 1
    if command == "parse" and len(argv) > 2:
        try:
            print(format_published(parse_release_input(argv[2], _site_timezone())))
        except ReleaseError as exc:
            print(f"❌ {exc}")
            return 1
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
