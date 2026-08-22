from __future__ import annotations

import os
from io import BytesIO
from typing import Any

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfWriter

import mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle as paddle_module
from mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle import PaddleOcrEngine
from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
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
