# MAT-230 Paddle OCR GPU 배포 구현 계획

status: approved
readiness: ready
active_track: MAT-230-paddle-gpu-runtime
linear_issue: MAT-230
phase: implemented-gpu-validated

## 승인 근거와 범위 원천

- 범위 원천은 [Linear MAT-230](https://linear.app/mate-pjt/issue/MAT-230)의 goal, done_when, non_goals, allowed_files, risk_checks, validation_commands다. 2026-09-14 이슈와 댓글을 직접 확인했다.
- 총괄 작업에서 승인된 GPU 설계와 별도 구현 작업 생성 승인을 전달받았다. 위 `status: approved`는 전달된 설계 승인이다. 사용자가 이 작업에서 전체 coding strategy와 Step 1 상세를 승인했고("진행해줘."), 이어 남은 Step 2 상세와 일반 검증 전체를 승인했다("다 진행해줘").
- 기존 MAT-168 계획을 재사용하지 않고 MAT-230 계획으로 교체했다.
- 브랜치: `feat/MAT-230-paddle-gpu-runtime`. 시작 시 `main` 작업 트리는 깨끗했다.
- 최초 승인은 코드 구현과 일반 테스트 범위였다. 이후 이 작업에서 사용자 직접 승인("승인")을 받아 전용 VM 임시 경로에서 실제 image build, 모델 다운로드, 합성 GPU 검증과 결과 기록을 시작했다. 기존 VM 서비스 변경, Backend/운영 설치, commit/push/PR과 Linear 상태 변경은 범위 밖이다.

## 전달된 설계 결정

- 기존 사업자등록증명 OCR HTTP 계약과 Mac Codex CLI 기본 실행을 유지한다.
- 배포 Paddle provider는 `gpu:0`을 명시하며 GPU가 없거나 초기화가 실패하면 준비 실패로 처리한다. 자동 장치 선택과 CPU fallback은 허용하지 않는다.
- GPU 검사, 모델 초기화, 비민감 합성 이미지 추론과 GPU 동기화를 모두 통과한 후에만 load를 완료한다. 기존 worker의 `load → READY` 순서를 유지하여 readiness가 예열 완료를 반영하게 한다.
- 단일 child worker, startup/processing timeout, 종료·재시작 책임과 Backend의 durable 책임을 유지한다.
- 모델을 준비하는 build stage와 GPU runtime stage를 분리한다. CPU/GPU Paddle 배포판은 같은 환경에 동시에 설치하지 않는다. runtime에는 GPU 배포판만 둔다.
- 배포 예시는 localhost 8100, GPU 한 개, 외부 주입한 내부 token, HTTPS S3 host allowlist를 요구한다.
- Docker RAM 제한으로 VRAM 상한을 보장한다고 설명하지 않는다. RTX 3060 Ti 8GB의 자원 경쟁, peak VRAM, 처리시간은 별도 승인된 실제 GPU 검증에서 측정한다.

## 공식 자료 재확인

설계 시점인 2026-09-14에는 문서/패키지 목록만 확인했다. 이후 사용자 승인을 받은 실제 wheel/model 다운로드와 GPU 실행 결과는 아래 VM 검증 절에 기록했다.

- [Paddle 공식 CUDA 12.6 인덱스](https://www.paddlepaddle.org.cn/packages/stable/cu126/paddlepaddle-gpu/)에 `paddlepaddle_gpu-3.3.1-cp311-cp311-linux_x86_64.whl`이 존재한다.
- [공식 FastDeploy 설치 문서](https://paddlepaddle.github.io/FastDeploy/get_started/installation/nvidia_gpu/)도 `paddlepaddle-gpu==3.3.1`을 cu126 인덱스에서 설치하도록 안내한다. 이 근거는 wheel 조합 확인에만 사용하며 FastDeploy 모델/아키텍처 지원을 OCR 호환성 근거로 사용하지 않는다.
- [Paddle 설치 안내](https://www.paddlepaddle.org.cn/documentation/docs/en/install/index_en.html)는 Python 3.11과 x86_64를 지원하며 CUDA/cuDNN 의존성 설치를 Paddle 패키지가 처리한다고 설명한다.
- [NVIDIA CUDA 호환 문서](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html)는 CUDA 12.x에 대해 신형 드라이버의 하위 호환을 설명한다. 드라이버 595.84는 이 기준에 부합하며, 후속 승인 검증에서 실제 컨테이너 GPU 접근과 PaddleOCR 추론도 통과했다.
- 기존 PaddleOCR/PaddleX 3.7.0, PP-OCRv5 한국어 모델과 NumPy 2.3.5를 유지한다.

## Coding strategy — 승인됨

### Step 1: GPU 예열 성공에 연결된 readiness (`gpu-readiness`)

상태: 사용자 상세 승인 후 구현 및 focused validation 완료.

입력과 출력:

- 입력은 단일 worker의 Paddle provider 초기화 요청이다. 실제 사용자 문서를 예열에 사용하지 않는다.
- 출력은 GPU 예열까지 끝난 사용 가능한 engine 또는 민감 상세를 노출하지 않는 초기화 실패다. 실패 시 기존 LOAD_FAILED 경로를 따라 readiness는 503이며 CPU 재시도는 하지 않는다.

책임과 변경 경로:

- `src/mate_ai/capabilities/business_registration_ocr/adapters/providers/paddle.py`에서 GPU 배포판 버전, CPU 패키지 부재, CUDA 지원, visible GPU, `gpu:0` 선택을 확인한다.
- PaddleOCR에 `device="gpu:0"`를 명시한다. 합성 문자가 있는 작은 이미지로 lazy predict 결과를 끝까지 소비하고 GPU를 동기화한 뒤 engine을 사용할 수 있게 한다. 실패한 pipeline은 준비 상태로 남기지 않는다.
- GPU 관련 import와 실행은 기존 child의 load 내부에 머무른다. 앱 import와 Codex provider는 Paddle을 요구하지 않는다.
- `tests/capabilities/business_registration_ocr/test_paddle_provider.py`와 필요한 `tests/test_app.py`, `tests/capabilities/business_registration_ocr/test_service.py`만 보강한다. 모델이나 GPU 없는 fake로 성공, CUDA/GPU 부재, 패키지 충돌, 초기화·예열 실패 및 지연을 재현한다.
- startup/timeout/recovery의 production 구현은 현재 계약으로 충분하므로 변경하지 않는 방향이다.

대안과 선택:

- 환경변수 자동 장치 선택은 CPU fallback 위험 때문에 사용하지 않는다.
- 범용 worker에 provider별 예열 지식을 넣는 대신 Paddle load가 준비 완료 계약을 충족하도록 한다.

Focused validation:

```bash
.venv/bin/python -m pytest -m "not paddle_smoke" tests/capabilities/business_registration_ocr/test_paddle_provider.py tests/test_app.py tests/capabilities/business_registration_ocr/test_service.py tests/capabilities/business_registration_ocr/test_codex_provider.py tests/test_settings.py
.venv/bin/ruff check .
git diff --check
```

### Step 2: GPU 배포 이미지와 실행 계약 (`gpu-image`)

- `pyproject.toml`, `Dockerfile`: OCR 공통 의존성과 Paddle 배포판을 분리하고 GPU 3.3.1/cu126를 고정한다. GPU 없는 별도 모델 준비 stage에서 CPU 3.3.1을 사용하며 최종 stage에는 모델 산출물만 전달한다. 최종 runtime은 CPU 패키지 부재와 GPU 버전을 build 중 import 없이 확인한다.
- 필요한 모델 준비 스크립트는 `scripts/download_paddle_models.py`에 둔다. 명시적 CPU 준비로 runtime GPU 검증을 build에서 실행하지 않는다. 모델 선택은 기존 PP-OCRv5 구성과 일치시킨다.
- `docker-compose.yml`, 신규 `docker-compose.gpu.yml`, `.env.gpu.example`, `README.md`에서 명시적 GPU image 검증과 VM 배포 예시를 정리한다. local Codex launcher는 변경하지 않는다.
- 새 GPU 배포 예시는 기존 local MinIO 허용값을 상속하지 않는 독립 구성으로 작성한다. token과 S3 allowlist 누락 시 구성 검증이 실패하며 HTTPS만 허용한다.
- `tests/test_deployment.py`에서 의존성 분리, 배포 예시의 필수값/GPU 요청/포트와 보안 설정을 검증한다.
- 이 step 직전에 정확한 파일별 상세와 명령을 다시 제시하고 별도 승인을 받는다.

Step 2 상세 — 사용자 승인 후 구현됨:

- 입력은 고정 Python/Paddle/OCR 의존성과 기존 한국어 PP-OCRv5 구성이다. 출력은 모델 준비와 GPU runtime을 분리한 Dockerfile 및 배포 예시다. 실제 이미지는 별도 build 승인 후 생성한다.
- `pyproject.toml`의 `paddle` extra에서 CPU 배포판을 제거하고 OCR/PaddleX 공통 의존성을 유지한다. `Dockerfile`은 별도 CPU 3.3.1 builder와 GPU 3.3.1/cu126 최종 stage를 구성하며 모델 산출물만 복사한다. 최종 stage는 importlib metadata로 CPU 부재와 GPU 버전을 검사한다.
- `scripts/download_paddle_models.py`는 기존 PP-OCRv5 옵션에 `device="cpu"`를 명시한다. runtime GPU load를 build에서 재사용하지 않는다. 최초 coding step에서는 작성만 했으며, 후속 GPU 검증 승인 뒤 model-builder에서 실행했다.
- `docker-compose.yml`의 명시적 `paddle` 검증 profile에 NVIDIA GPU 한 개 요청을 추가한다.
- 신규 `docker-compose.gpu.yml`은 기존 local 설정을 상속하지 않는다. 외부 image 식별자, 내부 token, JSON S3 allowlist, confidence 누락 시 Compose 검증을 실패시킨다. 32자 이상 token 정책은 기존 앱 설정 검증도 유지한다. HTTPS만 허용하며 localhost 8100, GPU 한 개, non-root/read-only root/tmpfs/capability drop을 적용한다.
- `.env.gpu.example`과 `README.md`는 비밀값 없는 필수 설정과 검증 명령을 제공한다. 실제 build·모델 다운로드·GPU smoke 승인 경계와 peak VRAM/RAM 및 지연 미측정 상태를 설명한다.
- `tests/test_deployment.py`는 모델 없는 의존성/모델 준비 검증을 수행한다. Compose 필수값 누락과 정규화된 GPU 요청/포트/보안 설정은 비민감 임시값으로 검사한다.
- 대안 비교: 같은 stage에서 CPU 설치 후 제거는 공유 모듈 오염 위험이 있어 피한다. 독립 배포 Compose로 local HTTP/host/token 기본값이 배포 환경에 섞이지 않게 한다.
- 검증: 신규 deployment focused pytest 후 전체 non-smoke pytest, ruff, 기본 Compose와 GPU Compose의 `config --quiet`, `git diff --check`. GPU Compose에는 비민감 임시값을 주입한다. 서비스는 시작하지 않는다.

최종 일반 검증은 Python 3.11 가상환경의 전체 non-smoke pytest, ruff, 기본 Compose 및 GPU 예시의 `config --quiet`, `git diff --check`다. Compose 검증에는 비민감 임시 값만 사용하고 서비스를 시작하지 않는다.

## 실제 VM 검증 — 승인 범위 완료

- 2026-09-15 KST, 이 작업의 사용자 직접 승인("승인")을 받아 전용 VM 경로에서 image build/model download/합성 GPU 검증을 수행했다. 기존 Qwen/Postgres/Mailpit 서비스는 유지했다.
- Image tag: `mate-ai:mat230-gpu-gqh_tzaa`. Image ID: `sha256:b0b8e63d5f6a51cf38bf407d55bf5c052008bd195aa3fa4b50d19163395a1afb`. Linux amd64, UID/GID 10001, Docker inspect 크기 4,506,358,702 bytes.
- VM 증거: `/home/sanghoon/mat230-gpu-gqh_tzaa`. 로컬 보고서와 로그: `/Users/sanghoon/.codex/visualizations/2026/09/14/01a0a050-9328-7322-9fe7-37e130dee48a/mat230-gpu-gqh_tzaa/gpu-validation-report.md`.
- 허용 목록 33개 파일로만 컨텍스트를 만들었고 검증 시작 시 저장소와 hash 일치를 확인했다. 실제 env/credential/사용자 문서/git 파일은 전달하지 않았다. 이후 README/계획서에는 실측 결과만 반영한다.
- 첫 build는 1,326.36초 후 GPU wheel 약 0.9/2.0GB 지점의 CDN 읽기 시간 초과로 실패했다. 모델 네 개 준비와 CPU 단계 pip check는 완료됐다. 같은 소스 재시도는 3,833.03초에 성공했고 GPU 단계 pip check와 CPU 배포판 부재 검사까지 통과했다.
- 최종 패키지: Paddle GPU 3.3.1/cu126, PaddleOCR 3.7.0, PaddleX 3.7.0. 설치 패키지 전체 버전 목록을 증거에 보관한다.
- 실제 GPU 검증은 새 컨테이너와 `/models` volume, RAM 6GB/CPU 4개/GPU 한 개, non-root/read-only root/tmpfs/capability drop으로 수행했다. 메모리 생성 PNG/PDF와 임시 token만 사용했으며 다운로드는 MockTransport로 대체했다. 실제 provider/worker/변환/API는 네트워크 차단 상태에서 실행했다.
- GPU 예열/readiness: ASGI probe 503 유지 후 7.286초에 200. PNG/PDF HTTP 200, 실제 Paddle OCR 실행 후 예상된 `DOCUMENT_TYPE_UNDETERMINED` 반환. 서버 처리시간 188ms/243ms (단일 합성 요청 측정).
- GPU 미할당: liveness 200, readiness 및 PNG/PDF 요청 503. 종료 후 child 0개.
- 실제 timeout/recovery: 처리 deadline 1ms를 강제하여 `PROCESSING_TIMEOUT`, 기존 child 회수 및 새 PID 복구를 확인했다. 추가 HTTP 검증에서 복구 중 readiness/후속 요청 503, 5.549초 후 readiness와 후속 추론 200을 확인했다. 종료 후 child 0개.
- 실제 Uvicorn: 임시 `127.0.0.1:32768`에서 readiness 200까지 7.523초, Docker healthcheck healthy. 검증 후 해당 컨테이너를 제거했다.
- 전체 GPU 표본 최대 1,885MiB, cgroup RAM 최대 2,192,322,560 bytes (2.04GiB), OOM 없음. GPU 최대 표본 간격 약 0.61초이며 순간 최대/VRAM 상한 보장은 아니다. 모든 검증 자원 제거 후 GPU 9MiB, 기존 세 컨테이너 ID/상태 유지.
- 관측된 진단: 정상 경로의 ccache 부재 경고는 비차단이었다. GPU 미할당 시 Paddle core import 오류와 강제 timeout 시 native termination trace는 해당 음성 검증에서 예상된 경로이며 외부 응답은 비민감 계약을 유지했다.
- Qwen과의 동시 추론, 최대 입력/지속 부하, 실문서 정확도와 실제 S3/Backend 연동은 범위 밖이다. 실제 운영 설치, commit/push/PR, Linear 상태 변경은 수행하지 않았다.

## 현재 검증 상태와 인계

- Python 3.11.9 가상환경과 고정 pytest/ruff가 존재하며 Paddle 패키지는 설치되어 있지 않다.
- 구현 전 baseline 일반 검증: 158 passed, 1 deselected. ruff, 기본 Compose config, diff 검사 통과.
- Step 1 focused 검증: 83 passed, 1 deselected. ruff, 기본 Compose config, diff 검사 통과. 기존 SWIG/Starlette deprecation warning 6개가 있으며 검사 실패는 없다.
- 추가 테스트 25개: 패키지 부재·버전·CPU/GPU 충돌, CUDA/GPU 부재와 선택 실패, lazy 예열 소비, 동기화 순서, 빈/잘못된 결과와 예열 실패, 실패 후 새 pipeline, 실제 spawn worker readiness와 startup timeout 회수, HTTP 503과 공급자 상세 비노출을 검증했다.
- 초기 timeout 테스트의 공유 Event 대기가 child 강제 종료 뒤 멈춰 해당 pytest만 종료했다. 강제 종료 대상 fake가 공유 대기 잠금을 보유하지 않게 수정한 뒤 해당 테스트와 focused suite가 통과했다.
- Step 1 책임 검산: provider GPU 준비/판독 책임 PASS, 기존 worker timeout/회수 PASS, HTTP·Backend durable 계약 유지 PASS, 공급자 상세 비노출 PASS, Codex 회귀 focused test PASS.
- Step 2 코드와 배포 예시: 사용자 승인 후 구현 완료. GPU 배포 검증 14개가 통과했으며 Compose RAM 값의 문자열 표현은 테스트에서 정규화했다.
- 최종 일반 검증: **197 passed, 1 deselected**, 17.47초. Paddle smoke는 제외했고 skip된 일반 테스트는 없다. ruff, 기본 Compose config, 비민감 임시값으로 실행한 GPU Compose config, diff 검사를 통과했다.
- 일반 검증 시 Dockerfile의 설치 메타데이터 검사 Python 구문을 compile로 확인했다. 이후 승인된 실제 image build와 Paddle GPU 검증은 위 절의 결과로 완료했다.
- 실제 GPU image build, 모델 준비, 합성 PNG/PDF, readiness/미할당 실패/timeout·HTTP 복구와 자원 측정 완료. 실제 GPU 검증은 임시 스크립트로 수행했으며 pytest paddle_smoke marker를 실행했다고 주장하지 않는다.
- 별도 test/review 작업 및 inspect에 최종 diff와 self-audit를 전달한다.
- 장기 문서 영향 후보: Paddle 배포 runtime의 GPU 필수 조건, 예열 readiness, VM 실행 설정. 문서 갱신 필요 여부의 최종 판정은 inspect에 맡긴다.

## Implementation self-audit

2026-09-15 KST 완료. Linear MAT-230을 다시 읽었으며 제품 범위 계약은 동일하다.
일반 검증과 사용자 승인 후 실제 VM 검증을 반영했다. N/A는 승인 범위 밖 검증이며 독립 test/review/inspect와 Linear 상태 변경은 남겨 둔다.

| 대조 항목 | 판정 | 근거와 남은 조건 |
| --- | --- | --- |
| done_when: 공식 Python/Paddle GPU/CUDA 조합 및 버전 고정 | PASS | 위 공식 cu126 CPython 3.11 wheel 확인, Dockerfile의 GPU 3.3.1/cu126 고정, provider 버전 검사. 동일 조합의 실제 VM image build와 GPU 초기화/추론도 통과했다. |
| done_when: GPU 필수, 예열 후 readiness | PASS | `paddle.py`의 CUDA/GPU 검사, 명시적 gpu:0, lazy 예열 결과 소비 및 동기화 후 pipeline 게시. `test_paddle_provider.py`의 성공·실패·지연·HTTP 503 테스트 통과. |
| done_when: Mac Codex CLI 유지 | PASS | local launcher·app·설정·Codex provider production diff 없음. 전체 일반 suite에 Codex 변환/timeout/기본 provider 테스트 포함. |
| done_when: 내부 포트·인증·HTTPS S3 배포 예시 | PASS | 독립 `docker-compose.gpu.yml`, `.env.gpu.example`, README. `test_deployment.py` 14개로 필수값 누락, GPU 한 개, localhost8100, 호스트/HTTPS 정책과 약한 token 거부 검증. |
| done_when: 기존 HTTP·단일 child·timeout·비기록 | PASS | HTTP/worker production 변경 없음. 197개 suite에 기존 계약·timeout·child 회수·예열 중 readiness·비노출 검증 포함. |
| done_when: 일반 테스트·정적 검사 | PASS | 197 passed, 1 smoke deselected. ruff, 두 Compose 설정, diff 검사 성공. |
| done_when: 실제 VM GPU smoke와 자원/처리시간 | PASS | 네트워크 차단 합성 PNG/PDF, 예열 readiness, GPU 미할당 503, native timeout/새 child와 HTTP 503→200 복구, 실제 Uvicorn healthcheck 통과. 표본 VRAM 1,885MiB/RAM 2.04GiB, 처리 188ms/243ms. |
| non_goals: 새 분석 기능·모델 변경 | PASS | 기존 PP-OCRv5 한국어 모델과 API 유지. Qwen/나라장터 분석 등 신규 capability 없음. |
| non_goals: 다른 저장소·기존 VM 서비스·운영 배포·공개 endpoint | PASS | mate-ai 파일만 변경. VM에서는 승인된 임시 build/검증 자원만 사용하고 검증 컨테이너·volume은 정리했다. 기존 세 서비스 유지, 실제 HTTP는 임시 loopback만 사용. |
| non_goals: Backend/전체 CI/CD 완료 주장 금지 | PASS | Backend/infra 후속 작업과 실측을 README에 구분. 이슈 상태를 변경하지 않았다. |
| allowed_files | PASS | Dockerfile, pyproject.toml, 두 Compose, env 예시, 모델 준비 script, Paddle adapter, 두 테스트 파일, README 및 이슈 계획서만 변경. |
| risk_checks: CPU/GPU 동시 설치·build/runtime 분리 | PASS | 공통 extra에 Paddle 배포판 없음. 서로 다른 stage에 CPU/GPU 설치, 최종 stage에서 CPU 부재 검사. 모델 파일만 복사. fake builder 테스트가 CPU 선택과 runtime 모델 옵션 일치를 검증. |
| risk_checks: 실제 이미지 빌드·wheel 설치 호환성 | PASS | 최초 CDN timeout을 원본 소스 재시도로 해소했다. GPU 설치 pip check, CPU 부재 검사, 실제 GPU load/추론 성공. image ID와 전체 패키지 버전 보관. |
| risk_checks: 8GB VRAM 실측과 회수 | PASS | GPU 표본 최대 1,885MiB, 종료 후 9MiB. README에 표본 간격/관측 한계와 Docker RAM 설정이 VRAM 상한/독점을 보장하지 않음을 명시. |
| risk_checks: Qwen 동시 추론 경쟁 | N/A — 승인 범위 밖 | 기존 Qwen 컨테이너는 유휴 상태로 유지했다. 동시 추론·최대 입력·지속 부하는 검증하지 않았으며 성능 보장을 하지 않는다. |
| risk_checks: SSRF·허용 host·민감정보 | PASS | 기존 download/auth 정책 유지. HTTPS/정확한 host 차단·허용 fake 테스트 통과. 실제 token/URL/원문/추출 데이터 및 credential 파일을 추가하지 않았다. |
| plan: coding gate와 책임 분리 | PASS | 전체 전략과 두 step 사용자 승인 기록. provider가 GPU 준비를 소유하고 worker는 lifecycle/timeout을 유지. 모델 준비는 build script로 분리. |

### 최종 인계

- 승인된 코드 구현, 일반 검증과 실제 image/VM GPU 검증 완료. README와 위 증거 경로에 측정값 및 한계를 반영했다.
- 독립 test/review와 inspect에서 최종 diff를 확인한다. commit/push/PR 및 Linear 상태 변경은 수행하지 않았다.
- 변경 파일 11개. 기존 사용자 변경을 되돌리거나 다른 저장소를 수정하지 않았다.
- 독립 test/review와 inspect에서 최종 diff, image ID, 합성 검증 결과와 자원 회수 증거를 확인한다. Qwen 동시 부하/실문서/S3·Backend 검증은 필요한 후속 범위에서 별도 수행한다.
