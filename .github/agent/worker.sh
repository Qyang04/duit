#!/usr/bin/env bash
# Worker contract: read /task/prompt.md, edit the files in /work, use CLAUDE_CODE_OAUTH_TOKEN.
set -euo pipefail
cd /work
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
# No --bare: it ignores the plan token. Instead: no CLAUDE.md, hooks, skills, plugins (safe-mode), no project
# settings (setting-sources), no .mcp.json. Permissions are bypassed because the container is the sandbox.
exec /worker/node_modules/.bin/claude -p --safe-mode --setting-sources user --strict-mcp-config \
  --tools Bash,Read,Edit,Write --model claude-sonnet-5-5 \
  --permission-mode bypassPermissions --max-turns 100 --max-budget-usd 5 \
  --no-session-persistence < /task/prompt.md
