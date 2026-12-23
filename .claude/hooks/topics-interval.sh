#!/bin/bash
# Stop hook: in an /orchestrate session, once the topics page
# ($scratchpad_dir/topics_page.html, rebuilt on every topics update) is
# older than TOPICS_INTERVAL_SECONDS, block the stop with a prompt to bring
# the Conversation Topics artifact up to date. This is the cadence for
# voice sessions, where per-turn updates are paused; in a typed session
# the page is refreshed every turn, so it never goes stale and this stays
# quiet. stop_hook_active keeps it from re-blocking the turn it caused.
set -euo pipefail

TOPICS_INTERVAL_SECONDS=${TOPICS_INTERVAL_SECONDS:-600}

payload=$(cat)
[[ "$(echo "$payload" | jq -r '.stop_hook_active // false')" == "true" ]] && exit 0

transcript=$(echo "$payload" | jq -r '.transcript_path // empty')
[[ -n "$transcript" && -f "$transcript" ]] || exit 0
grep -qE '"skill" *: *"orchestrate"|<command-name>/?orchestrate</command-name>' "$transcript" || exit 0

sp=$(echo "$payload" | jq -r '.scratchpad_dir // empty')
# The Stop payload may carry no scratchpad_dir: then use the newest page
# under any session scratchpad.
if [[ -n "$sp" ]]; then page="$sp/topics_page.html"
else page=$(ls -t /tmp/claude-*/s/*/scratchpad/topics_page.html 2>/dev/null | head -1); fi
[[ -f "$page" ]] || exit 0

age=$(( $(date +%s) - $(stat -c %Y "$page" 2>/dev/null || stat -f %m "$page") ))
(( age >= TOPICS_INTERVAL_SECONDS )) || exit 0

jq -n --arg m "$(( age / 60 ))" '{decision: "block", reason: ("Topics check: the Conversation Topics page was last rebuilt " + $m + " min ago. Add or update discussions.yaml rows for what has come up since, rebuild the page and republish it (see the orchestrate skill, section 2), then stop.")}'
