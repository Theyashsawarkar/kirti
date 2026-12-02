# kirti

<!-- identity -->
<p align="center">
  <img alt="kirti logo" src="assets/logo.svg" width="120">
</p>

<p align="center">
  <b>मृत्युः सर्वहरश्चाहमुद्भवश्च भविष्यताम् ।<br>
  कीर्तिः श्रीर्वाक्च नारीणां स्मृतिर्मेधा धृतिः क्षमा ॥</b><br>
  <i>Among the feminine qualities, I am renown (kīrti), fortune and speech, memory, intelligence, steadfastness and forbearance.</i><br>
  <sub>Bhagavad Gītā 10.34</sub>
</p>
<!-- /identity -->

**Your posts and network, on time, on their own.** Kīrti turns what you
build into LinkedIn and X posts, puts each one out at the hour it reaches the
most people, through your own browser (signed in as you, with
[sutradhar](https://github.com/Theyashsawarkar/sutradhar)), and keeps the
people you reach in one place. A [Vyom](https://github.com/Theyashsawarkar/vyom)
window shows the week, what went out and who answered.

<p align="center">
  <img alt="Kīrti's Week tab: two weeks of Tuesday-to-Thursday slots, one lane for LinkedIn and one for X, posted ones green, the next one yellow, a held one red, a draft waiting below; beside it the picked post as LinkedIn and X show it, with its image, then its checks and Post now, Move and Skip" src="assets/screenshots/week.png" width="100%">
</p>

> *Kīrti* (कीर्ति) is Sanskrit for renown: a good name, what people hear of you.

**Status: 0.2, early.** Scheduling, publishing, the window, the network view
and the writer work: Kīrti finds what's new in your public tool repos and
drafts the posts itself. Reading back each post's reach and the phone
(ekatva) come next: see the [roadmap](#roadmap).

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

- **A week of posts.** Posts go out on the days and at the hours you choose
  (Tuesday to Thursday, 9:00 on LinkedIn and 20:00 on X by default), at most
  three a week per site, one per day. `kirti slots` shows the next free ones.
- **Veto by default.** A notice 12 hours ahead says what goes out and when,
  with Skip on it. Do nothing and it goes.
- **Your own browser.** Posts go out through sutradhar in the browser you're
  signed in to: no API keys, no paid API, nothing logging in as you. The
  text is checked in the page before the last click.
- **X's ways.** A link in an X post cuts its reach, so a line that is only a
  link comes out of the post and goes in a reply under it.
- **A slot the laptop slept through** isn't posted late at night: Kīrti
  moves it to the next free slot and tells you.
- **The network.** The people you reached on LinkedIn and X, who accepted,
  and who to say hello to (you write that message yourself; Kīrti never does).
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

Design "Desk": one large panel with five tabs.

- **Week**: on the left, two weeks as small days (a dot per site, green
  posted, red held; today ringed) over the agenda: Up next, Waiting for you
  and Posted lately, with the near-white cursor on the picked post. On the
  right, that post as its site shows it (LinkedIn's "…see more" fold, X's
  reply), its checks, where it came from and its other-site twin, with Post
  now, Next slot and Skip (or Approve for a draft).
- **Posted**: what went out, with search (any words, any order) and sort.
- **Network**: today's and this week's requests against their limits, then
  everyone, with the accepted founders and recruiters first ("say hello").
- **Ideas**: add a lesson or a note; search and sort what's waiting.
- **Settings**: opens read-only; Edit unlocks the automation level and posts
  a week.

<p align="center">
  <img alt="The Network tab: today's and this week's requests against their limits as rings, then each person with their headline, the accepted ones marked 'say hello'" src="assets/screenshots/network.png" width="49%">
  <img alt="The Ideas tab: a box to add a lesson, search and sort, then ideas found in the tool repos, each with its score and a Write button" src="assets/screenshots/ideas.png" width="49%">
</p>
<p align="center">
  <img alt="A card the writer made for a post: the vyom logo, the headline 'Panels that behave like windows' and three short points, on graphite glass" src="assets/screenshots/card.png" width="49%">
  <img alt="The Settings tab, read-only until Edit: how automatic (Off, Ask, Veto, Full), posts a week, the slots, then the logo and the verse" src="assets/screenshots/settings.png" width="49%">
</p>
<p align="center"><sub>The window's screenshots use <code>scripts/demo.py</code>: made-up posts, people and ideas.</sub></p>

## Keys

Vim keys, the same grammar as every Vayu tool: the window opens in NORMAL
mode, `i` (or `/` on a list) types in the box, `Esc` comes back, and Space is
the leader (`?` shows every key, `Space Space` the palette).

| Key | What it does |
|---|---|
| `j` / `k` | Move to the next / previous post (Week) or row (Posted, Network, Ideas) |
| `gg` / `G`, `Ctrl+d` / `Ctrl+u` | Jump to the first / last, move 5 down / up |
| `Enter` | Open the post's link or the person's profile; on Ideas, write the idea |
| `o`, `Space o o` | Open the post's link or the person's profile |
| `v` | Switch to the same post on the other site (LinkedIn / X) |
| `[` / `]` | Show the two weeks before / after |
| `/` | Search the list (any words, any order) |
| `Space p a` | Approve the picked draft (it gets the next free slot) |
| `Space p n` | Post the picked post now (asks first) |
| `Space p m` | Move the picked post to the next free slot |
| `Space p s` | Skip the picked post (asks first) |
| `Space p w` | Write the picked idea's posts |
| `Space a i` | Add an idea |
| `Space y t` / `Space y l` | Copy the post's text / link |
| `Space s n`, `s o`, `s a`, `s z`, `s b` | Sort newest, oldest, A–Z, Z–A, best |
| `Space g w`, `g p`, `g n`, `g i`, `Space ,` | Go to Week, Posted, Network, Ideas, Settings |
| `Space e e` | Edit the settings (they open read-only) |
| `H` / `L`, `Tab` | Previous / next tab (Vyom's) |
| `q`, `Esc` | Close |

## From the shell

```sh
kirti status                      # what's next, counts
kirti list [words] [--state posted] [--site x] [--sort newest|oldest|soonest|name|name-desc|reach]
kirti add --topic "Vyom 0.13" --text post.txt [--x-text x.txt] --image card.png [--at next|now|draft|"tue 9:00"]
kirti slots                       # the next free slots per site
kirti skip ID… | kirti move ID --at next
kirti publish ID --dry-run        # every step but the last click; the draft is discarded
kirti idea "Lesson: …"            # something to post about later
kirti harvest [repo…]             # new tags, changelog notes and lessons, as ideas
kirti write ID [--at draft]       # draft an idea's posts, then follow the auto level
kirti approve ID…                 # a draft gets the next free slot
kirti auto [--install|--uninstall] # the daily run (harvest + write the best idea)
kirti import [--history]          # the network skill's ledger (contacted.csv)
kirti set KEY [VALUE]             # auto_level, per_week, days, slot.linkedin, slot.x, notice_hours, x_handle,
                                  # repos, harvest_days, write_min_score
```

## How sure is "on its own"?

| Level | What happens |
|---|---|
| `off` | Nothing is posted. |
| `ask` | Every draft waits for your Approve. |
| `veto` (default) | Scheduled on its own; a notice 12 h ahead lets you skip it. |
| `full` | Posted with no notice; a daily digest says what went out. |

Whatever the level, a post the privacy check flags is held for you.

## Files

- `~/.local/share/kirti/kirti.db`: posts, people, ideas, settings (SQLite).
- `~/.config/kirti/voice.md`: how you write; the writer follows it (made on first use).
- `~/.config/kirti/private.txt`: words a work post must never carry (one per
  line); `~/.config/git/private-patterns` is read too.
- `~/.config/systemd/user/kirti-*.timer`: one per scheduled post (and its notice).
- `~/Pictures/posts/<topic>-<date>/`: post images, kept outside any repo.

## How it works

`kirti add` writes the post and two user timers (`kirti-publish-ID.timer`,
`kirti-notice-ID.timer`). At the slot, systemd runs `kirti publish ID`, which
opens one `sutradhar mcp` session, opens LinkedIn's or X's composer in a
background tab, attaches the image, types the text, reads it back from the
page, then posts and records the link. Controls are found by their names,
never by remembered positions. The window reads the same store and changes
it through the same command, so the window, timers and agents always agree.

## Roadmap

1. ~~**Writer**~~: done in 0.2. Next: images from each tool's demo mode.
2. **Tracker**: each post's reach after 1 h, 24 h and 7 d; slots learned
   from your own numbers.
3. **Networker**: the daily outreach run from the window.
4. **Phone**: a Kīrti tab in ekatva, and the "posts in 42 min" sheet.

## License

MIT
