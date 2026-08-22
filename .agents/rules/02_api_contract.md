# API contract

- URI는 `/internal/v1/<capability>/...`처럼 업무 기능을 표현한다.
- model 이름으로 분기하는 범용 execute endpoint를 만들지 않는다.
- request와 response는 extra field를 기본 거부하고 identity 불일치를 명시적으로 실패시킨다.
- 4xx validation/auth, 5xx unavailable/internal failure 의미를 섞지 않는다.
- 기존 Backend consumer와 wire field, enum, timeout 의미를 변경할 때는 별도 cross-repo slice가 필요하다.
