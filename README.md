# Unprompted Blog Engine

A personal static site generator with a privacy-first, open-source mindset and an optional, LLM-powered editorial pipeline.

## What this is

At heart this is a small Python program that turns a folder of Markdown files into a complete static website - posts, tag pages, RSS feeds, a sitemap, an in-browser search index, and optionally an [llms.txt](https://llmstxt.org) with a Markdown copy of every page for AI agents (`site.llms_txt`) - and uploads it to a web server. No database, no runtime, no JavaScript framework. The output is plain files you could host anywhere.

Two ideas shape it:

- **Privacy-first.** Nothing about the finished site phones home. Fonts are self-hosted (no Google Fonts request), search runs entirely in the reader's browser (no hosted search service), YouTube embeds don't load until clicked, and comments come from Mastodon and Bluesky rather than a tracking widget. A reader can visit without any third party learning they did.
- **Open-source and local by default.** The whole engine is here and readable. The AI help is *optional* and runs locally through [Ollama](https://ollama.com) unless you deliberately opt into a hosted model. If you never want a model involved, you can write posts by hand and it is still a perfectly good static site generator.

The AI part is an editorial pipeline: throw a rough draft at it and it polishes the prose, translates stray German passages, suggests and reconciles tags, writes a title and summary, and weaves in links to your earlier posts, the way an editor would. It is a convenience, not a requirement, and you review everything it produces before it ships.

This repository is the reusable *engine*. Your drafts, published posts, credentials, and site identity are all gitignored and live only on your machine, so the engine can be shared or forked without dragging one person's blog along with it.

## Setup and configuration

### Requirements

- Python 3 (the only packages are `Markdown` and `PyYAML`, in `requirements.txt`)
- `lftp`, for deployment
- Bash
- [Ollama](https://ollama.com) - **only** if you use the AI editorial pipeline
- An [OpenRouter](https://openrouter.ai) key - **only** if you point a model role at a hosted model (the defaults use one for polishing outline-style drafts)

The plain build-and-deploy path needs just Python and `lftp`. Ollama and any API key are for the optional pipeline.

### Install

```bash
git clone YOUR_REPOSITORY_URL
cd YOUR_REPOSITORY_DIRECTORY

python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt

chmod +x publish.sh
./publish.sh --setup      # creates the working directories and runs diagnostics
```

### Configure who you are (`site.yaml`)

Everything that names you or your site - title, URL, author, contact, social links, footer text - lives in `site.yaml` at the repo root. `publish.sh` seeds it from `site.example.yaml` on first run; you can also copy it by hand:

```bash
cp site.example.yaml site.yaml
```

At minimum set `site.name`, `site.url`, `author.name`, `author.email`, and the entries under `links`. The same file holds presentation knobs (posts per page, feed length, reading-speed estimate, an optional tag-to-emoji map).

This matters more than the visible fields suggest: the invisible ones - the JSON-LD `author` block, the `og:image:alt` text - are exactly what search engines and social scrapers read to decide who wrote a post. Keeping all of them in one gitignored file is the point, so a fork starts neutral instead of publishing under your name.

The header's menu is configuration too. By default it carries About, your social links and Contact; add a `nav:` section to `site.yaml` and that list is replaced by your own, including one level of dropdowns. Submenus open on hover and on keyboard focus with no JavaScript, and sit inline and permanently open on narrow screens, where a hover target cannot be reached. Setting `site.tagline` puts the site name and that line in a masthead band above the menu row, which then stays stuck to the top on its own.

The footer can carry a row of links as well: list them under `footer.links` and they appear above the AI label on every page - the place for contact, your profiles elsewhere and a legal notice, which every page should offer but nobody navigates by. To change the footer's *markup* beyond that, edit `engine/templates/base.html`.

If you run several sites on this engine, the links between them can be written down once. Set `network:` to the path of a shared file of named links, and any `nav:` or `footer.links` entry can be `network: <key>` instead of a label and a URL. Labels in that file may be given per language, and the entry for the site being built is marked as the current one, so the same menu reads correctly on every site. `site.example.yaml` shows the file's format.

### Configure the AI pipeline (optional)

Model roles are defined in `engine/llm.py`, each a `{"provider", "model"}` pair where `provider` is `"ollama"` (local) or `"openrouter"` (hosted):

```python
UTILITY        = {"provider": "ollama",     "model": "gemma4:e4b"}   # tags, title, summary
POLISH_PROSE   = {"provider": "ollama",     "model": "gemma4:e4b"}   # tidy already-flowing prose
POLISH_OUTLINE = {"provider": "openrouter", "model": "google/gemini-3.5-flash"}  # use stronger remote model
TRIAGE         = {"provider": "ollama",     "model": "gemma4:e4b"}   # shortlist backlink candidates
WEAVE          = {"provider": "ollama",     "model": "gemma4:e4b"}   # add inline backlinks
IMAGE          = {"provider": "ollama",     "model": "gemma4:e4b"}   # alt text (needs a vision model)
```

Polishing is split by how finished the draft already is. A draft that is mostly bullet points needs a strong model to *write* it into prose, so it defaults to a hosted one; a draft that is already flowing sentences only needs a light copy-edit, which a small local model does about as well while keeping the text on your machine.

**To run entirely locally**, point `POLISH_OUTLINE` at a capable local model too, e.g. `{"provider": "ollama", "model": "gemma4:12b"}`. Then nothing leaves your machine and no API key is needed. Install whichever Ollama models you configure.

**To use a hosted model**, put your key in `publish.local.sh` (gitignored):

```bash
export OPENROUTER_API_KEY="sk-or-..."
```

Ingestion checks every role up front and fails fast with a clear message if a role needs a key that isn't set, so you never get halfway through a batch before finding out.

Prompt wording lives in `engine/prompts.yaml` (one entry per step, with its temperature) - edit it there to change what a model is told, no code change needed. Your writing voice lives in `content_pipeline/VOICE.md`; copy it from `VOICE.example.md` and paste in a few paragraphs of your own real writing so the polish step learns your voice.

### Configure deployment (`publish.local.sh`)

```bash
cp publish.local.example.sh publish.local.sh
```

Fill in the FTP details (the connection is upgraded to **FTPS** - TLS - at deploy time):

```bash
FTP_HOST="ftp.example.com"
FTP_USER="your-username"
FTP_PASS="your-password"
FTP_REMOTE_DIR="/"
```

`publish.local.sh` holds credentials and is gitignored. Never commit it. It is also where the optional `OPENROUTER_*`, `MASTODON_*` and `BLUESKY_*` variables go.

## Writing flow

There are two ways to get a post onto the site. They meet in the same place - `content_pipeline/content/`, the folder of finished Markdown the build reads - so you can mix them freely.

### a) Let the pipeline do the editorial work

Drop a rough Markdown draft into `content_pipeline/sources/`:

```
content_pipeline/sources/my-idea.md
```

Run the pipeline and it turns that draft into a polished post:

```bash
./publish.sh --ingest
```

The model polishes the prose, translates what is not already in English, picks and reconciles tags, writes a title and summary, and weaves in links to related earlier posts. The result lands as a dated `.md` file in `content_pipeline/content/`, and the original draft moves to `content_pipeline/processed/`. **Nothing is published yet** - this is a candidate for you to read and adjust.

### b) Write the finished post yourself (or with any assistant)

If you'd rather write the whole thing - by hand, or by pointing any LLM you like at the task - skip ingestion entirely and put a finished Markdown file straight into `content_pipeline/content/`. It needs valid frontmatter; `content_pipeline/TEMPLATE.md` is the reference:

```yaml
---
title: "My Post Title"
slug: "my-post-title"
date: 2026-07-21
tags: [Topic1, Topic2]
summary: "A crisp one-sentence summary."
themes: "Editorial coverage line used to match backlinks - never shown to readers."
---

Your post body in Markdown...
```

No model ever touches a file written this way (bar the best-effort image captioning at build time, which you can ignore). This is the path for posts you want full control over, or for content an assistant of your choice has already finished.

Ingestion would also do the bookkeeping that this path leaves to you: `announce: pending` (without it the post is never announced), tags spelled the way the site already spells them, quoted frontmatter. [`engine/docs/writing-content-directly.md`](engine/docs/writing-content-directly.md) lists every rule, and is written so you can hand it to an assistant as-is. `./publish.sh --check` checks the result.

**Standalone pages** (an about page, a colophon) work the same way but live in `content_pipeline/pages/`. A file `pages/about.md` renders to `/about.html` at the site root - no date, no tags, no feed entry - and only needs `title` and `description` in its frontmatter.

Two things worth knowing about them. A page named `index.md` claims `/` and replaces the post feed there, which is how you run a site whose front page is a landing page rather than a river of posts. And adding `layout: panel` to a page's frontmatter sets its title in a narrow left-hand column with the body beside it, in a sans face on a wider measure - signage rather than an article. Both are opt-in; a page without them renders exactly as before.

## Publishing a podcast

Link an audio file from a post and it becomes an episode. That is the whole
mechanism - there is no separate episode type, no second pipeline, and nothing
to remember beyond writing the link on a line of its own:

```markdown
[Listen to this episode](~/Recordings/2026-08-14-signal.mp3)
```

On the next build the file is copied into `public/audio/`, the link becomes a
player, and the episode joins a second feed at `/podcast.xml` alongside the
normal one. A link *inside a sentence* stays a plain link - the same rule
YouTube links already follow.

Turn it on by adding a `podcast:` section to `site.yaml` (see
`site.example.yaml`, which documents every key). Without one the engine
publishes text exactly as before. The section is validated strictly, on purpose:
a blog with a bad setting renders wrong and you notice, while a podcast with a
bad setting builds a feed that looks fine and is rejected by Apple days later.

You get `/podcast.html` with the show header, the subscribe button and every
episode; a player on each episode page; and `<enclosure>` tags in the main
`feed.xml` too, so people already subscribed to your writing can play episodes
without subscribing twice. Writing your own `content_pipeline/pages/podcast.md`
overrides the generated page.

**Episode GUIDs.** The first build that turns a post into an episode writes a
`guid:` into its frontmatter and never changes it again. Leave it there. It is
how every podcast app decides whether it has already seen an episode, so if it
changed, every subscriber would re-download your whole back catalogue - which is
also why the engine stores it rather than deriving it from the URL, and why you
can paste in a GUID from a show you are migrating and have it used verbatim.

**Optional bits.** `podcast: false` in a post's frontmatter keeps the player but
leaves the show. `episode_number:`, `season:`, `episode_type:` (`full`,
`trailer`, `bonus`) and `explicit:` feed the matching iTunes tags. `published:`
takes a full timestamp where `date:` is day-precision, which matters when two
episodes share a day. `image:` is the episode's own artwork; `feed_image:` is a
square version of it for podcast apps, which ignore artwork that is not a
square of 1400 to 3000 pixels. With `display.transcript_heading` set, the
podcast feed stops at the transcript and links to it, so shownotes stay under
Apple's 4000-character limit.

Episode durations need `mutagen` (`pip install -r requirements.txt`). Without
it everything still builds and the feed simply omits `<itunes:duration>`.

The subscribe button is Podlove's, vendored into the theme by
`python3 engine/fetch_podlove.py` so no reader's browser contacts podlove.org.
It is what turns a feed URL into one tap in whichever podcast app someone
actually uses.

**More than a list.** Optional `podcast:` settings turn the episode list into
one contact sheet per season, with blank frames for episodes not released yet
(`seasons`); show chosen frontmatter keys with each episode
(`fields`); lay episode pages out as an inspection tray, picture beside story
(`stage`); and keep an episode playing while the listener browses the site
(`persistent_player`). `visual: withheld` in an episode's frontmatter keeps its
picture off every surface, for a photograph the show may discuss but not
reproduce. A site's own stylesheet and script (`theme.stylesheet`,
`theme.script`) load after the engine's. All of it is off unless configured:
[`engine/docs/podcast-presentation.md`](engine/docs/podcast-presentation.md).

## Scheduling releases

A post with a `published:` time in the future is left out of the build until that time: no page, no feed entry, no audio in `public/`, no announcement. Everything else is live as always, so a site that never schedules anything builds exactly as before.

```yaml
date: 2026-12-04
published: "2026-12-04 07:00:00+01:00"
```

```bash
./publish.sh --ingest --release "2026-12-04 07:00"   # schedule a batch of drafts
./publish.sh --build --scheduled                      # preview them locally (cannot be deployed)
./publish.sh --release                                # for a timer: ship whatever has come due
```

A static site cannot publish by itself, so `--release` is meant to run from a timer at the release time. It uploads and announces only when something has come due since the last deploy. [`engine/docs/scheduling.md`](engine/docs/scheduling.md) covers the rules, timezones (`site.timezone`) and a ready-made systemd timer.

## Interacting with the system

Everything runs through `publish.sh`. The three stages - ingest, build, deploy - each run on their own so you can stop and check between them:

```bash
./publish.sh              # full pipeline: ingest drafts -> build -> confirm -> deploy
./publish.sh --ingest     # drafts -> content/, then stop
./publish.sh --build      # content/ -> public/, nothing uploaded (works on a fresh clone)
./publish.sh --serve      # serve public/ at http://127.0.0.1:8000 so you can look at it
./publish.sh --rebuild    # skip AI, rebuild public/ from current content, then deploy
./publish.sh --deploy     # upload the existing public/ as-is
./publish.sh --check      # check posts written straight into content/
./publish.sh --release    # for a timer: build, deploy only if a scheduled post came due
./publish.sh --help       # full list of modes
```

`--serve` runs a small range-capable server (`engine/preview_server.py`) rather than Python's stock one. That matters the moment you have audio: the stock server answers a Range request with the whole file, browsers read that as "seeking not supported", and your episode player's timeline stops responding while being perfectly correct.

Use `--serve` rather than opening `public/index.html` directly: the site's links are all root-absolute, so over `file://` every stylesheet and every post link points at your filesystem root and 404s. It serves on the loopback address only, so nothing is exposed to the network you happen to be on, and it applies no `.htaccess` - the redirects from old URLs, the gzip and the caching are the real host's job. Pass a port if 8000 is taken: `./publish.sh --serve 8080`.

**Drafting and editorial writing.** Put ideas in `content_pipeline/drafts/` while you work them out; move one to `content_pipeline/sources/` when it's ready for the pipeline.

**Reviewing what the pipeline produced.** After `--ingest`, open the new file in `content_pipeline/content/` and read it. The title, summary, tags, and inline backlinks are all the model's suggestions - treat them as a starting point and fix any that miss: drop an off-topic tag, add one it didn't think of, remove a backlink that doesn't fit. Edit the Markdown directly - it's yours now, and nothing is public until you build and deploy.

Ingestion works without `publish.local.sh` when using local models or API keys
exported in your shell. It rejects an existing output filename or public slug
instead of replacing an article; the draft stays in `sources/` for retry with a
different title. Edit existing articles directly in `content/`.

**Publishing directly.** Write or generate a finished post into `content_pipeline/content/` (flow b above), then `./publish.sh --rebuild` to build and deploy it. `--rebuild` skips the AI entirely.

**Editing a post.** Edit its `.md` file in `content_pipeline/content/` and rebuild. The URL comes from the `slug` field, so you can rename the file freely; change the `slug` only if you actually want the URL to change (old links will then 404 unless you add a redirect).

**Deleting a post.** Delete its `.md` file from `content_pipeline/content/` and rebuild. The build sweeps `public/` of anything it no longer generates, so the page, its feed entries, and its search-index entry all disappear on the next deploy.

> The build edits your source files in `content_pipeline/content/` - it self-hosts local images into `assets/` and writes back generated alt text. Commit `content/` before building so those changes are easy to review.

## Comments

### How commenting works

[Mastodon](https://joinmastodon.org) is a free, open-source social network built on an open standard (ActivityPub) - part of the "fediverse", a network of independent servers that talk to each other, with no single company owning it. [Bluesky](https://bsky.app) is built on a different open standard, the AT Protocol, with the same basic property: its posts are public and readable without an account.

This blog has no comment database of its own. Instead, when a post is published it can be announced on both networks, and the *replies to those announcements become the comment thread* on the article page. A reader clicks "Load comments" at the foot of a post, and the replies are fetched from each network's public API and shown inline as **one blended thread**, ordered by time. Each comment carries a small badge saying where it came from, and its permalink leads back to the original. Discussion happens in the open, and anyone can join in by replying from their own account on either network.

Nothing is fetched until the reader clicks, no account is needed to read, and there's no third-party widget: Mastodon replies are HTML and are sanitized in the browser with a self-hosted copy of DOMPurify, while Bluesky replies are plain text rendered as DOM nodes and need no sanitizer at all.

### Why these two, and not a comment service

Partly principle: both lean on an open standard rather than a proprietary widget, the site self-hosts the one script it needs, and neither adds tracking. Replies live on the poster's own account, on a network they chose, rather than in a database I own. And partly personal - this blog isn't a promotional exercise. Routing conversation through platforms I actually use fits better than bolting on a general-purpose comment service I don't believe in. Bluesky is here because a chunk of the conversation moved there; blending rather than tabbing the two keeps it one discussion rather than two half-empty ones.

Each network is independent and entirely optional - enable either, both, or neither in `publish.local.sh`:

```bash
MASTODON_SERVER="mastodon.social"    # your instance host, no https://
MASTODON_TOKEN="..."                 # scopes: write:statuses, write:bookmarks
MASTODON_ID="yourhandle"             # your @handle without the @

BLUESKY_HANDLE="you.bsky.social"
BLUESKY_APP_PASSWORD="xxxx-xxxx-xxxx-xxxx"   # an App Password, NOT your account password
```

Create the Bluesky app password at **bsky.app → Settings → App Passwords**. It can post on your behalf but cannot delete or migrate the account.

Each network also has two optional entries in `site.yaml` under `links:` - `mastodon` / `bluesky` for a header link, and `fediverse_creator` / `bluesky_creator` (handle or DID) to badge your own replies as OP. All four may be omitted: a link you leave out is not rendered at all, rather than pointing nowhere.

**Running a site with no social presence at all** is a supported configuration: leave the credentials out of `publish.local.sh` and the four `links:` entries out of `site.yaml`. Nothing is announced, no header link or `fediverse:creator` meta is emitted, and since the comment thread is driven by the coordinates that announcing writes, no post gets a comment section - `comments.js` is not even loaded. One caveat if you might change your mind later: every ingested post is stamped `announce: pending`, and with no network configured that marker never clears, so enabling one afterwards would announce the whole archive at once. Strip the `announce: pending` lines from older posts first if you only want new ones to go out.

With credentials set, deploying a new post announces it, bookmarks the announcement, and records its coordinates in the post's frontmatter so the thread appears. Re-runs never re-announce. Each network is skipped on its own when its credentials are missing, and if one network fails the other still goes out - the post stays pending and the next run posts only the missing half.

Creation keys and responses are checkpointed in `announcement_state` before
continuing, so a lost response or interrupted run can recover the original
announcement. An unresolved Mastodon attempt older than 50 minutes stops for
manual reconciliation because its server-side idempotency key expires; see
[announcement recovery](engine/docs/announcement-recovery.md).

Posts published before you enable a network keep whatever threads they already have; enabling Bluesky does not retro-announce your archive.

### Moderating comments

Threads are **open by default** - every reply shows, because it lives publicly on its own network anyway. Moderation is a hand-maintained file, `content_pipeline/content/comment_moderation.json`, keyed by post slug:

```json
{ "posts": { "my-slug": {
    "blocked": ["12345", "at://did:plc:xxxx/app.bsky.feed.post/3lxyz"],
    "approved": []
} } }
```

Both networks share one flat list - a Mastodon status ID is all digits and a Bluesky post is an `at://` URI, so the build tells them apart on sight. Every rendered comment carries its exact ID in a `data-comment-id` attribute, so the easiest way to block one is to inspect it on your own page and copy the value.

- **Hide a reply**: add its ID to that post's `blocked` list. Its replies drop with it.
- **Approve-only mode**: set `comments: curated` in a post's frontmatter, then list the IDs you want shown in `approved` (your own replies always show). This is the escape hatch for a thread that attracts a pile-on; the rest of the site stays open.
- **Turn comments off** for a post: add `comments: false` to its frontmatter.

Blocking declines to *reproduce* a reply on your page; it does not conceal that one was removed, and the reply stays public on its network. Because this is how removed replies are kept off the site, any problem with the file (bad JSON, a slug that matches no post, an ID in neither format) fails the build on purpose rather than silently un-blocking anything.

## Testing and deploying

### Preview locally before you ship

Build the site without touching the network or needing any credentials:

```bash
./publish.sh --build
```

Then open the result in a browser:

```
public/index.html
```

Click around - the homepage, a post, a tag page, the search box, the theme toggle. A healthy build prints no `🗑️ Cleaned up stale file` lines; treat any as a sign something is misconfigured. (You can also run `python3 engine/build_blog.py` directly, but that skips the static-file copy that `publish.sh` does, so prefer `--build`.)

### Deploy to the web server

When you're happy with `public/`, ship it:

```bash
./publish.sh --deploy
```

This mirrors `public/` to your server over FTPS with `lftp`, deleting remote files that are no longer present locally so the live site matches your build exactly. Two safeguards: passing `--deploy` *is* the confirmation (no prompt), and it refuses to run if `public/index.html` is missing, since the mirror would otherwise strip the live site.

Or do the whole thing at once - ingest any drafts, build, pause for a `y/N` confirmation, then deploy:

```bash
./publish.sh
```

That confirmation gate is deliberate: it's the last chance to look at `public/` before anything goes live.

## Local-only files

These are gitignored - the engine stays separate from your credentials, drafts, writing, and generated output:

- `site.yaml`, `publish.local.sh`
- `content_pipeline/content/`, `drafts/`, `processed/`, `sources/`, `pages/`
- `content_pipeline/VOICE.md`
- `public/`, `public_static/`

The one static directory that *is* tracked is `engine/templates/static/` - the theme (CSS, search script, fonts) - because it's a dependency of the engine, not site-specific content.

## A note on deeper documentation

This README is the tour. The details of how the engine is put together - the module boundaries, the build steps, the conventions - live in `engine/docs/`. Start there if you want to change how the engine itself works.

## Development process

Separate from the optional editorial pipeline above, the engine itself is developed heavily with AI on Linux in VS Code. I write very little code by hand and read the codebase selectively. For initial coding I lean on Claude Code (Opus or Fable), then use OpenCode with various models via OpenRouter - often Gemini Neon as the main driver - for architecture reviews, bug hunting, detailed architecture and refactoring. Everything else is done manually with the usual tools.
