#!/usr/bin/env python3
"""A made-up store for screenshots and live tests: posts, people and ideas
that belong to no one. Writes to $XDG_DATA_HOME/kirti (point it at a
throwaway folder; it refuses the real one)."""
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kirti import db, paths

real = Path.home() / ".local/share/kirti"
if paths.data_dir().resolve() == real.resolve():
    sys.exit("demo.py: set XDG_DATA_HOME to a throwaway folder first")

con = db.connect()
img = os.environ.get("DEMO_IMAGE", "")
mon = date.today() - timedelta(days=date.today().weekday())


def at(days, hm):
    h, m = hm.split(":")
    return datetime.combine(mon + timedelta(days=days), datetime.min.time()).replace(hour=int(h), minute=int(m)
                                                                                     ).isoformat(timespec="minutes")


LI = ("🔐 My AI agent asked for root while I was away from my laptop. I approved it from my phone, with my "
      "fingerprint.\n\nThat's ekatva 1.0 nightly: the open-source link between my Linux laptop and my Android "
      "phone, built so AI agents can reach me wherever I am.\n\nWhat's new:\n\n📱 Root commands from the phone.")
XT = ("🔐 My AI agent wanted root while I was away. I approved it from my phone, with my fingerprint.\n\n"
      "ekatva 1.0 nightly:\n📱 root commands, with what each one touches\n🔑 secrets, end to end, never logged\n"
      "\nhttps://ekatva.example.dev/")
src = {"repo": "ekatva", "tag": "v1.0.0-nightly.1", "commits": 4}
db.add_post(con, topic="sutradhar: your browser, for agents", tool="sutradhar", site="linkedin", text="🪡 sutradhar…",
            state="posted", slot=at(1, "09:00"), posted_at=at(1, "09:00"), url="https://example.org/1", image=img)
db.add_post(con, topic="sutradhar: your browser, for agents", tool="sutradhar", site="x", text="🪡 sutradhar…",
            state="posted", slot=at(1, "20:00"), posted_at=at(1, "20:00"), url="https://example.org/2", image=img)
db.add_post(con, topic="ekatva 1.0 nightly: root and secrets from the phone", tool="ekatva", kind="release",
            site="linkedin", text=LI, state="scheduled", slot=at(3, "09:00"), scheduler="kirti", image=img, source=src)
db.add_post(con, topic="ekatva 1.0 nightly: root and secrets from the phone", tool="ekatva", kind="release",
            site="x", text=XT.replace("\nhttps://ekatva.example.dev/", ""), reply="https://ekatva.example.dev/",
            state="scheduled", slot=at(3, "20:00"), scheduler="kirti", image=img, source=src)
db.add_post(con, topic="Vyom 0.13: panels that never cover each other", tool="vyom", site="linkedin", text="🪟 …",
            state="scheduled", slot=at(8, "09:00"), scheduler="kirti")
pid = db.add_post(con, topic="Lesson: cursor pagination beats offsets", kind="work", site="linkedin", text="📉 …",
                  state="held", slot=at(9, "09:00"), scheduler="kirti")
db.update_post(con, pid, held_reason="It names a client")
db.add_post(con, topic="Vyom 0.13.1: panels that behave like windows", tool="vyom", kind="release", site="linkedin",
            text="🪟 My Wayland panels now behave like windows.\n\n🧭 Each workspace keeps its own panels.", state="draft",
            image=os.environ.get("DEMO_DRAFT_IMAGE", img), source={"repo": "vyom", "tag": "v0.13.1", "idea": 1})
for i, (name, head, cat, status) in enumerate([
        ("Meera Iyer", "HR · hiring a founding backend engineer (Node, AI)", "recruiter", "accepted"),
        ("Arjun Dev", "CTO · voice agents for banks", "founder", "accepted"),
        ("Kavya Rao", "Head of Talent · a startup", "recruiter", "accepted"),
        ("Rohan Mehta", "Engineering manager · system design", "engineer", "sent"),
        ("Tara Singh", "Staff engineer · platform", "engineer", "sent")]):
    ts = (datetime.now() - timedelta(days=i)).isoformat(timespec="seconds")
    slug = name.lower().replace(" ", "-")
    con.execute("INSERT INTO people VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"linkedin:{slug}", "linkedin", f"https://example.org/in/{slug}", name, head, "", cat, 80 - i,
                 "made up", "connect", status, "", ts, ts))
con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created,source) VALUES(?,?,?,?,?,?,?,?)",
            ("Vyom 0.13: panels that never cover each other", "+ 0.11 instant panels (merged)", "release", "vyom",
             86, "waiting", db.now(), json.dumps({"tags": 3})))
con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created) VALUES(?,?,?,?,?,?,?)",
            ("Lesson: a socket handed to a helper stops Node reading it", "from an ekatva commit", "lesson", "ekatva",
             74, "waiting", db.now()))
con.commit()
print(f"demo store at {paths.db_path()}")
