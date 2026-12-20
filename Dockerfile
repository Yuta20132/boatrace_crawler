FROM python:3.14-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN python -m pip install --no-cache-dir uv==0.13.13
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY src/ ./src/
RUN uv sync --locked --no-dev --no-editable --no-cache

FROM base AS db-tools
COPY init_db.py ./

FROM base AS crawler
RUN apt-get update && apt-get install -y --no-install-recommends libarchive-tools default-mysql-client && rm -rf /var/lib/apt/lists/*
COPY crawler.py ./
CMD ["python", "crawler.py"]
