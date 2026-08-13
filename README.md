# Mate OCR

사업자등록증 원본을 2분짜리 단일 객체 URL로 받아 검사·판독하는 내부 전용 무상태 서비스다. DB, callback, S3 credential은 갖지 않는다.
입력은 실제 형식 검사, EXIF 방향·RGB 정규화, 흐림 품질 gate를 통과한 뒤 OCR provider로 전달된다.

## Runtime

- Python 3.11
- PaddleOCR 3.7.0 / PaddleX OCR Core 3.7.0 / PaddlePaddle 3.3.1 CPU / NumPy 2.3.5
- `paddleocr`와 `paddlepaddle` 버전은 2026-08-12 공식 PyPI JSON과 CPython 3.11 Linux wheel을 확인해 고정했다.
- adapter는 공식 PaddleX 3.7 `OCRResult`의 `rec_texts`, `rec_scores`, `rec_polys` 계약만 읽는다.
- PaddleX 3.7은 NumPy `<2.4`를 요구하므로 호환되는 2.3 최신 patch를 사용한다.
- local 기본 confidence는 0.80이다. test/production은 `MATE_OCR_MINIMUM_CONFIDENCE`를 명시하지 않으면 시작하지 않는다.
- 기본 provider는 PaddleOCR다. 로컬에서는 `MATE_OCR_PROVIDER=codex-cli`로 로그인된 Codex CLI를 선택할 수 있지만
  test/production 설정은 시작 단계에서 거부한다. CLI는 host에서 실행하며 Docker image에 넣지 않는다.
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

Docker image는 한국어 PP-OCRv5 모델을 build 시 `/models`에 내려받는다. runtime은 내부 network에서 실행하고
모델 volume과 256MB `/tmp` 외 root filesystem은 read-only다. Apple Silicon local Docker는 운영 서버와 같은
Linux amd64 image를 emulation하므로 실제 OCR smoke가 느릴 수 있다.
