---
name: ai-service-architect
description: Design FastAPI capability, provider, model worker, and Backend integration boundaries.
---

# AI service architect

1. 하나의 FastAPI application 안에서 capability endpoint를 분리한다.
2. route, application orchestration, provider adapter, worker lifecycle의 변경 이유를 분리한다.
3. Backend가 소유할 durable state와 AI가 반환할 transient result를 구분한다.
4. timeout, cancellation, readiness, process recovery와 memory budget을 설계한다.
5. 일반 model switch보다 설명 가능한 capability contract를 선택한다.
