from __future__ import annotations

import os
from io import BytesIO
from typing import Any

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfWriter

import mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle as paddle_module
from mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle import PaddleOcrEngine
from mate_ai.capabilities.business_registration_ocr.contracts import (
    DetectedDocumentKind,
    ExecutionStatus,
    FailureCategory,
    FieldExtractionStatus,
)
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.processing.extractor import BusinessRegistrationExtractor
from mate_ai.capabilities.business_registration_ocr.processing.inspection import DocumentInspector
from mate_ai.settings import OcrSettings


class FakePipeline:
    def __init__(self, result: list[dict[str, Any]]) -> None:
        self.result = result
        self.predict_calls = 0

    def predict(self, image: Image.Image) -> list[dict[str, Any]]:
        assert image.size == (300, 300)
        self.predict_calls += 1
        return self.result


def engine_with(
    monkeypatch: pytest.MonkeyPatch,
    result: list[dict[str, Any]],
) -> tuple[PaddleOcrEngine, dict[str, Any], FakePipeline]:
    monkeypatch.setattr(paddle_module, "version", lambda _: "3.7.0")
    captured: dict[str, Any] = {}
    pipeline = FakePipeline(result)

    def factory(**kwargs: Any) -> FakePipeline:
        captured.update(kwargs)
        return pipeline

    engine = PaddleOcrEngine(factory, lambda image: image)
    return engine, captured, pipeline


def document_result(title: str, *, issue_date_score: float = 0.95) -> list[dict[str, Any]]:
    texts = [
        title,
        "사업자등록번호",
        "100-00-00009",
        "대표자",
        "테스트대표",
        "개업연월일",
        "20200101",
        "발급일",
        "20260820",
        "상호(법인명)",
        "주식회사 테스트",
        "사업장 소재지",
        "서울특별시 중구 세종대로 1",
    ]
    scores = [0.95] * len(texts)
    scores[8] = issue_date_score
    positions = (
        (0, 0, 100),
        (0, 40, 100),
        (130, 40, 100),
        (0, 80, 100),
        (130, 80, 100),
        (0, 120, 100),
        (130, 120, 100),
        (0, 160, 100),
        (130, 160, 100),
        (0, 200, 100),
        (130, 200, 160),
        (0, 240, 100),
        (130, 240, 260),
    )
    polygons = [
        [[left, top], [left + width, top], [left + width, top + 20], [left, top + 20]]
        for left, top, width in positions
    ]
    return [{"rec_texts": texts, "rec_scores": scores, "rec_polys": polygons}]


def test_loads_korean_v5_once_and_translates_official_result_arrays(monkeypatch: pytest.MonkeyPatch) -> None:
    result = [
        {
            "rec_texts": ["합성문자"],
            "rec_scores": [0.91],
            "rec_polys": [[[10, 20], [110, 20], [110, 50], [10, 50]]],
        }
    ]
    engine, captured, pipeline = engine_with(monkeypatch, result)

    engine.load()
    engine.load()
    tokens = engine.recognize(Image.new("RGB", (300, 300)))

    assert captured == {
        "lang": "korean",
        "ocr_version": "PP-OCRv5",
        "use_doc_orientation_classify": True,
        "use_doc_unwarping": False,
        "use_textline_orientation": True,
    }
    assert pipeline.predict_calls == 1
    assert len(tokens) == 1
    assert tokens[0].confidence == 0.91
    assert (tokens[0].left, tokens[0].top, tokens[0].right, tokens[0].bottom) == (10, 20, 110, 50)
    assert "합성문자" not in repr(tokens[0])


@pytest.mark.parametrize(
    ("title", "kind", "status", "category"),
    [
        (
            "사업자등록증명",
            DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE,
            ExecutionStatus.SUCCEEDED,
            None,
        ),
        (
            "사업자등록증",
            DetectedDocumentKind.BUSINESS_REGISTRATION_CARD,
            ExecutionStatus.FAILED,
            FailureCategory.DOCUMENT_TYPE_MISMATCH,
        ),
    ],
)
def test_official_tokens_use_the_same_common_document_contract(
    monkeypatch: pytest.MonkeyPatch,
    title: str,
    kind: DetectedDocumentKind,
    status: ExecutionStatus,
    category: FailureCategory | None,
) -> None:
    engine, _, _ = engine_with(monkeypatch, document_result(title))
    engine.load()

    tokens = engine.recognize(Image.new("RGB", (300, 300)))
    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.detected_document_kind is kind
    assert result.status is status
    assert result.failure_category is category
    assert result.fields.company_name.value == "주식회사 테스트"
    assert result.fields.business_address.value == "서울특별시 중구 세종대로 1"


def test_vendor_score_is_bounded_evidence_and_low_field_score_cannot_succeed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, _, _ = engine_with(monkeypatch, document_result("사업자등록증명", issue_date_score=0.79))
    engine.load()

    result = BusinessRegistrationExtractor().extract(engine.recognize(Image.new("RGB", (300, 300))), 0.8)

    assert result.failure_category is FailureCategory.LOW_CONFIDENCE
    assert result.fields.issue_date.value == "20260820"
    assert result.fields.issue_date.confidence == 0.79
    assert result.fields.issue_date.status is FieldExtractionStatus.LOW_CONFIDENCE


def test_low_business_address_vendor_score_cannot_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    vendor_result = document_result("사업자등록증명")
    vendor_result[0]["rec_scores"][12] = 0.79
    engine, _, _ = engine_with(monkeypatch, vendor_result)
    engine.load()

    result = BusinessRegistrationExtractor().extract(engine.recognize(Image.new("RGB", (300, 300))), 0.8)

    assert result.failure_category is FailureCategory.LOW_CONFIDENCE
    assert result.fields.business_address.value == "서울특별시 중구 세종대로 1"
    assert result.fields.business_address.confidence == 0.79
    assert result.fields.business_address.status is FieldExtractionStatus.LOW_CONFIDENCE


@pytest.mark.parametrize(
    "result",
    [
        [{"rec_texts": ["x"], "rec_scores": [], "rec_polys": []}],
        [{"rec_texts": ["x"], "rec_scores": [float("nan")], "rec_polys": [[[0, 0]] * 4]}],
        [{"rec_texts": ["x"], "rec_scores": [0.9], "rec_polys": [[[0, 0]] * 3]}],
    ],
)
def test_malformed_vendor_result_is_retryable_engine_failure(
    monkeypatch: pytest.MonkeyPatch,
    result: list[dict[str, Any]],
) -> None:
    engine, _, _ = engine_with(monkeypatch, result)
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 300)))

    assert captured.value.category == FailureCategory.ENGINE_UNAVAILABLE


@pytest.mark.paddle_smoke
@pytest.mark.skipif(os.getenv("MATE_OCR_RUN_PADDLE_SMOKE") != "1", reason="real model smoke is opt-in")
def test_real_paddle_model_accepts_synthetic_image_and_pdf(settings: OcrSettings) -> None:
    image = Image.new("RGB", (800, 400), "white")
    ImageDraw.Draw(image).text((40, 120), "MATE OCR SYNTHETIC 20260812", fill="black")
    image_output = BytesIO()
    image.save(image_output, format="PNG")

    pdf_writer = PdfWriter()
    pdf_writer.add_blank_page(width=612, height=792)
    pdf_output = BytesIO()
    pdf_writer.write(pdf_output)

    inspector = DocumentInspector(settings)
    prepared_documents = (
        inspector.inspect(image_output.getvalue(), "image/png"),
        inspector.inspect(pdf_output.getvalue(), "application/pdf"),
    )
    engine = PaddleOcrEngine()

    engine.load()
    results = [engine.recognize(prepared.image) for prepared in prepared_documents]

    assert [prepared.detected_content_type for prepared in prepared_documents] == ["image/png", "application/pdf"]
    assert all(isinstance(result, list) for result in results)
