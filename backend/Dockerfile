FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VERSION=1.8.4 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl redis-tools \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "poetry==${POETRY_VERSION}"

WORKDIR /app/backend

# Install deps first (better layer caching)
COPY pyproject.toml ./
RUN poetry install --no-root --no-interaction

# Source copied at runtime via volume mount in dev; baked into image for prod.
COPY . .

WORKDIR /app
EXPOSE 8000
CMD ["poetry", "-C", "/app/backend", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
