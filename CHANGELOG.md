# Changelog

## 2026-11-21

- `claude-code-harness`를 기반으로 Google Antigravity(`agy` CLI / App / IDE) 전용 하네스 저장소(`agy-code-harness`)를 구성했습니다.
- 커스텀 서브에이전트 6개를 `.agents/agents/*.md` 형식(Gemini 4 Carbon/Neon/Argon 모델 라우팅, `commandExecutionPolicy`, `subagent: true`, `mainAgent: false`)으로 이식했습니다.
- 스킬 6개를 `.agents/skills/*/SKILL.md`로 이식하고 `invoke_subagent` / `send_message` 기반 재시도 조율을 반영했습니다.
- 안전 훅 2개를 Antigravity `PreToolUse` JSON 입출력 계약(`toolCall.args` → `{"decision":"allow"|"deny"}`) 및 `.agents/hooks.json` 형식으로 전환했습니다.
- `~/.gemini/config` 대상 심볼릭 링크 및 `hooks.json` 안전 병합 설치기(`scripts/install.py`)와 단위/훅 테스트를 추가했습니다.
- 사람 리뷰어용 읽기 전용 PR/브랜치 워크스루 스킬(`pr-walkthrough`, 총 7개 스킬)과 `references/walkthrough-template.md` 템플릿을 추가했습니다.
- `scripts/install.py`의 `exact_skill_dir_match`를 재귀적 비심볼릭 트리 및 SHA-256 해시 검증으로 확장해 다중 파일 스킬 디렉터리의 안전한 정리와 충돌 차단을 지원합니다.
- `coder` 및 `reviewer` 에이전트에 SLAP(단일 추상화 수준)·Stepdown Rule 기반 가독성 지침(과잉 추상화 방지 포함)을 추가했습니다.
- `anthropics/skills`의 `frontend-design` 스킬(`.agents/skills/frontend-design/`, Apache-2.0, 순수 Markdown, 총 8개 스킬)을 추가했습니다.

## 2026-12-13

- `require-pr-walkthrough.sh` 안전 훅을 추가해 같은 세션에서 `pr-walkthrough` 스킬을 거치지 않은 `gh pr create`/`gh pr new` 및 본문 수정 `gh pr edit`을 차단합니다(총 3개 안전 훅).
- `pr-walkthrough` 스킬과 템플릿을 CodeRabbit 워크스루 구조(Walkthrough 상황→문제→변경, 마이그레이션, Changes, 다크모드 안전 `rgba(66, 133, 244, 0.15)` 및 업무 말 중심 Sequence Diagram(s), Estimated code review effort, 봐 주셨으면 하는 곳, 배포)로 재구성하고 `--body-file` 기반 PR 본문 작성을 지원합니다.
- `coder.md`와 `work` 스킬에 Phase 테스트 통과 후 1회 리팩토링 패스 규칙을 추가했습니다(사소한 diff·리뷰 수정 회차 제외, git 되돌리기 금지).

## 2026-12-17

- `claude-code-harness#5`를 Antigravity 규격에 맞게 이식했습니다(총 10개 스킬):
  - `sequence-brief` 스킬(`.agents/skills/sequence-brief/`)을 추가하고 `plan`/`orchestrator` 스킬에서 런타임 흐름 변경 시 사전 시퀀스 그림 아티팩트 확인을 연동했습니다.
  - `pr-wait` 스킬(`.agents/skills/pr-wait/`, `scripts/pr_wait.py`, `tests/test_pr_wait.py`)을 추가해 모델 턴 소비 없이 백그라운드로 PR 리뷰·실패 검사·머지를 감시합니다(`STATE_DIR: ~/.gemini/config/pr-wait`).
  - `pr-walkthrough` 시퀀스 다이어그램 규칙에 실제 리소스 participant 원칙(파일·함수 금지, 내부 호출은 자기 화살표)과 기호 나열 금지 규칙을 반영했습니다.
