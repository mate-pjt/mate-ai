# Mate AI architecture

- 하나의 FastAPI application이 capability별 endpoint를 제공한다.
- HTTP route는 인증·validation·response mapping을 담당한다.
- application service는 use-case 흐름과 timeout·결과 조합을 담당한다.
- provider adapter는 PaddleOCR, 외부 LLM 같은 기술을 격리한다.
- worker/supervisor는 model lifecycle, process, resource cleanup을 소유한다.
- Backend가 durable job, retry, 권한과 product result persistence를 소유한다.
