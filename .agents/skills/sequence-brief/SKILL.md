---
name: sequence-brief
description: Before starting work that changes a runtime flow (messages, requests, jobs), create a standalone HTML sequence-diagram artifact showing the current flow, the fixed flow, and the work plan, with evidence in hover text, then get it reviewed and confirmed. Use when work is about to start after an investigation, for "작업 시작", "아티팩트로 시퀀스 다이어그램", "작업을 어떻게 할지 시퀀스에 담아"; do not use for a trivial edit, a factual answer, PR bodies (use pr-walkthrough), or code changes themselves.
---

# Sequence Brief

작업을 시작하기 전에, 사용자가 그림만 보고 "지금 어떻게 돌고, 무엇을 어떻게 고칠지"를 알 수 있는 아티팩트를 만든다. 코드는 사용자가 이 그림을 확인한 뒤에 고친다.

1. 근거를 모은다.
   - 흐름에 걸린 저장소의 실제 코드를 읽는다. 배포되는 브랜치(예: `origin/staging`, `origin/dev`) 기준으로 `file:line`, 함수명, 설정값을 확인한다.
   - 코드로 확인하지 못한 것(인프라 설정, 외부 서비스 제한)은 "참고: 코드로 확인하지 않음"으로 표시할 것을 따로 적어 둔다.
2. `./references/artifact-layout.md` 대로 한 파일짜리 HTML 아티팩트를 만든다. 대화의 아티팩트 디렉터리(`<appDataDir>/brain/<conversation-id>/scratch/sequence-brief.html` 등)에 저장하고 경로를 보고한다.
3. 실제 고객 이름·연락처·사업자번호 같은 개인 정보는 넣지 않고, 화면 예시에는 가짜 값을 쓴다. 비밀값·토큰·내부 접속 주소·환경변수는 이름만 쓰고 값은 넣지 않는다.
4. `reviewer` 에게 아티팩트의 사실(흐름·근거 위치)과 작업 계획(빠진 단계, 위험, 실패 시 대체 경로)을 읽기 전용으로 검토받는다. 저장한 HTML 파일 경로와 근거 저장소·기준 브랜치를 함께 넘긴다. 지적을 반영해 파일을 갱신한다. 흐름·근거 위치·작업 계획을 고쳤으면 한 번만 더 검토받고, 그다음에는 남은 지적을 결정할 것에 적어 사용자에게 넘긴다.
5. 사용자에게 아티팩트 경로와 결정할 것만 보고한다. 결정할 것은 선택지마다 추천 하나를 붙인다.
6. 사용자가 확인하면 작업을 시작한다(`plan` 스킬이 필요하면 이 그림의 작업 계획을 `Plans.md` 로 옮긴다). 작업 중 계획이 바뀌면 같은 아티팩트 파일을 고쳐 다시 보고한다.

PR 본문은 이 아티팩트를 옮겨 쓰지 않는다. PR 본문은 `pr-walkthrough` 가 diff 를 기준으로 따로 쓴다.
