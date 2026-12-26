# Antigravity (AGY) Code Harness

Google Antigravity(`agy` CLI, Antigravity App, IDE)의 기본 동작을 덮어쓰지 않고, 계획·구현·리뷰·릴리스를 일관되게 돕는 가벼운 개인용 하네스입니다.

## 구성

- 커스텀 서브에이전트 6개 (`.agents/agents/`): `explorer`, `planner`, `coder`, `tester`, `reviewer`, `documenter`
- 스킬 10개 (`.agents/skills/`): `plan`, `work`, `review`, `release`, `setup`, `orchestrator`, `pr-walkthrough`, `sequence-brief`, `pr-wait`, `frontend-design`
- 안전 훅 3개 (`.agents/hooks/` + `.agents/hooks.json`): 파괴적 명령 차단, 비밀 파일 쓰기 차단, `pr-walkthrough` 없이 PR 본문 쓰기 차단
- 설치기 (`scripts/install.py`): 정본을 전역 `~/.gemini/config`에 심볼릭 링크하고 `hooks.json`의 `agy-harness-safety`만 안전하게 병합

수명주기 훅 루프, 디스크 재시도 카운터, 외부 `agy -p` runner, 에이전트 호출 알림, 편집 후 자동 lint는 사용하지 않습니다. 재시도가 필요하면 `orchestrator` 스킬이 대화 안에서 `send_message`로만 조율합니다.

## 권장 흐름

작은 수정은 메인 에이전트가 직접 처리합니다. 요구사항이나 위험이 있는 변경은 다음 흐름을 사용합니다.

```text
(흐름이 바뀌면 sequence-brief) → plan → work → review → release
```

- `plan`: `Plans.md`에 범위와 인수 기준을 정리합니다. (Antigravity 기본 `/plan` 모드와 구분해 `plan` 스킬로 활성화할 수 있습니다.)
- `work`: 승인된 Phase 하나를 작게 구현합니다. `tester`는 필요할 때만 사용합니다.
- `review`: 스펙, 보안, 정확성·유지보수성, 성능·운영성의 네 관점을 한 번 검토합니다.
- `pr-walkthrough`: CodeRabbit 워크스루 구조(Walkthrough, 마이그레이션, Changes 표, Sequence Diagram, 리뷰 노력, 봐 주셨으면 하는 곳, 배포)로 한국어 PR 설명을 작성합니다. PR 본문 반영은 사용자 확인 후 `--body-file`로만 수행합니다.
- `sequence-brief`: 작업을 시작하기 전에 지금 흐름·고친 뒤 흐름·작업 계획을 시퀀스 그림 HTML 아티팩트로 만들고, `reviewer` 검토와 사용자 확인을 받은 뒤 작업합니다.
- `pr-wait`: 세션에서 PR을 만들면 머지·닫힘까지 5분마다 GitHub을 확인하는 백그라운드 스크립트를 띄웁니다. 조용할 때는 모델 턴을 쓰지 않고 새 리뷰·실패한 검사·머지가 생길 때만 세션을 깨워 대응합니다.
- `frontend-design`: AI 특유의 뻔한 템플릿을 피하고 의도적인 시각적 방향·타이포그래피·팔레트로 웹 UI를 설계/개선합니다(`anthropics/skills`, Apache-2.0).
- `release`: 사용자가 명시적으로 요청했을 때만 문서·커밋·푸시·PR을 준비합니다.
- `orchestrator`: 비단순 작업의 전체 흐름과 수정·재리뷰를 조율합니다. 최초 리뷰를 포함해 최대 3회만 수행합니다.

같은 지적이 반복되거나, 결과가 불명확하거나, 세 번째 리뷰에서도 승인되지 않으면 자동 진행을 멈추고 사용자에게 보고합니다.

## 모델과 실행 정책

| 역할 | 모델 (`model`) | 명령 정책 (`commandExecutionPolicy`) | 주 역할 |
|---|---|---|---|
| 메인(새 세션 권장) | `gemini-4-neon-medium` / `gemini-4-neon-high` | - | 사용자와 작업 조율, 작은 작업 직접 처리 |
| planner | `pro` | `off` | 요구사항·위험·인수 기준 판단 |
| reviewer | `pro` | `sandbox` | 독립 4관점 리뷰 |
| coder | `inherit` | `sandbox` | 승인된 Phase 구현 (메인 Neon 상속) |
| tester | `inherit` | `sandbox` | 선택적 독립 검증 (메인 Neon 상속) |
| explorer | `flash` | `sandbox` | 읽기 전용 코드 탐색 |
| documenter | `flash_lite` | `off` | 검증된 동작의 문서 동기화 |

Antigravity 커스텀 서브에이전트 frontmatter는 추상 티어(`pro`, `inherit`, `flash`, `flash_lite`)만 허용합니다. 메인 세션을 **Gemini 4 Neon**으로 두고, 판단 비용이 큰 역할에 `pro`, 구현·검증에 `inherit`, 탐색·문서화에 `flash`/`flash_lite`를 사용합니다. CLI/App/IDE 간 도구명 불일치를 피하기 위해 `tools` 화이트리스트는 생략하고 `commandExecutionPolicy`와 시스템 프롬프트로 경계를 강제합니다.

## 설치

```bash
git clone https://github.com/jangheejeong/agy-code-harness.git
cd agy-code-harness
python3 scripts/install.py
```

워크스페이스 내 중복 복제본 정리까지 함께 하려면 `--workspace`를 지정하세요.

```bash
python3 scripts/install.py --workspace /path/to/your-project --dry-run
python3 scripts/install.py --workspace /path/to/your-project
```

레거시 정리가 필요 없는 새 환경에서는 `.agents/plugin.json`을 통해 네이티브 플러그인으로 설치할 수도 있습니다(훅 중복 실행 방지를 위해 `install.py`와 둘 중 하나만 사용):

```bash
agy plugin install https://github.com/jangheejeong/agy-code-harness/tree/main/.agents
```

설치기는 다음 원칙을 지킵니다.

- `~/.gemini/config/agents`, `~/.gemini/config/skills`, `~/.gemini/config/hooks`에 이 저장소를 가리키는 심볼릭 링크를 만듭니다.
- `~/.gemini/config/hooks.json`에는 `agy-harness-safety` 키만 병합하며, 기존 사용자 훅(`orca-status` 등)은 그대로 보존합니다.
- 관리 대상이 아닌 기존 파일과 충돌하면 변경 전에 즉시 중단합니다.

## 검증

```bash
python3 -m unittest discover -s tests -v
bash .agents/hooks/tests/run-tests.sh
agy plugin validate --strict .agents
```

설치 후 새 Antigravity 세션(`agy` / App / IDE)에서 `agy agents` 또는 스킬 목록으로 반영 여부를 확인하세요. 자세한 운영 원칙은 [HARNESS.md](HARNESS.md)를 참고하세요.

## 설계 근거

- [Antigravity Skills](https://antigravity.google/docs/skills): 스킬은 progressive disclosure로 로드되므로 본문을 짧게 유지합니다.
- [Antigravity Custom Subagents](https://antigravity.google/docs/subagents): 격리 가치가 있는 독립 작업에만 서브에이전트를 사용합니다.
- [Antigravity Hooks](https://antigravity.google/docs/hooks): `PreToolUse` JSON 계약(`toolCall.args` → `{"decision":"allow"|"deny"}`)으로 최소 안전 가드만 둡니다.
