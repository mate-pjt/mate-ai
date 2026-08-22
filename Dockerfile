FROM python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d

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
RUN python -m pip install --no-cache-dir '.[paddle]' \
    && python -c "from paddleocr import PaddleOCR; PaddleOCR(lang='korean', ocr_version='PP-OCRv5', use_doc_orientation_classify=True, use_doc_unwarping=False, use_textline_orientation=True)" \
    && chown -R 10001:10001 /models

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=180s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/internal/health/ready', timeout=2)"]

CMD ["uvicorn", "mate_ocr.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
