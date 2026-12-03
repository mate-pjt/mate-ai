---
name: implementation-self-audit
description: Close every approved Mate AI contract item with evidence before handoff.
---

# Implementation self-audit

Plane 이슈 `끝나면 이렇게 돼요`(또는 작업 지시서 `done_when`), `non_goals`, `allowed_files`, `risk_checks`와 plan을 각각 PASS, FAIL, N/A로 표로 대조한다. 각 PASS에는 code/test/diff evidence를 연결한다. FAIL은 숨기지 말고 구현 또는 계약 재승인으로 해결하며, 범위 밖 변경과 민감정보 유출을 별도로 확인한다.
