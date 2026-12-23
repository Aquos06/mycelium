#!/bin/sh
# Aider, one non-interactive run (--message-file) on the coder model: Claude (MODEL_PROTOCOL=anthropic) or an
# OpenAI-compatible endpoint. It runs the tests after each edit (--auto-test) and fixes what fails. No git: the
# builder commits.
set -eu
test_file="tests/test_${MODULE_NAME}.py"
files="manifest.yaml app/main.py $test_file"
for f in tests/test_*.py; do
  [ -e "$f" ] && [ "$f" != "$test_file" ] && [ "$f" != "tests/test_contract.py" ] && files="$files $f"
done
if [ "${MODEL_PROTOCOL:-openai}" = anthropic ]; then
  [ -z "${MODEL_ENDPOINT:-}" ] || export ANTHROPIC_API_BASE="$MODEL_ENDPOINT"   # a proxy in front of Anthropic
  set -- --model "anthropic/$MODEL_NAME" --anthropic-api-key "$MODEL_KEY"
else
  set -- --model "openai/$MODEL_NAME" --openai-api-base "$MODEL_ENDPOINT" --openai-api-key "${MODEL_KEY:-none}"
fi
# shellcheck disable=SC2086
exec aider "$@" \
  --yes-always --no-git --no-auto-commits --no-check-update --no-analytics --no-show-model-warnings \
  --no-pretty --no-stream --test-cmd "python -m pytest -q tests" --auto-test \
  --read CONTRACT.md --read tests/test_contract.py --message-file /work/PROMPT.md $files
