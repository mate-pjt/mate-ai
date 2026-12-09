<!--
근거 요약 (초안, 2026-12-08)
- 지난 지적: `pr_review.py mine-findings` 결과 3건(PR 1개: #10, 2026-12-03). 고침 3. 범주 correctness 3, 전부 하네스(.agents/bin/workflow, .agents/docs/evidence.md).
  제품 코드(src/mate_ai) 지적은 아직 없다. 제품 쪽 기준은 규칙 파일과 코드에 근거한다.
- 고친 지적이 2번 이상인 묶음: 하네스 증거 파일 기본 경로가 .gitignore 밖(#10 G1·C1).
- 규칙 파일: AGENTS.md "반복 실수" 표의 "로그에 민감정보 금지, endpoint·service·adapter·worker 책임 분리 — 없음(판단 필요) — AI 리뷰" 행, "프로젝트 규칙",
  .agents/rules/01_architecture.md, 02_api_contract.md, 03_security.md, 04_runtime_resources.md, 05_testing.md, 07_code_comments.md.
- 위험도: main PR은 High(계획 Q4, risk-default.yml repos 항목).
-->
# mate-ai 리뷰 기준

공통 체크리스트에 더해 이 저장소에서 특히 본다. Mate AI는 입력을 처리해 구조화된 결과를 돌려주는 실행 경계다(지금은 사업자등록증 OCR).
Backend가 작업 상태·재시도·권한·결과 저장을 맡는다. **main PR은 사람이 merge한다.**

## 1. 민감정보가 밖으로 나가지 않는가 (AGENTS.md: AI 리뷰 대상)

- token, presigned URL, checksum, 원본 바이트, OCR 텍스트, 추출 개인정보(사업자번호·대표자 이름 등)를 로그·예외 메시지·fixture·commit에 남기지 않는가(03_security.md).
- 오류 응답 본문에 원문이나 내부 경로가 섞이지 않는가.
- 외부 모델(Codex CLI 등)에 보내는 내용이 OCR에 필요한 이미지와 지시문으로 한정되는가. 새로 더 보내는 정보가 있으면 사람에게 넘긴다.
- 내부 token은 상수 시간 비교를 쓰고 진단 출력에서 가리는가.

## 2. 다운로드와 실행 환경

- download URL은 scheme·host allowlist, redirect 금지, 크기 상한, timeout, checksum을 모두 검사하는가(03_security.md, `adapters/downloader.py`).
  allowlist·크기·timeout 기본값을 넓히는 변경은 이유가 있는가(`settings.py`의 `Field` 상한).
- service는 DB·callback·object storage 자격증명 없이 도는가. container는 non-root, read-only root, 제한된 tmpfs, capability drop을 유지하는가.

## 3. 모델·프로세스 수명 (04_runtime_resources.md)

- 무거운 모델을 요청마다 적재하지 않는가. lifecycle 소유자(worker/supervisor)가 분명한가.
- timeout·취소 뒤 child process, 임시 파일, 이미지, HTTP 응답을 정리하는가.
- 한 번의 실패가 다음 실행의 모델 상태를 오염시키지 않는가. readiness가 실제 모델 사용 가능성과 맞고 liveness와 구분되는가.
- timeout 관계가 유지되는가: 다운로드(`download_timeout_seconds`)와 처리(`processing_timeout_seconds`)가 각각 전체 요청(`request_timeout_seconds`)보다 짧고, Codex CLI(`codex_cli_timeout_seconds`)가 처리보다 짧으며, 기본 요청 timeout이 Backend read timeout 30초보다 짧은가(`settings.py` 검증, `tests/test_settings.py`).

## 4. API 계약 (02_api_contract.md)

- URI가 `/internal/v1/<업무 기능>/...` 모양인가. 모델 이름으로 분기하는 범용 실행 endpoint를 만들지 않는가.
- 요청·응답이 모르는 필드를 거부하고 identity 불일치를 명시적으로 실패시키는가.
- 4xx(검증·인증)와 5xx(사용 불가·내부 오류)를 섞지 않는가.
- Backend가 쓰는 wire field, enum, timeout 의미를 바꾸면 짝 Backend PR이 있는가(cross-repo slice).

## 5. 책임 분리와 테스트

- route(인증·검증·응답 변환), application service(흐름·timeout·결과 조합), provider adapter(PaddleOCR·Codex CLI 격리), worker(모델·프로세스) 책임이 섞이지 않는가(01_architecture.md).
- 테스트는 실제 네트워크·모델 다운로드 없이 실패와 경계값을 재현하는가. 상태 코드뿐 아니라 identity, 실패 범주, 자원 회수, 비노출을 확인하는가(05_testing.md).
- 보안 경계, 쉽게 안 보이는 timeout·취소, 모델 복구, 개인정보 비노출 이유에 주석이 있는가(07_code_comments.md).

## 6. 하네스(`.agents/**`)

- Backend에서 옮겨 온 기본 경로(`build/`)·문구가 이 저장소의 `.gitignore`·검사기와 맞는가(#10 G1·C1).
- 문서가 안내하는 증거 형식을 실제 검사기(`.agents/bin/pr-evidence.py`)가 받는가(#10 G2).

## 지적하지 않는다

- `paddle_smoke`·이미지 빌드를 PR에서 돌리지 않은 것(규칙상 비용을 알리고 승인 뒤 실행, 04_runtime_resources.md).
- CI가 강제하는 것: `ruff check .`, `pytest -m "not paddle_smoke"`, `harness-check`.
  (커밋 전 로컬 `guard commit`의 PR 크기·branch key·화면 증거 검사는 CI에서 돌지 않는다. 어긋나면 지적한다.)
