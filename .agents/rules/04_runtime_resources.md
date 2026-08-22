# Model and resource lifecycle

- 무거운 model은 요청마다 적재하지 않고 명시적인 owner가 lifecycle을 관리한다.
- timeout과 cancellation 뒤 child process, temp file, image와 HTTP response를 해제한다.
- readiness는 실제 model 사용 가능성과 일치하고 liveness와 구분한다.
- 한 실행 실패가 다음 실행의 model state를 오염시키지 않게 한다.
- Paddle smoke와 image build는 memory·시간 비용을 먼저 알리고 승인 뒤 실행한다.
