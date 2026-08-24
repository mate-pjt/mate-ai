# Mate AI

Mate의 AI 기능을 기능별 endpoint로 제공하는 내부 전용 FastAPI 서버다. 현재 제공하는 capability는 사업자등록증명 OCR이다.
향후 공고 첨부파일 분석·요약과 추천 기능도 같은 FastAPI application 안에 독립 endpoint와 module로 추가한다.

OCR은 사업자등록증명 원본을 2분짜리 단일 객체 URL로 받아 검사·판독하는 무상태 실행 경계다. DB, callback, S3 credential은 갖지 않는다.
입력은 실제 형식 검사, EXIF 방향·RGB 정규화, 흐림 품질 gate를 통과한 뒤 OCR provider로 전달된다.
실제 문서가 사업자등록증명인지 구분하고 발급일·사업자등록번호·대표자명·개업일을 필드별 상태와 함께 반환한다.
30일 유효성, 국세청 진위·사업 상태와 나라장터 회사 정보 조회는 Backend가 담당한다.

## Architecture

`mate_ai.app`은 FastAPI application과 capability lifecycle만 조립한다. 사업자등록증명 OCR은
`mate_ai.capabilities.business_registration_ocr` 아래에서 다음 책임으로 분리한다.

```text
HTTP API
  → application service
  → download / worker port
  → isolated worker process
  → Codex CLI 또는 Paddle provider
  → document inspection / image processing / field extraction
```

- `api.py`: 내부 인증 뒤 path/body identity와 readiness를 확인하고 application을 호출한다.
- `contracts.py`: Backend와 공유하는 JSON 요청·응답 및 OCR token 계약을 고정한다.
- `service.py`: download, worker 실행, 실패 응답과 결과 digest 생성을 조율한다.
- `ports.py`: application과 downloader·provider·worker 사이의 기술 중립 경계다.
- `adapters/`: 허용 URL download와 Codex CLI·Paddle provider 구현이다.
- `processing/`: 문서 형식 검사, 이미지 보정과 사업자 필드 추출 규칙이다.
- `worker/`: IPC contract, child process 처리, spawn·감시·재시작·종료를 분리한다.

향후 요약과 추천은 같은 FastAPI application의 별도 capability package와 업무 의미가 드러나는 endpoint로 추가한다.

## Local run

Backend의 local MinIO를 먼저 실행한 뒤 host에서 AI 서버를 시작한다. 최초 실행은 저장소의 `.venv`에 Paddle이 없는 가벼운 runtime dependency만 설치한다.

```bash
.agents/bin/dev-server
curl --fail http://127.0.0.1:8100/internal/health/ready
```

local은 로그인된 OpenAI Codex CLI를 OCR provider로 사용한다. `codex login status`가 `Logged in using ChatGPT`인지 확인할 수 있어야 하며, local OCR download URL은 host의 `localhost:9000`만 허용한다. MinIO는 AI 모델이 아니라 Backend가 원문을 보관하고 AI에 2분짜리 다운로드 URL을 제공하는 S3 호환 저장소다.

`dev-server`는 GUI app처럼 제한된 PATH에서도 `~/.local/bin/codex`를 찾고, `MATE_OCR_PROVIDER=codex-cli`를 강제한다. 원본·전체 OCR text는 Codex 결과나 로그에 남기지 않고 문서 종류와 필요한 네 필드 후보만 구조화한다.

## Runtime

- Python 3.11
- PaddleOCR 3.7.0 / PaddleX OCR Core 3.7.0 / PaddlePaddle 3.3.1 CPU / NumPy 2.3.5
- `paddleocr`와 `paddlepaddle` 버전은 2026-08-12 공식 PyPI JSON과 CPython 3.11 Linux wheel을 확인해 고정했다.
- adapter는 공식 PaddleX 3.7 `OCRResult`의 `rec_texts`, `rec_scores`, `rec_polys` 계약만 읽는다.
- PaddleX 3.7은 NumPy `<2.4`를 요구하므로 호환되는 2.3 최신 patch를 사용한다.
- local 기본 confidence는 0.80이다. test/production은 `MATE_OCR_MINIMUM_CONFIDENCE`를 명시하지 않으면 시작하지 않는다.
- local 기본 provider는 로그인된 OpenAI Codex CLI다. `test`와 `production`에서 Codex CLI를 선택하면 시작 단계에서 거부하며, 배포 runtime은 `MATE_OCR_PROVIDER=paddle`을 명시한다. CLI와 로그인 credential은 Docker image에 넣지 않는다.
- Codex CLI 경로는 `MATE_OCR_CODEX_CLI_EXECUTABLE`, 선택 model은 `MATE_OCR_CODEX_CLI_MODEL`, 내부 deadline은
  `MATE_OCR_CODEX_CLI_TIMEOUT_SECONDS`로 지정한다. CLI 실행에는 허용된 최소 환경변수만 전달하고 결과 임시 파일은 즉시 삭제한다.
- PDF 검사와 PaddleOCR 실행은 API 프로세스가 아닌 단일 child process에서 수행한다. 처리 제한 시간을 넘기면
  해당 child를 종료하고 새 child에서 모델을 다시 적재하며, 재적재 중 readiness는 `DOWN`이다.
- worker 모델 적재 제한 시간은 `MATE_OCR_WORKER_STARTUP_TIMEOUT_SECONDS`로 설정하며 기본값은 120초다.
- worker 시작 실패나 비정상 종료 후 재시도 간격은 `MATE_OCR_WORKER_RECOVERY_DELAY_SECONDS`로 설정하며 기본값은 1초다.

## Checks

```bash
python -m pytest -m "not paddle_smoke"
ruff check .
```

실제 Paddle 모델 smoke test는 모델 다운로드와 수 GB 메모리를 사용할 수 있어 명시적으로만 실행한다.

```bash
python -m pytest -m paddle_smoke
```

토큰, presigned URL, checksum, OCR text와 추출한 사업자 정보는 로그에 기록하지 않는다.

배포용 Docker image는 `paddle` optional dependency와 한국어 PP-OCRv5 모델을 build 시 `/models`에 내려받는다. 명시적 로컬 image 검증이 필요할 때만 `docker compose --profile paddle ...`을 사용하며 일반 local 실행에는 사용하지 않는다. runtime은 내부 network에서 실행하고
모델 volume과 256MB `/tmp` 외 root filesystem은 read-only다. Apple Silicon local Docker는 운영 서버와 같은
Linux amd64 image를 emulation하므로 실제 OCR smoke가 느릴 수 있다.
