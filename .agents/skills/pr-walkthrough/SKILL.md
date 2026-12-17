---
name: pr-walkthrough
description: Build a repository-read-only, human-friendly Korean walkthrough of a GitHub pull request or local branch diff to accelerate code review, either as a PR body or as an Antigravity artifact/guide. Use for PR onboarding, diff explanations, reviewer guides, or "PR 본문 쉽게 고쳐줘"; do not edit code, replace `review` verdicts, approve or merge PRs, or post comments to GitHub.
---

# PR Walkthrough

Produce a low-cognitive-load Korean explanation for a human reviewer without modifying repository files.

1. Gather complete change context:
   - For a GitHub PR: `gh pr view --json body,baseRefName,headRefName` and `git diff origin/<base>...origin/<head>` (or `gh pr diff`). Save the current body to scratch before changing it.
   - For a local branch: resolve the base branch and inspect `git diff <base>...HEAD` plus any in-scope untracked files.
   - Read surrounding functions, schemas, routers, and callers—never rely on diff hunks alone. Confirm endpoint paths, error codes, and migration names from the code.
2. For large multi-module PRs, optionally delegate read-only mapping of untouched callers or module boundaries to `explorer`.
3. Write it with `./references/walkthrough-template.md`:
   - CodeRabbit 워크스루와 같은 모양: Walkthrough → 마이그레이션(있음/없음 항상 명시, diff 경로로 판정) → Changes(같은 목적의 파일을 묶은 `묶음 / 파일 | 요약` 표, 요약은 diff 에서 실제로 바뀐 함수·필드·오류 코드로) → Sequence Diagram(s)(설명의 중심, 바뀐 흐름 전부, `autonumber`, 신규·변경 단계는 `rect` 강조, participant 는 실제 리소스(서비스·외부 시스템·DB·사람)를 영문으로, 파일·함수 금지) → Estimated code review effort → 봐 주셨으면 하는 곳(최대 3) → 배포 → 머지 전 손으로 확인할 것.
   - Plain, short Korean sentences. Facts only, checked against the diff.
   - Walkthrough 는 업무 상황(누가 무엇을 하면 어떤 시스템이 무엇을 하는지) → 문제 → 변경 순서로 쓴다. 코드·로그 속 용어(예: "배달", "임계")를 직역해 옮기지 말고 실제 동작으로 풀어 쓴다. 그림의 화살표 메시지·`alt` 조건도 같다(DB 상태값·SQL 용어 금지).
   - 그림 강조색은 반투명 `rgba(66, 133, 244, 0.15)` 만 쓴다(다크 모드에서도 글자가 보이게).
4. Output:
   - Default: return the explanation as a user-facing Antigravity Markdown Artifact (or in-conversation Markdown). Do not edit repository files, approve, or merge PRs.
   - When the user asks to create or update the PR body: write the new body to a scratch file and keep any CodeRabbit auto-generated block verbatim at the end. Show the draft and what was shortened or dropped, and apply it with `gh pr create --body-file <file>` or `gh pr edit <n> --body-file <file>` only after the user confirms. Always pass the body as a file, never inline with `--body "..."`, because backticks inside double quotes run as shell commands. Editing the PR body is allowed; PR comments and review replies are not.
5. Never post PR comments or reviews yourself. If the user wants the walkthrough as a comment, show a ready-to-paste draft that uses only repo-relative paths or GitHub PR links; the user posts it.
