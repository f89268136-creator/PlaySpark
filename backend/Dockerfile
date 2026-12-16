ARG DOCKER_OFFICIAL_IMAGE_PREFIX=public.ecr.aws/docker/library
FROM ghcr.io/astral-sh/uv:0.11.20 AS uv
FROM ${DOCKER_OFFICIAL_IMAGE_PREFIX}/python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv/playspark
COPY pyproject.toml uv.lock ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN uv sync --locked --no-dev && .venv/bin/python -m playwright install --with-deps chromium
COPY app app
COPY scripts scripts
COPY fixtures fixtures
COPY alembic.ini .
COPY migrations migrations
RUN useradd --create-home runner && cp -a /root/.cache/ms-playwright /opt/browser && chmod -R a+rX /opt/browser
ENV PATH="/srv/playspark/.venv/bin:$PATH" PLAYWRIGHT_BROWSERS_PATH=/opt/browser PYTHONUNBUFFERED=1
USER runner
