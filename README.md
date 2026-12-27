# kirti

<!-- identity -->
<p align="center">
  <img alt="kirti logo" src="assets/logo.svg" width="120">
</p>

<p align="center">
  <b>मृत्युः सर्वहरश्चाहमुद्भवश्च भविष्यताम् ।<br>
  कीर्तिः श्रीर्वाक्च नारीणां स्मृतिर्मेधा धृतिः क्षमा ॥</b><br>
  <i>I am all-devouring death, and the source of all that is yet to be; among the feminine qualities, I am renown (kīrti), fortune and speech, memory, intelligence, steadfastness and forbearance.</i><br>
  <sub>Bhagavad Gītā 10.34</sub>
</p>
<!-- /identity -->

**Your posts and network, on time, on their own.** Kīrti turns what you
build into LinkedIn and X posts, puts each one out at the hour it reaches the
most people, through your own browser (signed in as you, with
[sutradhar](https://github.com/Theyashsawarkar/sutradhar)), and keeps the
people you reach in one place. A [Vyom](https://github.com/Theyashsawarkar/vyom)
window shows every number at a glance (reach, what needs you, who answered)
and opens each one.

<p align="center">
  <img alt="Kīrti's Home: six numbers in a row (reach over 30 days, engagement, posts that need you, requests this week, the accept rate, people to say hello to), reach per day for LinkedIn and X with a scale, the month with a mark per post, the network from request to hello, who says yes by kind, and the best posts" src="assets/screenshots/home.png" width="100%">
</p>

> *Kīrti* (कीर्ति) is Sanskrit for renown: a good name, what people hear of you.

**Status: 0.7.** Scheduling, blog-first publishing on LinkedIn and X (X through its
share link, nothing typed, the blog link as a reply), retries, the writer, the
reach tracker, the network board and the window work; the phone (ekatva) and
the bar capsule come next: see the [roadmap](#roadmap).

## Contents

- [What it does](#what-it-does)
- [Install](#install)
- [The window](#the-window)
- [Keys](#keys)
- [From the shell](#from-the-shell)
- [How sure is "on its own"?](#how-sure-is-on-its-own)
- [Files](#files)
- [How it works](#how-it-works)
- [Roadmap](#roadmap)
- [License](#license)

## What it does

- **One story, one burst.** Each story goes out on one day in three
  places, minutes apart: its blog post goes live at 09:00, the X post
  linking it at 09:01, the LinkedIn post linking it at 09:02. A story with
  no blog post gets no slot; moving one version moves the story. Stories
  take every day of the week, spread out with a free day between them
  first, then filling the week, then the next week. `kirti slots` shows the
  next free days, `kirti spread` lays out what's scheduled again.
- **Veto by default.** A notice 12 hours ahead says what goes out and when,
  with Skip on it. Do nothing and it goes.
- **Changes in words.** `kirti revise ID 'make the hook sharper'` (or ask
  any agent to): the writer changes only that, from the story's own files
  and facts, every text is checked again, and a scheduled post keeps its
  slot; a skipped one is scheduled again. `--blog` changes the blog post too,
  even one that's out (same link, same date).
- **Your own browser.** Posts go out through sutradhar in the browser you're
  signed in to: no API keys, no paid API, nothing logging in as you. The
  text is checked in the page before the last click.
- **X's ways.** A link in an X post cuts its reach, so a line that is only a
  link comes out of the post and goes in a reply under it.
- **A slot the laptop slept through** isn't posted late at night: Kīrti
  moves it to the next free slot and tells you.
- **Blog first.** Every story is also a blog post on your blog
  ([Vāṅmaya](https://github.com/Theyashsawarkar/vanmaya), the `blog_repo`
  setting): the whole story, with the problem, the fix and the code. When the
  story's first post is due, Kīrti commits and pushes the blog post, waits
  until its page answers, and only then posts on LinkedIn and X, which stay
  short and direct and carry its link (on X, as a reply under the post: links
  in a post cut its reach). A blog post that won't go live holds
  the post and tells you. Once it's live, your website (`site_repo`) rebuilds,
  so its Blog page lists it within minutes. `kirti blog ID` shows it; `--body FILE` replaces it.
- **The network.** The people you reached on LinkedIn and X, who accepted,
  and a hello to each one who accepts: the daily outreach sends them a short,
  personal LinkedIn message (about their post, product or role; never an ask,
  a link or a template), once, at most `hellos_per_day` a day (default 10).
  `kirti outreach --install` runs the network skill every day at 11:30, aiming
  at about 100 new people a week on each site (15 a day).
- **It writes them.** `kirti harvest` reads your public tool repos (new tags,
  the CHANGELOG's Unreleased notes, commits with a `Lesson:` line) and turns
  them into scored ideas, one per tool. `kirti write ID` has Claude Code
  (`claude -p`, read-only tools, in that repo) draft both posts in your voice
  (`~/.config/kirti/voice.md`), citing where each claim comes from. Kīrti then
  checks the lengths, the link and your private list, and holds a draft that
  guesses at your own experience. The image is a screenshot the writer picks,
  or a card made from the post.
- **The daily run.** `kirti auto --install` runs at 10:30: harvest, then write
  the best idea if the week has room (one a day at most, never about a tool
  posted in the last two weeks). At Veto its posts are scheduled at least 12 h
  out, so the notice always comes first.
- **Ideas.** Note a lesson from work or anything worth a post. A work idea
  that names anything on your private list is held, never posted.
- **Stories from your work (briefs).** Hand Kīrti what happened and the
  files that show it: `kirti idea "What happened" --file report.html --image
  chart.png` (you, or any agent that finished the work). The files are copied
  into a private folder; the writer reads only that folder and tells the story
  the way you'd tell it at a meetup: the problem, how it was found, the fix,
  the real numbers, never the employer, client, product, repo, IDs or internal
  URLs. Every public text is checked against your private list before it can
  be posted. The image you give (cleaned of names and IDs) is the story's
  picture and the blog post's cover. Briefs score high, so the daily run
  writes them first; `kirti blog ID --live` puts the blog post up at once,
  while the posts keep their slots.
- **Wins.** Every story leaves its wins behind: the achievements and the real
  numbers in it, as private notes for your résumé and profiles (they may name
  your employer; they are never posted). `kirti wins` searches and sorts
  them, `kirti wins --export md` prints them for a résumé, `kirti win "…"`
  notes one by hand.

## Install

Needs Python 3.11+, [Vyom](https://github.com/Theyashsawarkar/vyom) 0.13+ for
the window, [sutradhar](https://github.com/Theyashsawarkar/sutradhar) with its
extension in your browser, and systemd's user manager for the timers.

```sh
git clone https://github.com/Theyashsawarkar/kirti ~/.local/share/vyom/plugins/kirti
ln -s ~/.local/share/vyom/plugins/kirti/bin/kirti ~/.local/bin/kirti
kirti set x_handle <your X handle>
kirti doctor
```

Open the window with `vyom kirti`.

## The window

Five pages (`vyom kirti`, or Super+p on Vayu), the same size as every Vyom
panel. A post is a **story** with two versions, LinkedIn's long one and X's
short one; each version keeps its own time, state and reach, and you act on
one or both.

- **Home**: every number at a glance, posts and network side by side. Six
  numbers (reach over 30 days, engagement, posts that need you, LinkedIn
  requests this week, the accept rate, people to say hello to), reach per
  day for each site beside the month, the network from request to hello,
  who says yes by kind (founders, recruiters, engineers, builders) and your
  best posts. **Every number, bar, chart day and calendar day opens its
  screen with that filter on**: the accept rate opens Network on Accepted,
  the Founders bar the founders who accepted, a day on the chart the posts
  out that day. The filter shows as an orange pill; ✕ clears it.
- **Posts**: one cover per story: its image (or its tool's colour and logo),
  two badges with each version's state icon and its time or reach, and the
  title. Enter opens the story on its LinkedIn version, as LinkedIn shows it
  ("…see more" marked); `Tab` switches to X; `b` switches between acting on
  this version or both: Approve, Post now, Next slot, Skip, Edit. A failed
  version offers **Try again** (the next free slot); one that may have gone
  out (the run stopped after its Post click) offers **It went out** and
  **Post again** (asks first). If X posting is turned off
  (`KIRTI_X_ENABLED=0`), an X version offers **Post on X by hand** (the text is
  copied and X opens) and **Mark posted**.
- **Network**: a pipeline board, left to right as a connection moves:
  Waiting, Accepted: hello next (the next outreach greets them), Said hello. Today's and this week's
  requests against your limits, **Run today's outreach** (the network skill
  in your browser, within those limits; it asks first), LinkedIn or X (`v`),
  a kind filter (`f` or `t`), search and sort. A sheet per person with why Kīrti picked
  them, the note you sent and the timeline.
- **Ideas**: one small card per idea (its tool's logo, a kind icon, a star on
  top picks, a short title), filtered by Waiting, Written, Held and Dropped
  and by kind. The sheet shows what happened, its sources and what it
  becomes; Write drafts both versions. **Held** ideas name something on your
  private list: they show with those words hidden, and Restore or Drop.
- **Settings**: Automation (Off, Ask, Veto, Full, the daily run), Schedule,
  Writer (which tools, the gap between posts about one tool), Network (the
  limits the network skill keeps, and who to reach), Privacy (your private
  words, as a count only), Accounts (what `kirti doctor` checked, and your X handle: `Enter` types it), About. Read-only until `Enter` (About has nothing to change); then
  `j` / `k` pick a field, `h` / `l` change it, `Enter` toggles, `[` / `]`
  change section, `Ctrl+S` saves, `Esc` discards.

Every list has search (any words, any order; `Ctrl+U` clears it) and sort
(`s`). What the window says shows above the footer and passes after a few
seconds; a failure stays longer, in red.

State icons: a check-circle is posted, a calendar scheduled, a clock goes
out within a day, a pencil a draft, a pause held, a question mark "may have
gone out: check", a slashed circle skipped.
Hover any icon for its word.

<p align="center">
  <img alt="Posts: covers in three columns, each with LinkedIn and X badges showing a state icon and a time or the reach" src="assets/screenshots/posts.png" width="49%">
  <img alt="A story open on its LinkedIn version: the post as LinkedIn shows it, the When and Checks sections, and 'LinkedIn only / Both versions' above the actions" src="assets/screenshots/sheet.png" width="49%">
</p>
<p align="center">
  <img alt="Network: the week's requests against the limits and Run today's outreach, then a board with three columns, Waiting, Accepted: hello next and Said hello, a card per person" src="assets/screenshots/network.png" width="49%">
  <img alt="Ideas: small cards with each tool's logo, a kind icon and a short title" src="assets/screenshots/ideas.png" width="49%">
</p>
<p align="center">
  <img alt="An idea open: a banner in the tool's colour, what happened with its sources, and what it becomes, with Write both versions" src="assets/screenshots/idea.png" width="49%">
  <img alt="Settings, read-only: the four automation levels as cards and the steps a post takes at Veto" src="assets/screenshots/settings.png" width="49%">
</p>
<p align="center"><sub>The screenshots use <code>scripts/demo.py</code>: made-up posts, people and ideas.</sub></p>

## Keys

Vim keys, the same grammar as every Vayu tool: NORMAL mode, `/` searches,
`Esc` comes back, Space is the leader (`?` shows every key, `Space Space`
the palette).

| Key | What it does |
|---|---|
| `h` `j` `k` `l` | Move between Home's tiles, covers, cards, the board's columns and people (Settings: sections; editing: `j` `k` field, `h` `l` change) |
| `gg` / `G`, `Ctrl+d` / `Ctrl+u` | Jump to the first / last, two rows down / up |
| `Enter` | Open the tile, post, person or idea (Settings: start editing, then toggle; on a number it moves on) |
| `Tab` / `Shift+Tab` | The next / previous page: Home, Posts, Network, Ideas, Settings (`Ctrl+1`…`Ctrl+5` jump) |
| `H` / `L` | The previous / next section of this page, the row under the tabs: Posts' All, Needs you, Coming up, Posted, Skipped; Ideas' filters; Network's kinds; Home's month; Settings' sections; in a post, its LinkedIn and X versions |
| `v` | Switch LinkedIn / X: a post's other version, or Network's board |
| `b` | In a post: act on this version or both |
| `Ctrl+F` / `Ctrl+B` | Show the next / previous page of a list (Posts, Network, Ideas; also `PgDn` / `PgUp`). A page holds as many cards as the panel has room for |
| `Esc` | Go back one step: close the sheet (Settings while editing: discard changes), or leave a screen Home opened, back on the same tile; with nowhere to go back to, close the panel |
| `o`, `Space o o` | Open the post's link or the person's profile (only LinkedIn and X links open); a written idea: its story |
| `/` | Search this page anew (`Ctrl+U` clears the search while typing; `Esc` keeps it) |
| `t` | The next kind (Network, Ideas) |
| `s` | The next sort |
| `R` | Read reach now from your own pages (asks first) |
| `Space r` | Run today's outreach (asks first) |
| `Space p a`, `p n`, `p m`, `p s` | Approve (a failed one: try again), post now, next slot, skip (this version or both) |
| `Space p e` | Edit the post's text (this version or both): the count and private-word check update as you type; `Ctrl+S` saves (a scheduled post keeps its slot), `Esc` stops typing, `Esc` again discards (asks if changed) |
| `Space p r` | Restore: a skipped post (as a draft), a dropped or held idea, or one whose write stopped |
| `Space p w`, `p d`, `p l` | Ideas: write both versions, drop, later |
| `Space m p` | Mark the post as posted (you posted it by hand, or it went out) |
| `Space m h` | Mark that you said hello to the picked person |
| `Space a i` | Add an idea (in the box: `Enter` adds, `Shift+Enter` a new line, `Esc` cancels) |
| `Space y t` / `Space y l` | Copy the post's text / link |
| `Space g h`, `g p`, `g n`, `g i`, `Space ,` | Go to Home, Posts, Network, Ideas, Settings |
| `Space e e` | Edit the settings (again: save) |
| `Ctrl+S` | Settings: save |
| `q` | Close |

## From the shell

```sh
kirti status                      # what's next, counts
kirti list [words] [--state posted] [--site x] [--sort newest|oldest|soonest|name|name-desc|reach]
kirti add --topic "Vyom 0.13" --text post.txt [--x-text x.txt] --image card.png [--at next|now|draft|"tue 9:00"]
kirti slots                       # the next free slots per site
kirti approve ID… | kirti skip ID… | kirti move ID --at next   # approve also retries a failed one
kirti publish ID --dry-run        # every step but the last click; the draft is discarded
kirti publish ID --again          # post one marked unsure again (look on the site first)
kirti move ID --again [--at WHEN] # move one marked unsure, once you checked it isn't out
kirti track                       # read each posted version's reach from your own pages (read-only)
kirti harvest [repo…]             # new tags, changelog notes and lessons, as ideas
kirti write ID [--at draft]       # draft an idea's posts (both versions), then follow the auto level
kirti idea "Lesson: …"            # something to post about later
kirti idea "What happened" --file report.html [--file notes.md] [--image chart.png]
                                  # a brief: a story from your work, told from these files (kept private)
kirti ideas [words] [--state waiting|held|writing|written|dropped|all] [--sort score|newest|oldest|name|name-desc]
kirti drop ID… | kirti later ID… | kirti restore ID…   # restore checks a held idea again
kirti hello linkedin:<slug>       # mark that you said hello yourself (the outreach greets the rest)
kirti mark-posted ID… [--url URL] # you posted it yourself (X by hand)
kirti revise ID "what to change" [--blog] [--keep]
                                  # the writer changes the story as you say; checked again, a skipped
                                  # version scheduled again (--keep leaves it), --blog the blog post too
kirti blog ID [--body FILE] [--live]  # the story's blog post (it goes live before the story is posted); replace it;
                                  # --live puts it up now (the posts keep their slots)
kirti wins [--search W] [--tag T] [--sort newest|oldest|title|title-desc] [--export md|json]
                                  # your wins: achievements and the numbers behind them (private)
kirti win "…" [--metric M]… [--tag T]… [--day D] | kirti win-drop ID…   # note or drop one by hand
kirti outreach [--install|--uninstall] # today's outreach: the network skill in your browser, within your limits
kirti net-set KEY VALUE           # the network skill's limits: linkedin_per_day, linkedin_per_week, linkedin_per_run,
                                  # x_per_day, x_per_week, notes_per_month, hellos_per_day, min_score, categories
kirti auto [--install|--uninstall] # the daily run: harvest, read reach, write the best idea
kirti enqueue ID-SLOT|auto|outreach|--due   # what the timers run: a job in sutradhar's queue (setting `queue`), else the work itself
kirti import [--network CSV]      # the network skill's ledger (contacted.csv)
kirti import --folder DIR [--topic T] [--tool T] [--kind K] [--linkedin STATE@WHEN[@sched]] [--x STATE@WHEN[@sched]]
                                  # a post made by hand before Kīrti (linkedin.txt / x.txt and its image)
kirti set KEY [VALUE]             # auto_level, per_week, days, slot.linkedin, slot.x, notice_hours, late_grace_hours,
                                  # harvest_days, write_min_score, tool_gap_days, tools_off, x_handle, github_owner,
                                  # repos, blog_repo, queue (`kirti set --help` lists each one's range)
kirti doctor                      # check what Kīrti needs (the window's Settings → Accounts reads it)
```

## How sure is "on its own"?

| Level | What happens |
|---|---|
| `off` | Nothing is posted. |
| `ask` | Every draft waits for your OK (Approve). |
| `veto` (default) | Scheduled on its own; a notice 12 h ahead lets you skip it. |
| `full` | Posted with no notice. |

Whatever the level, a post the privacy check flags is held for you.

When something goes wrong, Kīrti handles it itself where it safely can:

- **No browser open:** it opens your default browser and waits for sutradhar to connect.
- **A failure before Post is pressed** (a slow page, a hiccup, no browser): the post is tried again
  after 20, 40 and 60 minutes; only then is it failed and you told.
- **Post pressed but not confirmed:** it's marked "may have gone out" and never posted twice; the
  daily run looks for it on your profile and marks it posted when it's there.
- **X's link reply didn't go out, or a post's own link wasn't found:** the daily run finishes it.
- **The laptop was off at a slot:** it posts within `late_grace_hours`, else moves to the next slot.
- **The blog post won't go live:** the version is held and you're told; nothing links a missing page.
- **claude isn't working** (signed out, offline): the daily run tells you; `claude setup-token` makes
  a long-lived sign-in for unattended runs.
- **With `kirti set queue on`** (off by default; needs a sutradhar with `sutradhar job`): posts, the daily run
  and outreach go through sutradhar's job queue, one after another. A post that fails before Post is pressed
  keeps its slot, and the queue tries it again after 1, 5, 15 and then every 30 minutes. Later than
  `late_grace_hours` it moves to another day and you're told why; the third time it's failed. A post that may
  have gone out is only posted again when you say so. At login Kīrti queues what is due and was missed.
- **Timers** find sutradhar, claude and gh even with systemd's bare PATH.

## Files

- `~/.local/share/kirti/kirti.db`: posts, people, ideas, wins, settings (SQLite).
- `~/.local/share/kirti/briefs/idea<N>/`: a brief's files (private, 0700); the writer reads only these.
- `~/.config/kirti/voice.md`: how you write; the writer follows it (made on first use).
- `~/.config/kirti/private.txt`: words a work post must never carry (one per
  line); `~/.config/git/private-patterns` is read too.
- `~/.config/systemd/user/kirti-*.timer`: one per scheduled post (and its notice).
- `~/Pictures/posts/<topic>-<date>/`: post images, kept outside any repo.

## How it works

`kirti add` writes the post and two user timers (`kirti-publish-ID.timer`,
`kirti-notice-ID.timer`). At the slot, systemd runs `kirti enqueue ID-SLOT`, which
publishes the post, or gives it to sutradhar's job queue when `queue` is on. Publishing
opens one `sutradhar mcp` session, opens LinkedIn's or X's composer in a
background tab, attaches the image, types the text, reads it back from the
page, then posts and records the link. Controls are found by their names,
never by remembered positions. The window reads the same store and changes
it through the same command, so the window, timers and agents always agree.

## Roadmap

1. ~~**Writer**~~: done in 0.2. Next: images from each tool's demo mode.
2. ~~**Tracker**~~: done in 0.3 (`kirti track`, read from your own pages).
   Next: slots learned from your own numbers.
3. **Networker**: the daily outreach run from the window.
4. **Phone**: a Kīrti tab in ekatva, and the "posts in 42 min" sheet.

## License

MIT
