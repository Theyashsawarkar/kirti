#!/usr/bin/env python3
"""A made-up store for screenshots and headless tests: stories (LinkedIn + X
versions), reach readings, people and ideas that belong to no one. Writes to
$XDG_DATA_HOME/kirti (point it at a throwaway folder; it refuses the real one).
A world for it also needs KIRTI_NETWORK_TOML (a made-up network.toml with its own data_dir) and
KIRTI_NO_REAL_LEDGER=1, so outreach, import and net-run there can never reach the real ledger."""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kirti import db, paths

real = Path.home() / ".local/share/kirti"
if paths.data_dir().resolve() == real.resolve():
    sys.exit("demo.py: set XDG_DATA_HOME to a throwaway folder first (and KIRTI_NO_REAL_LEDGER=1)")

con = db.connect()


def big_cover():
    """A made-up 2000 x 1047 cover (a plain gradient), the size real covers are: the window must
    fit it, not grow to it (a real cover once made Home 6800 px wide and the panel blank)."""
    import struct
    import zlib
    w, h = 2000, 1047
    rows = b"".join(b"\0" + bytes(v for x in range(w) for v in (40 + x * 60 // w, 44 + y * 30 // h, 70 + x * 80 // w))
                    for y in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")
    out = paths.data_dir() / "demo-cover.png"
    out.write_bytes(png)
    return str(out)


img = os.environ.get("DEMO_IMAGE") or big_cover()
now = datetime.now().replace(minute=0, second=0, microsecond=0)


def at(days, hour):
    return (now.replace(hour=hour) + timedelta(days=days)).isoformat(timespec="minutes")


def story(topic, tool, kind, li, x, state_li, state_x, when_li=None, when_x=None, reach=None, image="", source=None, note=""):
    """reach: ((li views, likes, comments, reposts, curve), (x …)) for posted versions."""
    first = 0
    for site, text, state, when, r in (("linkedin", li, state_li, when_li, (reach or (None, None))[0]),
                                       ("x", x, state_x, when_x, (reach or (None, None))[1])):
        pid = db.add_post(con, topic=topic, site=site, text=text, kind=kind, tool=tool, image=image, state=state,
                          slot=when or "", scheduler="kirti" if state in ("scheduled", "draft", "held") else "external",
                          posted_at=when if state == "posted" else "",
                          url=(f"https://www.linkedin.com/feed/update/urn:li:activity:{7000 + len(tool)}000/" if site == "linkedin" else
                               f"https://x.com/madeup/status/{9000 + len(tool)}") if state == "posted" else "",
                          source=source or {}, story=first)
        first = first or pid
        if r:
            views, likes, comments, reposts, curve = r
            db.update_post(con, pid, metrics=json.dumps({"views": views, "likes": likes, "comments": comments,
                                                         "reposts": reposts, "at": db.now(), "curve": curve}))
        if note:
            db.update_post(con, pid, held_reason=note)


story("Your browser, for agents", "sutradhar", "release",
      "🪡 sutradhar: one extension that lets any AI agent use your real browser, the way you do.\n\nPayments, passwords and OTPs "
      "stay yours: it stops and pings you.\n\n🧩 Chrome, Firefox and Zen\n🤖 Claude Code, Codex, Gemini over MCP\n\n#OpenSource",
      "🪡 sutradhar: any AI agent, your real browser. Payments and passwords stay yours.",
      "posted", "posted", at(-9, 9), at(-9, 20),
      reach=((2140, 71, 12, 6, [[1, 310], [24, 1690], [168, 2140]]), (980, 33, 4, 7, [[1, 420], [24, 880], [168, 980]])),
      source={"repo": "sutradhar", "tag": "v0.1.1"})
story("Mail, Chat and WhatsApp in one terminal", "narada", "release",
      "📬 Mail, Google Chat and WhatsApp in one terminal window, with AI agents allowed to draft (never to send without you).",
      "📬 Mail, Chat and WhatsApp in one terminal.", "posted", "skipped", at(-7, 9), at(-7, 20),
      reach=((1630, 48, 7, 3, [[1, 200], [24, 1250], [168, 1630]]), None), source={"repo": "narada", "tag": "v0.14.0"})
story("Panels that never cover each other", "vyom", "release",
      "🪟 My Wayland panels now behave like windows: one set per workspace, several at once, the keyboard where you expect.",
      "🪟 Vyom 0.13: a panel you open keeps the keyboard, however slow its first frame.", "posted", "posted",
      at(-1, 9), at(-1, 20),
      reach=((1210, 39, 5, 2, [[1, 260], [24, 1210]]), (640, 21, 2, 3, [[1, 300], [20, 640]])),
      image=img, source={"repo": "vyom", "tag": "v0.13.0"})
story("Root and secrets from the phone", "ekatva", "release",
      "🔐 My AI agent asked for root while I was away from my laptop. I approved it from my phone, with my fingerprint.\n\n"
      "That's ekatva 1.0 nightly: the open-source link between my Linux laptop and my Android phone, built so AI agents can "
      "reach me wherever I am.\n\n📱 Root commands from the phone\n🔑 Secrets end to end, never logged\n🛡️ Pentested three "
      "ways\n\n#Linux",
      "🔐 My AI agent wanted root while I was away. I approved it from my phone, with my fingerprint.\n\nekatva 1.0 nightly:\n"
      "📱 root commands, with what each one touches\n🔑 secrets, end to end, never logged",
      "scheduled", "scheduled", at(1, 9), at(1, 20), image=img, source={"repo": "ekatva", "tag": "v1.0.0-nightly.1"})
story("Every pull request in one place", "sangam", "release",
      "🔀 Every pull request across my GitHub accounts, in one tmux popup, with agents allowed to review (never to merge).",
      "🔀 Every PR across my GitHub accounts, one tmux popup. Agents may review, never merge.", "scheduled", "scheduled",
      at(6, 9), at(6, 20), source={"repo": "sangam", "tag": "v2.5.0"})
story("Panels that behave like windows", "vyom", "release",
      "🪟 My Wayland panels now behave like windows. Open the launcher and quick settings side by side, switch workspaces, "
      "come back: each is as you left it.\n\n🧭 A panel belongs to its workspace\n🧩 Several at once, never covering each other",
      "🪟 Vyom 0.13.1: a panel you open keeps the keyboard, however slow its first frame.", "draft", "draft",
      source={"repo": "vyom", "tag": "v0.13.1", "idea": 1})
story("A made-up lesson: naming test fixtures", "", "work",
      "🧪 A made-up lesson: name a test fixture after what it shows, not after the bug that made you write it.",
      "🧪 A made-up lesson: name test fixtures after what they show.", "held", "held")

for i, (name, head, cat, status, score, why) in enumerate([
        ("Mira Placeholder", "Recruiter · a made-up startup", "recruiter", "accepted", 92, "Hiring for your stack (made up)"),
        ("Arlo Example", "CTO · a made-up startup", "founder", "accepted", 88, "Builds what you build (made up)"),
        ("Kaya Sample", "Head of Talent · a made-up company", "recruiter", "hello", 84, "Hires engineers remotely (made up)"),
        ("Nell Fictional", "Founder · a made-up startup", "founder", "sent", 86, "Ships weekly (made up)"),
        ("Remy Madeup", "Engineering manager · a made-up company", "engineer", "sent", 72, "Hiring engineers (made up)"),
        ("Tess Notreal", "Staff engineer · a made-up company", "engineer", "sent", 70, "Writes about systems (made up)"),
        ("@madeup_placeholder_01", "Builds in public · made up", "community", "followed", 66, "Builds tools in public (made up)")]):
    ts = (now - timedelta(days=i + 1)).isoformat(timespec="seconds")
    site = "x" if name.startswith("@") else "linkedin"
    slug = name.lower().replace(" ", "-").lstrip("@")
    con.execute("INSERT INTO people VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"{site}:{slug}", site, f"https://x.com/{slug}" if site == "x" else f"https://www.linkedin.com/in/{slug}-000/", name, head, "a made-up company", cat, score,
                 why, "follow" if site == "x" else "connect", status, "", ts, ts))
# A fuller made-up network for the board: names from no one.
FIRST = ["Zara", "Kian", "Ira", "Omar", "Lena", "Pia", "Sami", "Juno", "Veer", "Isha", "Nico", "Ada", "Maya", "Eli", "Anya",
         "Kabir", "Sia", "Aru", "Bela", "Cyra", "Dhruv", "Esha", "Faiz", "Gia"]
LAST = ["Madeup", "Example", "Sample", "Placeholder", "Fictional", "Notreal", "Imaginary", "Pretend", "Testcase", "Dummy"]
ROLE = {"founder": "CTO · a made-up AI startup", "recruiter": "Tech recruiter · remote-first", "engineer":
        "Staff engineer · distributed systems", "community": "Builds dev tools in public"}
for i, f in enumerate(FIRST):
    cat = ("founder", "engineer", "recruiter", "engineer", "founder", "community")[i % 6]
    status = ("sent", "accepted", "sent", "accepted", "hello", "sent", "accepted")[i % 7]
    ts = (now - timedelta(days=i % 13, hours=i)).isoformat(timespec="seconds")
    slug = f"{f.lower()}-{LAST[i % 10].lower()}"
    con.execute("INSERT INTO people VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"linkedin:{slug}", "linkedin", f"https://www.linkedin.com/in/{slug}-000/", f"{f} {LAST[i % 10]}", ROLE[cat],
                 "a made-up company", cat, 56 + (i * 7) % 38, "Works in your direction", "connect", status, "", ts, ts))
for title, detail, kind, tool, score, src in (
        ("narada v0.15.0", "- WhatsApp groups, read and reply\n- Agents may draft; you approve each send", "release", "narada", 86,
         {"tag": "v0.15.0"}),
        ("kendra v1.6.0 (and 3 release(s) before it)", "- Bento tiles for Wi-Fi, Bluetooth and DND\n- Opens in 40 ms", "release",
         "kendra", 85, {"tag": "v1.6.0"}),
        ("Lesson from ekatva: a socket handed to a helper stops Node reading it",
         "Passing a socket to a child made the parent's reads go silent; keep one owner.", "lesson", "ekatva", 74,
         {"commit": "4e1c2a9"}),
        ("What's new in sangam", "- Review comments inline\n- Counts per account in the tmux bar", "feature", "sangam", 65, {}),
        ("kosha v0.5.4", "- kosha update moves every tool to its latest release", "release", "kosha", 70, {"tag": "v0.5.4"}),
        ("Lesson: a made-up note on keeping commits small", "A made-up lesson, for the demo.", "work", "", 60, {})):
    con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created,source) VALUES(?,?,?,?,?,?,?,?)",
                (title, detail, kind, tool, score, "waiting", db.now(), json.dumps(src)))
# A held idea (it named a made-up word on a private list) and a dropped one, for the Held and Dropped filters.
for title, detail, state in (("Lesson: what a slow export taught me", "A made-up lesson that named something private.", "held"),
                             ("Lesson: tabs or spaces", "A made-up idea that was dropped.", "dropped")):
    con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created,source) VALUES(?,?,?,?,?,?,?,?)",
                (title, detail, "work", "", 50, state, db.now(), "{}"))

if "--big" in sys.argv:   # a year-sized store, to time the window: 3000 stories, 5000 people, 5000 ideas
    kinds = ("founder", "recruiter", "engineer", "community")
    for n in range(3000):
        posted = n % 3 == 0
        first = db.add_post(con, topic=f"Made-up story {n:04d}", site="linkedin", text=f"Made-up words {n}.", tool="vyom",
                            kind="release", state="posted" if posted else "draft", posted_at=at(-(n % 300), 9) if posted else "",
                            commit=False)
        db.add_post(con, topic=f"Made-up story {n:04d}", site="x", text=f"Made-up words {n}.", tool="vyom", kind="release",
                    state="posted" if posted else "draft", posted_at=at(-(n % 300), 20) if posted else "", story=first,
                    commit=False)
    for n in range(5000):
        ts = (now - timedelta(hours=n)).isoformat(timespec="seconds")
        con.execute("INSERT INTO people VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (f"linkedin:madeup-{n:05d}", "linkedin", f"https://www.linkedin.com/in/madeup-{n:05d}/",
                     f"Madeup Person {n:05d}", "Made-up role · a made-up company", "a made-up company", kinds[n % 4],
                     50 + n % 50, "Made up", "connect", ("sent", "accepted", "hello")[n % 3], "", ts, ts))
    con.executemany("INSERT INTO ideas(title,detail,kind,tool,score,state,created,source) VALUES(?,?,?,?,?,?,?,?)",
                    [(f"Made-up idea {n:05d}", "Made up.", "release", "vyom", 40 + n % 60, "waiting", db.now(), "{}")
                     for n in range(5000)])
con.commit()
print(f"demo store at {paths.db_path()}")
