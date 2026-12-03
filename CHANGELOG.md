# Changelog

Newest first. Releases are tags (`vX.Y.Z`) with `version` in plugin.toml.

## Unreleased

## 0.4.0 (2026-12-03)

- **Home shows every number at a glance, and every number is a door**: reach, engagement, what needs you, the week's LinkedIn requests against the cap, the accept rate and who to say hello to; reach per day beside the month; the network from request to hello; who says yes by kind; the best posts. A number, a bar, a chart day or a calendar day opens its screen with that filter on (an orange pill shows it, ✕ clears it); `h j k l` walk the tiles and `Enter` opens one.
- **Network is a pipeline board**: Waiting, Accepted, Say hello, Said hello, a card per person; LinkedIn or X, kinds, search and sort; today's and the week's requests against your limits, and **Run today's outreach** (`kirti outreach`: the network skill in your browser through `claude -p`, sutradhar and net.py only, within the limits; it asks first and tells you when it's done). The window reads the network skill's ledger whenever it changes, so new requests show at once.
- Sort on every list (`s`): Posts (needs you first, newest, oldest, A–Z, Z–A, most reach), Network (newest, oldest, A–Z, Z–A, best fit), Ideas.
- Settings work from the keyboard: after `Enter`, `j` / `k` pick a field, `h` / `l` change it, `Enter` toggles, `[` / `]` change section; the field you're on is lit. Network's limits (`kirti net-set`, shared with the network skill's network.toml) and who to reach can be changed; they used to show defaults, read from the wrong place. The daily run's switch waits for Save like everything else (it used to install the timer at once, and Discard didn't undo it).
- While X's posting recipe is off, an X version offers Post on X by hand (copies the text, opens X) and Mark posted (`kirti mark-posted`), instead of Post now turning it into "failed".
- Fixes found by pressing every button (`scripts/ui_walk.sh`, on a private headless screen with everything faked): Next slot could move a post earlier; "Skip X? It will go out." now says it won't; opening Kīrti on a tab left the tab bar on Home; the +/− buttons were drawn askew; an empty idea and a link that isn't there yet now say why nothing happened.
- The mode pill shows the conch (needs Vyom with picture icons in the pill).

## 0.3.0 (2026-12-02)

- The window, rebuilt from the chosen designs (~/Documents/mockups/kirti-*.html): Home (reach, engagement, posts out, network; the month's calendar with a popover per day; reach per day for each site, drawn as vectors; best posts), Posts (a cover per story with each version's state icon and time or reach; a sheet that shows a version as its site does, switches LinkedIn / X with Tab and acts on this version or both with `b`), Network (today's outreach, say hello, worth a reply on X, people cards and a sheet per person), Ideas (minimal cards with each tool's logo; a sheet with what happened, its sources and what it becomes) and Settings (seven sections, read-only until Enter, Ctrl+S saves, changes marked until saved). Line icons for every state, drawn as vectors in their meaning colour; each tool's cover uses its colour and logo from its repo.
- Stories: a post's LinkedIn and X versions share a `story` id (older rows are paired by topic on first open); `kirti add` and the writer make pairs; `approve` and `skip` take several ids.
- `kirti track`: reach, likes, comments and reposts for each posted version, read in one visit each from your LinkedIn activity page and your X profile (read-only; matched by the post's opening words); the daily run does it too. Each reading adds a point to the version's curve.
- `kirti drop`, `later`, `restore` for ideas; `kirti hello` marks a hello you sent; settings `tool_gap_days` and `tools_off` steer the daily run.

- Redesigned window, with vim keys. Week is a two-week strip of small days (a dot per site, coloured by state) over an agenda (Up next, Waiting for you, Posted lately), beside the picked post shown as its site shows it, with its checks and actions. Every list has a cursor (the near-white pill). Keys follow Vayu's grammar (Vyom's NORMAL / INSERT modes, Space leader, `?` help, palette): j / k, gg / G, Enter, `/`, `v` other site, `[ ]` weeks, Space p (post actions), Space s (sort), Space g (go to), Space y (copy), Space a i, Space e e. `scripts/keybinds.py` writes the keybind lines from kirti/vim.py.
- X publishing is off: on 2026-12-02 a post went out with a stray warm-up key, X's /compose/post opened the home page's inline composer, and typing after Enter garbled the text. Kīrti refuses X posts until the recipe is fixed; post on X by hand.
- The window is the size of every other centred Vyom panel (`[vyom] width x height`, 900 x 520 by default, times the scale), on every tab: the preview headings are shorter, the actions stack, the calendar scrolls inside its own rounded glass. It used to set its own 1240 x 760.
- A proper logo: a conch (śaṅkha), blown to announce, its sound going out. The window shows it (drawn as a vector at its size) and, in Settings, the verse. Screenshots in the README and on the website. The window opens on the next post due, not a draft.

## 0.2.0 (2026-12-02)

- The writer. `kirti harvest` turns new tags (one idea per tool, however many tags), the CHANGELOG's Unreleased notes (one per tool per week) and commits with a `Lesson:` line into scored ideas; only public repos under your account are read. `kirti write ID` drafts the LinkedIn and X posts with `claude -p` in that repo (read-only tools, your voice file), checks lengths, the link and your private list, gives the writer one more try when something's wrong, and holds a draft that guesses at your own experience. The image is a screenshot the writer picks, or a 1600x900 card rendered from the post in headless Chromium.
- `kirti approve`, and `kirti auto` (`--install`: a daily 10:30 timer): harvest, then write the best idea when the week has room, one a day at most, skipping tools posted about in the last two weeks. Written posts are scheduled at least `notice_hours` out, so the Veto notice always comes first.
- The window: drafts wait under the calendar ("Waiting for you") with Approve (`a`) and Skip; each tool idea has Write.
- LinkedIn: the image is set on the composer's hidden file input once LinkedIn makes it (its Media button often doesn't take the file); the text is read back from the editor as plain text (hashtags become links there), and a draft that doesn't match is thrown away. The editor is emptied first, in case LinkedIn restores an old draft. Checked with dry runs in a real signed-in browser on LinkedIn and X.
- `kirti add --at draft` (and `kirti move ID --at draft`): a post with no slot and no timer.
- First version. `kirti` schedules LinkedIn and X posts at the best free slot (Tuesday to Thursday, 9:00 / 20:00, at most 3 a week per site) with systemd user timers, and publishes them through one sutradhar session in your own browser: the text is read back from the page before the last click; on X a link-only line goes into a reply.
- Veto: a notice 12 h before a post, with Skip; a slot missed by more than 3 h moves to the next one instead of posting late.
- The Vyom window (design "Desk"): Week (calendar, the post as each site shows it, checks, Post now / Move / Skip), Posted, Network, Ideas, Settings (read-only until Edit). Search and sort on every list.
- `kirti import` brings in the network skill's ledger; `kirti idea` notes something to post about, holding a work idea that names anything on your private list.
