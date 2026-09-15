from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from PIL import Image, ImageDraw

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory, OcrToken
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure


class PaddleOcrEngine:
    """PaddleOCR 3.7 predict 결과를 Mate의 비민감 위치 token으로 변환한다."""

    name = "paddleocr"
    engine_version = "3.7.0"
    model_version = "PP-OCRv5:korean:server-det:mobile-rec"
    runtime_version = "3.3.1"
    device = "gpu:0"

    def __init__(
        self,
        pipeline_factory: Callable[..., Any] | None = None,
        array_converter: Callable[[Image.Image], Any] | None = None,
    ) -> None:
        self._pipeline_factory = pipeline_factory
        self._array_converter = array_converter
        self._pipeline: Any | None = None

    def load(self) -> None:
        """GPU 모델의 실제 예열을 끝낸 뒤에만 worker가 READY를 보낼 수 있게 한다."""
        if self._pipeline is not None:
            return
        try:
            runtime = self._load_gpu_runtime()
            factory = self._pipeline_factory
            if factory is None:
                factory = import_module("paddleocr").PaddleOCR
            pipeline = factory(
                lang="korean",
                ocr_version="PP-OCRv5",
                device=self.device,
                use_doc_orientation_classify=True,
                use_doc_unwarping=False,
                use_textline_orientation=True,
            )
            self._warm_up(pipeline, runtime)
        except Exception:
            # 공급자 예외에는 환경 정보가 섞일 수 있으므로 기존 비민감 실패 계약만 전달한다.
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE) from None
        self._pipeline = pipeline

    def _load_gpu_runtime(self) -> Any:
        """CPU와 GPU 배포판의 모듈 충돌을 차단하고 자동 장치 선택을 사용하지 않는다."""
        try:
            version("paddlepaddle")
        except PackageNotFoundError:
            pass
        else:
            raise RuntimeError("CPU Paddle distribution is not allowed")
        if version("paddlepaddle-gpu") != self.runtime_version or version("paddleocr") != self.engine_version:
            raise RuntimeError("Unsupported Paddle runtime version")

        # Codex 로컬 실행은 이 경로에 진입하지 않으므로 Paddle 설치나 GPU를 요구하지 않는다.
        runtime = import_module("paddle")
        if not runtime.is_compiled_with_cuda() or runtime.device.cuda.device_count() < 1:
            raise RuntimeError("Paddle CUDA GPU is unavailable")
        runtime.device.set_device(self.device)
        if runtime.device.get_device() != self.device:
            raise RuntimeError("Paddle GPU selection failed")
        return runtime

    def _warm_up(self, pipeline: Any, runtime: Any) -> None:
        """합성 문자로 검출·인식을 실행하고 지연된 GPU 오류까지 준비 단계에서 확인한다."""
        with Image.new("RGB", (640, 192), "white") as image:
            ImageDraw.Draw(image).text((32, 64), "MATE OCR WARMUP", fill="black", font_size=32)
            # 빈 이미지에서는 인식 모델을 건너뛸 수 있어 최소 한 개의 판독 결과를 요구한다.
            if not self._predict_tokens(pipeline, image):
                raise RuntimeError("Paddle warmup produced no text")
        runtime.device.synchronize(self.device)
        if runtime.device.get_device() != self.device:
            raise RuntimeError("Paddle GPU selection changed during warmup")

    def recognize(self, image: Image.Image) -> list[OcrToken]:
        """공식 rec_texts·rec_scores·rec_polys 배열을 길이와 좌표까지 검증해 변환한다."""
        if self._pipeline is None:
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE)
        try:
            return self._predict_tokens(self._pipeline, image)
        except OcrFailure:
            raise
        except Exception:
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE) from None

    def _predict_tokens(self, pipeline: Any, image: Image.Image) -> list[OcrToken]:
        results = pipeline.predict(self._convert_image(image))
        tokens: list[OcrToken] = []
        for result in results:
            texts = self._result_value(result, "rec_texts")
            scores = self._result_value(result, "rec_scores")
            polygons = self._result_value(result, "rec_polys")
            if not (len(texts) == len(scores) == len(polygons)):
                raise ValueError("Paddle OCR result arrays differ in length")
            tokens.extend(self._tokens(texts, scores, polygons))
        return tokens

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
