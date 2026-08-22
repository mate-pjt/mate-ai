from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from importlib.metadata import version
from typing import Any

from PIL import Image

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory, OcrToken
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure


class PaddleOcrEngine:
    """PaddleOCR 3.7 predict 결과를 Mate의 비민감 위치 token으로 변환한다."""

    name = "paddleocr"
    engine_version = "3.7.0"
    model_version = "PP-OCRv5:korean:server-det:mobile-rec"

    def __init__(
        self,
        pipeline_factory: Callable[..., Any] | None = None,
        array_converter: Callable[[Image.Image], Any] | None = None,
    ) -> None:
        self._pipeline_factory = pipeline_factory
        self._array_converter = array_converter
        self._pipeline: Any | None = None

    def load(self) -> None:
        """한국어 PP-OCRv5 model을 한 번만 조립하고 실제 package 버전을 검증한다."""
        if self._pipeline is not None:
            return
        factory = self._pipeline_factory
        if factory is None:
            from paddleocr import PaddleOCR

            factory = PaddleOCR
        if version("paddleocr") != self.engine_version:
            raise RuntimeError("Unsupported PaddleOCR runtime version")
        self._pipeline = factory(
            lang="korean",
            ocr_version="PP-OCRv5",
            use_doc_orientation_classify=True,
            use_doc_unwarping=False,
            use_textline_orientation=True,
        )

    def recognize(self, image: Image.Image) -> list[OcrToken]:
        """공식 rec_texts·rec_scores·rec_polys 배열을 길이와 좌표까지 검증해 변환한다."""
        if self._pipeline is None:
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE)
        try:
            results = self._pipeline.predict(self._convert_image(image))
            tokens: list[OcrToken] = []
            for result in results:
                texts = self._result_value(result, "rec_texts")
                scores = self._result_value(result, "rec_scores")
                polygons = self._result_value(result, "rec_polys")
                if not (len(texts) == len(scores) == len(polygons)):
                    raise ValueError("Paddle OCR result arrays differ in length")
                tokens.extend(self._tokens(texts, scores, polygons))
            return tokens
        except OcrFailure:
            raise
        except Exception:
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE) from None

    def _convert_image(self, image: Image.Image) -> Any:
        if self._array_converter is not None:
            return self._array_converter(image)
        import numpy as np

        return np.asarray(image.convert("RGB"))

    @staticmethod
    def _result_value(result: Any, key: str) -> Sequence[Any]:
        value = result[key] if isinstance(result, Mapping) else result[key]
        if hasattr(value, "tolist"):
            value = value.tolist()
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise ValueError("Paddle OCR result has an invalid shape")
        return value

    @staticmethod
    def _tokens(texts: Sequence[Any], scores: Sequence[Any], polygons: Sequence[Any]) -> list[OcrToken]:
        tokens: list[OcrToken] = []
        for text, score, polygon in zip(texts, scores, polygons, strict=True):
            normalized_text = str(text).strip()
            normalized_score = float(score)
            points = polygon.tolist() if hasattr(polygon, "tolist") else polygon
            if not normalized_text:
                continue
            if not math.isfinite(normalized_score) or not 0 <= normalized_score <= 1:
                raise ValueError("Paddle OCR score is invalid")
            if not isinstance(points, Sequence) or len(points) < 4:
                raise ValueError("Paddle OCR polygon is invalid")
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
            if not all(math.isfinite(coordinate) for coordinate in (*xs, *ys)):
                raise ValueError("Paddle OCR polygon is invalid")
            tokens.append(
                OcrToken(
                    text=normalized_text,
                    confidence=normalized_score,
                    left=min(xs),
                    top=min(ys),
                    right=max(xs),
                    bottom=max(ys),
                )
            )
        return tokens
