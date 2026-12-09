---
# 렌즈 형식 v1(A11이 읽는다). 앞머리는 risk.yml과 같은 YAML 부분집합(agent_review/risk.py parse_yaml)이다.
# 문자열은 그대로 쓰인다(YAML 이스케이프 없음). 본문 절: "## 고르는 기준"(렌즈 고르기 호출), "## 2차 점검"(상세 리뷰), "## 근거"(사람용).
name: 모델·provider·민감정보
version: 1
category: security
triggers:
  paths: ["src/mate_ai/**/adapters/**", "src/mate_ai/**/worker/**", "src/mate_ai/**/processing/**", "src/mate_ai/settings.py",
          "scripts/download_paddle_models.py", "Dockerfile", "docker-compose*.yml"]
  added_lines: ["_PROMPT", "--model", "model_version", "codex", "paddle", "PP-OCR", "timeout", "subprocess", "tempfile",
                "logger\.", "LOGGER\.", "logging\.", "log\.", "print\(", "download_allowed_hosts", "allow_http", "max_download_bytes", "minimum_confidence"]
---
## 고르는 기준

모델·provider·지시문을 바꾸거나, 외부로 보내는 내용·로그에 남는 내용·자원 수명(프로세스, 임시 파일, timeout)을 바꾸면 고른다.
- 규칙이 못 잡는 예:
  - 결과 정규화(processing)만 바꿨는데 판정 기준(신뢰도, 필드 추출 규칙)이 달라져 같은 입력의 결과가 바뀌는 변경.
  - 예외 메시지 문자열에 OCR 텍스트나 URL을 넣는 변경(로그 호출이 아님).
  - 설정 기본값·상한(`Field(le=...)`)만 바꿔 비용·지연이 늘어나는 변경.
- 고르지 않는다: 테스트만, 문서만 바뀐 변경.

## 2차 점검

- 모델·provider·지시문 변경: 같은 입력에 결과가 어떻게 달라지는지 근거(이전·이후 비교, 평가 표본)가 PR에 있는가. 없으면 사람에게 넘긴다.
  `model_version`이 실제 쓰는 모델과 맞게 응답에 실리는가(Backend가 결과 출처로 쓴다).
- 외부 provider로 보내는 데이터: 이미지·지시문 외에 개인정보·내부 식별자를 더 보내지 않는가. CLI 옵션이 사용자 설정·저장소 규칙을 읽지 않게 격리돼 있는가(`--ephemeral`, `--ignore-user-config` 등).
- 비용·지연: timeout·재시도·이미지 크기(dpi, 최대 픽셀) 상한이 늘었으면 요청 timeout 안에 끝나는가. 한 요청이 여러 번 모델을 부르지 않는가.
- 자원: timeout·취소·예외 뒤 child process, 임시 파일, 이미지 메모리가 정리되는가. 실패한 실행이 다음 실행의 모델 상태를 바꾸지 않는가.
- 비노출: token, presigned URL, checksum, 원본, OCR 텍스트, 추출 개인정보가 로그·예외·fixture에 없는가.
  Backend로 돌려주는 OCR 결과(`OcrExecutionResponse`)는 계약에 있는 필드(`sha256`, 성공 시 `fields`의 판독값 등)만 담고, 계약에 없는 원문·OCR 텍스트·개인정보를 더 싣지 않는가.
  계약 필드가 `repr`·로그로 새지 않는가(`repr=False`).
- 다운로드 경계: allowlist·redirect·크기·checksum 검사를 지나지 않는 새 경로가 없는가.
- 테스트: 실제 네트워크·모델 없이 fake로 timeout, 잘못된 출력(schema 불일치), 프로세스 정리, 비노출을 확인하는가.

## 근거

- 지난 지적에는 이 범주 지적이 없다(3건 모두 하네스, #10). 규칙과 코드 근거로 둔다.
- 규칙: .agents/rules/03_security.md(비노출, download 검사, 최소 권한), 04_runtime_resources.md(모델·프로세스 수명), 05_testing.md(fake로 재현),
  02_api_contract.md(범용 모델 switch endpoint 금지), AGENTS.md "반복 실수" 표의 민감정보·책임 분리 AI 리뷰 행.
- 코드: `adapters/providers/codex_cli.py`(지시문 `_PROMPT`, `--model`, timeout), `adapters/providers/paddle.py`(`model_version`),
  `adapters/downloader.py`(allowlist·10MB·checksum), `settings.py`(timeout·크기 상한)(origin/main 4288314).
- 계획 9장의 렌즈 후보 `prompt-model-eval-cost`를 지금 코드(OCR provider)에 맞춰 좁혔다.
