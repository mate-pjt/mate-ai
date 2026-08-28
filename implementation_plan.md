status: approved
readiness: ready
active_track: MAT-164-codex-ocr-required-nullable-fields
linear_issue: MAT-164

# MAT-164 Codex OCR nullable 출력 필드 필수화

## 목표

Codex CLI의 strict structured output이 모든 속성을 항상 포함하고, 판독값이 없을 때 속성을 생략하는 대신 `null`을 반환하도록 OCR 응답 schema를 보정한다.

## 승인된 계약

- `value`, `confidence`, `documentKindConfidence`는 nullable이지만 생략할 수 없는 필드다.
- 필드가 존재하고 값이 `null`인 응답은 허용한다.
- 필드 자체가 빠진 응답은 schema validation에서 거절한다.
- OCR prompt, 판독 규칙, Paddle provider, Backend wire 계약은 변경하지 않는다.

## Coding step

### `mat164-step1-required-nullable-schema`

- Codex CLI Pydantic 모델에서 nullable 필드의 omission default를 제거한다.
- root 결과와 field candidate의 모든 속성이 JSON Schema `required`에 포함되는지 회귀 테스트한다.
- 기존 Codex provider 동작과 민감정보 비노출 테스트를 유지한다.

## 허용 경로

- `src/mate_ai/capabilities/business_registration_ocr/adapters/providers/codex_cli.py`
- `tests/capabilities/business_registration_ocr/test_codex_provider.py`
- `implementation_plan.md`

## 검증

```bash
python -m pytest tests/capabilities/business_registration_ocr/test_codex_provider.py
python -m pytest -m "not paddle_smoke"
ruff check .
docker compose config --quiet
git diff --check
```

## 완료 조건

- 모든 Codex OCR output property가 required schema를 가진다.
- 기존 OCR provider 회귀가 없다.
- Paddle model 다운로드나 실제 OCR inference는 실행하지 않는다.
