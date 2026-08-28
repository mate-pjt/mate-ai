---
description: Design a merge-safe Mate AI capability or API slice
---

# 기능 설계

1. `.agents/bin/refresh-rules`와 `.agents/bin/workflow check`를 실행한다.
2. `design-first-gate`와 `grill-me`로 사용자 목표, 입력·출력, 동기/비동기 의미, 실패 상태, 비기능 요구를 확인한다.
3. `ai-service-architect`로 FastAPI endpoint, application orchestration, provider/model 경계, 자원·timeout·격리 책임을 정한다.
4. `api-design-principles`와 `security-auditor`로 인증, 멱등성, payload 크기, 민감정보, SSRF, 로그·보존 정책을 검토한다.
5. `to-issues`로 작업을 repository별 merge-safe child PR slice로 나눈다.
6. 각 child의 `goal`, `done_when`, `non_goals`, `allowed_files`, `risk_checks`, `validation_commands`를 작성한다. 실제 Linear issue를 읽어 이 계약을 표로 보여주고 사용자 확인을 받으며, 계획서에 같은 필드를 범위 원천처럼 중복 저장하지 않는다.
7. 구현 agent가 판단할 세부 함수·파일 배치를 과도하게 고정하지 않고, 반드시 지켜야 할 계약과 제약을 명시한다.
8. 사용자 승인을 받은 뒤 `implementation_plan.md`에 `status: approved`, `readiness: ready`, `active_track`, `linear_issue`를 기록하고 `approve plan`을 실행한다.
