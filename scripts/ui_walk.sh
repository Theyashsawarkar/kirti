#!/bin/bash
# Press every button of Kīrti's window on a made-up store, on a private headless
# sway (never the live desktop), with every outside effect faked. Prints a report.
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
export XDG_DATA_HOME=$t/data XDG_CONFIG_HOME=$t/config XDG_CACHE_HOME=$t/cache
export KIRTI_SYSTEMCTL=/bin/true KIRTI_NOTIFY=/bin/true KIRTI_UNITS=$t/units KIRTI_NO_WAIT=1
export KIRTI_NO_REAL_LEDGER=1   # never the network skill's default ledger (the user's real one)
export KIRTI_SUTRADHAR="python3 $here/tests/fake_sutradhar.py" FAKE_LOG=$t/sutra.log
export KIRTI_CLAUDE="python3 $here/tests/fake_claude.py" KIRTI_CHROMIUM="python3 $here/tests/fake_chromium.py"
export KIRTI_IMAGES=$t/images KIRTI_GH=/bin/false PATH="$t/bin:$PATH"
export KIRTI_BLOG_REPO=""   # never the real blog: the made-up stories have no blog posts
# the fake claude's log and its one made-up answer (outreach and write read it)
export FAKE_CLAUDE_LOG=$t/claude.log FAKE_DRAFT=$t/drafts.json
echo '["Made-up answer: nothing was sent."]' > "$FAKE_DRAFT"
mkdir -p "$t/bin" "$t/units" "$t/network"
# a made-up network config and ledger: never the user's own
export KIRTI_NETWORK_TOML=$t/network.toml
printf 'data_dir = "%s/network"\ninterests = ["Node.js", "System design"]\ncategories = ["founder", "recruiter", "engineer", "community"]\nlinkedin_per_day = 15\nlinkedin_per_week = 100\nmin_score = 55\n' "$t" > "$KIRTI_NETWORK_TOML"
printf 'ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\n2026-12-03T10:00:00,linkedin,linkedin:zara-made-up,https://www.linkedin.com/in/zara-madeup-000/,Zara Madeup,CTO at a made-up startup,Nowhere,founder,80,connect,,sent,made up\n' > "$t/network/contacted.csv"
# `kirti` in the window's subprocesses: this checkout, never an installed one
printf '#!/bin/sh\nexec python3 %s/bin/kirti "$@"\n' "$here" > "$t/bin/kirti"; chmod +x "$t/bin/kirti"
printf '#!/bin/sh\necho "xdg-open $*" >> %s/opened.log\n' "$t" > "$t/bin/xdg-open"; chmod +x "$t/bin/xdg-open"
python3 "$here/scripts/demo.py" >/dev/null
rt=/run/user/$(id -u)/vk-walk; rm -rf "$rt"; mkdir -m700 -p "$rt"
export XDG_RUNTIME_DIR=$rt
unset SWAYSOCK I3SOCK WAYLAND_DISPLAY DISPLAY LD_PRELOAD
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman GTK_A11Y=none NO_AT_BRIDGE=1 GDK_DEBUG=no-portals
printf 'output HEADLESS-1 resolution %s scale 1\n' "${WALK_RES:-1280x800}" > "$rt/cfg"
dbus-run-session -- sh -c '
  sway -c "$XDG_RUNTIME_DIR/cfg" >/dev/null 2>&1 & pid=$!
  for i in $(seq 40); do ls "$XDG_RUNTIME_DIR"/wayland-[0-9] >/dev/null 2>&1 && break; sleep 0.25; done
  WAYLAND_DISPLAY=$(ls "$XDG_RUNTIME_DIR" | grep -m1 "^wayland-[0-9]*$") timeout 300 python3 ${WALK_SCRIPT:-'"$here"'/scripts/ui_walk.py} 2>&1 | grep -v "atspi\|a11y\|portal"
  kill $pid'
[ -f "$t/opened.log" ] && cat "$t/opened.log"
echo "--- network.toml after:"; cat "$KIRTI_NETWORK_TOML"
rm -rf "$rt"
