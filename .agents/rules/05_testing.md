# Testing

- pure transformation은 unit test, HTTP/auth는 FastAPI test client, download 보안은 fake transport, process lifecycle은 deterministic fake로 검증한다.
- 실제 network·model download 없이 실패와 경계값을 재현하는 test를 기본으로 한다.
- `paddle_smoke`는 일반 suite에서 제외한다.
- test는 민감한 원문이나 실제 token을 fixture에 넣지 않는다.
- assertion은 상태 코드뿐 아니라 identity, failure category, 자원 회수와 비노출 계약을 확인한다.
