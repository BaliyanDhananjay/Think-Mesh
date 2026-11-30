FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 thinkmesh \
    && useradd --uid 10001 --gid thinkmesh --create-home thinkmesh \
    && mkdir -p /app/storage \
    && chown thinkmesh:thinkmesh /app/storage

COPY --chown=thinkmesh:thinkmesh app ./app
COPY --chown=thinkmesh:thinkmesh migrations ./migrations
COPY --chown=thinkmesh:thinkmesh alembic.ini ./
USER thinkmesh
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM runtime AS test
ENV RUFF_CACHE_DIR=/tmp/ruff-cache
USER root
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY --chown=thinkmesh:thinkmesh pyproject.toml ./
COPY --chown=thinkmesh:thinkmesh tests ./tests
COPY --chown=thinkmesh:thinkmesh scripts ./scripts
USER thinkmesh
CMD ["sh", "-c", "alembic upgrade head && python -m app.graph.cli init && exec python -m pytest tests -q -p no:cacheprovider"]

FROM runtime AS production