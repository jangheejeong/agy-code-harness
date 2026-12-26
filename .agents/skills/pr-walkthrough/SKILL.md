---
name: pr-walkthrough
description: Build a repository-read-only, human-friendly Korean walkthrough of a GitHub pull request or local branch diff to accelerate code review, either as a PR body or as an Antigravity artifact/guide. Use for PR onboarding, diff explanations, reviewer guides, or "PR 본문 쉽게 고쳐줘"; do not edit code, replace `review` verdicts, approve or merge PRs, or post comments to GitHub.
---

# PR Walkthrough

Produce a low-cognitive-load Korean explanation for a human reviewer without modifying repository files.

1. Gather complete change context:
   - For a GitHub PR: `gh pr view --json body,baseRefName,headRefName` and `git diff origin/<base>...origin/<head>` (or `gh pr diff`). Save the current body to scratch before changing it.
   - For a local branch: resolve the base branch and inspect `git diff <base>...HEAD` plus any in-scope untracked files.
   - Read surrounding functions, schemas, routers, and callers—never rely on diff hunks alone. When re-editing an existing body after new commits, re-check every Changes row against the latest head. Confirm endpoint paths, error codes, and migration names from the code.
2. For large multi-module PRs, optionally delegate read-only mapping of untouched callers or module boundaries to `explorer`.
3. Write it with `./references/walkthrough-template.md`:
   - 맨 위에 유즈케이스(지금 동작 → 이번 PR 이후, 지어낸 예시 값 하나로 끝까지 번호 매긴 단계, 갈래 불릿, 기존 동작이 그대로인 조건)를 둔다. 예시 값은 본문 전체(Walkthrough·그림)에서 같은 것을 쓴다. 그다음 CodeRabbit 워크스루와 같은 모양: Walkthrough → 마이그레이션(있음/없음 항상 명시, diff 경로로 판정) → Changes(같은 목적의 파일을 묶은 `묶음 / 파일 | 요약` 표, 요약은 diff 에서 실제로 바뀐 함수·필드·오류 코드로) → Sequence Diagram(s)(설명의 중심, 바뀐 흐름 전부, `autonumber`, 신규·변경 단계는 `rect` 강조, participant 는 실제 리소스(서비스·외부 시스템·DB·사람)를 영문으로, 파일·함수 금지) → Estimated code review effort → 봐 주셨으면 하는 곳(최대 3) → 배포 → 머지 전 손으로 확인할 것.
   - Plain, short Korean sentences. Facts only, checked against the diff. 본문 문장도 누가 무엇을 하는지 주어와 서술어를 갖춰 쓰고(Changes 요약 칸은 예외), 다 쓴 뒤 처음 보는 리뷰어의 눈으로 다시 읽어 한 번에 이해되지 않는 문장을 고친다.
   - 그림 하나에는 대표 사례 하나만 10단계 안팎으로 그린다. `alt`·`opt` 를 겹치지 않고, 바뀌지 않은 갈래와 바로 끝나는 갈래는 그림 아래 불릿으로 뺀다(이번 PR 에서 새로 생기거나 바뀐 거절은 그림에 남긴다).
   - 유즈케이스는 사용자 눈(무엇을 하면 무엇이 보이는지), Walkthrough 는 시스템 눈으로 원인(어느 판정이 그렇게 만드는지) → 변경(새 계약과 그대로인 것) 순서로 쓰고, 같은 장면·갈래를 두 절에 되풀이하지 않는다. 코드·로그 속 용어(예: "배달", "임계")를 직역해 옮기지 말고 실제 동작으로 풀어 쓴다. 그림의 화살표 메시지·`alt` 조건도 같다(DB 상태값·SQL 용어 금지).
   - 그림은 상황이 생기는 앞 단계부터 그린다. 갈래마다 뒤에 두 단계 이상이 이어지면 갈래마다 그림을 나눈다. 서비스 사이 식별자를 언제 발급하고 언제 실어 보내는지, 결과 상태가 무엇인지 적는다. 그림 제목은 누가 무엇을 하면 어떻게 되는지를 주어와 서술어가 있는 문장으로 쓰고 "세 번째 그림" 같은 순번 머리말은 쓰지 않는다. 결과 값이 갈래를 가르면 제목을 `경우 N. 상황 → 결과 값` 으로 쓰고(상황은 문장으로), 재시도처럼 따로 설명이 필요한 동작은 그림 앞 "먼저 알아 둘 것"으로 푼다. 원인이 그림 밖 흐름에 있는 갈래는 "드문 경우" 불릿으로 뺀다. 다른 서비스의 거절 갈래는 그 서비스가 확인하는 것을 자기 화살표로, 대표 이유를 거절 응답에 적는다. 채널마다 거치는 리소스가 다르면 채널마다 그림을 나누고, participant 는 화살표에 처음 등장하는 순서대로 왼쪽부터 둔다.
   - 그림 강조색은 반투명 `rgba(66, 133, 244, 0.15)` 만 쓴다(다크 모드에서도 글자가 보이게).
   - 채널·사용자를 내부 기호(`C1`)로 부르지 않는다. 화살표 글에는 `#` 를 쓰지 않고(뒤가 잘린다) Mermaid 예약어(`par`, `end` 등)를 participant 이름으로 쓰지 않으며, 넣기 전에 파서로 확인한다.
4. Output:
   - Default: return the explanation as a user-facing Antigravity Markdown Artifact (or in-conversation Markdown). Do not edit repository files, approve, or merge PRs.
   - When the user asks to create or update the PR body: write the new body to a scratch file and keep any CodeRabbit auto-generated block verbatim at the end. Show the draft and what was shortened or dropped, and apply it with `gh pr create --body-file <file>` or `gh pr edit <n> --body-file <file>` only after the user confirms. Always pass the body as a file, never inline with `--body "..."`, because backticks inside double quotes run as shell commands. Editing the PR body is allowed; PR comments and review replies are not.
5. Never post PR comments or reviews yourself. If the user wants the walkthrough as a comment, show a ready-to-paste draft that uses only repo-relative paths or GitHub PR links; the user posts it.
