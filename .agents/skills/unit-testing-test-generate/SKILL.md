---
name: unit-testing-test-generate
description: Design a risk-based pytest matrix for a Mate AI PR slice.
---

# Unit testing matrix

정상 입력, identity mismatch, validation boundary, auth, timeout/cancellation, provider failure, worker recovery, resource cleanup, sensitive-data non-disclosure를 risk에 따라 선택한다. 각 test가 어떤 계약을 증명하는지와 focused pytest command를 제시한다.
