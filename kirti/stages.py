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
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from . import bundle as bundlemod
from . import paths, privacy, skills, writer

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


TRIES = {"blog": 3, "hooks": 3}   # the stages with the most rules to keep get one more try


def _only_results(problems, story, facts_mod):
    """akarshan's "exact figure" rule reads loose fact lines; with tattvabodha's structured story the measured
    results are known exactly, so a number that isn't one of them (a setting, a spec, a count) is no exact figure."""
    measured = facts_mod.measured(story)
    out = []
    for p in problems:
        m = re.search(r"shows ([\d.,]+), an exact figure", p)
        if m and facts_mod.norm(m.group(1)) not in measured:
            continue
        out.append(p)
    return out


def cover_problems(hooks, story, guard, hooks_mod, generic=False):
    """Everything a cover or title shows, on every platform (its own changes included), through maryādā's guard
    (truth, order, wording, the story's private names) and the user's private list: what the pictures say is
    held to the same rules as the posts."""
    out = []
    titles = hooks.get("titles") if isinstance(hooks.get("titles"), dict) else {}
    texts = [(f"titles.{k}", str(v)) for k, v in titles.items() if k in ("search", "description", "og")]
    spec = {"cover": hooks.get("cover") if isinstance(hooks.get("cover"), dict) else {},
            "platforms": hooks.get("platforms") if isinstance(hooks.get("platforms"), dict) else {}}
    texts += [(w, t) for w, t in hooks_mod._texts(spec) if w.startswith("cover.")]
    for where, text in texts:
        for rule, msg in guard.check(text, story, "title" if where.startswith("titles.") else "cover"):
            out.append(f"{where} ({rule}): {msg}")
        out += [f"{where}: {label}" for label in privacy.matches(text, generic=generic)]
    return list(dict.fromkeys(out))


def _ask(stage, context, contract, cwd, check, deadline):
    """The stage's answer, checked by its skill; more tries with the reasons. Raises StageError."""
    feedback = []
    for _ in range(TRIES.get(stage, 2)):
        left = deadline - time.monotonic()
        if left < MIN_LEFT:
            break
        try:
            ans = writer.ask_claude(_prompt(stage, context, contract, feedback), cwd,
                                    timeout=min(left, STAGE_MAX[stage]))
        except writer.BadAnswer as e:
            feedback = [str(e)]
            continue
        try:
            problems = check(ans) if isinstance(ans, dict) else ["the answer must be one JSON object"]
        except Exception as e:   # noqa: BLE001 (a malformed answer is refused with its reason, then retried)
            problems = [f"the answer's shape is wrong: {type(e).__name__}: {e}"]
        if not problems:
            return ans
        feedback = problems
    raise StageError(stage, feedback or ["no time left for it"])


def _sources(idea, repo, anchor=None):
    """What the facts stage reads: the idea (with its own commits and tag), the folder its sources are in (the
    model reads it itself), and for a story written again, the story as it stands: it must stay that story."""
    try:
        src = json.loads(idea.get("source") or "{}") if isinstance(idea.get("source"), str) else (idea.get("source") or {})
    except ValueError:
        src = {}
    ctx = {"idea": {"title": idea.get("title", ""), "body": idea.get("body", ""), "kind": idea.get("kind", ""),
                    "tag": src.get("tag", ""), "commits": src.get("commits", [])},
           "sources": f"the files in {repo} (read them; cite each fact's file, commit or section)",
           "scope": ("This story is exactly the idea above (and its commits and tag, when given): find the facts "
                     "of THAT change only. A repo has other, newer work in it; leave it out.")}
    if anchor:
        ctx["the_story_as_it_stands"] = anchor
        ctx["scope"] += (" You are writing an existing story again: it must stay the same story (the same subject, "
                         "the same change, the same lesson) as the_story_as_it_stands, which is already published "
                         "at its address. Use its blog post and facts as the primary source; the repo only to "
                         "confirm and add detail about that same change.")
    return ctx


def _state():
    f = paths.data_dir() / "anvikshiki-state.json"
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def _recent_openings(con, n=6, skip_story=None):
    """The first lines of the newest posts (another story's: a story being written again isn't its own rival)."""
    if not con:
        return []
    rows = con.execute("SELECT text FROM posts WHERE text != '' AND story IS NOT ? ORDER BY id DESC LIMIT ?",
                       (skip_story, n * 2)).fetchall()
    return [r[0].strip().splitlines()[0] for r in rows if r[0].strip()][:n]


def _commit(b, stage, data, skill, inputs=()):
    f = b.write_file(f"{stage}.json", json.dumps(data, ensure_ascii=False, indent=1))
    ver = bundlemod.skill_version(skills.path(skill)) if skill else ""
    b.commit(stage, [f], skill=skill, skill_ver=ver, inputs=inputs)


def _legacy_facts(story):
    """The facts as lines, the way the rest of Kīrti (akarshan's check, privacy) reads them."""
    norm = skills.module("tattvabodha").norm
    lines = [str(f["claim"]) for f in story.get("facts") or [] if isinstance(f, dict) and f.get("claim")]
    for m in story.get("measurements") or []:
        if isinstance(m, dict):
            b = "–".join(norm(v) for v in m.get("before", []))
            a = "–".join(norm(v) for v in m.get("after", []))
            lines.append(f"{m.get('what', '')} {b} -> {a} {m.get('unit', '')}".strip())
    return lines


def _achievements(story):
    ms = [m for m in story.get("measurements") or [] if isinstance(m, dict)]
    if not ms:
        return []
    norm = skills.module("tattvabodha").norm
    metrics = [f"{m.get('what')} {'–'.join(norm(v) for v in m['before'])} -> {'–'.join(norm(v) for v in m['after'])} "
               f"{m.get('unit', '')}".strip() for m in ms]
    return [{"title": story.get("about", "")[:120], "detail": (story.get("hook_assets") or {}).get("lesson", ""),
             "metrics": metrics, "tags": []}]


def write(idea, repo, blog_info, con=None, budget=writer.CLAUDE_BUDGET, voice="", generic=False, story_id=None,
          anchor=None):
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
        story = _ask("facts", _sources(idea, repo, anchor), "story.json, as tattvabodha describes.", repo,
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
        for k in ("frame", "heat", "visual"):   # one story, one frame, one heat, one cover visual on every platform
            draw["x"][k] = dict(draw["linkedin"][k])
        _commit(b, "draw", draw, "anvikshiki", ["facts"])
        pick = {k: v["value"] for k, v in draw["linkedin"].items()}
        # 3. the blog post
        cats = (blog_info or {}).get("cats") or {}
        series = (blog_info or {}).get("series") or {}
        bctx = {"story": story, "draw": pick, "voice": voice, "categories": cats, "series": series,
                "link": link, "tool_link": (blog_info or {}).get("tool_link", "")}
        def check_blog(d):
            if len(cats) == 1 and isinstance(d, dict):   # a rewrite keeps its category: code pins it, not the model
                d["category"] = next(iter(cats))
            err = blog_mod.check(d, story, list(cats) or None, list(series))[0]
            if err:
                return err
            ok = [x for x in ((blog_info or {}).get("tool_link", "").rstrip("/"),
                              "https://github.com/" + (blog_info or {}).get("owner", "Theyashsawarkar") + "/",
                              (blog_info or {}).get("base", "")) if x]
            for u in writer.URL.findall(d["body"]):
                u = u.rstrip(".,;:)]>*_`'\"")
                if not any(u.lower() == o.lower() or u.lower().startswith(o.rstrip("/").lower() + "/") for o in ok):
                    err.append(f"the blog post links to {u}; link only the tool or the author's repos")
            words = writer.slop(d["body"]) + writer.slop(d["title"])
            if words:
                err.append(f"the blog post sounds like AI or marketing ({', '.join(words)}); say it plainly")
            return err

        blogd = _ask("blog", bctx, "blog.json, as kathashilpa describes.", repo, check_blog, deadline)
        _commit(b, "blog", blogd, "kathashilpa", ["facts", "draw"])
        # 4. titles and covers, beside the posts
        hctx = {"story": story, "blog": {"title": blogd["title"], "summary": blogd["summary"]},
                "draw": {"frame": pick["frame"], "heat": pick["heat"], "visual": pick["visual"]},
                "must": "use exactly the drawn heat and cover visual type"}
        hooks_contract = ('the "hooks" object: {"kind", "heat", "metric", "counts", "titles": {"search", "description", '
                          '"og"}, "cover": {...}, "platforms": {...}}, as akarshan describes (its spec without the '
                          'blog title and the posts\' hooks, which come from the other stages). Hard limits, counted '
                          'in words: cover.headline at most 6, cover.says at most 6, cover.chip at most 6, at most 4 '
                          'labels of 1-3 words; cover.number at most 7 characters; titles.search at most 60 characters, '
                          'titles.description at most 155, titles.og at most 70.')

        story_counts = [c["value"] for c in story.get("counts") or [] if isinstance(c, dict)]

        def own(h):
            """What only Kīrti decides: the mark and logo (the tool's), and which figures may lead (the facts' counts)."""
            if isinstance(h.get("cover"), dict):
                h["cover"] = {k: v for k, v in h["cover"].items() if k not in ("mark", "logo")}
            if isinstance(h.get("platforms"), dict):
                h["platforms"] = {pl: ({k: v for k, v in c.items() if k not in ("mark", "logo")} if isinstance(c, dict) else c)
                                  for pl, c in h["platforms"].items()}
            h["counts"] = story_counts
            return h

        def check_hooks(h):
            if not isinstance(h, dict):
                return ["the answer must be one JSON object"]
            h = own(h)
            spec = {**h, "titles": {**(h.get("titles") or {}), "blog": blogd["title"], "linkedin_hook": "-", "x_hook": "-"}}
            err, warn = hooks_mod.check(spec, "\n".join(_legacy_facts(story)))
            err = [e for e in err if "_hook" not in e] + _only_results([w for w in warn if "exact figure" in w], story,
                                                                       facts_mod)
            cov = h.get("cover") or {}
            if (cov.get("visual") or {}).get("type") != pick["visual"]:
                err.append(f"cover.visual.type must be the drawn {pick['visual']!r}")
            if h.get("heat") != pick["heat"]:
                err.append(f"heat must be the drawn {pick['heat']}")
            return err + cover_problems(h, story, guard, hooks_mod, generic)

        pctx = {"story": story, "blog": blogd, "link": link, "recent_openings": _recent_openings(con, skip_story=story_id),
                "draw": {"linkedin": {k: v["value"] for k, v in draw["linkedin"].items()},
                         "x": {k: v["value"] for k, v in draw["x"].items()}}, "voice": voice}
        with ThreadPoolExecutor(max_workers=2) as pool:
            fh = pool.submit(_ask, "hooks", hctx, hooks_contract, repo, check_hooks, deadline)
            def check_posts(p):
                err = posts_mod.check(p, story, link, pctx["recent_openings"])[0]
                li, x = str(p.get("linkedin", "")), str(p.get("x", ""))
                most = writer.LI_SHORT if blog_info else writer.LI_LIMIT
                if len(li) > most:
                    err.append(f"linkedin is {len(li)} characters; at most {most}: the detail goes in the blog post")
                for name, text in (("linkedin", li), ("x", x)):
                    for u in writer.URL.findall(text):
                        if link and u.rstrip("/.,)") != link.rstrip("/"):
                            err.append(f"{name} links to {u}; use only {link}")
                    words = writer.slop(text)
                    if words:
                        err.append(f"{name} sounds like AI or marketing ({', '.join(words)}); say it plainly")
                return err

            fp = pool.submit(_ask, "posts", pctx, "posts.json, as sukti describes.", repo, check_posts, deadline)
            hooks, posts = fh.result(), fp.result()
        hooks = own(hooks)
        _commit(b, "hooks", hooks, "akarshan", ["facts", "draw", "blog"])
        _commit(b, "posts", posts, "sukti", ["facts", "draw", "blog"])
    except StageError as e:
        return {"topic": idea.get("title", ""), "linkedin": "", "x": "", "bundle": key}, [str(e)]
    hooks = {**hooks, "draw": {k: {"value": v["value"], "p": v["p"]} for k, v in draw["linkedin"].items()}}
    draft = {"topic": story.get("about") or idea.get("title", ""), "linkedin": posts["linkedin"], "x": posts["x"],
             "blog": {k: blogd.get(k, "") for k in ("title", "summary", "category", "series", "body")},
             "hooks": hooks, "facts": _legacy_facts(story), "guesses": story.get("guesses") or [],
             "achievements": _achievements(story), "story": story, "draw": draw, "bundle": key}
    # 5. the gate across stages: titles and posts tell the same share, nothing breaks maryādā, and no public
    #    text (posts, blog post, titles, cover) carries a private word or a secret
    problems = (_only_results(writer.hooks_problems(draft), story, facts_mod) + writer.privacy_problems(draft, generic=generic)
                + cover_problems(hooks, story, guard, hooks_mod, generic))
    return draft, list(dict.fromkeys(problems))


def bundle_dir(key):
    return Path(paths.data_dir()) / "stories" / str(key)
