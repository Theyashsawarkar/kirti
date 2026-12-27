# Changelog

Newest first. Releases are tags (`vX.Y.Z`) with `version` in plugin.toml.

## Unreleased

- **Kīrti's work can go through sutradhar's job queue** (`kirti set queue on`; off by default, and off nothing changes). Posts, the daily run and outreach then run one after another in the one browser, and a job that fails is tried again by the queue:
  - **A post that stops before its Post click keeps its slot** and goes out at the next try. Until now it became `failed` or got a new time. What a post was is stored with its claim, so an `unsure` one stays `unsure`.
  - **After the click nothing is tried again**: the post is `unsure` and you're asked. Kīrti doesn't put an `unsure` post out again by itself under the queue, not even when your profile doesn't show it: it tells you.
  - **Three hours late** it moves to another day and says why; the third time it's `failed` and you're told.
  - **`kirti enqueue --due`**, at login and in the daily run, queues every post that is past its slot and still scheduled.
  - **Post now** and **Post again** queue the post for this minute.
- **The timers run `kirti enqueue`**, which does what they did before while the switch is off. Installed units are rewritten by themselves.

- **Posts dated in the first days of a new month go into X's scheduler again.** X leaves the month before on the page after turning it, with our month's first days greyed out in it, and Kīrti took that dead button: 1 and 3 January were refused (they kept Kīrti's own timer). It now takes the one that can be pressed.

- **"click: FAILED" on the Post click no longer means "never clicked", in so many words.** sutradhar looks at the page after a click and can answer FAILED though the click went out. A rule in Kīrti said such a post was never clicked and could be tried again. It never fired (it looked for the words at the start of a line, where they never were), so no post went out twice because of it; one small change to the message would have woken it. The rule is gone: only a refusal by the user counts as "not clicked". The click also carries `once`, so sutradhar won't repeat it by itself (from its next version).

- **One browser, one run at a time.** Two posts due the same minute each opened a browser, and the first to finish closed its own under the other's Post click (2026-12-26). Now Kīrti asks sutradhar for the browser, which opens one at most and outside the job, and runs take turns (up to 20 minutes; after that the post is tried again later).

- **"Posted" needs proof, and a post that never came out goes out by itself.** Three LinkedIn posts were clicked but never appeared, two of them stored as posted: Kīrti left the page 4 seconds after the click, while LinkedIn was still sending the picture, and its browser ended with the job. Now it waits up to a minute for LinkedIn's own "View post", and a post it can't find is `unsure`. `kirti check` (30 minutes later by itself, and in the daily run) looks at the profile: found, it's posted; missing in two looks 20 minutes apart, both reading back past the click, it goes out again. An empty or short page proves nothing. The same for posts left in X's or LinkedIn's own scheduler.

- **The daily run hands the coming week's posts to X's and LinkedIn's own schedulers** (`kirti sync`, up to 5 stories a day), so they go out with the laptop off. One a site doesn't take keeps Kīrti's timer. LinkedIn moved its schedule button into "Post options"; Kīrti finds it in both places.
- **X link replies go out again**: X calls the button "Reply" there, Kīrti looked for "Post". The click is stored first; after it a reply is only looked for, never sent twice.

- **LinkedIn's scheduler is believed only when LinkedIn says so.** It sends the picture for about 7 seconds after the click; Kīrti left after 3.5, and three posts it stored as scheduled weren't there. It now waits for "Post scheduled", else reads LinkedIn's scheduled list (to its end: its heading's count is wrong). The daily run and `kirti check` compare that list with Kīrti's: a post that isn't in it goes back on Kīrti's timer and still goes out.

## 0.26.2 (2026-12-15)

- `kirti move` takes a story's other versions to the same minute: with varied posting times on, they used to land on the same day at their own varied time (X up to 75 minutes from LinkedIn), breaking the one-time rule.

## 0.26.1 (2026-12-15)

- `kirti rewrite` keeps the story's blog category even when the blog stage answers another one: code pins it, the model doesn't choose it. With vishvakarma 0.18.1 (code, list markers, commit hashes and "comment out" no longer refused), the gates stop refusing honest stories.

## 0.26.0 (2026-12-15)

- `kirti rewrite ID [--take-over]`: writes a story again, whole, with the staged skills, keeping its day and blog address; holds its versions while it writes and puts them back exactly on any failure (crash-safe); refuses a story partly out, listed, or due within 13 hours.
- The staged writer hardened from two reviews: facts anchored to the idea's commits or the published story, every cover field checked for truth and privacy, the draw shared by both platforms, counts taken from the story.

## 0.25.0 (2026-12-15)

- Writing in stages (`writer = staged`): facts (tattvabodha) → a fair draw (anvikshiki) → the blog post (kathashilpa) → titles and covers (akarshan) ∥ the posts (sukti), each checked by its skill's script and kept in the story's bundle.
- `kirti learn` (weekly) and `kirti research` (monthly), each with `--install`: learning from reach slowly, research kept as hypotheses that never edit a skill.
- A human pace (sahaja): post times vary on quarter hours around the slot, outreach volume and start time vary, quiet days.

## 0.24.0 (2026-12-15)

- Skills load from vishvakarma, never copied (`kirti doctor` lists them); a story's bundle with content hashes, provenance and `stale()`/`verify()`.

## 0.23.0 (2026-12-15)

- Each place gets its own titles and picture (akarshan): 4:5 LinkedIn and X covers, a 16:9 blog cover, a 1200 × 630 link preview, search and preview titles; percentages up front, exact figures in the middle.

## 0.22.0 (2026-12-15)

- Blog series (the AWS stories are one), and covers may show the shares the facts prove.

## 0.21.1 (2026-12-14)

- LinkedIn scheduling no longer fails for the first days of next month: its calendar shows them greyed out at the end of this month, and `schedule_linkedin` clicked that disabled copy instead of turning the page.
- Two tests that scheduled "next" broke after 22:00, when the 12-hour notice for tomorrow 10:00 is already past; they use a slot two days ahead.

## 0.21.0 (2026-12-14)

- **Covers lead with a hook and the chart that proves it** (look "8c", chosen after the infographic rounds). The story's most striking true number is set huge on a wall tinted toward the hook's mood, with the hook title under it; the chart on the panel turned toward you draws the claim (a 81-minute CI run where the database dies at minute 12 and the rest fall like dominoes). No code, no raw screenshots.
- **Colour carries the mood**, from the theme's meaning colours: red when something broke or was at risk, yellow when stuck or waiting, green for a win, peach for a gotcha. Green otherwise only marks the payoff: the near-white chip ("Fixed: …") and the "now" bars.
- `kirti/infographic.py`: six chart types (bars, timeline, cascade, ticks, flow, compare) and a guard. Every number on a cover must be in the story's facts or blog post (positions on a chart excepted, numbers written as words counted); a story whose cover breaks this is held (no proper cover, no slot).
- The writer gives each story a `cover` (big, sub, title, mood, fix, chart) and is told how to pick a hook (before → after, the tiny cause, the reveal, the question, the gotcha, the hunt, the worst day, the domino).
- `kirti covers --hooks DIR` draws given hooks; `--queued` also redoes stories already on a site or the blog, and pushes the blog post again with its new cover. A blog post written again unchanged counts as up.
- Text on a cover shrinks to its column instead of running into the chart.

## 0.20.0 (2026-12-14)

- **A cover for every story, the real work as its subject** (`kirti/cover.py`, the look chosen after five rounds of options: "weight and light", in Vayu's Spatial style). The front panel turns toward you in space with light on its top edge: the story's own screenshot or picture when it has one, else its blog post's real code, config or log block (set in the theme's colours, sized to fill the panel), else its facts. Another real screen of the tool waits far behind; a flat glass card carries the tool's logo, the headline, one line from the story and a green chip for what's now done. Every font and picture is inlined (Inter and JetBrains Mono ship in assets/fonts, OFL).
- The writer gives every story a `chip` and its cover this way; `kirti covers` (`--chips FILE`, `--dry-run`) makes them again for stories not yet up or in a site's queue.
- `spread` never touches a post in a site's queue.

## 0.19.1 (2026-12-14)

- Scheduling on the sites, from the first real runs: X's picker is driven by its labels (the composer is hidden from the page tools; focused, Enter or Space opens it); its button reads "Post / Schedule" once a time is set and a layer covers it (clicked through); LinkedIn's clock is found by its icon (once a post is queued it's only a count). A send click the page refuses counts as never clicked, so the post gets Kīrti's timer back at once.
- A skipped post is drawn as clearly as any other (it was faded); its pills say it's skipped.
- The window walk-through never uses the real blog.

## 0.19.0 (2026-12-14)

- **In the cloud.** `kirti sync` (`--dry-run` fills every dialog, then discards) puts scheduled stories on the sites' own schedulers: the blog post is pushed dated its day (the blog builds it at its address at once and lists it from that day), then the X and LinkedIn posts are scheduled on X and LinkedIn themselves, with the blog link, so they go out with the laptop off. A version in a site's queue leaves Kīrti's timer just before the last click (never both); a failure keeps the timer. The daily run marks them posted once they're on your profile. X's scheduler is treated like LinkedIn's (`x` scheduler): moving or editing it is done there.
- **Times picked for reach:** X and LinkedIn both at 10:00 by default (one story, one moment; the blog is listed from 00:05).
- **X's new design (2026-12-14):** X dropped the page hooks Kīrti used. The composer (a textarea in `[role=dialog][data-composer] form`), the image upload (one upload, a preview "Preview of …"; the character ring is no longer taken for an upload in progress), the Post button and reading posts on the profile (for links and reach) all work on the new page, and still on the old one. One tab per run: retries no longer pile up composers.
- LinkedIn's scheduler: the day is picked in its calendar (its Date box ignores typing), the time is typed, and "Posting at …" is read back before Confirm.

## 0.18.2 (2026-12-14)

- Fewer stories held for nothing: the writer copies real snippets from the files, or gives an example the text calls an example (never a made-up one passed off as real); a guess is only a claim about your experience, actions or reasons the files don't show, not an example marked as one or an explanation that follows from the code; in a work brief, "I" for the work it describes is yours.

## 0.18.1 (2026-12-14)

- The writer's brief keeps first person to what the facts show you did, gives no motive, need or past moment the facts don't, and states the takeaway as what the change shows. Stories told as a person were being held for guessing at your experience.

## 0.18.0 (2026-12-14)

- **One story, one burst, every time.** A story's blog post goes live at 09:00, its X post at 09:01, its LinkedIn post at 09:02, the same day (`slot.x` and `slot.linkedin` default to 09:01 and 09:02; a `kirti-blog-<id>` timer a minute before the first post puts the blog post live). Never a blog post one day and its posts days later.
- A story with no blog post gets no slot (when the blog repo is set): it stays a draft or held, with why.
- `kirti move` moves the story's other scheduled version to the same day, at its own time.

## 0.17.1 (2026-12-14)

- Fix: 0.17.0's brief said "Write to one developer", and the prompt travels as an argument to `claude -p`, where Kīrti's own check refuses any argument naming the Write tool (the writer may only read). Reworded; the check stays.

## 0.17.0 (2026-12-14)

- **Copywriting in the writer's brief**: the hook is the most surprising concrete thing; specifics, the real command or number; strong verbs and no filler; LinkedIn in short paragraphs for a phone; blog titles that make a promise the post keeps; an ending that gives a takeaway, never a call for likes or a question; a release told as the one change that matters, the rest under "Also in this release".
- More AI-sounding words send a draft back: moreover, furthermore, in conclusion, crucial, pivotal, streamline, foster, showcase, "in the world of", "when it comes to", embark.

## 0.16.2 (2026-12-14)

- Post and idea cards keep their title to one line, ending in … (the whole title shows when you point at it, and in the post), so every card in a row is the same height.

## 0.16.1 (2026-12-14)

- Fix: the cursor didn't show on a Home tile marked Watch or Needs you (its coloured edge hid the cursor's ring), so h j k l seemed to skip it. The edge is now the tile's border and the ring shows over it.
- The Network card is one stop for the cursor, like the tiles (Enter opens Network; a number still opens its column with a click).

## 0.16.0 (2026-12-14)

- **The calendar shows three months**: this one and the next two, each with its name. On a smaller panel they scroll inside the card.
- **Network** shows Sent, Accepted, Said hello and On X as numbers, then each of the last five weeks as a pair of bars (requests sent, accepted), and says how many accepted are waiting for a hello. Watch while someone is.
- **Who says yes** is a small card per kind of person with their accept rate; the kind that says yes most is tinted green, a kind asked 10 times or more with no yes shows in yellow.
- **Best posts** are the three covers that reached the most people, each with its rank, its reach, the tool, and a bar showing how LinkedIn and X split it.

## 0.15.0 (2026-12-14)

- **Home: is it going well, at a glance.** The reach chart is replaced by six tiles: Reach, Engagement, New people, Reach per post, Posting and Hellos waiting. Each shows LinkedIn and X side by side, as two numbers and as two lines on one chart (smooth, with a soft fill and a dot on today), a line on how it compares (with the 30 days before, or a goal such as 2% engagement), one plain sentence, and a corner that says Good, Watch or Needs you. A tile that needs you moves to the front and gets a coloured edge. Enter opens what's behind a tile.
- `scripts/ui_walk.sh` takes `WALK_RES` (the headless screen's size).

## 0.14.1 (2026-12-14)

- Fix: a blog post that needs a cover (the blog refuses a published post without one) failed Kīrti's build check when a story was written or revised, so the story was held or the change refused. The check now builds with the story's cover, or a stand-in before the image is made.

## 0.14.0 (2026-12-14)

- **A story goes out on one day.** Its LinkedIn version at 9:00 and its X version at 20:00 on the same day, both sending people to the same blog post. Days are picked per story (spread with a free day between stories, then the week's other days, then the next week), and `kirti spread` puts a story's versions back together.
- **Told like a person.** Every prompt (write and revise) now carries a storytelling brief: start inside the problem, what was tried, the real cause, the fix, what changed, the one thing worth taking away; the blog post reads like a good engineering blog, and LinkedIn and X are the same story cut short. The default voice file says the same.
- **AI-sounding drafts go back.** A draft whose posts or blog use words like "delve", "unlock", "seamless", "game-changer", "here's the thing", "Thoughts?", or em dashes is sent back to the writer with what to change.

## 0.13.0 (2026-12-14)

- **Every day of the week, spread out.** Posts go out on any day now (`days` defaults to all seven, `per_week` to 7), not crammed into Tuesday to Thursday. A new post takes the first day of the week with a free day on each side; when the week has no such day left it takes any free day of the week; a full week passes to the next. So a week fills Mon, Wed, Fri, Sun, then Tue, Thu, Sat.
- **`kirti spread`** (`--dry-run` to see it first) lays the scheduled posts out again that way, in their order. Posts due within the Veto notice keep their slot.
- A post sent early holds the day it went out, not its old slot.

## 0.12.1 (2026-12-10)

- **No pager.** A list is only its cards: the pager under it is gone, and its room goes to one more row of cards. Ctrl+F / Ctrl+B (PgDn / PgUp) still turn the page, and j / k past the last card still go on to the next.

## 0.12.0 (2026-12-10)

- **Pages that fill the panel.** Posts, Network and Ideas show a page of cards at a time, as many as the panel has room for (measured from the laid-out page, and again when it goes full screen or back), so a full-screen Network column holds 11 people, not 6. Under the cards, a pager says where you are, "Page 2 of 337 · 6–10 of 1681", with ‹ › to turn it. Show more and Show earlier are gone.
- **Ctrl+F / Ctrl+B** turn the page (also PgDn / PgUp); the cursor keeps its place on the page. j / k past a page's end, G and gg still go there too.

## 0.11.4 (2026-12-10)

- **Esc goes back a step.** What Enter opened from Home (a filtered Posts or Network screen, a post), Esc leaves, back on Home with the same tile picked, so Who Says Yes → Founders → Esc lands on Founders again. A post opened from Home goes back in one Esc. With nowhere left to go back to (Home, or a tab you chose yourself), Esc closes the panel; q always closes it.
- q and Esc are never dropped while a page is still building.
- The window walk-through presses Esc after every Home tile and checks it comes back to that tile.

## 0.11.3 (2026-12-10)

- **Home's keys go where you look.** h j k l now move to the nearest thing that way on screen. Before, every tile of the bottom cards counted as one row, so l walked down the Who Says Yes bars like j, and j from the calendar jumped to the last best post. Now j and k walk a card's own rows (bars, best posts), h and l cross to the card beside, landing on the row level with you, and j from the calendar lands on the first best post.

## 0.11.2 (2026-12-10)

- **Calmer post cards.** Each card is its picture in a 2:1 frame (whole, never cropped, sized from the card's real width, so it stays big on a full-screen panel), then a quiet line (the tool, and when it goes out or its reach), the title in a softer off-white at a lighter weight with room between lines, and a soft pill per version. Nothing sits on the picture any more; cards are soft glass, and the one you're on is brighter glass instead of a hard white ring.
- The window walk-through's stand-in for Vyom takes the confirm dialog's new arguments.

## 0.11.1 (2026-12-10)

- **When, said plainly.** A post card's line says when its next version goes out the way a person says it, with the date: "tomorrow · Fri 11 Dec", "in 3 days, this week · Sun 13 Dec", "in 5 days, next week · Tue 15 Dec", "in 13 days · Wed 23 Dec", "next month · …". Its pills carry the date too ("16 Dec 09:00"; the second version on the same day shows only its hour), and so do a post's LinkedIn / X tabs ("Tue 15 Dec 09:00").
- Post cards take their height from their width, so a picture stays big at any panel size; a long tool name is cut with … instead of pushing past the card.

## 0.11.0 (2026-12-10)

- **Keys, made plain.** `Tab` / `Shift+Tab` switch the pages (Home, Posts, Network, Ideas, Settings); `H` / `L` step through the page's own sections, the row under the tabs: Posts' All, Needs you, Coming up, Posted and Skipped; Ideas' filters; Network's kinds; Home's month; Settings' sections; in an open post, its LinkedIn and X versions. `h j k l` move as before. `f`, `[` and `]` still work, unlisted. The footer says `Tab tabs` and each page's `H L`. Needs Vyom 0.14.1 for the footer.
- Pressing `L` twice quickly moves two sections: keys that only change the view are no longer dropped while a page is still building.
- Fix: post cards are all one height (a third of the page). A lone row stretched a card with a picture to the whole page.

## 0.10.4 (2026-12-10)

- Fix: Home's Best posts stretched each post's picture into a long thin strip across the row. Each is a small rounded picture now (64 × 40), the same in every row.

## 0.10.3 (2026-12-10)

- Every question the window asks before acting (Post now, Skip, Post again, Mark posted, Read reach, Run outreach, Save anyway, Discard) is Vyom 0.14's dialog in the middle of the panel, with the post named and its button saying what it does; Skip, Post again, Save anyway and Discard are red. With an older Vyom it asks as before.

## 0.10.2 (2026-12-10)

- Fix: while a post was being published (Post now, or its slot), the Posts page went blank: there was no icon for "posting". It has one now, and a state without an icon shows a plain dot instead of breaking the page.

## 0.10.1 (2026-12-10)

- Fix: a post's own picture (a wide 16:9 cover from a brief) was cropped on its card in Posts, and the badges and title covered its edges. Cards now show the whole picture, between the badges and the title, with rounded corners.

## 0.10.0 (2026-12-10)

- **A hello to everyone who accepts.** Each daily outreach first finds who accepted your requests (your newest LinkedIn connections, matched against the ledger) and sends each one a short, personal message: thanks, and one true line about their post, product or role. Never a job or referral ask, a link or the same text twice; checked by the network skill's `net.py hello` before it's logged; once per person; at most `hellos_per_day` a day (default 10, in Settings → Network and `kirti net-set`). Needs vishvakarma 0.12.0's network skill.
- The Network board's Accepted and Say hello columns are one: **Accepted: hello next**.

## 0.9.1 (2026-12-10)

- Fix: a `# ` comment in a blog post's code block (a shell comment) was taken for a title line, and the story was held.

## 0.9.0 (2026-12-10)

- **Changes in words.** `kirti revise ID "what to change"`: Kīrti's writer changes only what you ask, reading the story's own brief or repo and its facts, and every text goes through the same checks as a new story (links, lengths, the private list, the blog build). A scheduled version keeps its slot; a skipped, held, failed or draft one is scheduled again, so a veto plus a change request is one step (`--keep` leaves it as it is). `--blog` lets it change the blog post too: one that's already out is updated in place, with the same link and its first date.
- The Veto notice says how to change a post: ask any agent, or `kirti revise ID`.

## 0.8.1 (2026-12-10)

- Fix: a store made before 0.8.0 didn't get the wins table, so writing a story failed at its last step (nothing was saved). The store's version is raised, so it's added on the next start.

## 0.8.0 (2026-12-10)

- **Stories from your work.** `kirti idea "What happened" --file report.html --image chart.png` hands Kīrti a brief: the files are copied into a private folder (an HTML report also as plain text), and the writer reads only that folder and tells the story blog first, never naming the employer, client, product, repo, IDs or internal URLs. Every public text is still checked against your private list. Briefs score 70, so the daily run writes them first. A work idea without a brief is still written by hand.
- **Wins.** Each story the writer drafts leaves its achievements and their real numbers as private notes for your résumé and profiles: `kirti wins` (search, tag, sort, `--export md|json`), `kirti win` to note one by hand, `kirti win-drop`.
- `kirti blog ID --live` puts a story's blog post up now; its LinkedIn and X posts keep their slots.

## 0.7.2 (2026-12-08)

- As each blog post goes live, Kīrti starts your website's deploy (`site_repo`, default Theyashsawarkar/theyashsawarkar.dev, its site-aws.yml), so its Blog page lists the post within minutes; the site also rebuilds hourly. Empty `site_repo` turns it off; a failure never holds the post.

## 0.7.1 (2026-12-08)

- Fix: a post the daily run found on your profile (it "may have gone out") kept its old slot's timer; the timer is taken down now.

## 0.7.0 (2026-12-08)

- **X goes out on its own again.** A new recipe opens X's own share link with the post's text in it, so nothing is typed into X's editor (typing garbled posts and once sent a stray key). The image is attached and its upload waited for, the text is read back before Post, and the blog link goes as a reply under the post the same way. `KIRTI_X_ENABLED=0` turns it off (then X is posted by hand, as before).
- **Retries.** A post that fails before its Post click (no browser, a slow page, a hiccup) is tried again after 20, 40 and 60 minutes; only then is it failed and you told.
- **No browser open:** Kīrti opens your default browser and waits for sutradhar to connect.
- **Loose ends, every day:** the daily run finds a post that "may have gone out" on your profile (and marks it posted), sends an X link reply that didn't go, and fills in a post's own link when it wasn't found (LinkedIn's activity page changed: its links are now read from the analytics links).
- The daily run tells you when claude isn't working (signed out: `claude setup-token`).

## 0.6.3 (2026-12-08)

- Fix: `kirti publish` (or Post now) on an X version while X is posted by hand only printed the hint; its blog post wasn't put live first, so a hand post could link a page that isn't there yet. It goes live first now, as at the slot.

## 0.6.2 (2026-12-08)

- Fix: the daily run thought every repo was private and wrote nothing, because `gh` lives in Homebrew (/home/linuxbrew/.linuxbrew/bin), also missing from a timer's PATH. Kīrti now adds Homebrew's bin too, when it exists.

## 0.6.1 (2026-12-08)

- Fix: the daily timers couldn't find sutradhar (and on some machines claude): systemd runs them with a PATH that has no ~/.local/bin, so a timed post, the reach check and outreach would fail with "sutradhar isn't installed". Kīrti now adds ~/.local/bin to the end of its PATH when it starts.

## 0.6.0 (2026-12-08)

- **Blog first.** The writer drafts a blog post with every story (500 to 1500 words, a category of the blog's, links only to the tool and your repos), and the LinkedIn and X posts become short and direct (LinkedIn under 1200 characters) and end with the blog post's link. When the story's first version is due, Kīrti writes the post into the blog repo (`blog_repo`, default ~/personal/vanmaya), builds it, commits, pushes, and waits until its page answers; only then is anything clicked. A blog post that won't go live holds that version and tells you; the other version finds it live and doesn't push again. A post the blog's builder refuses is held when it's written. `kirti blog ID` shows it, `--body FILE` replaces it while it's a draft; `kirti show` names it. Stories without a blog repo work as before.
- **The network grows every day.** `kirti outreach --install`: the network skill daily at 11:30 (a systemd timer), told to use the day's whole allowance on LinkedIn and X. New limits: about 100 new people a week on each site, 15 a day (`linkedin_per_week` 100, `linkedin_per_day` 15, new `x_per_week` 100, `x_per_day` 15), editable in Settings.

## 0.5.1 (2026-12-07)

- Fix: the window opened as a blank blur when a post had a real-size cover. A picture asked for its image's own width (2000 px), Home grew to 6800 px, wider than the panel, and sway showed nothing. Covers now fill the room they're given (`Fill`), the Best posts thumbnail stays a small square, and the demo store makes a full-size cover so `scripts/ui_walk.sh` measures one.

## 0.5.0 (2026-12-07)

An agni-pariksha (four perfectionist reviewers: UI/UX, code, robustness, security, then a tester who tried to break it) ran ten rounds until all five signed off on one commit: 186 problems fixed, with tests (47 → 264).

**Safety**
- A post is never left "posting": if sutradhar dies, the run is killed (Ctrl-C, systemd) or anything fails, the post becomes failed (before the Post click) or the new **unsure** state after it ("Kīrti may have posted #N: check your profile"). Unsure posts are never retried by accident (`publish/move --again`; `mark-posted` takes them; the window offers "It went out" and "Post again"). Rows left by dead runs are recovered on the next run.
- Two runs can't both post one post, and one idea can't be written twice (atomic claims; ideas show "Writing…").
- The sutradhar session has one reader: a timed-out answer can't be taken by the next call; a dead sutradhar is reported at once. Stop and failures are read from sutradhar's own report, never from page text.
- `kirti track` never holds the store locked while the browser runs; reach is saved per site; post matching is closest-first and ignores very short openings.
- A post is armed before it's stored as scheduled; systemctl, git and gh calls time out.

**Security**
- Outreach's Claude gets only the network skill's folder (read), its data folder (read/write), `net.py` and 13 named sutradhar tools (no eval_js, cookies, clipboard…), no other MCP servers, settings, hooks or skills.
- The writer has no shell and reads only the repo it writes about; Kīrti puts the commits in the prompt.
- The privacy check works with `~/.config/git/private-patterns` (regexes), checks the card's text too, catches secrets (tokens, keys, e-mails, home paths) in every public text, matches `@handles`, and holds every draft when there's no private list. Held ideas are visible (Ideas › Held, `kirti ideas --state held`) without showing the private word.
- The store is private (0700/0600); the window opens only LinkedIn and X links; the card's logo is an image, not inline SVG; public-repo checks keep dotted names and expire after a week.

**Behaviour**
- Settings are checked against one table (`kirti set --help` lists them); bad times (past, 25:00) are refused before anything is stored; "no free slot" is a clear error.
- `kirti auto` puts an idea it can't write off for a week and tries the next; `later` means a week; ideas with no tool count; "this week" is the coming week.
- Harvest compares tag dates in local time (tags made on GitHub were missed); each idea's card has its own image.
- Network import skips bad ledger rows and dedupes by action; the Veto notice's Skip skips its own story only.
- Every CLI error is "kirti: …" on stderr with exit 1; `kirti --help` is grouped with examples; `approve` takes failed posts; `import --folder` replaces the one-off `--history`.

**Round 2 (the reviewers again: fixes of the fixes)**
- A written story goes in whole: both slots are chosen before any timer starts; if one version can't be scheduled, both are held with the reason, so nothing is lost or posted twice. A killed write no longer leaves its idea "writing"; a write ends within 22.5 minutes.
- `kirti publish ID --again` posts now. A post being published belongs to its run (pid + process start time, not the clock); a run whose claim was taken never clicks Post.
- Timers run `kirti publish --timer ID-SLOT` and post only a post still scheduled for that slot; older unit templates are rewritten on the next run; failing to remove a timer is reported.
- While X publishing is off, X versions are posted by hand: a gentle reminder at their slot, then `kirti mark-posted`.
- Outreach runs net.py only through `kirti net-run` (Kīrti's network.toml, no `--config`, files only in the data folder); every file tool of the writer and outreach is limited to its folders.
- `kirti add` and `kirti publish` check for private words and secrets too; held ideas show ••• (CLI and window); bad private patterns can't crash or hang the check; phone numbers count as secrets.
- Migrations run once in a write transaction; harvest never holds the store while git runs; `list --sort reach` works; LIKE wildcards match as themselves; ideas are ordered as the daily run picks them, everywhere.
- Window: a post's actions sit in a full-width footer and no sheet overflows (the walk checks 48 sheets); long commands are never killed from the window; covers name each version when they differ; X by hand shown as such; footer keys and banners follow the Ideas filter; the status strip never covers the page; an editable X handle in Accounts; no edit mode where nothing is editable; empty searches name search and filter.

**Round 3**
- The daily run puts an idea off only for its own trouble (no repo, private repo, unusable answer); out of time leaves every idea for tomorrow; claude down (offline, signed out, timed out) stops after one try. It writes first, then reads reach with the time left (up to 5 min); its unit allows 40 minutes (older units updated on the next run).
- A write paused by a suspend isn't taken for dead (judged by pid, start time and command line, not the clock); a run that finds its idea taken over holds its story instead of scheduling a copy; leftover claims are cleaned up, also from the window, and Restore works on a stuck "writing" idea.
- The window's Post now / Post again under Vyom's systemd service aren't mistaken for an old timer; an unwritable units folder no longer breaks unrelated commands.
- A post's keys do exactly what its buttons show; "Both versions" offers only what both can do (Tab picks one for the rest). Held work ideas hide generic words like the CLI. No empty status band. "Restore" everywhere. X's preview uses the graphite card.

**Round 4**
- Kīrti never posts or moves a post scheduled outside it (LinkedIn's own scheduler): `publish`/`move` refuse and say to change it there or `mark-posted` it once out; `--take-over` hands it to Kīrti after you cancel it there; `skip` says it only stops tracking; the window offers only Mark posted.
- An idea on which claude times out twice is put off a week instead of stalling the daily run; after 3 quiet daily runs a gentle notice says so.
- A reach reading cut short still closes Kīrti's tab; an unwritable units folder makes skip/move say so instead of a traceback.
- "Mark both posted" asks first when a version failed or may not be out; a dropped idea's sheet says what Restore does.

**Tester round (a perfectionist tester used and broke it end to end)**
- Posts can be edited: `kirti edit ID [--text TEXT|FILE|-] [--topic] [--both] [--force]` re-checks length and privacy and keeps the slot; in the window an editor sheet with a live length and privacy check, Ctrl+S saves, "Save anyway" when held.
- auto_level off means nothing is posted, not even posts scheduled before: at its slot such a post is held with a gentle notice; switching to off says how many are paused. Veto notices follow the level.
- The window stays fast on a year of data (5000 people, 5000 ideas, 3000 stories): moving the cursor rebuilds nothing, lists build a page at a time with Show more, search waits for a pause, keys pressed during a slow build are dropped; `scripts/demo.py --big` and timing budgets in ui_walk (page 500 ms, cursor 50 ms, search 150 ms).
- Fail closed and say why: an unreadable private list holds everything; a broken network.toml stops outreach, net-run, net-set and import (no silent fallback to the default ledger folder); a damaged, read-only or busy store is one line, not a traceback; `kirti list | head` ends quietly.
- Stopping outreach stops its claude run too; `write --at` is checked before claude runs; `net-set` keeps limits in range and order; timeouts count against an idea only with claude's full time, once a day.
- `list`/`ideas` take several words; `set` alone lists settings; the Veto notice lists versions in time order; `track`, failed `move` and empty `import --folder` say what really happened; posts in LinkedIn's scheduler are marked in the list and on covers.
- Home's middle row is walked left to right; the idea sheet says what happens next at your level; demo data uses obviously made-up names, README screenshots re-taken.

**Round 6**
- G, gg, Ctrl+d and Ctrl+u are instant on a year of data: lists build a window of cards around the cursor (Show earlier / Show more); the walk times them (50 ms).
- Changing notice_hours or the level re-arms only the notices, never a working publish timer; a post whose timer is gone is held and said.
- An edit landing while a post is being published is read and checked again, so what goes out is what's stored; edits never land on a post being posted.
- While the private list can't be read, held ideas are hidden whole; such holds say "Kīrti can't read your private list".
- Outreach doesn't wait on what claude left running, and stops it. Kīrti says when it uses the network skill's default ledger folder; `KIRTI_NETWORK_DIR` picks one; `KIRTI_NO_REAL_LEDGER=1` (tests, the walk) refuses the default; `net-run` gives net.py the same folder.
- The demo data no longer carries a real work story (README screenshots re-taken); Network's meters turn yellow over their limits; a key dropped during a slow build says so; `kirti edit --text -` without stdin or with non-UTF-8 says so.

**Round 7**
- A post edited over and over while Kīrti is posting it is held (approve gives it a new slot), with a notice, instead of silently not going out.
- Stopping `kirti net-run` no longer leaves its temporary copy of the network config behind; outreach stops only claude's own process group, never one that reused its pid.
- After closing a post, idea or person on a long list, the card you picked is back in view; a page rebuild no longer moves the cursor to the first card.
- Release ideas read "Release: narada v0.15.0" in the window, so every idea title starts the same way.

**Tester round 2**
- A post's timer that finds the store busy, read-only or damaged retries a busy one, then sends an urgent notice instead of failing silently; a post still scheduled hours after its slot is held with a notice on the next run.
- If `kirti outreach` is killed outright, its claude stops too (it holds the lock and gets a parent-death signal), so no second outreach starts beside it.
- Several Kīrti processes opening a store from an older version at once no longer fail with "database is locked".
- Ideas are found by the words their cards show ("release narada"), in the window and `kirti ideas`.
- Closing the editor goes back to the story it came from; "Both versions" offers "Edit both" side by side; `kirti edit --topic` changes the whole story's topic and says so.
- `kirti doctor` reports an unreadable private list once; turning Kīrti off says how many posts in LinkedIn's own scheduler still go out there.

**Round 10**
- After a suspend or a long sleep, Kīrti no longer holds posts its own timers are about to post or move: only a post whose own timer ran for that slot and still couldn't post it is held, with a notice.
- How long Kīrti waits for a busy store can be set with `KIRTI_BUSY_SECONDS` (default 10); the test suite runs twice as fast.
- When outreach can't start because its lock is held, it says which process holds it.

**Window**
- No overflow on a first run (empty store); search fields are dark glass pills; the add box is readable; bars have no outline; held/unsure are yellow, red only for failed.
- Footer hints follow open sheets; status messages have their own pill; every button with a key shows it; new keys `Space m h`, `Space m p`, `Space p r`, `v`, `t`, `R`, Ctrl+S, Ctrl+U; `/` starts a fresh search.
- Reach chart has a scale, a legend and "Read reach now"; empty states say what to do; rates show "—" with nothing to count; Accounts comes from `kirti doctor`; About shows the real store path.
- The window's logic lives in `kirti/model.py`, with tests; the walk checks widths on an empty store.
- README up to date with new screenshots; `AGENTS.md` points to `CLAUDE.md`; the verse's full meaning.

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
