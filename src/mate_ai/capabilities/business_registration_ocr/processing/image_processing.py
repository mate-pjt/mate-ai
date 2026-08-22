from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.settings import OcrSettings


@dataclass(frozen=True)
class ImageQualityMeasurement:
    """원본이나 OCR text를 보존하지 않는 판독 품질 측정값이다."""

    sharpness_score: float


@dataclass(frozen=True)
class ProcessedDocumentImage:
    """방향·색상 정규화와 사전 품질 gate를 통과한 OCR 입력이다."""

    image: Image.Image
    quality: ImageQualityMeasurement


class ImageOrientationNormalizer:
    """카메라 EXIF 방향을 실제 pixel에 반영하고 OCR 색상 공간을 RGB로 고정한다."""

    def normalize(self, image: Image.Image) -> Image.Image:
        return ImageOps.exif_transpose(image).convert("RGB")


class DocumentSharpnessAnalyzer:
    """회전 정규화된 grayscale의 Laplacian 분산으로 명백한 흐림을 거부한다."""

    def __init__(self, settings: OcrSettings) -> None:
        self._analysis_max_dimension = settings.quality_analysis_max_dimension
        self._minimum_score = settings.minimum_sharpness_score

    def measure(self, image: Image.Image) -> ImageQualityMeasurement:
        analysis_image = image.convert("L")
        analysis_image.thumbnail(
            (self._analysis_max_dimension, self._analysis_max_dimension),
            Image.Resampling.LANCZOS,
        )
        pixels = np.asarray(analysis_image, dtype=np.float32)
        if pixels.shape[0] < 3 or pixels.shape[1] < 3:
            raise OcrFailure(FailureCategory.UNREADABLE)
        laplacian = (
            -4 * pixels[1:-1, 1:-1] + pixels[:-2, 1:-1] + pixels[2:, 1:-1] + pixels[1:-1, :-2] + pixels[1:-1, 2:]
        )
        score = float(np.var(laplacian))
        if not np.isfinite(score) or score < self._minimum_score:
            raise OcrFailure(FailureCategory.UNREADABLE)
        return ImageQualityMeasurement(sharpness_score=score)


class DocumentImagePreprocessor:
    """OCR 전에 방향 정규화와 흐림 품질 판정을 순서대로 조립한다."""

    def __init__(
        self,
        settings: OcrSettings,
        orientation_normalizer: ImageOrientationNormalizer | None = None,
        sharpness_analyzer: DocumentSharpnessAnalyzer | None = None,
    ) -> None:
        self._orientation_normalizer = orientation_normalizer or ImageOrientationNormalizer()
        self._sharpness_analyzer = sharpness_analyzer or DocumentSharpnessAnalyzer(settings)

    def process(self, image: Image.Image) -> ProcessedDocumentImage:
        normalized = self._orientation_normalizer.normalize(image)
        quality = self._sharpness_analyzer.measure(normalized)
        return ProcessedDocumentImage(image=normalized, quality=quality)
