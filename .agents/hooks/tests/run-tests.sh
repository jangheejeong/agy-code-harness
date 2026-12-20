#!/bin/bash
set -u

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
BLOCK="$ROOT/.agents/hooks/block-destructive.sh"
SECRETS="$ROOT/.agents/hooks/protect-secrets.sh"
PR_WALKTHROUGH="$ROOT/.agents/hooks/require-pr-walkthrough.sh"
passed=0
failed=0

extract_decision() {
  if command -v jq >/dev/null 2>&1; then
    jq -r '.decision // ""' 2>/dev/null
  else
    python3 -c 'import json, sys; print(json.load(sys.stdin).get("decision", ""))' 2>/dev/null
  fi
}

check() {
  local name="$1" expected="$2" script="$3" payload="$4" output status actual
  set +e
  output=$(printf '%s' "$payload" | bash "$script" 2>/dev/null)
  status=$?
  set -e
  actual=$(printf '%s' "$output" | extract_decision)
  if [ "$status" -eq 0 ] && [ "$actual" = "$expected" ]; then
    passed=$((passed + 1))
  else
    failed=$((failed + 1))
    printf 'FAIL %s: expected status=0 decision=%s, got status=%s decision=%s (out=%s)\n' \
      "$name" "$expected" "$status" "$actual" "$output" >&2
  fi
}

set -e

check "root rm" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"rm -rf /"}}}'
check "home rm" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"rm -rf $HOME"}}}'
check "system rm in compound command" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"echo ok && rm -rf /etc/cache"}}}'
check "force push" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git push --force origin main"}}}'
check "short force push" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git -C repo push -f origin main"}}}'
check "force refspec" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git push origin +main"}}}'
check "remote hard reset" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git reset --hard origin/main"}}}'
check "physical disk write" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"dd if=/tmp/x of=/dev/rdisk2"}}}'
check "build cleanup" "allow" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"rm -rf build"}}}'
check "normal push" "allow" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git push origin feature/x"}}}'
check "local hard reset" "allow" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git reset --hard HEAD~1"}}}'
check "invalid input fails open" "allow" "$BLOCK" 'not-json'

check "env file (CLI Path)" "deny" "$SECRETS" '{"toolCall":{"name":"write_file","args":{"Path":"/tmp/.env.local"}}}'
check "private key (IDE TargetFile)" "deny" "$SECRETS" '{"toolCall":{"name":"write_to_file","args":{"TargetFile":"/tmp/client.pem"}}}'
check "credential json" "deny" "$SECRETS" '{"toolCall":{"name":"edit_file","args":{"Path":"/tmp/aws-credentials.json"}}}'
check "mcp config" "deny" "$SECRETS" '{"toolCall":{"name":"write_file","args":{"Path":"/tmp/mcp_config.json"}}}'
check "dot mcp config" "deny" "$SECRETS" '{"toolCall":{"name":"write_file","args":{"Path":"/tmp/.mcp.json"}}}'
check "env template" "allow" "$SECRETS" '{"toolCall":{"name":"write_file","args":{"Path":"/tmp/.env.example"}}}'
check "credential docs" "allow" "$SECRETS" '{"toolCall":{"name":"write_file","args":{"Path":"/tmp/credentials.md"}}}'
check "source token name" "allow" "$SECRETS" '{"toolCall":{"name":"edit_file","args":{"Path":"/tmp/token_service.py"}}}'
check "ordinary source" "allow" "$SECRETS" '{"toolCall":{"name":"replace_file_content","args":{"TargetFile":"/tmp/service.py"}}}'

TMP=$(mktemp -d)
trap 'rm -r "$TMP"' EXIT
printf '%s\n' '{"step_index":1,"type":"USER_INPUT","content":"hi"}' > "$TMP/without.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","tool_calls":[{"name":"read_file","args":{"Path":"\"/Users/example/.gemini/config/skills/pr-walkthrough/SKILL.md\""}}]}' > "$TMP/with.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","tool_calls":[{"name":"view_file","args":{"AbsolutePath":"/Users/example/.gemini/config/skills/pr-walkthrough/references/walkthrough-template.md"}}]}' > "$TMP/with-template.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","tool_calls":[{"name":"read_file","args":{"Path":"/Users/example/.gemini/config/plugins/agy-code-harness/skills/pr-walkthrough/SKILL.md"}}]}' > "$TMP/with-plugin-skill.jsonl"
printf '%s\n' '{"step_index":1,"type":"USER_INPUT","content":"<command-name>/pr-walkthrough</command-name>"}' > "$TMP/with-cmd.jsonl"
printf '%s\n' '{"step_index":1,"type":"USER_INPUT","content":"<command-name>/agy-code-harness:pr-walkthrough</command-name>"}' > "$TMP/with-plugin-cmd.jsonl"
printf '%s\n' '{"step_index":1,"type":"USER_INPUT","content":"please check skills/pr-walkthrough/SKILL.md later"}' > "$TMP/mention-only.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","tool_calls":[{"name":"read_file","args":{"Path":"README.md"}},{"name":"run_command","args":{"CommandLine":"ls .agents/skills/pr-walkthrough/SKILL.md"}}]}' > "$TMP/cross-tool.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","tool_calls":[{"name":"read_file","args":{"Path":"/repo/.agents/skills/pr-walkthrough/SKILL.md.bak"}}]}' > "$TMP/bak-suffix.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","tool_calls":[{"args":{"Path":"/repo/.agents/skills/pr-walkthrough/SKILL.md"},"name":"read_file"}]}' > "$TMP/args-before-name.jsonl"
printf '%s\n' '{"step_index":2,"type":"PLANNER_RESPONSE","content":"<command-name>/pr-walkthrough</command-name>"}' > "$TMP/non-user-cmd.jsonl"
pr_payload() {  # $1 command, $2 transcript
  printf '{"toolCall":{"name":"run_command","args":{"CommandLine":%s}},"transcriptPath":"%s"}' "$(printf '%s' "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')" "$2"
}

check "pr create without pr-walkthrough" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/without.jsonl")"
check "pr new alias without pr-walkthrough" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr new --title x --body-file b.md' "$TMP/without.jsonl")"
check "pr edit body-file without pr-walkthrough" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --body-file b.md' "$TMP/without.jsonl")"
check "pr edit after push" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'git push origin x && gh pr edit 3 -F b.md' "$TMP/without.jsonl")"
check "pr create with pr-walkthrough" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/with.jsonl")"
check "pr create with plugin-installed skill read" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/with-plugin-skill.jsonl")"
check "pr create with plugin-namespaced slash command" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/with-plugin-cmd.jsonl")"
check "pr create help" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --help' "$TMP/without.jsonl")"
check "pr edit title only" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --title "use -b flag"' "$TMP/without.jsonl")"
check "commit message mentions pr create" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'git commit -m "docs: gh pr create usage"' "$TMP/without.jsonl")"
check "pr view" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr view 12 --json body' "$TMP/without.jsonl")"
check "rtk prefix" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'rtk gh pr create --fill' "$TMP/without.jsonl")"
check "absolute gh path" "deny" "$PR_WALKTHROUGH" "$(pr_payload '/opt/homebrew/bin/gh pr create --fill' "$TMP/without.jsonl")"
check "command builtin prefix" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'command gh pr create --fill' "$TMP/without.jsonl")"
check "env var prefix" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'GH_REPO=o/r gh pr create --fill' "$TMP/without.jsonl")"
check "line continuation body" "deny" "$PR_WALKTHROUGH" "$(pr_payload $'gh pr edit 12 --title x \\\n  --body-file b.md' "$TMP/without.jsonl")"
check "heredoc body mentions -h" "deny" "$PR_WALKTHROUGH" "$(pr_payload $'gh pr create --body-file - <<EOF\nCLI 에 -h 옵션 추가\nEOF' "$TMP/without.jsonl")"
check "quoted title mentions -h" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title "fix -h flag" --body-file b.md' "$TMP/without.jsonl")"
check "help on another command" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --body-file b.md && ls -h' "$TMP/without.jsonl")"
check "semicolon inside quoted title" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --title "a;b" --body-file f' "$TMP/without.jsonl")"
check "single-quoted double-quote does not bypass guard" "deny" "$PR_WALKTHROUGH" "$(pr_payload "echo 'say \"' && gh pr create --title \"x\" --body-file b.md" "$TMP/without.jsonl")"
check "nested command substitution edit" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit $(gh pr view --json number -q .number) --body-file b.md' "$TMP/without.jsonl")"
check "nested command substitution create" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'echo $(gh pr create --fill)' "$TMP/without.jsonl")"
check "double-quoted command substitution denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'url="$(gh pr create --fill)"' "$TMP/without.jsonl")"
check "double-quoted nested-quote edit substitution denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'url="$(gh pr edit 12 --title "foo" --body-file b.md)"' "$TMP/without.jsonl")"
check "env -u FOO wrapper before gh pr create denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'env -u FOO gh pr create --fill' "$TMP/without.jsonl")"
check "multiple command substitutions first denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'echo $(gh pr create --fill) $(date)' "$TMP/without.jsonl")"
check "single-quoted command substitution allowed" "allow" "$PR_WALKTHROUGH" "$(pr_payload "echo '\$(gh pr create --fill)'" "$TMP/without.jsonl")"
check "redirection 2>&1 before body-file denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 2>&1 --body-file b.md' "$TMP/without.jsonl")"
check "redirection 2>&1 after body-file denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --body-file b.md 2>&1' "$TMP/without.jsonl")"
check "comment with apostrophe before gh pr create denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload $'echo ok # don\'t\ngh pr create --fill\necho done # don\'t' "$TMP/without.jsonl")"
check "quoted heredoc doc example allowed" "allow" "$PR_WALKTHROUGH" "$(pr_payload $'cat <<\'EOF\'\ngh pr create --fill\nEOF' "$TMP/without.jsonl")"
check "quoted heredoc followed by real gh pr create denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload $'cat <<\'EOF\'\nexample\nEOF\ngh pr create --fill' "$TMP/without.jsonl")"
check "echo plain gh pr create string allowed" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'echo gh pr create --fill' "$TMP/without.jsonl")"
check "cross-tool read_file plus run_command denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --fill' "$TMP/cross-tool.jsonl")"
check "SKILL.md.bak suffix denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --fill' "$TMP/bak-suffix.jsonl")"
check "args before name in read_file allowed" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --fill' "$TMP/args-before-name.jsonl")"
check "slash command tag in non-user record denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --fill' "$TMP/non-user-cmd.jsonl")"
check "comment mentioning gh pr create allowed" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'echo ok # gh pr create --fill' "$TMP/without.jsonl")"
check "comment mentioning -h does not bypass" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --body-file b.md # fix -h' "$TMP/without.jsonl")"
check "pr edit -b flag" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 -b "new body"' "$TMP/without.jsonl")"
check "pr edit --body flag" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --body "new body"' "$TMP/without.jsonl")"
check "pr edit --body= flag" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --body="new body"' "$TMP/without.jsonl")"
check "pr edit --body-file= flag" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr edit 12 --body-file=b.md' "$TMP/without.jsonl")"
check "pr create with view_file template" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/with-template.jsonl")"
check "pr create with slash command tag" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/with-cmd.jsonl")"
check "plain mention without tool call still denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --title x --body-file b.md' "$TMP/mention-only.jsonl")"
check "missing transcriptPath denied" "deny" "$PR_WALKTHROUGH" '{"toolCall":{"name":"run_command","args":{"CommandLine":"gh pr create --fill"}}}'
check "non-existent transcriptPath denied" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh pr create --fill' "$TMP/does-not-exist.jsonl")"
check "null toolCall fails open cleanly" "allow" "$PR_WALKTHROUGH" '{"toolCall":null}'
check "ordinary command fast-path" "allow" "$PR_WALKTHROUGH" "$(pr_payload 'python3 -m unittest discover -s tests' "$TMP/without.jsonl")"
check "block-destructive ordinary command fast-path" "allow" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"python3 -m unittest discover -s tests"}}}'
check "unicode escaped rm blocked" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"\u0072\u006d -rf /"}}}'
check "unicode escaped git force push blocked" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"\u0067\u0069\u0074 push --force origin main"}}}'
check "tab escaped rm blocked" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"rm\t-rf /"}}}'
check "tab escaped git force push blocked" "deny" "$BLOCK" '{"toolCall":{"name":"run_command","args":{"CommandLine":"git\tpush --force origin main"}}}'
check "unicode escaped gh pr create blocked" "deny" "$PR_WALKTHROUGH" '{"toolCall":{"name":"run_command","args":{"CommandLine":"\u0067\u0068 pr create --title x --body y"}},"transcriptPath":"'"$TMP/without.jsonl"'"}'
check "tab escaped gh pr create blocked" "deny" "$PR_WALKTHROUGH" '{"toolCall":{"name":"run_command","args":{"CommandLine":"gh\tpr create --title x --body y"}},"transcriptPath":"'"$TMP/without.jsonl"'"}'
check "single-quoted gh pr create blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload "'gh' pr create --title x --body-file b.md" "$TMP/without.jsonl")"
check "double-quoted gh pr create blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload '"gh" pr create --title x --body-file b.md' "$TMP/without.jsonl")"
check "backslash-escaped gh pr create blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'g\h pr create --title x --body-file b.md' "$TMP/without.jsonl")"
check "single-quote split gh pr create blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload "g'h' pr create --fill" "$TMP/without.jsonl")"
check "empty single-quote split gh pr create blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload "g''h pr create --fill" "$TMP/without.jsonl")"
check "adjacent stdout redirection after gh blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh>/dev/null pr create --title x --body-file b.md' "$TMP/without.jsonl")"
check "adjacent stdin redirection after gh blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh</dev/null pr create --fill' "$TMP/without.jsonl")"
check "adjacent combined redirection after gh blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh&>/tmp/out pr create --title x --body-file b.md' "$TMP/without.jsonl")"
check "adjacent heredoc redirection after gh blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload $'gh<<EOF pr create --fill\nhi\nEOF' "$TMP/without.jsonl")"
check "adjacent here-string redirection after gh blocked" "deny" "$PR_WALKTHROUGH" "$(pr_payload 'gh<<<x pr create --fill' "$TMP/without.jsonl")"
check "pr-walkthrough invalid input fails open" "allow" "$PR_WALKTHROUGH" 'not-json'

# Realistic PreToolUse envelope containing "rm"/"git"/"dd" in paths/UUID:
# verify fast-path spawns 0 parser subprocesses and non-PR gh command spawns at most 1.
STUB_BIN="$TMP/stub-bin"
PARSER_LOG="$TMP/parser-calls.log"
mkdir -p "$STUB_BIN"
for tool in jq python3; do
  real_bin=$(command -v "$tool" 2>/dev/null || true)
  [ -n "$real_bin" ] || continue
  cat > "$STUB_BIN/$tool" <<EOF
#!/bin/bash
printf '%s\n' "$tool" >> "$PARSER_LOG"
exec "$real_bin" "\$@"
EOF
  chmod +x "$STUB_BIN/$tool"
done

check_parser_calls() {
  local name="$1" expected_decision="$2" expected_calls="$3" script="$4" payload="$5" output status actual actual_calls
  : > "$PARSER_LOG"
  set +e
  output=$(printf '%s' "$payload" | PATH="$STUB_BIN:$PATH" bash "$script" 2>/dev/null)
  status=$?
  set -e
  actual=$(printf '%s' "$output" | extract_decision)
  actual_calls=$(wc -l < "$PARSER_LOG" | tr -d ' ')
  if [ "$status" -eq 0 ] && [ "$actual" = "$expected_decision" ] && [ "$actual_calls" -eq "$expected_calls" ]; then
    passed=$((passed + 1))
  else
    failed=$((failed + 1))
    printf 'FAIL %s: expected status=0 decision=%s calls=%s, got status=%s decision=%s calls=%s (out=%s)\n' \
      "$name" "$expected_decision" "$expected_calls" "$status" "$actual" "$actual_calls" "$output" >&2
  fi
}

ENVELOPE_ORDINARY='{"session_id":"a1b2dd34-5678","transcriptPath":"/Users/example/.gemini/config/projects/github-app/tx.jsonl","cwd":"/Users/example/Projects/crm_messaging","toolCall":{"name":"run_command","args":{"CommandLine":"pytest -q"}}}'
ENVELOPE_GH_VIEW='{"session_id":"a1b2dd34-5678","transcriptPath":"/Users/example/.gemini/config/projects/github-app/tx.jsonl","cwd":"/Users/example/Projects/crm_messaging","toolCall":{"name":"run_command","args":{"CommandLine":"gh pr view 8 --json body"}}}'

check_parser_calls "block-destructive envelope fast-path skips parser" "allow" 0 "$BLOCK" "$ENVELOPE_ORDINARY"
check_parser_calls "require-pr-walkthrough envelope fast-path skips parser" "allow" 0 "$PR_WALKTHROUGH" "$ENVELOPE_ORDINARY"
check_parser_calls "require-pr-walkthrough non-PR gh parses command only once" "allow" 1 "$PR_WALKTHROUGH" "$ENVELOPE_GH_VIEW"

printf '%s passed, %s failed\n' "$passed" "$failed"
[ "$failed" -eq 0 ]
