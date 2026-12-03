# Build from repository root:
#   docker build -f services/detector/Dockerfile -t straph-detector .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies layer
RUN pip install --no-cache-dir confluent-kafka jsonschema pydantic pydantic-settings

# Application source code
COPY contracts/ contracts/
COPY services/ services/

RUN useradd --system --no-create-home appuser && mkdir -p /data && chown -R appuser:appuser /data
USER appuser

CMD ["python", "-m", "services.detector.worker"]
