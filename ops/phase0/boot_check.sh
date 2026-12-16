#!/usr/bin/env bash
# Phase 0 exit test, last line: both pinned CLIs complete a headless task after an
# unattended start. Runs once per WSL boot as a systemd user unit (see
# install_boot_check.sh) and appends one JSON line to
# ~/.local/state/software-factory/boot-check.jsonl. Prints no secret.
set -u
export PATH="$HOME/.local/bin:$PATH" DISABLE_AUTOUPDATER=1 AGY_CLI_DISABLE_AUTO_UPDATE=true
unset ANTHROPIC_API_KEY

STATE="${XDG_STATE_HOME:-$HOME/.local/state}/software-factory"
mkdir -p "$STATE"
PROMPT="Reply with exactly: factory-ok"
cd "$(mktemp -d)" || exit 1

# The network can lag behind the user session at boot.
for _ in $(seq 30); do
  curl -fsS -m 3 -o /dev/null https://api.github.com/zen && break
  sleep 2
done

claude_reply="$(CLAUDE_CODE_OAUTH_TOKEN="$(cat "$HOME/.config/software-factory/secrets/claude-oauth-token")" \
  timeout 180 claude -p "$PROMPT" --setting-sources user --model claude-haiku-5-5 \
  --output-format json 2>"$STATE/boot-check-claude.err" | jq -r '.result // empty')"

agy_reply="$(timeout 180 agy -p "$PROMPT" --output-format json 2>"$STATE/boot-check-agy.err" \
  | jq -r '.response // empty' | tr -d '\n')"

jq -cn \
  --arg at "$(date -Is)" --arg booted "$(uptime -s)" \
  --arg claude "$claude_reply" --arg agy "$agy_reply" \
  --arg claude_version "$(claude --version 2>/dev/null)" --arg agy_version "$(agy --version 2>/dev/null)" \
  --argjson agy_stderr_lines "$(wc -l < "$STATE/boot-check-agy.err")" \
  '{at: $at, wsl_booted: $booted, claude_ok: ($claude == "factory-ok"), agy_ok: ($agy == "factory-ok"),
    agy_stderr_lines: $agy_stderr_lines, claude_version: $claude_version, agy_version: $agy_version}' \
  >> "$STATE/boot-check.jsonl"
