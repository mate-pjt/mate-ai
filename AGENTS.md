# Mate AI Codex Harness

이 저장소는 PR slice를 하나의 Linear child issue로 전달한다.

```text
1 child issue = 1 branch = 1 issue-specific plan = 1 PR
```

PR slice는 독립적으로 merge, test, review, revert 가능한 최소 기능 완성 단위다. Worktree는 서로 다른 미병합 branch를 실제로 동시에 작업할 때만 추가한다.

## Entry point

요청 단계에 맞는 launcher를 계획과 편집보다 먼저 실행한다.

```bash
.agents/bin/workflow design
.agents/bin/workflow implement
.agents/bin/workflow test
.agents/bin/workflow review
.agents/bin/workflow inspect
.agents/bin/workflow harness-maintenance
```

Launcher가 출력한 workflow file, state, approval gate, validation 책임을 현재 실행 계약으로 사용한다. Workflow 시작과 재개 시 `.agents/bin/workflow check`, 편집 직전 `guard edit`, commit·push·PR 직전 `guard commit`을 실행한다.

## Workflow map

- `design`: AI capability와 API 계약을 merge-safe child PR slice로 나누고 issue-specific plan 승인을 받는다.
- `implement`: 승인된 PR slice를 coding step으로 구현하고 focused validation과 implementation self-audit을 완료한다.
- `test`: 실제 diff와 위험을 독립적으로 분석해 pytest 중심의 PR-slice test matrix를 작성·실행한다.
- `review`: Python/FastAPI 정확성, 책임 응집도·분리, 모델 자원 경계, 보안, 테스트 검증 무결성을 독립 검토한다.
- `inspect`: 변경 경로와 위험에 맞는 pre-PR final QC, 개발자 인수 요약, commit·push·PR 승인 gate를 담당한다.
- `harness-maintenance`: 사용자 승인 아래 `AGENTS.md`, `.agents/**`, `.github/workflows/harness-ci.yml`만 변경하며 제품 경로가 섞이면 실패한다.

## Runtime boundary

- 하나의 FastAPI application이 기능별 endpoint를 제공한다.
- local launcher는 host에서 로그인된 OpenAI Codex CLI를 provider로 사용하며 Paddle package나 model을 요구하지 않는다.
- 배포용 Docker image만 Paddle dependency와 model을 소유한다. Compose의 Paddle profile은 명시적 image 검증용이며 기본 local 실행 경로가 아니다.
- model 이름을 받는 범용 switch endpoint를 만들지 않고 OCR, 문서 분석, 추천처럼 업무 의미가 드러나는 계약을 사용한다.
- endpoint, application service, provider adapter, model worker 책임을 분리한다.
- Backend가 product workflow, durable job, retry, 권한과 결과 영속화를 소유한다. Mate AI는 입력을 처리해 구조화된 결과를 반환하는 실행 경계다.
- 현재 OCR은 DB, callback, S3 credential을 갖지 않으며 짧은 수명의 허용된 download URL만 읽는다.

## Validation

- Python 3.11과 `pyproject.toml`의 고정 버전을 기준으로 한다.
- 기본 검증은 `python -m pytest -m "not paddle_smoke"`, `ruff check .`, `docker compose config --quiet`, `git diff --check`다. local runtime 변경은 OpenAI inference 없이 readiness까지 확인한다.
- 실제 Paddle model smoke는 model download와 수 GB memory를 사용하므로 사용자 승인 없이 실행하지 않는다.
- token, presigned URL, checksum, 원문, OCR text, 추출 개인정보를 로그·예외·fixture·commit에 기록하지 않는다.

## Delivery rules

- 현재 범위는 Linear child의 `goal`, `done_when`, `non_goals`, `allowed_files`, `risk_checks`, `validation_commands`를 기준으로 판단한다.
- 다른 Mate repository는 계약 확인을 위한 read-only 접근만 허용한다. 제품 수정과 실행은 해당 repository의 별도 Linear slice에서 수행한다. 단, inspect가 `UPDATE_REQUIRED`로 판정하고 final QC가 통과한 장기 문서는 현재 issue를 근거로 `../mate-docs/llms.md` 또는 `../mate-docs/docs/**`만 직접 갱신하며, 문서 commit과 PR은 `mate-docs`에 분리한다.
- 현재 child 밖의 사용자 변경을 되돌리거나 삭제하거나 일괄 포맷하지 않는다.
- 구현 완료 전 승인 계약과 최종 diff를 `PASS`, `FAIL`, `N/A + 근거`로 대조한다.
- 사용자 승인 전에는 commit, push, PR 생성과 외부 상태 변경을 수행하지 않는다.
- 사용자가 시작한 process나 container를 종료하지 않는다.
- 사용자 설명은 실제 데이터 흐름과 한국어 의미를 먼저 전달하고, 내부 식별자는 뒤에 덧붙인다.
- 장기 문서 갱신 여부는 inspect만 최종 판정한다. `../mate-docs/llms.md`와 `../mate-docs/docs/engineering/documentation.md`의 Wiki Update Check를 적용하며 기본값은 `NOT_REQUIRED`다.
