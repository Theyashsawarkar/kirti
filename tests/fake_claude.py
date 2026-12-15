#!/usr/bin/env python3
"""A stand-in for `claude -p ... --output-format json`: answers with a draft
from $FAKE_DRAFT (a JSON list; the Nth call gets the Nth item, the last one
after that), logs each call (cwd, prompt, argv) to $FAKE_CLAUDE_LOG. An item
that is a string is printed as the raw answer (junk, for the error paths).
$FAKE_CLAUDE_SLEEP waits that many seconds first; $FAKE_CLAUDE_EXIT exits with
that code. Made-up words only."""
import json
import os
import sys
import time

prompt = sys.argv[sys.argv.index("-p") + 1]
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(json.dumps({"cwd": os.getcwd(), "prompt": prompt, "argv": sys.argv[1:]}) + "\n")
time.sleep(float(os.environ.get("FAKE_CLAUDE_SLEEP") or 0))
if os.environ.get("FAKE_CLAUDE_EXIT"):
    print("made-up failure", file=sys.stderr)
    sys.exit(int(os.environ["FAKE_CLAUDE_EXIT"]))
with open(os.environ["FAKE_DRAFT"]) as f:
    drafts = json.load(f)
with open(os.environ["FAKE_CLAUDE_LOG"]) as f:
    n = sum(1 for _ in f)
d = drafts[min(n, len(drafts)) - 1]
# A staged write (kirti/stages.py) starts each prompt with "STAGE: <name>"; an item with "stages" answers each
# stage by its name, so stages run in parallel get their own answer whatever order they come in.
stage = prompt.split("\n", 1)[0].removeprefix("STAGE: ").strip() if prompt.startswith("STAGE: ") else ""
if isinstance(d, dict) and "stages" in d:
    d = d["stages"].get(stage, "no answer for this stage")
text = d if isinstance(d, str) else "Here it is:\n" + json.dumps(d)
print(json.dumps({"type": "result", "result": text}))
