#!/bin/bash
# Antigravity PreToolUse hook (matcher: run_command): PR 본문을 쓰는 gh 명령은 pr-walkthrough 스킬을 거친 뒤에만 허용한다.
# 대상: `gh pr create`/`gh pr new`, 본문을 바꾸는 `gh pr edit --body/--body-file/-b/-F`.
# 판정: 이 세션 대화 기록(transcriptPath)에 pr-walkthrough 스킬 호출(read_file/view_file)이 있으면 통과.
# Protocol: stdout JSON {"decision":"deny","reason":"..."} to block, {"decision":"allow"} to pass through (exit 0).
#
# 알려진 한계(의도적으로 막지 않음):
# - `gh api -X PATCH .../pulls/N -f body=...` 처럼 gh api 로 본문을 바꾸는 우회는 보지 않는다.
# - 서브에이전트에서 실행돼도 훅이 받는 transcriptPath 는 해당 실행 컨텍스트의 기록이다.
#   서브에이전트에서 PR 을 생성할 때 메인 세션에서만 pr-walkthrough 를 실행했다면 차단될 수 있다.
# - 대화 기록에 pr-walkthrough 스킬 읽기 흔적이 있기만 하면 통과한다(호출 대상 PR 은 구분하지 않는다).
# - 따옴표 안을 비우므로 `bash -c "gh pr create ..."` 는 보지 않는다. heredoc 본문의 홑따옴표 개수가
#   홀수면 뒤따르는 명령이 따옴표 구간으로 잘못 묶여 빠질 수 있다.
# - `gh pr -R o/r create` 처럼 하위 명령 앞에 옵션이 오거나, `-bx` 처럼 옵션과 값이 붙은 형태는 보지 않는다.
# - perl 이 없으면(macOS 는 /usr/bin/perl 기본 탑재) 문자열 정리 없이 ; & | 로만 나눈다.

set -u

INPUT=$(cat)

allow() {
  printf '{"decision":"allow"}\n'
  exit 0
}

block() {
  local reason="BLOCKED (require-pr-walkthrough.sh): $1"
  if command -v jq >/dev/null 2>&1; then
    jq -nc --arg reason "$reason" '{decision: "deny", reason: $reason}'
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import json, sys; print(json.dumps({"decision": "deny", "reason": sys.argv[1]}))' "$reason"
  else
    printf '{"decision":"deny","reason":"BLOCKED (require-pr-walkthrough.sh)"}\n'
  fi
  exit 0
}

# --- JSON extraction: jq -> python3 -> loud-warn fail-open (block-destructive.sh 와 같은 방식) ---
if command -v jq >/dev/null 2>&1; then
  EXTRACTOR="jq"
elif command -v python3 >/dev/null 2>&1; then
  EXTRACTOR="python3"
else
  echo "[require-pr-walkthrough] WARNING: jq and python3 both missing — pr-walkthrough guard is DISABLED" >&2
  allow
fi

read_field() {
  local field="$1"
  if [ "$EXTRACTOR" = "jq" ]; then
    printf '%s' "$INPUT" | jq -r --arg f "$field" '
      if type != "object" then ""
      elif $f == "command" then ((.toolCall? | objects | .args? | objects | (.CommandLine // .command)) // "")
      else (.transcriptPath // "") end' 2>/dev/null || true
  else
    printf '%s' "$INPUT" | python3 -c '
import json, sys
field = sys.argv[1]
try:
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        sys.exit(0)
    if field == "command":
        tc = data.get("toolCall")
        args = tc.get("args") if isinstance(tc, dict) else None
        if isinstance(args, dict):
            val = args.get("CommandLine") or args.get("command") or ""
            if isinstance(val, str):
                print(val)
    else:
        val = data.get("transcriptPath") or ""
        if isinstance(val, str):
            print(val)
except Exception:
    pass
' "$field" 2>/dev/null || true
  fi
}

CMD=$(read_field command)
[ -z "$CMD" ] && allow

# Fast-path: 일반 명령(git status, ls 등)은 gh 나 줄 이어쓰기가 없으면 즉시 통과한다.
case "$CMD" in
  *gh*|*\\*) ;;
  *) allow ;;
esac

# 판별 전에 명령 문자열을 한 번 정리한다.
# 1) 줄 끝 `\` 이어쓰기를 합친다. 2) 따옴표 안 문자열을 왼쪽부터 한 번에 비운다(여러 줄 포함).
# 3) 셸 `#` 주석을 제거한다. 4) 명령 치환($(..), <(..), `..`)은 바깥과 분리해 둘 다 검사한다.
# 5) 줄바꿈·;·&·| 를 명령 구분으로 보고 한 줄에 한 조각씩 나눈다.
command_segments() {
  if command -v perl >/dev/null 2>&1; then
    printf '%s' "$CMD" | perl -0777 -pe '
      s/\\\n/ /g;
      s/"(?:[^"\\]|\\.)*"|\x27[^\x27]*\x27/""/gs;
      s/(?:^|[ \t])#[^\n]*//gm;
      my @extra;
      while (s/\$\(([^()]*)\)/ /g) { push @extra, $1; }
      while (s/[<>]\(([^()]*)\)/ /g) { push @extra, $1; }
      while (s/`([^`]*)`/ /g) { push @extra, $1; }
      $_ .= "\n" . join("\n", @extra) if @extra;
      s/[;&|]/\n/g;
    '
  else
    printf '%s' "$CMD" | tr ';&|' '\n\n\n'
  fi
}

# 조각 안의 gh 호출을 `gh pr <하위명령> ...` 꼴로 떼어 낸다.
# 앞에 rtk·command·환경변수·경로(/opt/homebrew/bin/gh)가 붙어도 잡는다.
GH_PR_PREFIX='(^|[[:space:](`])([^[:space:]()`]*/)?gh[[:space:]]+pr[[:space:]]+'

gh_pr_calls() {
  command_segments | grep -E -- "$GH_PR_PREFIX" | sed -E "s#.*${GH_PR_PREFIX}#gh pr #"
}

writes_pr_body() {
  local call sub
  while IFS= read -r call; do
    [ -z "$call" ] && continue
    # 도움말 요청은 그 gh 호출 안에서만 본다(다른 명령의 -h 는 무시).
    printf '%s' "$call" | grep -Eq -- '[[:space:]](--help|-h)([[:space:]]|$)' && continue
    sub=$(printf '%s' "$call" | awk '{print $3}')
    case "$sub" in
      create|new) return 0 ;;
      edit)
        printf '%s' "$call" | grep -Eq -- '[[:space:]](--body|--body-file|-b|-F)([[:space:]=]|$)' && return 0
        ;;
    esac
  done <<EOF
$(gh_pr_calls)
EOF
  return 1
}

pr_walkthrough_used() {
  local transcript
  transcript=$(read_field transcript)
  [ -n "$transcript" ] && [ -f "$transcript" ] || return 1
  LC_ALL=C grep -Eq -- '"name"[[:space:]]*:[[:space:]]*"(read_file|view_file)".*skills/pr-walkthrough/(SKILL\.md|references/walkthrough-template\.md)|<command-name>/?pr-walkthrough</command-name>' "$transcript"
}

writes_pr_body || allow
pr_walkthrough_used && allow

block "PR 본문은 pr-walkthrough 스킬로 작성해야 합니다. 먼저 pr-walkthrough 스킬(SKILL.md)을 읽어 본문을 만든 뒤 --body-file 로 다시 시도하세요."
