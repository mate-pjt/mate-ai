status: approved
readiness: ready
active_track: MAT-135-ai-runtime-bootstrap
linear_issue: MAT-135

# MAT-135 OCR FastAPI 독립 저장소 구축

## 승인된 결과

- 기존 Backend의 `mate-ocr` 파일 이력을 독립 private `mate-pjt/mate-ai` 저장소에 보존한다.
- FastAPI server는 하나만 운영하고 현재 OCR endpoint와 wire contract를 유지한다.
- local은 저장소의 host launcher가 8100 포트의 AI server를 실행하고, 로그인된 OpenAI Codex CLI를 OCR provider로 사용한다.
- local runtime은 Paddle package와 model을 설치하거나 적재하지 않으며, OCR download URL은 host에서 접근 가능한 `localhost:9000`만 허용한다.
- 배포용 Docker image는 Paddle provider와 고정된 model dependency를 소유한다. 실제 배포 topology와 secret 값은 이 slice에서 결정하지 않는다.
- Backend가 durable OCR job과 결과 저장을 계속 소유하고 Mate AI는 무상태 실행 경계로 남는다.
- Backend 최신 approval gate와 개발자 인수 요약을 Python/FastAPI 기준으로 변환한 repository harness를 제공한다.

## Coding steps

1. Git history와 독립 runtime/CI를 구축한다.
2. local OpenAI Codex host runtime과 배포 Paddle image의 provider·dependency 경계를 분리한다.
3. Backend approval workflow를 Mate AI architecture, pytest, ruff, Compose 기준으로 변환한다.
4. unit test, lint, local readiness, Compose, workflow self-test와 diff를 검산한다.

## 비목표

- 추천·문서 요약 endpoint 구현
- OCR request/response 변경
- 여러 FastAPI server 또는 별도 model gateway 도입
- Backend job, retry, 권한, persistence 책임 이전
- local에서 실제 사업자 문서를 OpenAI에 전송하는 smoke test

## Validation

```bash
python -m pytest -m "not paddle_smoke"
ruff check .
docker compose config --quiet
.agents/bin/dev-server # readiness까지만 별도 process에서 검증하고 종료
bash .agents/bin/workflow-self-test
bash -n .agents/bin/workflow .agents/bin/workflow-self-test .agents/bin/refresh-rules
git diff --check
```
