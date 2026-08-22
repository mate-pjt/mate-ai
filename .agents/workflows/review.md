---
description: Independent multi-perspective Mate AI diff review
---

# 코드 및 테스트 리뷰

1. `.agents/bin/refresh-rules`와 `.agents/bin/workflow check`를 실행한다.
2. Linear child, approved plan, actual diff, tests와 runtime configuration을 독립적으로 읽는다.
3. 다음 관점을 순서대로 검토한다.
   1. `code-review-ai-ai-review`: Python, FastAPI, async/process 동작과 회귀
   2. `code-refactoring-refactor-clean`: 변경된 함수의 책임 응집도와 결합
   3. `mate-ai-conventions-check`: endpoint/application/provider/worker 경계와 자원 소유권
   4. `api-design-principles`: URI, DTO, error, version과 기존 내부 계약
   5. `security-auditor`: 인증, SSRF, 입력 크기, secret·개인정보·로그
   6. `qa-test-reviewer`: oracle, mock, assertion, 위험 분기와 false confidence
4. Finding은 severity, path:line, 영향, 근거, 추천 수정으로 작성한다.
5. 수정 승인 뒤 `approve review-fixes <label>`과 `guard edit <label>`을 실행하고 focused validation을 갱신한다.
6. P0/P1 상태, finding 처리표, residual risk와 inspect 인계 정보를 보고한다.
