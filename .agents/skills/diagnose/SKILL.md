---
name: diagnose
description: Diagnose Mate AI test, runtime, model, integration, and environment failures.
---

# Diagnose

1. 재현 command와 실제 stderr를 보존하되 민감값을 출력하지 않는다.
2. production code, test, dependency/runtime, Docker/resource, contract mismatch로 분류한다.
3. 가장 좁은 failed boundary를 재현한다.
4. 원인과 증거를 설명하고 수정 요청이 없으면 진단만 보고한다.
