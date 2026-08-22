---
name: api-design-principles
description: Review internal FastAPI URI, DTO, error, identity, and version contracts.
---

# API design principles

- URI는 capability와 resource identity를 표현한다.
- request path와 body identity는 일치해야 한다.
- validation, unauthorized, unavailable, permanent execution failure를 구분한다.
- response는 consumer가 추론하지 않도록 구조화된 status와 category를 제공한다.
- wire 변경은 Backend consumer와 함께 추적 가능한 별도 slice로 전달한다.
