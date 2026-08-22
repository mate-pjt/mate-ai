status: approved
readiness: ready
active_track: MAT-137-ai-capability-boundaries
linear_issue: MAT-137

# MAT-137 기능 중심 OCR package 경계 리팩터링

## 승인된 결과

- 하나의 FastAPI application과 기존 OCR endpoint·인증·wire contract를 유지한다.
- Python top-level package는 저장소 역할을 나타내는 `mate_ai`로 바꾸고, 사업자등록증 OCR은 독립 capability 경계 안에 둔다.
- application 조립, HTTP 입력, OCR orchestration, provider port/adapter, document processing, worker process lifecycle의 변경 이유를 분리한다.
- local Codex CLI와 production Paddle provider 정책, child process 격리, timeout·recovery·readiness 의미를 유지한다.
- Docker와 local launcher는 새 package entrypoint를 사용하고 기존 운영 환경변수 이름을 유지한다.
- 테스트는 외부 HTTP 계약과 worker recovery를 포함한 기존 동작을 새 package 경계에서 동일하게 증명한다.

## Coding step

1. `mat137-step1-business-ocr-capability-boundary`
   - 동일한 사업자등록증 OCR 입력과 응답을 기능 중심 package를 통해 제공한다.
   - app은 조립과 lifecycle을 소유하고, route는 HTTP 검증·인증과 application 호출까지만 담당한다.
   - application service는 download와 worker 실행을 조율하고 provider·process 세부 구현을 알지 않는다.
   - provider interface와 Codex/Paddle adapter를 분리하고 provider 세부가 HTTP contract로 새지 않게 한다.
   - worker contract, child process pipeline, supervisor의 spawn·감시·재시작·종료 책임을 분리한다.
   - 기존 테스트를 새 package 경계로 이전하고 package build, Docker entrypoint, local readiness를 함께 검증한다.

## 비목표

- OCR endpoint, request/response JSON, failure category 또는 인증 방식 변경
- 추천·공고 요약 capability 구현
- provider나 model version 변경
- Backend job, retry, S3, persistence 책임 변경
- Paddle model smoke 실행
- production 배포 topology, Kubernetes 또는 observability 구현

## 허용 경로

- `src/**`
- `tests/**`
- `pyproject.toml`
- `Dockerfile`
- `docker-compose.yml`
- `README.md`
- `.agents/bin/dev-server`
- `implementation_plan.md`

## 위험 검산

- multiprocessing spawn target와 test injection factory가 새 import path에서도 직렬화 가능해야 한다.
- worker timeout, cancellation, crash recovery, graceful shutdown과 readiness가 회귀하지 않아야 한다.
- HTTP authentication, validation error sanitization, path/body identity 검증을 유지한다.
- token, presigned URL, checksum, 원문, OCR text와 추출 개인정보를 로그·예외·fixture에 노출하지 않는다.
- local은 Codex CLI만 사용하고 Paddle package/model을 요구하지 않는다.
- Docker build와 uvicorn factory import path가 실제 wheel package와 일치해야 한다.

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
