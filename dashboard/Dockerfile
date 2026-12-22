# Build context: the project root (grid/). See dashboard/docker-compose.yml.
FROM node:22-alpine AS web
WORKDIR /web
COPY dashboard/frontend/package.json dashboard/frontend/package-lock.json ./
RUN npm ci
COPY dashboard/frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OGFS_PROJECT_ROOT=/app OGFS_VAR_DIR=/var/ogfs
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt /tmp/project-requirements.txt
COPY dashboard/backend/requirements.txt /tmp/api-requirements.txt
RUN pip install --no-cache-dir -r /tmp/api-requirements.txt \
 && (pip install --no-cache-dir -r /tmp/project-requirements.txt || echo "some pipeline extras skipped")
# pipeline code (main.py, common/, load/ ...) and the dashboard; data is a volume
COPY . /app
COPY --from=web /web/dist /app/dashboard/frontend/dist
RUN useradd -m ogfs && mkdir -p /var/ogfs && chown -R ogfs /var/ogfs
USER ogfs
WORKDIR /app/dashboard/backend
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
