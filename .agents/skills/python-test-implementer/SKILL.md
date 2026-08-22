---
name: python-test-implementer
description: Implement focused deterministic pytest tests for FastAPI and model boundaries.
---

# Python test implementer

- pure unit boundary를 우선하고 실제 network와 model download를 fake로 대체한다.
- async fixture와 process fake의 lifecycle을 명확히 닫는다.
- HTTP test는 status뿐 아니라 body identity와 failure meaning을 확인한다.
- test 이름은 도메인 조건과 기대 결과를 표현한다.
- 작성 직후 가장 좁은 pytest selector를 실행한다.
