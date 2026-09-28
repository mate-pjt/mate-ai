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
- PaddleOCR 3.7.0 / PaddleX OCR Core 3.7.0 / PaddlePaddle GPU 3.3.1 (CUDA 12.6) / NumPy 2.3.5
- Python 3.11 Linux x86_64 GPU wheel을 [Paddle 공식 cu126 인덱스](https://www.paddlepaddle.org.cn/packages/stable/cu126/paddlepaddle-gpu/)에서 확인해 고정했다.
  `paddlepaddle_gpu-3.3.1-cp311-cp311-linux_x86_64.whl`을 사용한다. [공식 설치 안내](https://paddlepaddle.github.io/FastDeploy/get_started/installation/nvidia_gpu/)에도 같은 버전·인덱스 조합이 명시되어 있다.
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
- Paddle provider는 GPU 배포판 버전과 CPU 패키지 부재, CUDA 지원 및 GPU 접근을 검사하고 `gpu:0`을 명시한다.
  비민감 합성 문자의 검출·인식 결과를 끝까지 소비하고 GPU 동기화가 성공해야 worker의 `load()`가 끝난다.
  GPU 부재·초기화·예열 실패 시 CPU로 전환하지 않으며 readiness는 503을 유지한다. 재시작하는 child에도 같은 검증을 적용한다.

## Checks

```bash
.venv/bin/python -m pytest -m "not paddle_smoke"
.venv/bin/ruff check .
docker compose config --quiet
git diff --check
```

일반 테스트는 GPU나 Paddle 모델을 사용하지 않는다. Docker Compose CLI가 있으면 GPU 배포 예시의 필수 설정,
GPU 요청, 내부 포트 및 다운로드 정책도 검증한다. CLI가 없으면 해당 구성 테스트는 skip되므로 배포 전 별도 실행해야 한다.

실제 Paddle 모델 smoke test는 **별도 승인을 받은 Linux NVIDIA GPU 검증 환경에서만** 실행한다.
해당 환경에는 CPU 패키지 없이 GPU 3.3.1/cu126와 `.[paddle,dev]`가 필요하다. 모델 다운로드와 수 GB RAM/VRAM을
사용할 수 있으며, marker와 환경변수 둘 다 지정해야 실제 실행된다.

```bash
MATE_OCR_RUN_PADDLE_SMOKE=1 python -m pytest -m paddle_smoke
```

토큰, presigned URL, checksum, OCR text와 추출한 사업자 정보는 로그에 기록하지 않는다.

## Main CI/CD

`CI` workflow는 모든 PR과 `main` push에서 일반 pytest/Ruff와 두 Compose 구성을 검사한다.
PR에서는 Paddle 모델 다운로드, 이미지 게시, VM 연결을 하지 않는다. CI 전용 계약 검사는 다음과 같다.

```bash
.venv/bin/python -m pip install --require-hashes -r ops/requirements-ci.txt
.venv/bin/python -m unittest discover -s ops/tests -p 'test_*.py' -v
actionlint -shellcheck= -config-file ops/ci/actionlint.yaml .github/workflows/ci.yml
```

원본 `mate-pjt/mate-ai`의 `main` push만 검증 성공 후 기존 Dockerfile의 `runtime` target을
Linux amd64 이미지로 GHCR에 게시한다. 이 main 단계는 모델 다운로드와 CPU build stage를 수행하지만
GPU 추론 검증을 대신하지 않는다. 처음 게시할 때 hosted runner 디스크 여유와 120분 제한 내 완료 여부를
확인해야 한다. 기존 이미지의 약4.5GB 크기·약64분 빌드 기록은 hosted runner 성공 증거가 아니다.

검증된 commit의 Dockerfile, `.dockerignore`, package metadata, Python source와 모델 준비 script만
별도 artifact로 전달한다. `.env`·인증 파일·untracked 파일은 포함하지 않는다. 게시 job은 verify가 반환한
artifact ID로만 내려받고 commit/run/검증 attempt, 정확한 파일 목록과 내용을 다시 확인한 뒤 빌드한다.
실패 job만 재실행하더라도 원래 verify attempt를 사용한다. artifact 보존기간(3일)이 지났다면 전체 CI를 재실행한다.
로컬 Docker build도 같은 입력만 보내도록 `.dockerignore`를 파일별 allowlist로 관리한다.
Python source 파일을 추가할 때 이 목록도 갱신해야 하며, 누락은 CI 계약 검사에서 실패한다.

이미지에는 source/revision label과 추적용 commit/run tag를 붙인다. 배포에는 tag를 쓰지 않고 build action이
반환한 `ghcr.io/mate-pjt/mate-ai@sha256:<64자리 소문자 hex>`만 전달한다.

배포는 저장소 변수 `MATE_AI_DEPLOY_ENABLED`가 `true`인 경우에만 활성화된다. **설정하지 않으면 꺼져 있다.**
`mate-ai-deploy` 전용 runner는 checkout/build/Docker 접근 없이 다음 root 소유 명령만 호출한다.

```text
sudo -n -- /usr/local/sbin/mate-deploy-ai <digest-ref>
```

진행 중인 main 실행과 공유 AI 배포는 새 push로 취소하지 않으며 배포 실패 종료 코드를 그대로 반영한다.
수동 취소·timeout·host 장애 복구, GPU 예열/readiness, 기존 이미지 rollback, 모델 volume 수명과
test/prod 공유 token·허용 S3 host는 **MAT-243의 VM 배포 계약**이다. 해당 준비와 첫 배포 검증 전에는
활성화 변수를 켜지 않는다. 현재 CI 연결의 로컬 테스트 통과를 실제 게시·GPU smoke·VM 준비 완료로 간주하지 않는다.

## GPU image

`paddle` extra는 OCR/PaddleX 공통 의존성만 설치한다. CPU와 GPU 배포판은 모두 `paddle` 모듈을 제공하므로
동시에 설치하지 않는다. Dockerfile의 공통 base에는 둘 다 없으며 다음 두 stage로 분리한다.

- `model-builder`: CPU `paddlepaddle==3.3.1`을 설치하고 `scripts/download_paddle_models.py`가
  명시적 `device="cpu"`로 한국어 PP-OCRv5 모델을 준비한다. GPU가 없는 builder에서도 가능하다.
- `runtime`: 공식 cu126 인덱스에서 `paddlepaddle-gpu==3.3.1`만 설치한다. CPU 패키지와 CPU 실행 캐시를
  복사하지 않고 `/models/official_models` 산출물만 전달한다. build에서는 설치 메타데이터만 검사하며
  실제 GPU 초기화와 예열은 runtime child가 담당한다.

이미지 빌드는 패키지·모델 다운로드와 CPU 모델 초기화를 수행하므로 **별도 승인 후** 실행한다.
아래 명령은 빌드 예시이며, MAT-230 코드/일반 테스트 작업에서는 실행하지 않았다.

```bash
docker build --platform linux/amd64 --target runtime -t mate-ai:mat-230-gpu .
```

Mac의 기본 local 실행은 계속 `.agents/bin/dev-server`와 Codex CLI를 사용한다.
`docker compose --profile paddle ...`은 Linux NVIDIA GPU에서의 명시적 이미지 검증용이다.
Apple Silicon Docker emulation은 NVIDIA GPU 검증 환경을 대신하지 않는다.

## VM GPU deployment example

`docker-compose.gpu.yml`은 VM test 환경용 독립 예시다. 기본 Compose의 local HTTP·MinIO host·token 값을
상속하지 않도록 `-f docker-compose.gpu.yml`만 지정한다. [Docker GPU 지원](https://docs.docker.com/compose/how-tos/gpu-support/)이
설정된 Linux x86_64 host와 NVIDIA Container Toolkit이 필요하다. 구성은 GPU 한 개를 요청하고 앱은 컨테이너에서
보이는 `gpu:0`을 사용한다. host 드라이버가 있다는 사실만으로 컨테이너 GPU 사용 가능성을 확인할 수는 없다.

`.env.gpu.example`을 참고해 실제 설정을 **저장소 밖**의 secret manager 또는 접근을 제한한 환경 파일로 관리한다.
예시 파일은 image와 token이 비어 있어 그대로 실행할 수 없다.

| 필수 설정 | 의미 |
| --- | --- |
| `MATE_OCR_IMAGE` | 승인된 GPU 이미지 태그 또는 digest |
| `MATE_OCR_INTERNAL_TOKEN` | 32자 이상 내부 token. 이미지·저장소에 포함하지 않는다. |
| `MATE_OCR_DOWNLOAD_ALLOWED_HOSTS` | 실제 presigned URL의 정확한 S3 hostname을 담은 JSON 배열. scheme/path/wildcard 제외 |
| `MATE_OCR_MINIMUM_CONFIDENCE` | 배포 환경에서 명시적으로 결정한 OCR 임계값 |

서비스는 `127.0.0.1:8100`으로만 포트를 공개하며 HTTPS download만 허용한다. 컨테이너 내부 포트는 8000이다.
Backend가 별도 컨테이너에 있으면 이 localhost 포트에 직접 접근할 수 없으므로, 내부 network/접속 경로 연결은
후속 infra 작업에서 결정한다. 공개 OCR endpoint나 S3 credential은 추가하지 않는다.

설정 파일 경로를 `/etc/mate-ai/gpu.env`로 준비했다면 구성 검증은 다음과 같다. token을 출력하지 않도록
일반 `config` 대신 `config --quiet`를 사용한다.

```bash
docker compose --env-file /etc/mate-ai/gpu.env -f docker-compose.gpu.yml config --quiet
```

실제 서비스 시작은 **VM 변경 승인과 이미지 준비 후** 수행한다. 이 구현 작업에서는 실행하지 않았다.

```bash
docker compose --env-file /etc/mate-ai/gpu.env -f docker-compose.gpu.yml up -d --no-build --pull never
curl --fail http://127.0.0.1:8100/internal/health/live
curl --fail http://127.0.0.1:8100/internal/health/ready
```

non-root UID/GID 10001, read-only root, capability drop과 256MB `/tmp`를 유지한다. `/models` volume은 이미지의
모델 파일로 최초 채워지고 PaddleX lock/cache 쓰기를 허용한다. 모델 구성이 바뀌는 이미지로 교체할 때는 기존 volume이
새 모델을 가리지 않는지 확인하고 새 volume을 사용하는 갱신 계획을 세운다. 이 작업은 기존 volume을 삭제하지 않는다.

예시의 6GB `mem_limit`은 host RAM 제한이며 **VRAM 상한을 보장하지 않는다**. GPU 한 개 요청도 다른 프로세스와의
GPU 독점이나 메모리 격리를 보장하지 않는다. RTX 3060 Ti 8GB에서는 동시 workload와 peak VRAM을 별도로 측정해야 한다.

## GPU verification evidence

2026-09-15 KST, 사용자 승인 아래 RTX 3060 Ti 8GB / 드라이버 595.84 VM에서 Linux amd64 이미지를 빌드하고 검증했다.
이미지 ID는 `sha256:b0b8e63d5f6a51cf38bf407d55bf5c052008bd195aa3fa4b50d19163395a1afb`이며,
`docker image inspect`의 크기는 4,506,358,702 bytes다. 첫 빌드는 GPU wheel 다운로드 중 읽기 시간 초과로 실패했고,
소스를 바꾸지 않은 재시도가 3,833.03초에 성공했다. GPU 3.3.1, PaddleOCR/PaddleX 3.7.0과 CPU 패키지 부재를 확인했다.

새 컨테이너에 GPU 한 개, RAM 6GB, CPU 4개, non-root/read-only root, `/tmp` tmpfs와 새 `/models` volume을 적용했다.
메모리에서 만든 합성 PNG/PDF와 임시 token만 사용했다. 다운로드는 MockTransport로 대체하고 실제 provider·worker·문서
변환·API를 실행했으며, 합성 OCR과 실패/복구 검증 컨테이너의 네트워크는 차단했다.

| 검증 항목 | 결과 |
| --- | --- |
| 모델 포함 및 GPU 추론 | 네트워크 차단 상태에서 PNG/PDF OCR 완료. 알려진 문서 제목이 없는 합성 입력에 예상한 `DOCUMENT_TYPE_UNDETERMINED` 반환 |
| 예열 readiness | ASGI readiness는 예열 중 503, 7.286초 후 200. liveness 200 |
| GPU 미할당 | readiness와 PNG/PDF 요청 모두 503, liveness 200. CPU fallback 없음 |
| timeout 및 HTTP 복구 | 1ms 처리 timeout을 강제한 원요청은 HTTP 200 + `PROCESSING_TIMEOUT`. 기존 child 회수 후 readiness/후속 요청 503, 5.549초 후 새 worker와 HTTP 200 복구 |
| 실제 Uvicorn HTTP | 임시 loopback 포트에서 7.523초 후 readiness 200, Docker healthcheck healthy |
| 자원 회수 | 모든 검증 종료 후 child 0개, 검증 컨테이너·volume 제거, GPU 사용량 9MiB로 복귀 |

합성 PNG/PDF 요청의 서버 처리시간은 각각 **188ms / 243ms**였다. 전체 검증에서 관측한 장치 VRAM 표본 최대값은
**1,885MiB**, 컨테이너 cgroup `memory.peak` 최대값은 **2,192,322,560 bytes (약 2.04GiB)**였다. GPU 표본 간격은
최대 약 0.61초로, 순간 최대값을 모두 포착하거나 VRAM 상한을 보장하는 측정은 아니다.

기존 Qwen 컨테이너는 유휴 상태로 유지했다. Qwen과 동시 추론, 지속/최대 입력 부하, 실문서 정확도 및 실제 S3/Backend
연동은 검증하지 않았다. 일반 suite는 197 passed, 1 paddle smoke deselected이며, 위 실제 GPU 검증은 별도 임시 실행
스크립트로 수행했다. 독립 test/review와 inspect의 최종 인수는 별도 workflow에서 진행한다.
