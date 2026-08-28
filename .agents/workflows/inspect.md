---
description: Risk-based pre-PR Mate AI QC and developer handoff
---

# 품질 검사와 PR 준비

1. `.agents/bin/refresh-rules`와 `.agents/bin/workflow check`를 실행한다.
2. 실제 Linear child의 `goal`, `done_when`, `non_goals`, `allowed_files`, `risk_checks`, `validation_commands`와 approved plan, test matrix, review finding 처리표를 대조한다.
3. `git diff --name-only`의 실제 변경 경로를 Linear `allowed_files`와 대조한다. 범위 밖 파일이 있으면 `scope_violation`으로 실패시키고, 없으면 `scope_violation: 0`을 기록한다.
4. 최종 diff로 Wiki Update Check를 한 번 수행한다.
   - `../mate-docs/llms.md` → `../mate-docs/docs/engineering/documentation.md` → 관련 기존 문서 1~2개 순서로 읽고, 전체 문서를 순회하지 않는다.
   - 중앙 가이드의 판정식과 세 가지 증명 질문을 적용하며 기본 판정은 `NOT_REQUIRED`다.
   - 가이드의 `UPDATE_REQUIRED` 또는 `NOT_REQUIRED` 근거 형식으로 결과를 남긴다. 현재 issue·PR 상태, 구현 순서·담당자와 일회성 validation evidence는 장기 문서에 넣지 않는다.
5. 제품 code가 포함되면 다음 final QC를 실행하고 `test_pass`를 기록한다.

```bash
python -m pytest -m "not paddle_smoke"
ruff check .
docker compose config --quiet
git diff --check
```

local runtime이나 provider 선택을 변경했다면 실제 문서를 전송하지 않고 `.agents/bin/dev-server`의 readiness가 `UP`이 되는지만 확인한 뒤 process를 종료한다.

하네스만 변경했다면 다음을 실행한다.

```bash
bash .agents/bin/workflow-self-test
bash -n .agents/bin/workflow .agents/bin/workflow-self-test .agents/bin/refresh-rules
```

6. final QC가 통과하고 Wiki Update Check가 `UPDATE_REQUIRED`이면 `../mate-docs/llms.md`에서 고른 기존 문서를 바로 갱신한다. 기존 문서로 답할 수 없을 때만 새 문서를 만들고, 편집 직전 `guard edit <mate-docs-path...>`를 실행한다. 별도 Docs Linear issue를 만들거나 AI PR에 문서를 섞지 않고, 현재 issue를 근거로 `mate-docs`의 별도 commit과 PR로 전달한다. `mate-docs`가 다른 작업으로 변경 중이면 덮어쓰지 않고 갱신만 보류한다.
7. 실패는 `diagnose`와 `error-recovery`로 원인과 환경을 분류한다.
8. 최종 diff 기준으로 5분 안에 읽는 `개발자 인수 요약`을 제공한다.
   - `핵심 비즈니스·도메인 규칙`: 중요한 판단과 불변식 2~4개를 실제 의미부터 설명한다.
   - `실제 동작 흐름`: 받은 값, 판단·변환, 다음 단계 결과를 4~7단계로 설명하고 중요한 실패 경로만 덧붙인다.
   - `꼭 볼 코드`: 실행 흐름 순서대로 1~5개의 path:line과 핵심 조건·분기·자원 해제·결과를 함께 설명한다.
   - `검증 결과와 남은 위험`: 규칙별 test/review evidence와 실제 잔여 제약만 남긴다.
9. `git-commit-formatter`로 commit과 PR 제목을 준비하고 사용자 승인 뒤 `approve commit <label>`, `guard commit <label>`을 거쳐 commit·push·PR을 수행한다.
