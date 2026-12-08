# Mate AI Harness

이 저장소의 작업 단위는 다음과 같다.

```text
1 Plane issue(MATEP-n) 또는 task key = 1 branch = 1 PR
```

PR은 독립적으로 merge, test, review, revert 가능한 최소 단위다. 작업은 origin/main 기준 worktree에서 한다.

규칙은 이 파일에만 쓴다. `CLAUDE.md`는 Claude Code가 이 파일을 읽도록 `@AGENTS.md` 한 줄만 둔다.

## 언어

- 사람이 읽는 글은 한국어로 쓴다: commit 메시지, PR 제목·본문, 리뷰 답글, Plane 이슈·댓글, 작업 보고, 코드 주석·docstring, 문서.
- 코드 식별자, 명령어, 경로, 로그·오류 원문, 외부 고유명사, commit 접두사(`feat:`, `fix:` 등)는 원문 그대로 둔다.
- 영어로 된 플레이북(pstack 등)이나 도구 출력을 따를 때도 산출물은 한국어로 쓴다.

## 기록 위치

- API 계약(요청·응답·오류)은 백엔드 Swagger(`mate-backend`의 `swagger-readonly/app.json`)에 있다. 화면과 클라이언트는 이 계약을 따른다.
- 이슈와 진행 상황, 작업 근거(시나리오·결과·증거 링크)는 Plane에 남긴다.
- `mate-docs`는 도메인 의미, 시스템 구조, 결정 이유(ADR)처럼 오래 가는 지식만 다룬다. API가 바뀌었다는 이유만으로 고치지 않고, 변경 때문에 기존 문서·ADR의 설명이 실제와 달라질 때만 그 부분을 고친다. 고칠 문서는 `../mate-docs/llms.md`에서 찾고, `mate-docs` 저장소의 별도 PR로 고친다.
- PR 리뷰 봇: mate-pjt/agent-tools. 이 저장소의 리뷰 기준·위험도·렌즈는 .agents/review/에 있고, 바꾸면 사람이 merge한다.

## PR 크기

사용자가 PR 코드를 직접 읽을 수 있도록 PR 하나의 변경량을 제한한다.

| `pr_type` | 상한(추가한 줄) |
| --- | --- |
| `feature`, `fix` | 약 1,000줄 |
| `refactor`, `harness`, `docs` | 약 400줄 |

- 삭제 줄, 생성 파일(lock 파일), 통째로 삭제한 파일, `.agents/pstack/`는 세지 않는다.
- 넘으면 각각 단독 merge 가능한 PR로 나눈다. 앞 PR이 merge된 뒤 다음 PR을 origin/main에서 시작한다.
- 나눌 수 없으면 plan에 `size_exception: <이유>`를 적고 PR 본문 첫 줄에 같은 이유를 밝힌다.
- `.agents/bin/workflow guard commit`이 이 상한을 검사한다.

## 작업 방식: pstack

작업은 pstack(`.agents/pstack/`, Claude Code용으로 수정한 원본 일부)을 따른다.

1. `.agents/pstack/skills/poteto-mode/SKILL.md`를 먼저 읽는다.
2. 작업에 맞는 플레이북을 고르고 기록한다.

```bash
.agents/bin/workflow feature            # 새 기능
.agents/bin/workflow bug-fix            # 버그 수정
.agents/bin/workflow refactoring        # 동작을 바꾸지 않는 구조 변경
.agents/bin/workflow perf-issue         # 성능
.agents/bin/workflow investigation      # 읽기 전용 조사
.agents/bin/workflow multi-phase-plan   # 여러 PR로 나눌 큰 작업의 계획
.agents/bin/workflow harness-maintenance
```

3. 플레이북 단계를 따른다. 코드 플레이북은 `.agents/local/plan.md`(git 추적 안 함)에 key와 `pr_type`을 둔다.

```text
plane_issue: MATEP-n            # 또는 task_key: TASK-YYYYMMDD-slug
pr_type: feature                # feature | fix | refactor | harness | docs (생략하면 플레이북 기준)
size_exception:                 # 상한을 넘길 때만 이유
```

4. 마지막은 pstack의 Opening a PR이다. commit 전 `.agents/bin/workflow guard commit`을 통과한다. PR 본문은 pstack의 영문 제목 대신 `.github/pull_request_template.md` 틀(왜 바꿨나요 / 무엇이 바뀌나요 / 바뀌지 않는 것 / 확인한 방법 / 화면 증거 / 조심할 점)로, 짧은 문장과 항목으로 나눠 읽기 쉽게 채운다.

Mate 전용 스킬은 `.agents/skills/`에 있다. pstack과 이 문서가 충돌하면 이 문서를 따른다.

## 승인

- 사용자는 착수 범위(Plane 이슈·작업 지시서)와 merge를 결정한다. Plane 이슈를 새로 쓰거나 고칠 때는 `.agents/docs/user-explanation.md`의 이슈 틀을 쓴다.
- 승인된 범위 안의 설계 세부, 구현 단계, 테스트, 리뷰 반영, commit·push·PR은 단계별 승인 없이 진행한다.
- 범위·요구사항이 바뀌거나 코드로 답할 수 없는 결정이 생기면 그 결정만 모아 사용자에게 묻는다.
- merge, 배포, 실제 데이터 변경, 비밀정보·권한·보안 설정은 사용자 승인 없이 하지 않는다.
- 실제 Paddle model smoke(`paddle_smoke`)는 model download와 수 GB memory를 쓰므로 사용자 승인 없이 실행하지 않는다.

## 화면 증거

PR마다 사용자가 확인할 수 있는 증거를 남긴다. 이 저장소는 화면이 없는 API·모델 변경이 대부분이다.

- 화면·영상이 있으면 `mode: ui`로 이미지·영상 파일을 남긴다.
- 그 밖(API·모델·하네스·문서 변경)은 `mode: unavailable`과 실제 사유, 변경 범위 테스트 로그를 대체 검증으로 남긴다. 서비스를 띄워 보낸 실제 요청·응답(합성 입력만)은 그 로그에 넣는다. PR 본문에 화면 미검증을 밝힌다.
- 흐름과 manifest 형식은 `.agents/docs/evidence.md`를 따른다. `guard commit`이 manifest를 검사한다.

## 프로젝트 규칙

- 코드 규칙은 `.agents/rules/`를 따른다. Python 3.11과 `pyproject.toml`의 고정 버전이 기준이다.
- 기본 검증은 `python -m pytest -m "not paddle_smoke"`, `ruff check .`, `docker compose config --quiet`, `git diff --check`다. 변경 범위만 돌린다. local runtime 변경은 OpenAI inference 없이 readiness까지 확인한다.
- 하나의 FastAPI application이 기능별 endpoint를 제공한다. model 이름을 받는 범용 switch endpoint를 만들지 않고 OCR, 문서 분석, 추천처럼 업무 의미가 드러나는 계약을 쓴다.
- endpoint, application service, provider adapter, model worker 책임을 분리한다.
- local launcher는 host에서 로그인된 OpenAI Codex CLI를 provider로 쓰며 Paddle package나 model을 요구하지 않는다. 배포용 Docker image만 Paddle dependency와 model을 소유한다.
- Backend가 product workflow, durable job, retry, 권한과 결과 영속화를 소유한다. Mate AI는 입력을 처리해 구조화된 결과를 반환하는 실행 경계다. 현재 OCR은 DB, callback, S3 credential을 갖지 않으며 짧은 수명의 허용된 download URL만 읽는다.
- token, presigned URL, checksum, 원문, OCR text, 추출 개인정보를 로그·예외·fixture·commit에 기록하지 않는다.
- 로컬 실행·설정 도구는 `.agents/bin/dev-server`, `.agents/bin/setup-local`이다.
- 다른 Mate 저장소는 계약 확인에 필요한 파일만 읽는다. `mate-frontend`는 수정하지 않는다.
- 현재 작업 밖의 사용자 변경을 되돌리거나 삭제하거나 일괄 포맷하지 않는다. 사용자가 시작한 process나 container를 종료하지 않는다.
- 비밀값, 실제 환경값, access token, private payload를 읽거나 출력하거나 기록하지 않는다.
- branch와 PR 제목에는 Plane key(`MATEP-n`) 또는 task key를 넣는다. PR 본문에는 Plane 이슈 링크를 넣는다.
- 사용자에게 하는 설명은 결과와 전후 변화를 먼저, 실제 데이터 흐름과 근거를 그다음에 쓴다(`.agents/docs/user-explanation.md`).

## 반복 실수는 검사로 막는다

- 같은 지적(사용자·리뷰)이 두 번 나오면 `.agents/pstack/skills/correct/SKILL.md`대로 가장 높은 단계에서 막는다: 아키텍처 → 타입 → lint·테스트(오류 메시지에 고치는 방법) → 문서. 새 검사는 실제 과거 실수에서 실패하는지 확인한다.
- 이미 흔한 패턴은 지금 있는 위반을 얼려 두고 새로 늘어나는 것만 실패시킨다. 얼린 목록을 늘리거나 검사를 끄는 변경은 사용자 확인이 필요하다.
- 아래 표에 규칙과 강제 수단을 함께 둔다. 강제 수단이 없는 규칙이 다시 어겨지면 같은 변경에서 검사로 올린다. 실수가 일어날 수 없게 되면 그 줄을 지운다.

| 규칙 | 강제 수단 |
| --- | --- |
| Python 코드 스타일·오류 | `ruff check .` (CI) |
| 단위 동작 | `python -m pytest -m "not paddle_smoke"` (CI) |
| PR 크기 상한, branch·key 일치, 화면 증거 | `.agents/bin/workflow guard commit` |
| 하네스 스크립트 검사 | `.agents/bin/harness-check` (하네스 CI) |
| 로그에 민감정보 금지, endpoint·service·adapter·worker 책임 분리 | 없음(판단 필요) — AI 리뷰 |
