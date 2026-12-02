# Changelog

Newest first. Releases are tags (`vX.Y.Z`) with `version` in plugin.toml.

## Unreleased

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
