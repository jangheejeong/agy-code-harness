# PR Walkthrough Template (PR 본문용, 한국어)

목표: CodeRabbit 워크스루와 같은 모양으로 쓰되, 리뷰어가 diff 를 열기 전에 "무엇이 왜 어떻게 바뀌었고 어디를 봐야 하는지"를 알게 한다. 짧고 쉬운 한국어로 쓴다.
절 제목은 CodeRabbit 과 같은 영문(`Walkthrough`, `Changes`, `Sequence Diagram(s)`)을 쓰고, 우리가 덧붙인 절은 한글 제목을 쓴다.
빈 절은 만들지 말고 뺀다. 단, 마이그레이션 절은 항상 쓴다. 아래 순서를 지킨다.
저장소 PR 템플릿에 꼭 채워야 하는 항목(예: `티켓 번호`)이 있으면 그 항목만 Walkthrough 위에 둔다. 나머지 옛 템플릿 항목은 이 구조로 대신한다.
괄호 안 설명(예: "항상 쓴다")은 작성 지침이다. 본문 제목에는 옮기지 않는다.

---

## Walkthrough

두세 문장. 이 PR 이 무엇을 바꾸는지, 왜 바꾸는지, 핵심 변경이 어디인지.
누가 이 코드를 부르는지(예: "Gate 만 부릅니다")와, 누가 무엇을 할 수 있게 되거나 막히는지를 밝힌다.

## 마이그레이션

항상 쓴다. 생략하지 않는다.

리뷰어가 가장 먼저 확인하는 항목이다. 없을 때도 빼지 말고 한 줄로 쓴다.

- 없으면: `마이그레이션: 없음`
- 있으면: 저장소마다 파일 하나씩 아래처럼 쓴다.
  - `파일 경로`: 무엇을 바꾸는지(테이블·열 추가, 열 변경·삭제, 인덱스, 데이터 수정)
  - 기존 데이터 영향: 기존 행에 값을 채우는지, 비우는지, 지우는지
  - 되돌리기: 역방향 마이그레이션이 있는지, 되돌리면 데이터가 사라지는지
  - 배포 순서: 코드보다 먼저 적용해야 하는지, 큰 테이블 잠금이 걸릴 수 있는지

판정 근거는 diff 의 경로다(`migrations/`, `alembic/versions/`, `*.sql`, 스키마 정의 파일). 모델만 바뀌고 마이그레이션 파일이 없으면 "모델 변경 있음, 마이그레이션 파일 없음"이라고 쓰고 봐 주셨으면 하는 곳에 올린다.

## Changes

diff 를 이해하는 지도다. 파일을 하나씩 나열하지 않고, 같은 목적으로 함께 바뀐 파일을 한 행으로 묶는다.
묶음이 많으면 주제별 소제목(굵은 한 줄)을 달고 표를 나눈다.

**회사 개설 제휴사 검증**

| 묶음 / 파일 | 요약 |
|---|---|
| **응답 스키마** <br> `apps/company/schema.py` | 오류 코드 `PAYROLL_SERVICE_IN_USE`, `PARTNER_SUBSCRIPTION_NOT_FOUND` 추가. |
| **검증 규칙 추가** <br> `apps/company/service/provision.py` | `provision_partner_company` 앞단에 급여 사용 중·구독 이력 검사를 추가. 실패하면 409 를 돌려준다. |
| **기존 동작 변경** <br> `apps/user/service.py` | `link_admin` 이 이미 연결된 관리자를 다시 연결하지 않음. 그 밖에는 기존과 같음. |
| **테스트** <br> `apps/company/tests/test_provision.py` | 409 두 가지와 정상 개설 경우를 검증. |

- 첫 칸: **묶음 이름**(무엇을 하는 변경인지) + `<br>` + 파일 경로. 파일이 많으면 `20+ 에이전트 파일`처럼 묶어 쓴다.
- 요약 칸: diff 에서 실제로 무엇이 추가·삭제·교체됐는지 함수명·필드명·오류 코드로 쓴다. 이 행이 왜 필요한지 한 구절을 붙인다.
- 새 기능 바깥에서 기존 동작이 달라지는 곳은 묶음 이름을 **기존 동작 변경**으로 따로 빼고, 무엇은 그대로인지도 쓴다.
- 행 순서가 곧 읽는 순서다: 요청·응답 모양 → 핵심 로직 → 부수 처리 → 기존 동작 변경 → 테스트.
- 줄 번호는 쓰지 않는다(커밋마다 어긋난다).
- Sequence Diagram 의 단계 번호를 가리킬 때는 "그림 3번 단계"처럼 쓴다.

## Sequence Diagram(s)

리뷰어가 그림만 보고도 "누가 무엇을 부르고, 어디서 갈라지고, 무엇이 저장되는지"를 알 수 있어야 한다. 글로 설명하던 내용은 먼저 그림에 넣을 수 있는지 본다. 그림에 넣을 수 없는 것만 아래 불릿으로 남긴다.

CodeRabbit 워크스루와 같은 Mermaid `sequenceDiagram` 으로 그린다.

```mermaid
sequenceDiagram
  autonumber
  participant Gate
  participant provision_partner_company
  participant DB
  participant ServiceFront
  Gate->>provision_partner_company: POST 회사 개설(partner_id, biz_no)
  rect rgb(255, 244, 214)
    Note over provision_partner_company: 이번 PR 에서 추가
    alt 다른 경로로 급여 사용 중
      provision_partner_company-->>Gate: 409 PAYROLL_SERVICE_IN_USE
    else 이 제휴사 이력 없고 원래 관리자 아님
      provision_partner_company-->>Gate: 409 PARTNER_SUBSCRIPTION_NOT_FOUND
    else 검사 통과
      Note over provision_partner_company: 아래 저장 단계로 진행
    end
  end
  provision_partner_company->>DB: 관리자·구독 저장 후 커밋
  opt 급여 대행 구독인 경우
    provision_partner_company->>ServiceFront: 급여 시작 요청
    Note over ServiceFront: 실패해도 DB 저장은 유지
  end
  provision_partner_company-->>Gate: 200 {company_id}
```

그림에 넣을 것:

- 바뀐 흐름은 빠짐없이 그린다. 흐름이 여럿이면 흐름마다 그림을 따로 그리고, 그림 위에 한 줄 제목을 단다. 분량 규칙(두 화면)보다 이 규칙이 우선이다. 대신 글 절을 줄인다.
- `alt` 에는 거절 분기뿐 아니라 통과 분기(`else 검사 통과`)도 그려서, 거절 뒤에 다음 단계가 이어지는 것처럼 읽히지 않게 한다.
- `autonumber` 로 단계 번호를 붙인다. 본문의 다른 절에서는 "3번 단계"처럼 번호로 가리킨다.
- 이번 PR 에서 새로 생기거나 바뀐 단계는 `rect rgb(255, 244, 214)` 로 감싸고 `Note` 로 "이번 PR 에서 추가/변경"이라고 적는다. 감싸지 않은 단계는 기존과 같다는 뜻이다.
- 요청에는 핵심 입력값을, 응답에는 상태 코드와 핵심 반환값을 적는다(예: `200 {company_id}`, `409 PAYROLL_SERVICE_IN_USE`).
- 분기는 `alt 조건` / `else 조건` / `end`, 선택 단계는 `opt 조건` 으로 그린다. 조건은 코드의 실제 판정 기준을 쉬운 말로 옮긴다.
- DB 저장·커밋, 외부 API 호출, 큐·비동기 작업은 별도 화살표로 드러낸다. 트랜잭션 경계, 실패해도 남는 것, 재시도는 `Note over` 로 적는다.

그림 형식:

- participant 이름은 영문(시스템명·함수명)으로 쓴다. 상자 안 한글은 GitHub 이 폭을 좁게 재서 끝을 자른다("인증번호 발송" → "인증번호 발"). 한글은 화살표 메시지, `alt`·`opt` 조건, `Note` 에만 쓴다.
- 한 그림에 participant 는 6개 이하, 메시지는 25자 안팎. 넘치면 흐름을 나눈다.
- `flowchart` 는 쓰지 않는다(노드 상자의 한글이 잘린다). Mermaid 를 못 쓰는 곳이면 ```text 트리(`├─▶ (예)` / `└─▶ (아니오)`)로 대신한다.
- 그림 아래 불릿은 그림으로 표현하지 못한 예외만 2~3개 쓴다.

## Estimated code review effort

CodeRabbit 과 같은 한 줄: `🎯 3 (Moderate) | ⏱️ ~25 minutes`.
등급은 1 (Trivial) · 2 (Simple) · 3 (Moderate) · 4 (Complex) · 5 (Critical). 바뀐 흐름 수, 마이그레이션, 외부 연동, 기존 동작 변경이 많을수록 올린다.

## 봐 주셨으면 하는 곳

최대 3개. `제목:` 다음에 무엇이 걱정인지 쉬운 말로 1~2문장, 그리고 리뷰어에게 묻는 한 마디.
보안·정보 노출, 트랜잭션 밖 외부 호출, 중간 상태가 남는 순서 같은 것을 우선한다.

## 배포

다른 저장소 PR 과의 배포 순서와 관련 PR(링크), 뒤로 미룬 일. 마이그레이션은 위 절에 쓰고 여기서 반복하지 않는다.

### 머지 전 손으로 확인할 것

- [ ] 자동 테스트가 못 보는 것만(실제 외부 API, 스테이징 DB 상태, 상대 시스템의 오류 처리)

CodeRabbit 의 Poem(시)·Tips 같은 장식 절은 쓰지 않는다.

---

## 쓰기 규칙

1. 문장은 짧게. 한 문장에 한 가지. 괄호 안에 괄호를 넣지 않는다.
2. 처음 나오는 용어는 그 자리에서 풀고, 식별자는 리뷰어가 검색해야 할 때만 남긴다.
3. 줄임말·내부 기호·영문 약어를 설명 없이 쓰지 않는다. 처음 한 번 풀고 이후엔 그 한글 표현으로 굳힌다(예: `백필` → `과거 기록 채워넣기`). 파일명·함수명·SQL 키워드는 원문 그대로 둔다.
4. 비유를 쓰지 않는다. 실제 값·코드·엔드포인트·오류 코드로 설명한다(예: "관문 역할" 대신 "`POST /gate/token` 이 401 을 돌려준다").
5. 굵은 글씨는 한 문단(또는 불릿 묶음)에 한 곳까지만 쓴다. 예외: Changes 의 주제 소제목과 표 첫 칸 묶음 이름은 CodeRabbit 형식대로 굵게 쓴다.
6. 같은 내용을 두 절에 반복하지 않는다.
7. 금방 낡는 숫자(테스트 개수, 줄 번호, 커버리지)는 넣지 않는다.
8. 리뷰어가 접근할 수 없는 참조(로컬 문서, 내부 결정 번호)는 쓰지 않는다.
9. 분량: 작은 PR 은 한 화면, 큰 PR 도 두 화면 안쪽. 넘치면 Changes 묶음을 더 크게 합친다. 그림은 줄이지 않는다(Sequence Diagram 규칙 우선).
10. 세부 사항을 줄일 때는 무엇을 뺐는지 사용자에게 보고한다(본문에는 쓰지 않음).

## 서식·링크 규칙

1. 코드 위치는 저장소 기준 상대 경로. 로컬 `file://` 링크 금지.
2. 다른 PR 은 `저장소#번호` 또는 GitHub 링크로.
3. 본문 끝의 CodeRabbit 자동 블록(`<!-- This is an auto-generated comment: release notes by coderabbit.ai -->` ~ `<!-- end of auto-generated comment ... -->`)은 그대로 보존한다.
4. 맺음 줄(🤖 Generated with …)은 CodeRabbit 블록 앞에 둔다.
