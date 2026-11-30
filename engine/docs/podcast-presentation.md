# Podcast presentation: seasons, the tray, captions, the persistent player

Optional ways for a podcast site to look like more than a list of episodes.
Every one of them is off unless `site.yaml` turns it on, and a site that turns
none on renders exactly what it rendered before they existed. They were built
for *Photo People* (a photo-history show whose front page is a contact sheet),
but none of them knows anything about photography.

| Setting | What it does |
|---|---|
| `podcast.fields` | Shows chosen frontmatter keys with each episode: on its frame or row, and labelled on the episode page. |
| `visual:` (frontmatter) | `withheld` or `stand-in`: for an episode whose picture may not, or cannot, be shown. |
| `podcast.seasons` | The episode list becomes one contact sheet per season, with a fixed number of frames. |
| `podcast.year_key` | The frontmatter key with an episode's year: printed on an unprinted frame, summed up as a season's span. |
| `podcast.stage` | Episode pages become an inspection tray (picture beside the story, the season's sheet underneath); the list page opens with the newest episode on the tray. |
| `podcast.persistent_player` | Playback continues while the listener moves around the site. |
| `theme.stylesheet`, `theme.script` | The site's own CSS and JavaScript, loaded after the engine's. |

```yaml
theme:
  accent: "#D12F15"
  stylesheet: "/photopeople.css"   # a file in public_static/
  script: "/photopeople.js"        # likewise

podcast:
  # ... the usual title, cover, category, explicit ...
  homepage: true
  seasons:
    size: 10                 # frames per sheet
    label: "Season"          # default
    position: top            # sheet first; default bottom (under the tray)
  year_key: year             # the frontmatter key holding an episode's year
  fields:                    # a mapping (key: label) or a list of keys
    year: "Year"
    place: "Place"
    photographer: "Photographer"
  visual_labels:             # what an unshown picture's frame says
    withheld: "Not printed"
    stand-in: "Stand-in - not the original photograph"
  persistent_player: true
  stage: true
```

Everything is validated when the build starts, like the rest of `podcast:`.
A switch must be a real YAML `true`/`false`: a quoted `"false"` is refused,
because Python reads it as true.

## Captions: `podcast.fields`

Each listed key is read from the episode's frontmatter and shown where the
episode appears. A list value is joined with commas; an absent or empty one is
left out, so episodes do not all need every key. On the episode page the
values form a labelled list under the byline (`<dl class="episode-fields">`,
each entry carrying `data-field="<key>"` for styling).

## Pictures that are not shown: `visual:`

| Value | Frame and tray | Player, feed, link cards |
|---|---|---|
| `photo` (or absent) | the episode's `image:` | the episode's `image:` |
| `withheld` | an unprinted frame: the year (`year_key`) and `visual_labels.withheld` | the show cover |
| `stand-in` | the episode's `image:`, labelled with `visual_labels.stand-in` | the episode's `image:` |

Podcast apps show an episode's artwork only when it is a square of 1400 to
3000 pixels. A photograph rarely is, so an episode can name a second file for
the feed alone: `feed_image:`, the same picture prepared as a square. The
feed's `<itunes:image>` uses it; the frame, the tray, the player and link
cards keep `image:`. `./publish.sh --check` warns about feed artwork of the
wrong shape or size. `withheld` drops both.

`withheld` is for a photograph the show discusses but has no right to
reproduce. It removes the episode's `image:` **everywhere at once**: the
list, the player card, `<itunes:image>`, `og:image` and the Bluesky
thumbnail. An image inside the post body is the author's own decision and is
not touched. Leave `image:` off a withheld episode anyway, so the file never
gets hosted.

**An unknown value stops the build.** A misspelt `withheld` that quietly fell
back to `photo` would publish exactly the picture that must not be shown.

## Contact sheets: `podcast.seasons`

Every episode then needs `season: <number>`, and a missing one stops the build.
`./publish.sh --check` reports it ahead of time, scheduled episodes included.

- The episode list page (`/`, or `/podcast.html` without `podcast.homepage`)
  shows the show header and the **newest season's** sheet.
- Every season also has its own page, **`/seasons/<n>.html`**. That URL keeps
  meaning that season after the next one starts, so link to it rather than to
  the front page. With more than one season, each sheet has links to the others.
- A sheet shows the released episodes in order (`episode_number`, then release
  date), numbered 01, 02, ..., and then **blank frames up to `size`**. A blank
  frame carries its number and nothing else: no title, link, picture or date,
  so nothing about a scheduled episode is published before its release (see
  [`scheduling.md`](scheduling.md)).
- Above the frames: `Episodes 3 / 10`, the season's total running time, and,
  with `podcast.year_key`, the span of years.
- `position: top` puts the sheet first: on the list page above the tray and
  the show header, on an episode page (with `stage`) above the tray. The
  default, `bottom`, puts it underneath.
- A season with more episodes than `size` gets a longer sheet; `--check`
  warns about it.

With seasons on, the sheet replaces the paginated list; `display.page_size`
no longer applies to episodes.

## The tray: `podcast.stage`

An episode page is laid out as an inspection tray: on the left the episode's
picture, large (or the unprinted frame of a withheld one), with the
`podcast.fields` captions under it as a ledger; on the right a kicker
(episode number, date, tags), the title, the summary, and the whole body,
player included. With `podcast.seasons`, the season's contact sheet follows
with **this episode's frame marked** (`is-current`, `aria-current="page"`).

The picture is the episode's **`image:`**, so with `stage` on, do not repeat
it as the first image of the body. A stand-in's caption and any further
pictures belong in the body as usual.

The list page puts the **newest released episode** on a tray between the show
header and the sheet: picture, captions, title linking to the page, summary,
the story's opening paragraph, a **Listen** link and *Read the story*. Listen
is a link to the episode page, so it works without JavaScript. With
`persistent_player` it plays in place (`data-dock-play`).

Off (the default), episode pages are articles as before.

## The persistent player: `podcast.persistent_player`

Adds `player-dock.js`, which owns the one `<audio>` that plays, in a bar fixed
to the bottom of the window. Only a site that turns this on gets the file,
whether in `public/` or in its pages.

- **Episode page players** hand playback to the dock. A page whose episode is
  the one playing shows it playing; another episode's page shows its own
  player idle.
- **Lists play directly.** Rows and frames get a small play
  button of their own, next to (never inside) the link to the episode page.
  The one that is playing carries `is-playing`.
- **While something is playing, links within the site swap the page in place**
  instead of loading it: the dock fetches the page, replaces `<div
  class="container">`, updates the title, and the address changes as usual.
  Back and forward work. **With nothing playing, every link is an ordinary page
  load**, so this machinery only runs while someone is listening.
- Anything unexpected (a network error, a page without the usual
  `body > .container`) falls back to loading the page normally. The position
  is kept in `sessionStorage`, so the dock comes back paused where it was: a
  browser will not resume audio on a new page without a fresh click.
- Not intercepted: links to other sites, `target`/`download` links, modifier
  clicks, feeds, audio, Markdown copies, `/embed/`, anything inside an element
  marked `data-no-dock`, and a `#fragment` on the current page.

After a swap the dock re-runs what a page load would have: scripts inside the
new content (the subscribe button), `comments.js` when the page has a thread,
and `podcast.js`'s player setup. Then it fires **`engine:pageswap`** on
`document`, with the new content as `event.detail.root`. **A site script that
sets anything up on load must listen for it too**, or the setup is missing
from every page reached by a swap:

```js
function attach(root) { /* ... */ }
attach(document);
document.addEventListener('engine:pageswap', function (e) { attach(e.detail.root); });
```

The dock's labels are English, or German when `<html lang>` starts with `de`.

## Your own look: `theme.stylesheet` and `theme.script`

Root-absolute paths to files in `public_static/`. The stylesheet is linked
after the engine's `style.css` and the brand colour, so it only has to state
what is different. The engine's classes and custom properties (`--bg`,
`--text-main`, `--border`, ...) are the interface. The script is deferred and
runs on every site page, never in an embed player. Both carry a `?v=` content
hash, and a named file that does not exist stops the build.

This is the supported way to restyle a site. Dropping a `style.css` into
`public_static/` replaces the engine's stylesheet outright, and that site then
silently misses every later change to it.

## Markup reference

```
.contact-sheet[data-season]
  .sheet-head > h2 > a                 "Season 1", links to /seasons/1.html
               dl.sheet-stats > div > dt, dd
  ol.sheet-frames
    li.frame[data-visual][data-dock-*]
      a.frame-link
        .frame-picture > img | .frame-picture.frame-blank > .frame-blank-year, .frame-blank-label
                        .frame-note    (stand-in)
        .frame-number                  "01"
        .frame-title
        .frame-fields > span[data-field]
      button.dock-cue                  (added by player-dock.js)
    li.frame.frame-unexposed > .frame-picture, .frame-number
nav.season-nav > ol > li > a | span[aria-current]
li.frame.is-current > a[aria-current="page"]       (podcast.stage)
.frame-episode, .frame-duration                  episode number, length

article.episode-stage[data-visual]                (podcast.stage)
  .stage-plate > .frame-picture, dl.episode-fields
  .stage-dossier > p.stage-kicker > .stage-episode, .stage-date, .stage-tags
                   h1 (episode page) | h2 > a (list page)
                   p.stage-summary
                   .article-content (episode page) | p.stage-lead, p.stage-actions > a.stage-listen, a.stage-more

.player-dock (.is-playing)
  a.dock-art > img, .dock-main > a.dock-title, .dock-bar > button.dock-back,
  button.dock-play, button.dock-fwd, .dock-progress > .bar, .dock-time,
  button.dock-speed; button.dock-close
body.has-player-dock                   while the dock is open
```
