"""Writing a story in stages, each by the skill that knows that craft (all from vishvakarma, never copied).

  1. facts  (tattvabodha)            story.json: every claim with its source, measurements, counts, strength
  2. draw   (anvikshiki)             the story's frame, heat, cover visual, opening and question, drawn fairly
  3. blog   (kathashilpa)            the blog post, in the author's voice
  4. hooks  (akarshan)  ∥  posts (sukti)   titles and covers, beside the LinkedIn and X posts
  5. the gate                        maryādā over everything, and the titles and posts tell the same share

Every model call is told only its skills (plus maryādā and vāgmitā's evidence where they apply), checked by
that skill's own script, and given one more try with the reasons if it fails. Every output goes into the
story's bundle (kirti/bundle.py) with the skill's version and its inputs' hashes, so the two parallel stages
can't trip over each other and a later change re-runs only what it touches.

`write()` returns the draft in the shape Kīrti's write flow already uses (topic, linkedin, x, blog, hooks,
facts, guesses, achievements), plus "story", "draw" and "bundle".
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from . import bundle as bundlemod
from . import paths, skills, writer

# Each stage's skills: the craft first, then the evidence and the rules it must keep.
SKILLS_FOR = {
    "facts": ("tattvabodha", "maryada"),
    "blog": ("kathashilpa", "vagmita", "maryada"),
    "hooks": ("akarshan", "vagmita", "maryada"),
    "posts": ("sukti", "vagmita", "sahaja", "maryada"),
}
# Seconds a stage's model call may take (the parallel ones share their slot).
STAGE_MAX = {"facts": 300, "blog": 420, "hooks": 240, "posts": 240}
MIN_LEFT = 45


class StageError(RuntimeError):
    """A stage couldn't produce a checked answer in its tries and time: the story is held with the reasons."""

    def __init__(self, stage, problems):
        super().__init__(f"{stage}: " + "; ".join(problems[:5]))
        self.stage, self.problems = stage, problems


def _prompt(stage, context, contract, feedback=()):
    parts = [f"STAGE: {stage}",
             ("You are one stage of a pipeline that turns real work into a blog post and social posts. "
             "Follow the skills below exactly; the rules in maryada are never broken. Use only what the story "
             "gives you (and, for the facts stage, the sources you can read). Answer with one JSON object, "
              "nothing else.")]
    for s in SKILLS_FOR[stage]:
        parts.append(f"=== skill: {s} ===\n{skills.text(s)}")
    parts.append("=== this story ===\n" + json.dumps(context, ensure_ascii=False, indent=1))
    parts.append("=== your answer ===\n" + contract)
    if feedback:
        parts.append("=== your last answer was refused for these reasons; fix every one ===\n- " + "\n- ".join(feedback))
    return "\n\n".join(parts)


def _ask(stage, context, contract, cwd, check, deadline):
    """The stage's answer, checked by its skill; one more try with the reasons. Raises StageError."""
    feedback = []
    for _ in range(2):
        left = deadline - time.monotonic()
        if left < MIN_LEFT:
            break
        try:
            ans = writer.ask_claude(_prompt(stage, context, contract, feedback), cwd,
                                    timeout=min(left, STAGE_MAX[stage]))
        except writer.BadAnswer as e:
            feedback = [str(e)]
            continue
        problems = check(ans)
        if not problems:
            return ans
        feedback = problems
    raise StageError(stage, feedback or ["no time left for it"])


def _sources(idea, repo):
    """What the facts stage reads: the idea, and the folder its sources are in (the model reads it itself)."""
    return {"idea": {"title": idea.get("title", ""), "body": idea.get("body", ""), "kind": idea.get("kind", "")},
            "sources": f"the files in {repo} (read them; cite each fact's file, commit or section)"}


def _state():
    f = paths.data_dir() / "anvikshiki-state.json"
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def _recent_openings(con, n=6):
    rows = con.execute("SELECT text FROM posts WHERE text != '' ORDER BY id DESC LIMIT ?", (n * 2,)).fetchall() if con else []
    return [r[0].strip().splitlines()[0] for r in rows if r[0].strip()][:n]


def _commit(b, stage, data, skill, inputs=()):
    f = b.write_file(f"{stage}.json", json.dumps(data, ensure_ascii=False, indent=1))
    ver = bundlemod.skill_version(skills.path(skill)) if skill else ""
    b.commit(stage, [f], skill=skill, skill_ver=ver, inputs=inputs)


def _legacy_facts(story):
    """The facts as lines, the way the rest of Kīrti (akarshan's check, privacy) reads them."""
    lines = [f"{f['claim']} ({f.get('source', '')})" for f in story.get("facts") or [] if isinstance(f, dict)]
    for m in story.get("measurements") or []:
        if isinstance(m, dict):
            b = "–".join(f"{v:g}" for v in m.get("before", []))
            a = "–".join(f"{v:g}" for v in m.get("after", []))
            lines.append(f"{m.get('what', '')} {b} -> {a} {m.get('unit', '')}".strip())
    return lines


def _achievements(story):
    ms = [m for m in story.get("measurements") or [] if isinstance(m, dict)]
    if not ms:
        return []
    metrics = [f"{m.get('what')} {'–'.join(f'{v:g}' for v in m['before'])} -> {'–'.join(f'{v:g}' for v in m['after'])} "
               f"{m.get('unit', '')}".strip() for m in ms]
    return [{"title": story.get("about", "")[:120], "detail": (story.get("hook_assets") or {}).get("lesson", ""),
             "metrics": metrics, "tags": []}]


def write(idea, repo, blog_info, con=None, budget=writer.CLAUDE_BUDGET, voice=""):
    """The story, written in stages. Returns (draft, problems): problems is [] when every stage passed."""
    deadline = time.monotonic() + budget
    key = f"idea-{idea['id']}"
    b = bundlemod.Bundle(key)
    facts_mod, guard = skills.module("tattvabodha"), skills.module("maryada")
    blog_mod, posts_mod, hooks_mod = skills.module("kathashilpa"), skills.module("sukti"), skills.module("akarshan")
    learn = skills.module("anvikshiki")
    link = (blog_info or {}).get("link", "")
    try:
        # 1. facts
        story = _ask("facts", _sources(idea, repo), "story.json, as tattvabodha describes.", repo,
                     lambda s: facts_mod.check(s, repo)[0], deadline)
        _commit(b, "facts", story, "tattvabodha")
        # 2. draw (no model: fair, logged)
        state = _state()
        draw = {p: learn.draw(story, state, seed=f"{key}|{date.today().isoformat()}", platform=p) for p in ("linkedin", "x")}
        fixed = json.loads(os.environ.get("KIRTI_DRAW_FIX") or "{}")   # tests: a known draw (logged with p = 1)
        for picks in draw.values():
            for k, v in fixed.items():
                if k in picks:
                    picks[k] = {**picks[k], "value": v, "p": 1.0}
        _commit(b, "draw", draw, "anvikshiki", ["facts"])
        pick = {k: v["value"] for k, v in draw["linkedin"].items()}
        # 3. the blog post
        cats = (blog_info or {}).get("cats") or {}
        series = (blog_info or {}).get("series") or {}
        bctx = {"story": story, "draw": pick, "voice": voice, "categories": cats, "series": series,
                "link": link, "tool_link": (blog_info or {}).get("tool_link", "")}
        blogd = _ask("blog", bctx, "blog.json, as kathashilpa describes.", repo,
                     lambda d: blog_mod.check(d, story, list(cats) or None, list(series))[0], deadline)
        _commit(b, "blog", blogd, "kathashilpa", ["facts", "draw"])
        # 4. titles and covers, beside the posts
        hctx = {"story": story, "blog": {"title": blogd["title"], "summary": blogd["summary"]},
                "draw": {"frame": pick["frame"], "heat": pick["heat"], "visual": pick["visual"]},
                "must": "use exactly the drawn heat and cover visual type"}
        hooks_contract = ('the "hooks" object: {"kind", "heat", "metric", "counts", "titles": {"search", "description", '
                          '"og"}, "cover": {...}, "platforms": {...}}, as akarshan describes (its spec without the '
                          'blog title and the posts\' hooks, which come from the other stages).')

        def check_hooks(h):
            spec = {**h, "titles": {**(h.get("titles") or {}), "blog": blogd["title"], "linkedin_hook": "-", "x_hook": "-"}}
            err, warn = hooks_mod.check(spec, "\n".join(_legacy_facts(story)))
            err = [e for e in err if "_hook" not in e] + [w for w in warn if "exact figure" in w]
            cov = h.get("cover") or {}
            if (cov.get("visual") or {}).get("type") != pick["visual"]:
                err.append(f"cover.visual.type must be the drawn {pick['visual']!r}")
            if h.get("heat") != pick["heat"]:
                err.append(f"heat must be the drawn {pick['heat']}")
            for k in ("search", "description", "og"):
                for rule, msg in guard.check(str((h.get("titles") or {}).get(k, "")), story, "title"):
                    err.append(f"titles.{k} ({rule}): {msg}")
            return err

        pctx = {"story": story, "blog": blogd, "link": link, "recent_openings": _recent_openings(con),
                "draw": {"linkedin": {k: v["value"] for k, v in draw["linkedin"].items()},
                         "x": {k: v["value"] for k, v in draw["x"].items()}}, "voice": voice}
        with ThreadPoolExecutor(max_workers=2) as pool:
            fh = pool.submit(_ask, "hooks", hctx, hooks_contract, repo, check_hooks, deadline)
            fp = pool.submit(_ask, "posts", pctx, "posts.json, as sukti describes.", repo,
                             lambda p: posts_mod.check(p, story, link, pctx["recent_openings"])[0], deadline)
            hooks, posts = fh.result(), fp.result()
        _commit(b, "hooks", hooks, "akarshan", ["facts", "draw", "blog"])
        _commit(b, "posts", posts, "sukti", ["facts", "draw", "blog"])
    except StageError as e:
        return {"topic": idea.get("title", ""), "linkedin": "", "x": "", "bundle": key}, [str(e)]
    hooks = {**hooks, "draw": {k: {"value": v["value"], "p": v["p"]} for k, v in draw["linkedin"].items()}}
    draft = {"topic": story.get("about") or idea.get("title", ""), "linkedin": posts["linkedin"], "x": posts["x"],
             "blog": {k: blogd.get(k, "") for k in ("title", "summary", "category", "series", "body")},
             "hooks": hooks, "facts": _legacy_facts(story), "guesses": story.get("guesses") or [],
             "achievements": _achievements(story), "story": story, "draw": draw, "bundle": key}
    # 5. the gate across stages: titles and posts tell the same share, nothing breaks maryādā
    problems = writer.hooks_problems(draft)
    return draft, problems


def bundle_dir(key):
    return Path(paths.data_dir()) / "stories" / str(key)
