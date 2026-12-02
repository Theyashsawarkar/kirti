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

> *Kīrti* (कीर्ति) is Sanskrit for renown: a good name, what people hear of you.

**Status: 0.1, early.** Scheduling, publishing, the window and the network
view work. Writing posts by itself from your releases, reading back each
post's reach, and the phone (ekatva) come next: see [PLAN.md](#roadmap).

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

- **Week**: two weeks of your posting days, one lane per site. A post due
  within a day is yellow (you can still skip it), posted is green, held or
  failed is red. Beside the calendar, the picked post as LinkedIn and X show
  it (LinkedIn's "…see more" fold, X's reply), its checks and where it came
  from, with Post now, Move and Skip.
- **Posted**: what went out, with search (any words, any order) and sort.
- **Network**: today's and this week's requests against their limits, then
  everyone, with the accepted founders and recruiters first ("say hello").
- **Ideas**: add a lesson or a note; search and sort what's waiting.
- **Settings**: opens read-only; Edit unlocks the automation level and posts
  a week.

## Keys

| Key | What it does |
|---|---|
| `j` / `k` | Pick the next / previous post in the week |
| `s` | Skip the picked post (asks first) |
| `p` | Post the picked post now (asks first) |
| `m` | Move the picked post to the next free slot |
| `o` | Open the picked post's link |
| `r` | Reload posts, people and ideas |
| `/` | Search the list on this tab |
| `Tab` / `Shift+Tab` | Next / previous tab (Vyom's) |
| `Esc` | Close |

## From the shell

```sh
kirti status                      # what's next, counts
kirti list [words] [--state posted] [--site x] [--sort newest|oldest|soonest|name|name-desc|reach]
kirti add --topic "Vyom 0.13" --text post.txt [--x-text x.txt] --image card.png [--at next|now|draft|"tue 9:00"]
kirti slots                       # the next free slots per site
kirti skip ID… | kirti move ID --at next
kirti publish ID --dry-run        # every step but the last click; the draft is discarded
kirti idea "Lesson: …"            # something to post about later
kirti import [--history]          # the network skill's ledger (contacted.csv)
kirti set KEY [VALUE]             # auto_level, per_week, days, slot.linkedin, slot.x, notice_hours, x_handle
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

1. **Writer**: drafts from new tags, changelog entries and commit lessons,
   with images from each tool's demo mode.
2. **Tracker**: each post's reach after 1 h, 24 h and 7 d; slots learned
   from your own numbers.
3. **Networker**: the daily outreach run from the window.
4. **Phone**: a Kīrti tab in ekatva, and the "posts in 42 min" sheet.

## License

MIT
