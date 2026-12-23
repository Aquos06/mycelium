#!/bin/sh
# Claude Code, one non-interactive run (-p), on the coder model: Claude, with the key the gateway's claude
# provider uses (MODEL_KEY) and the model chosen in Settings → Models (MODEL_NAME). It is already in a container
# of its own, so it may act without asking; it runs as `module`, never root.
set -eu
export ANTHROPIC_API_KEY="$MODEL_KEY"
[ -z "${MODEL_ENDPOINT:-}" ] || export ANTHROPIC_BASE_URL="$MODEL_ENDPOINT"   # a proxy in front of Anthropic
export DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
exec claude -p "$(cat /work/PROMPT.md)" --dangerously-skip-permissions --max-turns "${MAX_TURNS:-60}" \
  ${MODEL_NAME:+--model "$MODEL_NAME"}
