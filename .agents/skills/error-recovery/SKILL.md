---
name: error-recovery
description: Recover systematically from Mate AI build, test, runtime, and model failures.
---

# Error recovery

- 같은 실패를 무작정 반복하지 않는다.
- dependency 미설치, architecture mismatch, cache permission, port/container 충돌과 production defect를 먼저 구분한다.
- model download·smoke가 필요한 복구는 비용을 알리고 승인을 받는다.
- 수정 뒤 failed focused check부터 재실행하고 broader validation으로 확장한다.
- 사용자가 시작한 process나 container는 종료하지 않는다.
