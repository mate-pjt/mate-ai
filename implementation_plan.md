status: approved
readiness: ready
active_track: MAT-141-business-registration-certificate-ocr
linear_issue: MAT-141

# MAT-141 사업자등록증명 문서 종류·발급일 판독

## 승인된 사용자 결과

- 사진·스캔·PDF로 제출된 문서의 실제 내용이 공식 `사업자등록증명`인지 판독한다.
- 정부24·홈택스·손택스·세무서·지자체 민원창구·무인발급기 등 발급 경로는 판정 조건으로 사용하지 않는다.
- `사업자등록증`, 다른 증명서, 임의 문서는 인증용 OCR 성공으로 취급하지 않는다.
- 공식 사업자등록증명이면 발급일, 사업자등록번호, 대표자명, 개업일을 정규화해 반환한다.
- 필수값 일부가 누락되거나 신뢰도가 낮아도 안전하게 정규화할 수 있는 추출값과 필드 상태는 반환하되, 해당 실행은 인증 진행이 가능한 성공으로 반환하지 않는다.
- local Codex CLI와 production Paddle provider가 같은 문서 종류·필드·성공·실패 의미를 반환한다.

## AI와 Backend의 책임 경계

Mate AI는 짧은 수명의 허용된 URL에서 문서를 읽고, 문서 종류와 네 필드의 판독 결과를 구조화해 반환하는 무상태 실행 경계다.

```text
문서 다운로드·형식/품질 검사
  -> 실제 문서 종류 판독
  -> 발급일·사업자번호·대표자명·개업일 추출
  -> 필드별 값·confidence·판독 상태와 실행 결과 반환
```

다음 판단과 외부 호출은 Mate AI에 넣지 않는다.

- 현재 날짜와 비교한 발급 30일 이내 판정
- 국세청 등록정보 진위확인과 사업자 상태조회
- 나라장터 회사명·주소·전화번호·업종 보강
- 인증 회사 생성, 재업로드 상태, retry와 결과 영속화

같은 OCR 결과를 받은 뒤 30일·진위·영업 상태·회사 등록 흐름을 결정하는 주체는 서버 Clock과 durable workflow를 소유한 Backend다.

## Backend와 공유할 wire 계약

### 요청 문서 종류

- 내부 실행 요청의 `documentType`은 `BUSINESS_REGISTRATION_CERTIFICATE`를 사용한다.
- 기존 `BUSINESS_REGISTRATION`처럼 `사업자등록증명`과 `사업자등록증`을 영어 이름만으로 구분할 수 없는 wire 값은 사용하지 않는다.
- Backend 내부 저장 enum의 이름과 wire enum의 이름은 같을 필요가 없으며 MAT-142 adapter가 명시적으로 변환한다.

### 판독 문서 종류

응답은 파일명·확장자·요청 선언과 별개로 실제 본문에서 판독한 문서 종류와 confidence를 반환한다.

- `BUSINESS_REGISTRATION_CERTIFICATE`: 공식 사업자등록증명
- `BUSINESS_REGISTRATION_CARD`: 사업자등록증
- `OTHER_DOCUMENT`: 읽을 수 있으나 다른 문서
- `UNDETERMINED`: 제목·서식이 충분히 판독되지 않음

문서 종류 confidence가 설정된 최소 기준보다 낮으면 공식 사업자등록증명 성공으로 취급하지 않는다. `사업자등록증명`은 `사업자등록증`을 포함하는 문자열이므로, 긴 정확 명칭을 우선 판정하고 두 종류를 명시적으로 분리한다.

### 필드 판독

`businessNumber`, `representativeName`, `openingDate`, `issueDate` 각각은 다음 정보를 가진다.

- `value`: 안전하게 정규화된 값. 누락 또는 형식 오류면 `null`이며, 낮은 신뢰도인 경우 정규화 가능한 값은 보존한다.
- `confidence`: provider가 반환한 0~1 판독 신뢰도. 판독 근거가 없으면 `null`이다.
- `status`:
  - `EXTRACTED`: 형식과 최소 confidence를 모두 통과
  - `LOW_CONFIDENCE`: 값은 정규화됐으나 최소 confidence 미달
  - `MISSING`: 대응 값을 찾지 못함
  - `INVALID_FORMAT`: 값을 읽었으나 사업자번호 checksum 또는 날짜·이름 형식을 통과하지 못함

사업자번호는 숫자 10자리, 개업일과 발급일은 `yyyyMMdd`, 대표자명은 현재 Unicode NFC·공백 정규화 계약을 유지한다. 원문 전체나 정규화에 실패한 원시값은 wire에 포함하지 않는다.

### 실행 성공과 실패

- `SUCCEEDED`: 문서 종류가 confidence 기준을 통과한 `BUSINESS_REGISTRATION_CERTIFICATE`이고 네 필드가 모두 `EXTRACTED`인 경우에만 반환한다.
- `FAILED`: 문서 불일치·문서 종류 미확정·필수값 누락/형식 오류·낮은 confidence 또는 기존 파일/engine 실패에 반환한다.
- 문서 불일치는 별도 failure category로 구분하고, 누락·형식 오류·낮은 confidence는 필드 상태와 top-level failure category를 함께 반환한다.
- 같은 문서를 시스템이 자동 재시도할 수 있다는 기존 `retryable` 의미는 유지한다. 문서 불일치·필드 문제는 `retryable=false`이며 사용자가 새 파일을 올릴 수 있다는 의미와 혼동하지 않는다.
- 문서 내용까지 판독된 결정적 실패에는 판독 문서 종류와 가능한 필드 결과를 보존하고 그 결과를 포함한 `resultDigest`를 생성한다. download·timeout·engine unavailable처럼 판독 결과가 없는 실패는 기존처럼 필드와 digest를 만들지 않는다.
- 여러 내용 문제가 동시에 있으면 문서 종류 미확정/불일치, 필수값 누락·형식 오류, 낮은 confidence 순으로 대표 failure category를 결정하며 필드별 상태는 모두 보존한다.

## 전체 구현 전략

- HTTP route와 application service는 인증·identity·download·worker 조율과 wire 응답 구성만 담당한다.
- 공통 문서 분석기는 OCR token에서 실제 문서 종류와 네 필드의 정규화·confidence·상태를 계산한다. provider별 코드에 사업 규칙을 중복하지 않는다.
- Paddle adapter는 vendor 결과를 기존 위치 token 계약으로 변환하고 공통 분석기를 사용한다.
- Codex CLI adapter는 전체 OCR text를 받지 않는 최소 JSON schema로 문서 종류, 네 필드 후보와 각 confidence만 받고, 공통 분석기가 동일한 정규화·상태·성공 규칙을 적용할 수 있는 provider-neutral 입력으로 변환한다.
- worker는 파일 검사·이미지 보정·provider 실행·공통 분석을 격리 process 안에서 수행하고, 내용 실패의 부분 판독 결과도 IPC로 반환한다. timeout·crash·재적재·readiness 의미는 유지한다.
- 서비스는 결정적 성공과 내용 실패 모두의 canonical 응답으로 digest를 계산하되 duration과 digest 자체는 digest 입력에서 제외한다.

## Coding steps

### 1. `mat141-step1-certificate-analysis-contract`

결과: 실제 문서가 사업자등록증명인지 구분하고 네 필드의 값·confidence·상태를 한 공통 domain 결과로 계산한다.

- 요청/응답 wire enum과 부분 판독 가능한 필드 계약을 추가한다.
- `사업자등록증명`, `사업자등록증`, 다른 문서, 판독 불가를 명시적으로 구분한다.
- 사업자번호·대표자명·개업일의 기존 정규화 규칙을 유지하고 발급일 정규화를 같은 날짜 규칙으로 추가한다.
- 누락, 형식 오류, 낮은 confidence를 예외로 즉시 버리지 않고 전체 필드 상태를 만든 뒤 대표 failure category를 결정한다.
- 사업자등록증명 성공 조건과 내용 실패 우선순위를 공통 분석기 한 곳에 둔다.

Focused validation:

```bash
python -m pytest tests/capabilities/business_registration_ocr/test_extractor.py
ruff check src/mate_ai/capabilities/business_registration_ocr/contracts.py src/mate_ai/capabilities/business_registration_ocr/processing tests/capabilities/business_registration_ocr/test_extractor.py
git diff --check
```

### 2. `mat141-step2-provider-contract-parity`

결과: local Codex CLI와 production Paddle이 공통 분석 계약에 필요한 동일 의미의 입력을 만들며, 어느 provider에서도 사업자등록증을 사업자등록증명으로 승인하지 않는다.

- Codex prompt와 strict output schema를 정확한 사업자등록증명 판독, 발급일, 네 필드별 confidence로 제한한다.
- Codex의 환경 격리, read-only sandbox, deadline, process group 종료, 결과 크기 제한과 임시 파일 삭제를 유지한다.
- Paddle의 공식 token 배열 검증과 model 자원 경계를 유지하고 공통 분석기로 종류·필드를 판정한다.
- 발급기관 문구가 다르더라도 공식 문서 제목과 필수 영역이 판독되면 허용하며, 발급기관 이름을 성공 조건으로 추가하지 않는다.
- model 출력에 전체 OCR text, 주민등록번호나 그 밖의 문서 개인정보가 추가되지 않도록 schema와 테스트를 제한한다.

Focused validation:

```bash
python -m pytest tests/capabilities/business_registration_ocr/test_codex_provider.py tests/capabilities/business_registration_ocr/test_paddle_provider.py
ruff check src/mate_ai/capabilities/business_registration_ocr/adapters/providers tests/capabilities/business_registration_ocr/test_codex_provider.py tests/capabilities/business_registration_ocr/test_paddle_provider.py
git diff --check
```

### 3. `mat141-step3-worker-http-result`

결과: Backend가 한 응답만으로 인증 진행 가능 여부와 재업로드 안내에 필요한 문서 종류·부분 필드 상태를 받을 수 있다.

- worker IPC와 application 결과에 문서 판독 결과를 연결하고 내용 실패에서도 부분 결과를 잃지 않는다.
- HTTP 성공·문서 불일치·필드 누락·낮은 confidence·operational failure JSON을 고정한다.
- 내용 실패 digest가 문서 종류·네 필드의 값/confidence/status를 포함하고 같은 결과에서 안정적인지 검증한다.
- 기존 내부 인증, path/body identity, URL/checksum 비노출, timeout 뒤 worker 교체와 readiness 회복을 유지한다.
- README의 capability 명칭과 Backend 공유 계약을 `사업자등록증명` 기준으로 갱신한다.

Focused validation:

```bash
python -m pytest tests/capabilities/business_registration_ocr/test_service.py tests/test_app.py
ruff check src tests
git diff --check
```

## PR slice 완료 조건

- 공식 사업자등록증명만 `SUCCEEDED`이며 사업자등록증과 다른 문서는 명확한 내용 실패다.
- 발급기관과 무관하게 발급일·사업자번호·대표자명·개업일을 필드별 상태와 함께 반환한다.
- 누락·형식 오류·저신뢰 결과가 안전한 부분값을 보존하되 인증 성공으로 오인되지 않는다.
- local Codex와 Paddle이 같은 wire/domain 의미를 만족한다.
- 30일 계산, 국세청·나라장터 호출, 회사 등록 workflow가 mate-ai에 추가되지 않는다.
- timeout·worker recovery·readiness·내부 인증·민감정보 비노출이 회귀하지 않는다.

## 비목표

- Backend의 30일 유효성 계산과 한국 날짜 Clock 구현
- 국세청 진위·사업 상태 또는 나라장터 회사 정보 API 호출
- OCR 결과, 원문 또는 회사 인증 상태 영속화
- 회사 생성, 미인증 회사 등록, 합치기·신고·승인 workflow
- 사용자 화면과 재업로드 UX 구현
- provider/model version 변경 또는 신규 dependency 추가
- 실제 Paddle model smoke 실행

## 허용 경로

- `src/mate_ai/app.py`
- `src/mate_ai/capabilities/business_registration_ocr/**`
- `tests/conftest.py`
- `tests/test_app.py`
- `tests/capabilities/business_registration_ocr/**`
- `README.md`
- `implementation_plan.md`

## 위험 검산

- `BUSINESS_REGISTRATION_CERTIFICATE`와 `BUSINESS_REGISTRATION_CARD`가 prefix 매칭 때문에 뒤바뀌지 않아야 한다.
- requested document type을 detected document kind로 그대로 복사하지 않고 실제 문서 본문으로 판정해야 한다.
- low-confidence 값은 화면 확인용으로 보존할 수 있지만 `SUCCEEDED`가 되어서는 안 된다.
- 정규화 실패 원문, 전체 OCR text, 사업자 정보, presigned URL과 checksum을 log·exception·fixture에 기록하지 않는다.
- 내용 실패는 건강한 worker를 교체하지 않고, engine/timeout/internal failure만 기존 recovery 정책을 따른다.
- Codex와 Paddle의 confidence 산출 방식이 달라도 동일 최소 기준과 필드 상태 의미를 적용해야 한다.
- response schema 변경은 MAT-142 Backend consumer와 동일 enum·필드명·실패 의미로 맞춰야 한다.

## 최종 validation

```bash
python -m pytest -m "not paddle_smoke"
ruff check .
docker compose config --quiet
git diff --check
```

실제 Paddle model smoke는 model download와 수 GB memory를 사용하므로 이 PR의 자동 검증에 포함하지 않는다.
