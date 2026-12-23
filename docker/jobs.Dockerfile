# DataHub AI batch jobs: the Python CLI (migrations, sync, imports, publishing, recommendations, RAG index).
#   docker compose run --rm jobs db migrate          (any `python -m datahub_ai ...` arguments)
#   docker compose --profile app up                  (the one-off `init` service runs docker/init.sh first)

FROM python:3.14.4-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY datahub_ai/ datahub_ai/
COPY scripts/ scripts/
COPY db/ db/
COPY sample_data/ sample_data/
COPY docker/init.sh docker/init.sh
RUN useradd --uid 1000 --create-home datahub && mkdir -p local_data models && chown datahub local_data models
USER datahub
ENTRYPOINT ["python", "-m", "datahub_ai"]
CMD ["--help"]
