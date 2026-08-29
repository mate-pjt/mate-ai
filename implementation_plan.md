status: approved
readiness: ready
active_track: MAT-168-certificate-company-source
linear_issue: MAT-168
repository: mate-ai

# MAT-168 사업자등록증명 회사 기본정보 OCR 확장

## 목표

사업자등록증명의 사업자번호·회사명·대표자명·개업일·사업장 주소·발급일을 하나의 판독 결과로 반환해 Backend가 법적 기본정보의 단일 출처로 사용할 수 있게 한다.

## 승인된 계약

- OCR 성공에는 사업자번호, 회사명, 대표자명, 개업일, 사업장 주소, 발급일과 각 confidence가 모두 존재한다.
- 회사명 또는 사업장 주소가 누락되거나 형식이 유효하지 않거나 신뢰도가 기준 미만이면 성공으로 반환하지 않는다.
- 문서 내용·품질 실패는 재업로드 대상이고, timeout·engine/internal 장애만 동일 파일 재시도 대상이다.
- OCR은 사업장 주소를 한 줄 원문으로 추출하며 기본주소·상세주소를 임의로 분리하지 않는다.
- 기존 문서 종류, 30일 발급일, checksum, 민감정보 비노출 계약을 유지한다.

## Coding steps

### `mat168-ai-contract`

- OCR 내부/wire 계약과 provider 출력 schema에 회사명·사업장 주소를 추가한다.
- 성공·실패 결과의 필드 조합과 result digest가 새 필드를 포함하도록 확장한다.

### `mat168-ai-extraction`

- 회사명과 사업장 주소를 사업자등록증명 라벨·행 구조에서 추출한다.
- 누락·형식 오류·저신뢰도 분류를 기존 필수 필드와 같은 규칙으로 적용한다.

## 허용 경로

- `src/mate_ai/capabilities/business_registration_ocr/**`
- `tests/capabilities/business_registration_ocr/**`
- `tests/test_app.py`
- `implementation_plan.md`

## Focused validation

```bash
python -m pytest tests/capabilities/business_registration_ocr
ruff check src/mate_ai/capabilities/business_registration_ocr tests/capabilities/business_registration_ocr
git diff --check
```

## 완료 조건

- 정상 증명서에서 회사명과 전체 사업장 주소가 기존 네 필드와 함께 반환된다.
- 두 신규 필드의 누락·저신뢰도·비정상 형식이 결정적 content failure로 반환된다.
- Codex local provider와 Paddle deploy provider가 동일한 wire 계약을 만족한다.
- 원문 OCR text와 개인정보가 로그·예외·fixture에 새로 노출되지 않는다.

## 제외 범위

- 나라장터 조회와 회사 등록 정책
- 기존 인증 회사 정보 변경
- 주소의 기본/상세 분리
- 실제 Paddle model 다운로드 smoke
