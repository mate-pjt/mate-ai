---
description: Implement an approved Mate AI PR slice with coding-step feedback gates
---

# 코드 개발

1. `.agents/bin/refresh-rules`와 `.agents/bin/workflow check`를 실행하고 승인된 plan, Linear child, 실제 code와 test를 읽는다.
2. `agile-task-slicer`로 전체 coding steps와 구현 전략을 제안한다. 각 step은 사용자에게 보이는 기능·계약 결과와 focused validation이 있는 단위여야 한다.
   - 동작·책임·계약·승인 파일 범위가 바뀔 때만 새 step으로 나눈다. 같은 step의 오타·import·기계적 정리는 다시 승인받지 않는다.
3. 사용자가 전체 전략을 승인하면 `approve strategy <label>`을 기록한다.
4. 각 coding step 직전에 정확한 입력·출력, 책임 배치, 변경 경로, 대안, focused validation을 제안하고 사용자 피드백과 승인을 기다린다.
5. 승인 뒤 `approve step <label>`과 `guard edit <label>`을 실행하고 해당 step 범위만 편집한다.
6. `mate-ai-conventions-check`와 `code-refactoring-refactor-clean`으로 endpoint·application·provider·worker 책임이 한 곳에 몰리지 않았는지 검산한다.
7. focused pytest/ruff/Compose 검증을 통과하면 `complete step <label>`로 승인을 만료하고 결과를 보고한다.
8. 다음 step은 새 상세 전략을 제시하고 다시 사용자 피드백을 기다린다.
9. 실패는 `diagnose`와 `error-recovery`로 production 결함, test 결함, 환경, 계약 불명확을 분류한다.
10. 모든 step 뒤 `implementation-self-audit`으로 `done_when`, `non_goals`, 보안, 자원 해제, test evidence를 PASS/FAIL/N/A로 닫는다.
11. 장기 문서 영향 후보가 있으면 inspect에 한 줄로 인계한다.
