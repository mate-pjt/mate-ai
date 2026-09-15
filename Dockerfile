FROM python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PADDLE_PDX_CACHE_HOME=/models \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

RUN apt-get update \
    && apt-get install --no-install-recommends -y libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 mateocr \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent mateocr \
    && mkdir -p /app /models \
    && chown -R 10001:10001 /app /models

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir '.[paddle]'

# 두 Paddle 배포판은 같은 모듈을 제공하므로 서로 다른 stage에만 설치한다.
FROM base AS model-builder
RUN python -m pip install --no-cache-dir paddlepaddle==3.3.1 \
    && python -m pip check
COPY scripts/download_paddle_models.py ./scripts/download_paddle_models.py
RUN python scripts/download_paddle_models.py

FROM base AS runtime
ENV MATE_OCR_PROVIDER=paddle \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility
RUN python -m pip install --no-cache-dir paddlepaddle-gpu==3.3.1 \
        --index-url https://www.paddlepaddle.org.cn/packages/stable/cu126/ \
    && python -m pip check
# GPU import/초기화는 하지 않고 설치 메타데이터만 검사하므로 빌드에는 GPU가 필요 없다.
RUN python - <<'PY'
from importlib.metadata import PackageNotFoundError, version

try:
    version("paddlepaddle")
except PackageNotFoundError:
    pass
else:
    raise RuntimeError("CPU Paddle distribution must not be installed in the GPU image")
if version("paddlepaddle-gpu") != "3.3.1":
    raise RuntimeError("Unexpected GPU Paddle version")
PY

# CPU 실행 캐시와 Python 패키지를 제외하고 모델 산출물만 전달한다.
COPY --from=model-builder --chown=10001:10001 /models/official_models/ /models/official_models/

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=180s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/internal/health/ready', timeout=2)"]

CMD ["uvicorn", "mate_ai.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
