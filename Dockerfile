FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY bridge_art ./bridge_art
COPY algorithms ./algorithms
RUN pip install --no-cache-dir '.[web]' \
    && useradd --create-home --uid 10001 bridge-art

COPY app.json ./
USER bridge-art
EXPOSE 8000
CMD ["uvicorn", "bridge_art.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
