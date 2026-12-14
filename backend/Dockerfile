FROM ghcr.io/astral-sh/uv:0.11.20 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv/playspark
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev && .venv/bin/python -m playwright install --with-deps chromium
COPY app app
COPY scripts scripts
COPY fixtures fixtures
COPY alembic.ini .
COPY migrations migrations
RUN useradd --create-home runner && cp -a /root/.cache/ms-playwright /opt/browser && chmod -R a+rX /opt/browser
ENV PATH="/srv/playspark/.venv/bin:$PATH" PLAYWRIGHT_BROWSERS_PATH=/opt/browser PYTHONUNBUFFERED=1
USER runner
