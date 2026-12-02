#!/usr/bin/env python3
"""A stand-in for `claude -p ... --output-format json`: answers with a draft
from $FAKE_DRAFT (a JSON file), logs the prompt to $FAKE_CLAUDE_LOG. Made-up words only."""
import json
import os
import sys

prompt = sys.argv[sys.argv.index("-p") + 1]
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(json.dumps({"cwd": os.getcwd(), "prompt": prompt, "argv": sys.argv[1:]}) + "\n")
with open(os.environ["FAKE_DRAFT"]) as f:
    drafts = json.load(f)
with open(os.environ["FAKE_CLAUDE_LOG"]) as f:
    n = sum(1 for _ in f)
d = drafts[min(n, len(drafts)) - 1]
print(json.dumps({"type": "result", "result": "Here it is:\n" + json.dumps(d)}))
