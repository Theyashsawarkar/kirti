"""ānvīkṣikī's data loop for Kīrti: from each posted version's readings to the odds the next draws use.

The metric is earned attention per 1,000 views at the 72-hour reading (the snapshot nearest 72 h, at least
48 h in): likes + 2 x reposts + 3 x comments (a comment is what the platforms' rankers weigh most), against the
platform's trailing 14-day median, so the account's growth and algorithm shifts are absorbed. The choices are
the story's draw (its bundle), never what the writer would have picked. anvikshiki's learn.fit does the rest
(shrinkage, ageing, acting only on strong evidence) and the state is written to anvikshiki-state.json, which
stages.write reads for the next draws.
"""
import json
import statistics
from datetime import datetime, timedelta

from . import bundle, paths, skills

HORIZON, EARLIEST = 72.0, 48.0


def _metric(r):
    views = max(1, r["views"])
    return (r["likes"] + 2 * r["reposts"] + 3 * r["comments"]) / views * 1000


def _choices(con, p):
    src = json.loads(p["source"] or "{}")
    if isinstance(src, str):        # an older row stored its source encoded twice
        src = json.loads(src or "{}")
    if not isinstance(src, dict):
        return {}
    key = src.get("bundle")
    if key:
        try:
            draw = json.loads(bundle.Bundle(key).read("draw").read_text())
            return {k: v["value"] for k, v in (draw.get(p["site"]) or {}).items()}
        except (bundle.BundleError, OSError, ValueError, KeyError):
            pass
    d = (src.get("hooks") or {}).get("draw") or {}
    return {k: v.get("value") for k, v in d.items() if isinstance(v, dict)}


def outcomes(con):
    """[{platform, day, metric, baseline, choices}] for every posted version with a reading near 72 h."""
    rows = con.execute("SELECT * FROM posts WHERE state='posted' AND posted_at!=''").fetchall()
    out = []
    for p in rows:
        snaps = con.execute("SELECT * FROM outcomes WHERE post=? AND hours>=? ORDER BY ABS(hours-?) LIMIT 1",
                            (p["id"], EARLIEST, HORIZON)).fetchone()
        if not snaps:
            continue
        choices = _choices(con, p)
        if not choices:
            continue
        out.append({"platform": p["site"], "day": p["posted_at"][:10], "metric": _metric(snaps), "choices": choices})
    for o in out:   # the platform's trailing 14-day median of the metric, as the baseline
        day = datetime.fromisoformat(o["day"])
        window = [x["metric"] for x in out if x["platform"] == o["platform"]
                  and day - timedelta(days=14) <= datetime.fromisoformat(x["day"]) < day]
        o["baseline"] = statistics.median(window) if window else o["metric"]
    return out


def learn(con):
    """The weekly fit: writes anvikshiki-state.json and returns it."""
    state = skills.module("anvikshiki").fit(outcomes(con))
    f = paths.data_dir() / "anvikshiki-state.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(f)
    return state
