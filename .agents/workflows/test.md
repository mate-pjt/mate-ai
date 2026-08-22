---
description: Build and execute an independent Mate AI risk-based test matrix
---

# 테스트 생성

1. `.agents/bin/refresh-rules`와 `.agents/bin/workflow check`를 실행한다.
2. 구현 설명을 정답으로 보지 않고 Linear 계약, approved plan, actual diff와 기존 test를 독립적으로 읽는다.
3. `unit-testing-test-generate`로 정상·경계·오류·보안·자원 회수 시나리오를 포함한 PR-slice matrix를 제안한다.
4. 사용자 승인 뒤 `approve matrix <label>`과 `guard edit <label>`을 실행한다.
5. `python-test-implementer`로 가장 좁은 유효 경계에 test를 작성하고 즉시 focused pytest를 실행한다.
6. `qa-test-reviewer`로 assertion 강도, fake/mock 현실성, async·process 경계와 false confidence를 검산한다.
7. 실제 Paddle smoke는 사용자 승인과 충분한 자원이 있을 때만 별도 실행한다.
8. 실패는 `diagnose`와 `error-recovery`로 원인을 분류하고 matrix evidence를 갱신한다.
