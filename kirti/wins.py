"""Wins: the user's achievements and the key facts behind them, kept for their profiles and résumé.

Every story Kīrti writes leaves its wins here (the writer lists them next to the posts), and the user
or an agent can note one by hand (`kirti win`). They are private notes: they may name the employer,
the client and the real numbers, so they never go into a post and never leave the machine; `kirti wins
--export md` prints them for updating a résumé, LinkedIn or Naukri by hand.
"""
import json
from datetime import date

from . import db

SORTS = {"newest": "newest first", "oldest": "oldest first", "title": "title A to Z", "title-desc": "title Z to A"}
TITLE_MAX, DETAIL_MAX, METRIC_MAX = 200, 2000, 200


def _list(v, cap=12):
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    return [str(x).strip()[:METRIC_MAX] for x in v if isinstance(x, (str, int, float)) and str(x).strip()][:cap]


def add(con, title, detail="", metrics=(), tags=(), day=None, origin="by hand", idea=0, story=0, commit=True):
    """One win; returns its id. The same title on the same day is noted once (a story written twice)."""
    title = " ".join(str(title or "").split())[:TITLE_MAX]
    if not title:
        raise ValueError("a win needs a title")
    day = day or date.today().isoformat()
    date.fromisoformat(day)
    old = con.execute("SELECT id FROM wins WHERE day=? AND lower(title)=lower(?)", (day, title)).fetchone()
    if old:
        return old["id"]
    cur = con.execute("INSERT INTO wins(day,title,detail,metrics,tags,origin,idea,story,created) "
                      "VALUES(?,?,?,?,?,?,?,?,?)",
                      (day, title, str(detail or "").strip()[:DETAIL_MAX], json.dumps(_list(metrics)),
                       json.dumps(_list(tags, 8)), origin, idea, story, db.now()))
    if commit:
        con.commit()
    return cur.lastrowid


def from_draft(con, draft, idea=0, story=0):
    """The wins the writer listed with a story (draft['achievements']); malformed ones are skipped."""
    made = []
    for w in draft.get("achievements") or []:
        if isinstance(w, str):
            w = {"title": w}
        if not isinstance(w, dict) or not isinstance(w.get("title"), str) or not w["title"].strip():
            continue
        day = w.get("day") if isinstance(w.get("day"), str) else None
        try:
            date.fromisoformat(day or "")
        except ValueError:
            day = None
        made.append(add(con, w["title"], w.get("detail") if isinstance(w.get("detail"), str) else "",
                        w.get("metrics") or [], w.get("tags") or [], day=day, origin=f"idea {idea}",
                        idea=idea, story=story, commit=False))
    return made


def rows(con, query="", tag="", sort="newest"):
    """The wins after search (every word, any order, any case: title, detail, metrics, tags) and the tag."""
    words = (query or "").lower().split()
    out = []
    for r in con.execute("SELECT * FROM wins").fetchall():
        w = dict(r, metrics=json.loads(r["metrics"] or "[]"), tags=json.loads(r["tags"] or "[]"))
        hay = " ".join([w["title"], w["detail"], *w["metrics"], *w["tags"]]).lower()
        if any(x not in hay for x in words):
            continue
        if tag and tag.lower() not in (t.lower() for t in w["tags"]):
            continue
        out.append(w)
    if sort in ("title", "title-desc"):
        out.sort(key=lambda w: (w["title"].lower(), w["id"]), reverse=sort == "title-desc")
    else:
        out.sort(key=lambda w: (w["day"], w["id"]), reverse=sort != "oldest")
    return out


def markdown(ws):
    """The wins as Markdown, for updating a résumé or a profile."""
    lines = ["# Wins", ""]
    for w in ws:
        lines.append(f"## {w['title']}")
        lines.append(f"*{w['day']}*" + (f" · {', '.join(w['tags'])}" if w["tags"] else ""))
        lines.append("")
        if w["detail"]:
            lines += [w["detail"], ""]
        lines += [f"- {m}" for m in w["metrics"]]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
