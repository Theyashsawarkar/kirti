# Changelog

Newest first. Releases are tags (`vX.Y.Z`) with `version` in plugin.toml.

## Unreleased

- LinkedIn: the image is set on the composer's hidden file input once LinkedIn makes it (its Media button often doesn't take the file); the text is read back from the editor as plain text (hashtags become links there), and a draft that doesn't match is thrown away. The editor is emptied first, in case LinkedIn restores an old draft. Checked with dry runs in a real signed-in browser on LinkedIn and X.
- `kirti add --at draft` (and `kirti move ID --at draft`): a post with no slot and no timer.
- First version. `kirti` schedules LinkedIn and X posts at the best free slot (Tuesday to Thursday, 9:00 / 20:00, at most 3 a week per site) with systemd user timers, and publishes them through one sutradhar session in your own browser: the text is read back from the page before the last click; on X a link-only line goes into a reply.
- Veto: a notice 12 h before a post, with Skip; a slot missed by more than 3 h moves to the next one instead of posting late.
- The Vyom window (design "Desk"): Week (calendar, the post as each site shows it, checks, Post now / Move / Skip), Posted, Network, Ideas, Settings (read-only until Edit). Search and sort on every list.
- `kirti import` brings in the network skill's ledger; `kirti idea` notes something to post about, holding a work idea that names anything on your private list.
