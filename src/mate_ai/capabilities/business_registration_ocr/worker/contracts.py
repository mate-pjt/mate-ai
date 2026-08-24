from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from mate_ai.capabilities.business_registration_ocr.ports import OcrEngine

READY: Final = "ready"
LOAD_FAILED: Final = "load_failed"
EXECUTE: Final = "execute"
PROCESSED: Final = "processed"
FAILED: Final = "failed"
SHUTDOWN: Final = "shutdown"

EngineFactory = Callable[[], OcrEngine]


@dataclass(frozen=True)
class EngineInstanceFactory:
    """테스트에서 주입한 가벼운 engine을 spawn worker 안에서 돌려준다."""

    engine: OcrEngine

    def __call__(self) -> OcrEngine:
        return self.engine
