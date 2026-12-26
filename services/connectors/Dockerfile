# Build context: repo root (see docker-compose.yml). services/connectors/ is the `connectors` package itself.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY sdk /opt/mycelium-sdk
COPY services/connectors/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir /opt/mycelium-sdk -r /tmp/requirements.txt
WORKDIR /srv
COPY services/connectors ./connectors
CMD ["python", "-m", "connectors"]
