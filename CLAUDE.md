# kirti -- notes for agents

A Vyom tool and a command (`bin/kirti`), in its own repo per Vayu's plugin rule (github.com/Theyashsawarkar/vayu, CLAUDE.md "Plugins"). Posts the user's work to LinkedIn and X at the best slots through sutradhar (their own browser), and keeps their network. Plan and design decisions: PLAN.md (local, not in git: it names private things).

- `kirti/cli.py` the command; `kirti/db.py` the store (SQLite, the only writer); `kirti/slots.py` slots + systemd user timers; `kirti/publish.py` the LinkedIn / X recipes; `kirti/sutra.py` one `sutradhar mcp --name kirti` session per run (a `sutradhar call` per step can't work: each call is a new agent that doesn't own the last one's tab); `kirti/harvest.py` ideas from the public tool repos; `kirti/writer.py` drafts through `claude -p` (read-only tools) and the image; `kirti/tracker.py` reach, read-only, from the user's own LinkedIn activity page and X profile; `kirti/icons.py` vector line icons; `kirti/art.py` each tool's cover colour and logo; `kirti/chart.py` the reach chart (Gsk paths, no Cairo); `kirti/panel.py` the Vyom window (Home, Posts, Network, Ideas, Settings; designs in ~/Documents/mockups/kirti-*.html, local) (only imported when Vyom loads the package).
- A post is a story: LinkedIn and X versions share `posts.story`; the window shows and acts on stories.
- The window never changes the store itself: it runs `kirti …` in the background, so timers, the window and agents agree.
- Nothing personal in the repo: no employer, client, hostname or real people. Private words are read at run time (`~/.config/kirti/private.txt`, `~/.config/git/private-patterns`). Demo data: `scripts/demo.py` (made up).
- Tests: `python3 -m unittest discover -s tests` with a fake sutradhar (tests/fake_sutradhar.py), fake claude, gh and chromium, fake systemctl and fake notify-send in a throwaway HOME; they never touch the real browser, timers or screen. `ruff check .` must pass.
- Never test a real post. `kirti publish ID --dry-run` stops before the last click and discards the draft; run it only with the user's OK (it drives their signed-in browser).
- The window: test it in a headless sway (see Vyom's CLAUDE.md) with `XDG_DATA_HOME` pointing at a store made by `scripts/demo.py`, never on the user's screen.
- Every key has a `# keybind: Vyom/kirti | <keys> | <Verb> ...` line in kirti/panel.py and a row in README's key table.
- Every change: a CHANGELOG.md entry; releases are tags with `version` in plugin.toml bumped. The website is generated: `python3 scripts/build-site.py`.
