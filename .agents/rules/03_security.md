# Security and sensitive data

- internal token은 constant-time 비교하고 진단 출력에서 숨긴다.
- download URL은 scheme, host allowlist, redirect, size, timeout, checksum을 검증한다.
- token, presigned URL, checksum, source bytes, OCR text와 추출 개인정보를 로그에 남기지 않는다.
- service는 DB·callback·object-storage credential 없이 최소 권한으로 실행한다.
- container는 non-root, read-only root filesystem, 제한된 tmpfs와 capability drop을 유지한다.
