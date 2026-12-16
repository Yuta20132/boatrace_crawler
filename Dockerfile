FROM python:3.14-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

FROM base AS db-tools
COPY pyproject.toml crawler.py init_db.py ./
RUN python -m pip install --no-cache-dir .

FROM base AS crawler
COPY crawler.py .
CMD ["python", "crawler.py"]
