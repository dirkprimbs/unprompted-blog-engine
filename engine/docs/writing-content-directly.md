# Writing posts and episodes directly into `content/`

**Read this before writing any file into `content_pipeline/content/`.** It is
written for anyone - a person or an AI agent - who produces *finished* posts
and puts them straight into `content/` instead of running them through
`./publish.sh --ingest`.

## Why skip ingestion for finished text

Ingestion is an editing pipeline for rough drafts. On text that is already
finished it does harm:

- **It rewrites.** The polish step runs the text through a small model, and
  finished prose can only get worse from that.
- **It translates into English.** The polish prompt and the title step both
  translate non-English text. A German article run through ingest comes out
  in English.

So finished work goes straight into `content/`. The catch: ingest also does a
post's bookkeeping, and in `content/` nothing does it for you. Most mistakes
fail *silently* - a post that is never announced, a tag page for a misspelling,
a post skipped with one warning line in a long build log. Follow the rules
below, then run `./publish.sh --check`.

## The file

One file per post:

```
content_pipeline/content/YYYY-MM-DD_Title_With_Underscores.md
```

- The date is the day the post goes live, and the title words are joined with
  underscores, using only `A-Z a-z 0-9 _`. The filename is for humans; the URL
  comes from `slug`.
- **Never create, edit or delete anything in `content_pipeline/sources/`**,
  and never touch other posts unless you were asked to.

## The frontmatter

```yaml
---
title: "Licht am Abend"
slug: "fm042-licht-am-abend"
date: 2026-12-04
published: "2026-12-04 07:00:00+01:00"
tags: ["Lichtführung", "Porträt"]
summary: "One or two sentences for the archive, the feed and the announcement."
themes: "comma-separated coverage line for matching related posts; never shown to readers"
announce: pending
---
```

| Key | Rule |
|---|---|
| `title` | Required. **Double-quoted.** |
| `slug` | Required. Lowercase `a-z 0-9 -`, unique across the site, no `.html`. It becomes the URL; **never change it after release**. |
| `date` | Required. `YYYY-MM-DD`, unquoted: the release day. |
| `published` | For a scheduled post: the release moment, double-quoted, **always with its offset** (`+01:00` in German winter, `+02:00` in summer). Leave it out to publish at the next build. See [`scheduling.md`](scheduling.md). |
| `tags` | A YAML list. **Reuse the existing spelling**: read `content_pipeline/content/existing_tags.json` first. Make a new tag only on purpose; `Licht` next to `Lichtführung` makes two tag pages. |
| `summary` | **Double-quoted.** Shown in listings, feeds and the announcement text. |
| `themes` | **Double-quoted.** Without it, the post is never offered as a related-post link. |
| `announce` | `pending` on every new post, or it will **never** be announced. |

Further rules:

- **Inside a double-quoted value, write no `"`** (use `'` or typographic
  quotes). A stray `"` or an unquoted `:` breaks the YAML, and the build then
  skips the post with only a warning.
- **Plain hyphens** (`-`), never en or em dashes, in frontmatter and body.
- **Never write engine-owned keys**: `guid`, `audio_bytes`, `mastodon_host`,
  `mastodon_id`, `bluesky_uri`, `announcement_state`. The build and
  `announce.py` write them. An episode GUID you invent is permanent and
  becomes part of every subscriber's app.
- Optional for episodes: `episode_number`, `season`, `episode_type` (`full`,
  `trailer`, `bonus`), `explicit` (true/false), `image` (an `assets/...` path
  to the episode's own artwork), and `feed_image` (the same picture as a
  square of 1400 to 3000 pixels, used only as the artwork in podcast apps;
  without it the feed uses `image`, and `--check` warns when that is not
  square or the wrong size).
- **A transcript goes last**, under the heading named in
  `display.transcript_heading`. The page folds it away, and the podcast feed
  stops at it and links to it, because Apple cuts episode descriptions at
  4000 characters. Everything listeners need in their app (links, credits)
  belongs above it.
- **Read the site's `podcast:` section in `site.yaml` before writing an
  episode** (see [`podcast-presentation.md`](podcast-presentation.md)):
  - with `seasons:`, every episode **must** have `season: <number>` and should
    have `episode_number:`, which orders the frames;
  - with `year_key:`, the episode needs that key (usually `year:`) as a plain
    number, e.g. `year: 1932`;
  - with `fields:`, fill those keys (e.g. `place:`, `photographer:`); they
    are shown with the episode;
  - with `stage: true`, the episode's `image:` is shown large next to the
    text, so **do not repeat it in the body**.
- **`visual:` for a picture you may not show.** `visual: withheld` when the
  episode is about a photograph whose rights the show does not hold. Then
  write **no `image:`** and put no copy of the picture in the post; say in the
  text where it can be seen, with a link. `visual: stand-in` when `image:` is a
  picture of your own standing in for the original. Any other value stops the
  build. **When in doubt about the rights, use `withheld`**: an unprinted
  frame can be printed later, but a published picture cannot be unpublished.

## The body

Plain Markdown after the frontmatter. Do not repeat the title as an `# H1`:
the page renders the title itself.

- **Links to other posts**: write the bare slug with `.html`, e.g.
  `[the last episode](fm041-blende.html)`. The build makes it absolute, and a
  link to a post that does not exist (yet) is shown as plain text instead of
  becoming a dead link. Never write the full `https://.../posts/...` URL for
  your own site.
- **Images**: `![Alt text that describes the picture](path)`, where the path is
  relative to `content/` or absolute. The build copies the file into
  `content/assets/` and rewrites the path. Write real alt text, in the
  site's language.
- **YouTube**: a bare video URL on a line of its own becomes a player.

## Episodes: the audio

A post becomes an episode when it links an audio file **on a line of its own**:

```markdown
[Episode anhören](audio/fm042-licht-am-abend.mp3)
```

Put the file at `content_pipeline/content/audio/fm042-licht-am-abend.mp3` and
link it as `audio/<name>`, exactly as above. That is its final hosted form:
the build mirrors it to `public/audio/` once the post is released, measures it
for the feed, and never rewrites your line.

- **The filename is a public URL for years.** It ends up in podcast apps and
  directories. Use the site's naming scheme (e.g. `fm<number>-<slug>.mp3`),
  lowercase, no spaces, and **never rename a file after release**.
- Two different files with the same name stop the build; that is on purpose.
- Do not re-encode, trim or tag the audio. The engine never touches it, and
  neither should you: the mastered file is the published file.
- A link *inside a sentence* stays a plain link and does not make an episode.

## An episode and its companion post

Two files, same `published:` and `date:`, each linking the other by slug. They
are released in the same build, so their links appear together.

## Before you finish

```bash
./publish.sh --check        # every post; exit status 1 means errors
./publish.sh --check content_pipeline/content/2026-12-04_Licht_am_Abend.md
```

Errors (❌) must be fixed: unreadable frontmatter, no title, an unreadable
`published:`, a slug used twice, an episode whose audio file is missing, an
unknown `visual:`, an episode without `season:` on a site with seasons.
Warnings (⚠️) are the conventions above. Each one is a decision: fix it, or
know why not. Then `./publish.sh --build` shows whether the post is live or
withheld (`⏳ Withheld ...`). **Do not deploy** unless you were asked to.
