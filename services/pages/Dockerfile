# Build context: repo root (see docker-compose.yml). services/pages/ is the `pages` package itself.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
COPY sdk /opt/mycelium-sdk
COPY services/pages/requirements.txt /tmp/requirements.txt
# the headless shell only: no window, a third of the full browser
# libatomic1: Playwright's own installer (a node binary) does not start on arm64 without it
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && pip install --no-cache-dir /opt/mycelium-sdk -r /tmp/requirements.txt \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 pages
WORKDIR /srv
COPY services/pages ./pages
USER pages
CMD ["python", "-m", "pages"]
