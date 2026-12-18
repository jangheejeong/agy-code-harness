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
# - `bash -c "gh pr create ..."` 처럼 하위 셸 문자열 인자는 보지 않는다.
# - `gh pr -R o/r create` 처럼 하위 명령 앞에 옵션이 오거나, `-bx` 처럼 옵션과 값이 붙은 형태는 보지 않는다.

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

# --- Fast-path command extraction: jq -> python3 -> loud-warn fail-open ---
if command -v jq >/dev/null 2>&1; then
  CMD=$(printf '%s' "$INPUT" | jq -r '
    if type != "object" then ""
    else ((.toolCall? | objects | .args? | objects | (.CommandLine // .command)) // "") end' 2>/dev/null || true)
elif command -v python3 >/dev/null 2>&1; then
  CMD=$(printf '%s' "$INPUT" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        sys.exit(0)
    tc = data.get("toolCall")
    args = tc.get("args") if isinstance(tc, dict) else None
    if isinstance(args, dict):
        val = args.get("CommandLine") or args.get("command") or ""
        if isinstance(val, str):
            print(val)
except Exception:
    pass
' 2>/dev/null || true)
else
  echo "[require-pr-walkthrough] WARNING: jq and python3 both missing — pr-walkthrough guard is DISABLED" >&2
  allow
fi

[ -z "$CMD" ] && allow

# Fast-path: 일반 명령(git status, ls 등)은 gh 나 줄 이어쓰기가 없으면 즉시 통과한다.
case "$CMD" in
  *gh*|*\\*) ;;
  *) allow ;;
esac

if ! command -v python3 >/dev/null 2>&1; then
  echo "[require-pr-walkthrough] WARNING: python3 missing — pr-walkthrough guard is DISABLED" >&2
  allow
fi

# python3 로 셸 명령(따옴표·주석·heredoc·리다이렉션·중첩 치환)과 JSONL 대화 기록을 정확히 판정한다.
# exit 0 = allow, exit 10 = deny
printf '%s' "$INPUT" | python3 -c '
import json
import os
import re
import sys

WRAPPER_CMDS = {"rtk", "command", "env", "exec", "nohup", "time", "builtin", "sudo"}
SKILL_SUFFIXES = (
    "/skills/pr-walkthrough/SKILL.md",
    "/skills/pr-walkthrough/references/walkthrough-template.md",
)
CMD_TAG_RE = re.compile(r"<command-name>/?pr-walkthrough</command-name>")
REDIR_OP_RE = re.compile(r"^(?:\d*[<>]&-|\d*[<>]&?\d+|\d*>>|\d*<>|&>>|&>|\d*[<>])$")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def scan_cmd_subst(text: str, start: int):
    """Scan $(...), <(...), or >(...) starting at start (index of $, <, or >). Returns (inner, end_pos)."""
    n = len(text)
    depth = 1
    j = start + 2
    in_sq = False
    in_dq = False
    while j < n and depth > 0:
        c = text[j]
        if not in_sq and c == "\\":
            j += 2
            continue
        if not in_dq and c == "\x27":
            in_sq = not in_sq
        elif not in_sq and c == "\"":
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
        j += 1
    return text[start + 2 : j - 1 if depth == 0 else j], j


def extract_substitutions(text: str):
    """Extract command text inside $(...), <(...), >(...), and `...` from double-quoted or unquoted text."""
    subs = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "`":
            j = i + 1
            buf = []
            while j < n and text[j] != "`":
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            subs.append("".join(buf))
            i = j + 1
            continue
        if i + 1 < n and ch in ("$", "<", ">") and text[i + 1] == "(":
            inner, i = scan_cmd_subst(text, i)
            subs.append(inner)
            continue
        i += 1
    return subs


def _skip_heredoc_bodies(text: str, pos: int, heredocs: list, extra_subs: list) -> int:
    """Consume pending heredoc bodies starting after a newline; return new index."""
    n = len(text)
    for delim, quoted, strip_tabs in heredocs:
        body_lines = []
        while pos < n:
            nl = text.find("\n", pos)
            if nl == -1:
                line = text[pos:]
                pos = n
            else:
                line = text[pos:nl]
                pos = nl + 1
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate == delim:
                break
            body_lines.append(line)
        if not quoted and body_lines:
            extra_subs.extend(extract_substitutions("\n".join(body_lines)))
    return pos


def _parse_heredoc_delim(text: str, pos: int):
    """Parse <<[-]DELIM starting after <<. Returns (delim, quoted, strip_tabs, new_pos) or None."""
    n = len(text)
    strip_tabs = False
    if pos < n and text[pos] == "-":
        strip_tabs = True
        pos += 1
    while pos < n and text[pos] in (" ", "\t"):
        pos += 1
    if pos >= n or text[pos] in ("\n", ";", "&", "|", "<", ">"):
        return None
    quoted = False
    buf = []
    while pos < n and text[pos] not in (" ", "\t", "\n", ";", "&", "|", "<", ">"):
        c = text[pos]
        if c == "\x27":
            quoted = True
            pos += 1
            while pos < n and text[pos] != "\x27":
                buf.append(text[pos])
                pos += 1
            pos += 1
        elif c == "\"":
            quoted = True
            pos += 1
            while pos < n and text[pos] != "\"":
                if text[pos] == "\\" and pos + 1 < n:
                    buf.append(text[pos + 1])
                    pos += 2
                else:
                    buf.append(text[pos])
                    pos += 1
            pos += 1
        elif c == "\\" and pos + 1 < n:
            quoted = True
            buf.append(text[pos + 1])
            pos += 2
        else:
            buf.append(c)
            pos += 1
    delim = "".join(buf)
    return (delim, quoted, strip_tabs, pos) if delim else None


def parse_commands(script: str, depth: int = 0):
    """Lex a shell script into a list of simple-command token lists, including nested substitutions."""
    if depth > 8:
        return []
    commands = []
    current = []
    extra_subs = []
    heredocs = []
    tok = []
    has_tok = False
    i = 0
    n = len(script)

    def flush_tok():
        nonlocal has_tok
        if has_tok:
            current.append("".join(tok))
            tok.clear()
            has_tok = False

    def flush_cmd():
        flush_tok()
        if current:
            commands.append(list(current))
            current.clear()

    while i < n:
        c = script[i]
        # Line continuation outside quotes
        if c == "\\" and i + 1 < n and script[i + 1] == "\n":
            i += 2
            continue
        # Whitespace
        if c in (" ", "\t"):
            flush_tok()
            i += 1
            continue
        # Newline ends command and triggers pending heredoc bodies
        if c == "\n":
            flush_cmd()
            i += 1
            if heredocs:
                i = _skip_heredoc_bodies(script, i, heredocs, extra_subs)
                heredocs.clear()
            continue
        # Shell comment at token boundary
        if c == "#" and not has_tok:
            nl = script.find("\n", i)
            i = n if nl == -1 else nl
            continue
        # Single-quoted string (opaque)
        if c == "\x27":
            has_tok = True
            i += 1
            while i < n and script[i] != "\x27":
                tok.append(script[i])
                i += 1
            i += 1
            continue
        # Double-quoted string (handle nested $(...) and `...` directly so nested quotes do not break scanning)
        if c == "\"":
            has_tok = True
            i += 1
            while i < n and script[i] != "\"":
                if script[i] == "\\" and i + 1 < n:
                    if script[i + 1] == "\n":
                        i += 2
                        continue
                    tok.append(script[i + 1])
                    i += 2
                elif script[i] == "$" and i + 1 < n and script[i + 1] == "(":
                    inner, i = scan_cmd_subst(script, i)
                    extra_subs.append(inner)
                    tok.append("__SUB__")
                elif script[i] == "`":
                    i += 1
                    buf = []
                    while i < n and script[i] != "`":
                        if script[i] == "\\" and i + 1 < n:
                            buf.append(script[i + 1])
                            i += 2
                        else:
                            buf.append(script[i])
                            i += 1
                    extra_subs.append("".join(buf))
                    tok.append("__SUB__")
                    i += 1
                else:
                    tok.append(script[i])
                    i += 1
            i += 1
            continue
        # Backtick command substitution
        if c == "`":
            has_tok = True
            i += 1
            buf = []
            while i < n and script[i] != "`":
                if script[i] == "\\" and i + 1 < n:
                    buf.append(script[i + 1])
                    i += 2
                else:
                    buf.append(script[i])
                    i += 1
            extra_subs.append("".join(buf))
            tok.append("__SUB__")
            i += 1
            continue
        # $(...) / <(...) / >(...) command or process substitution
        if i + 1 < n and c in ("$", "<", ">") and script[i + 1] == "(":
            has_tok = True
            sub_depth = 1
            j = i + 2
            in_sq = False
            in_dq = False
            while j < n and sub_depth > 0:
                ch = script[j]
                if not in_sq and ch == "\\":
                    j += 2
                    continue
                if not in_dq and ch == "\x27":
                    in_sq = not in_sq
                elif not in_sq and ch == "\"":
                    in_dq = not in_dq
                elif not in_sq and not in_dq:
                    if ch == "(":
                        sub_depth += 1
                    elif ch == ")":
                        sub_depth -= 1
                j += 1
            extra_subs.append(script[i + 2 : j - 1 if sub_depth == 0 else j])
            tok.append("__SUB__")
            i = j
            continue
        # Here-document << or <<- (not <<<)
        if c == "<" and i + 1 < n and script[i + 1] == "<" and not (i + 2 < n and script[i + 2] == "<"):
            flush_tok()
            parsed = _parse_heredoc_delim(script, i + 2)
            if parsed is not None:
                delim, quoted, strip_tabs, new_i = parsed
                heredocs.append((delim, quoted, strip_tabs))
                i = new_i
                continue
        # Redirections containing & (e.g. 2>&1, >&2, <&0, &>, &>>) must NOT split commands
        if c in ("<", ">") or (c == "&" and i + 1 < n and script[i + 1] == ">"):
            # Check if current token is an fd number like "2"
            if has_tok and "".join(tok).isdigit() and c in ("<", ">"):
                pass
            else:
                flush_tok()
            # Consume redirection operator
            op_start = i
            if c == "&":
                i += 2 if (i + 2 < n and script[i + 2] == ">") else 1
                if i < n and script[i] == ">":
                    i += 1
            else:
                i += 1
                if i < n and script[i] in ("<", ">", "&"):
                    i += 1
                    if script[op_start:i] == "<<" and i < n and script[i] == "<":
                        i += 1
                    elif script[i - 1] == "&":
                        if i < n and script[i] == "-":
                            i += 1
                        else:
                            while i < n and script[i].isdigit():
                                i += 1
            redir_str = ("".join(tok) if has_tok else "") + script[op_start:i]
            tok.clear()
            has_tok = False
            current.append(redir_str)
            continue
        # Command separators: ; | || & && ( )
        if c in (";", "|", "&", "(", ")"):
            flush_cmd()
            if i + 1 < n and script[i : i + 2] in ("||", "&&"):
                i += 2
            else:
                i += 1
            continue
        # Escaped char outside quotes
        if c == "\\" and i + 1 < n:
            has_tok = True
            tok.append(script[i + 1])
            i += 2
            continue
        has_tok = True
        tok.append(c)
        i += 1

    flush_cmd()
    for sub in extra_subs:
        if sub.strip():
            commands.extend(parse_commands(sub, depth + 1))
    return commands


def strip_redirections(tokens: list) -> list:
    """Remove redirection tokens and their target filenames from a simple command."""
    out = []
    skip_next = False
    for t in tokens:
        if skip_next:
            skip_next = False
            continue
        if REDIR_OP_RE.match(t):
            # Operators ending in an fd/dash (2>&1, >&-) take no separate target token
            if not re.search(r"&(?:\d+|-)$", t):
                skip_next = True
            continue
        out.append(t)
    return out


def is_pr_body_write(tokens: list) -> bool:
    args = strip_redirections(tokens)
    idx = 0
    while idx < len(args):
        t = args[idx]
        if ENV_ASSIGN_RE.match(t):
            idx += 1
            continue
        base = os.path.basename(t)
        if base in WRAPPER_CMDS:
            idx += 1
            # Skip flags on wrapper commands (including value-taking env flags like -u FOO, -C DIR)
            while idx < len(args) and args[idx].startswith("-"):
                flag = args[idx]
                idx += 1
                if base == "env" and flag in ("-u", "-C", "--unset", "--chdir") and idx < len(args):
                    idx += 1
            continue
        break
    if idx + 2 >= len(args):
        return False
    if os.path.basename(args[idx]) != "gh" or args[idx + 1] != "pr":
        return False
    rest = args[idx + 2 :]
    if any(arg in ("--help", "-h") for arg in rest):
        return False
    sub = rest[0]
    if sub in ("create", "new"):
        return True
    if sub == "edit":
        for arg in rest[1:]:
            if arg in ("--body", "--body-file", "-b", "-F") or arg.startswith(("--body=", "--body-file=")):
                return True
    return False


def _clean_path(val) -> str:
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("\"", "\x27"):
        s = s[1:-1]
    return s


def _tool_call_reads_pr_walkthrough(tc) -> bool:
    if not isinstance(tc, dict):
        return False
    name = tc.get("name")
    if name not in ("read_file", "view_file"):
        return False
    args = tc.get("args")
    if not isinstance(args, dict):
        return False
    for key in ("Path", "AbsolutePath"):
        path = _clean_path(args.get(key))
        if path and any(path.endswith(suffix) for suffix in SKILL_SUFFIXES):
            return True
    return False


def _is_user_record(rec: dict) -> bool:
    return (
        rec.get("type") in ("USER_INPUT", "user")
        or rec.get("source") == "USER"
    )


def transcript_used_pr_walkthrough(transcript_path: str) -> bool:
    if not transcript_path or not os.path.isfile(transcript_path):
        return False
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict):
                    continue
                tool_calls = rec.get("tool_calls")
                if isinstance(tool_calls, list):
                    for tc in tool_calls:
                        if _tool_call_reads_pr_walkthrough(tc):
                            return True
                if _is_user_record(rec):
                    for field in ("content", "message", "text"):
                        val = rec.get(field)
                        if isinstance(val, str) and CMD_TAG_RE.search(val):
                            return True
    except OSError:
        return False
    return False


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(data, dict):
        return 0
    tc = data.get("toolCall")
    args = tc.get("args") if isinstance(tc, dict) else None
    cmd = (args.get("CommandLine") or args.get("command") or "") if isinstance(args, dict) else ""
    if not isinstance(cmd, str) or not cmd:
        return 0
    cmds = parse_commands(cmd)
    if not any(is_pr_body_write(tokens) for tokens in cmds):
        return 0
    transcript = data.get("transcriptPath")
    if isinstance(transcript, str) and transcript_used_pr_walkthrough(transcript):
        return 0
    return 10


sys.exit(main())
'
STATUS=$?
if [ "$STATUS" -eq 10 ]; then
  block "PR 본문은 pr-walkthrough 스킬로 작성해야 합니다. 먼저 pr-walkthrough 스킬(SKILL.md)을 읽어 본문을 만든 뒤 --body-file 로 다시 시도하세요."
fi
allow
