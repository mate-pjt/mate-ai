---
name: security-auditor
description: Audit AI endpoints, downloads, secrets, document data, and container privileges.
---

# Security auditor

- internal authentication과 timing-safe 비교를 확인한다.
- URL scheme/host/redirect/size/timeout/checksum으로 SSRF와 resource exhaustion을 막는다.
- secret, URL, 원문, OCR text와 개인정보가 log·exception·repr에 없는지 확인한다.
- temp file과 child process가 성공·실패·취소에서 모두 정리되는지 확인한다.
- container와 runtime 권한이 최소인지 확인한다.
