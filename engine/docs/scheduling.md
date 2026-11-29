# Scheduled publishing

A static site cannot publish anything on its own, so scheduling comes in two
halves. **The build leaves out every post whose release time has not come
yet**, and **a timer runs a build and deploy** at the release time. Between the
two, a post can be written, checked and hosted weeks ahead, while nothing about
it is online until its moment.

The code lives in `engine/release.py` (the gate and the ledgers), and in
`build_blog.py`'s `scan_releases()` and `_mirror_public()`.

## The rule

A post is **withheld** when its frontmatter has a `published:` timestamp that
lies after the moment of the build. Everything else is live:

| Frontmatter | Result |
|---|---|
| no `published:` (only `date:`) | live, always - `date:` is never a gate |
| `published:` in the past | live |
| `published:` in the future | withheld until then |
| `published:` that cannot be read | **the build stops** and names the file |

The last row is deliberate. The feed used to fall back to "now" for a value it
could not read. A gate that did the same would publish a mistyped release time
early, which is exactly what scheduling must not do.

`date:` is not a gate because ingest writes today's *local* date and the feed
reads a bare date as midnight UTC. Gating on it would hide a post ingested just
after local midnight for some hours, on a site that never asked for scheduling.

**Timezones.** A timestamp with an offset (`"2026-12-04 07:00:00+01:00"`) means
exactly that moment. One without is read as UTC, which is how the RSS builder
has always read it, so feed dates for existing posts do not move. The engine
always writes the offset when *it* schedules a post.

## Scheduling a post

Write `published:`, and the matching `date:`, into the post's frontmatter:

```yaml
date: 2026-12-04
published: "2026-12-04 07:00:00+01:00"
announce: pending
```

Or let ingest do it for a whole batch of drafts:

```bash
./publish.sh --ingest --release "2026-12-04 07:00"
```

A typed time without an offset means the zone in `site.timezone`
(`"Europe/Berlin"`), else the build machine's own zone. Set `site.timezone`
when your audience lives somewhere else than the machine that builds the site.
Ingest dates the post (filename and `date:`) by the release day, not the
ingest day.

An episode and its companion post that should go out together carry **the same
`published:` value**. They then go live in the same build, and their links to
each other appear together.

## What a build does with a withheld post

- **No page, no listing.** It is not in the index, tag pages, feeds,
  `podcast.xml`, sitemap, search index, llms.txt or embed pages, because it
  never enters the list all of those are built from.
- **Media is hosted, but not published.** Its images and audio are copied
  into `content/assets/` and `content/audio/` and the Markdown repointed, as
  for any post, but nothing is copied into `public/`. Audio filenames are not
  namespaced, so an early copy would be downloadable at a guessable URL.
- **Links to it are healed away in memory.** A live post linking a withheld
  one shows plain text until release day. The source file keeps the link.
- **It is not announced.** `announce.py` leaves it `announce: pending`, and the
  deploy that publishes it announces it.
- **No GUID yet.** An episode gets its `guid:` on the first build that
  publishes it.
- It is listed in the build output:

  ```
  ⏳ Withheld 2 scheduled post(s):
     2026-12-04 07:00 +0100  fm042-licht
     2026-12-04 07:00 +0100  fm042-licht-begleittext
  ```

`python3 engine/release.py status` prints the same list, plus whether a release
is due.

## Looking at a scheduled post before it is out

```bash
./publish.sh --build --scheduled
./publish.sh --serve
```

This builds as if every scheduled post were already released. It leaves
`public/.scheduled-preview` behind, and **every deploy refuses to run while
that file exists**. The next plain `./publish.sh --build` removes the
unreleased pages again (expect a batch of `🗑️ Cleaned up stale file` lines on
that one build; that is the preview leaving) and the marker with them.

A preview build writes GUIDs into scheduled episodes. That is harmless: a GUID
is written once and never changes, whichever build wrote it.

## Releasing on time

```bash
./publish.sh --release
```

This builds, compares the live posts with the ones the last deploy shipped,
and uploads and announces only if they differ. A run with nothing due prints
`Nothing new to release` and uploads nothing. It asks no questions, so a timer
can run it. Like `--deploy`, it needs `publish.local.sh`.

The rule is "released by now", not "released at exactly now". A run that fires
late, or after the machine was off, releases everything that came due in
between. An announcement goes out only for posts the build actually published,
so a release time that passes between the build and the announcement step does
not produce a link that 404s.

Two ledgers in `content_pipeline/content/` make this work (both gitignored,
like everything there):

- `release_state.json` - written by every build: the live slugs, the
  scheduled ones, the next release time.
- `deployed_state.json` - written after every successful deploy: the live
  slugs that went online.

Without a deploy ledger (the first run after upgrading), `--release` deploys
once, which is always safe.

### A systemd timer

On the machine that holds the site folder and `publish.local.sh`, and that is on
at release time:

```ini
# ~/.config/systemd/user/my-site-release.service
[Unit]
Description=Release scheduled posts for my site

[Service]
Type=oneshot
WorkingDirectory=%h/path/to/site
ExecStart=%h/path/to/site/publish.sh --release
```

```ini
# ~/.config/systemd/user/my-site-release.timer
[Unit]
Description=Weekly release for my site

[Timer]
# A few minutes after the release time, in the zone the time is meant in.
OnCalendar=Fri *-*-* 07:05:00 Europe/Berlin
# Missed while the machine was off? Run as soon as it is back.
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now my-site-release.timer
loginctl enable-linger "$USER"     # keep user timers running when logged out
journalctl --user -u my-site-release.service   # what the last run did
```

Running it more often than weekly is harmless (every run with nothing due is a
build and nothing else), which is the easy way to support releases on
different days.

If the machine is off at release time and stays off, nothing is released. A
machine that is always on, such as a NAS with Python and `lftp`, is the more
reliable home for the timer.
