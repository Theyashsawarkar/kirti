#!/bin/sh
# Copies vishvakarma's akarshan skill script into Kīrti (kirti/akarshan.py): its fonts resolve to Kīrti's
# assets/fonts (the same relative path). Run after changing skills/akarshan/scripts/hooks.py in vishvakarma;
# tests/test_akarshan_vendor.py checks the copy still matches when vishvakarma is checked out beside Kīrti.
set -e
src="${1:-$HOME/personal/vishvakarma/skills/akarshan/scripts/hooks.py}"
dst="$(dirname "$0")/../kirti/akarshan.py"
{ echo '# Vendored from vishvakarma: skills/akarshan/scripts/hooks.py (scripts/vendor-akarshan.sh). Edit it there.'
  sed '1{/^#!/d;}' "$src"; } > "$dst"
echo "vendored $src -> $dst"
