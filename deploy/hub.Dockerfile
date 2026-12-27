# The hub: FastAPI API + the built web app, one container. Build context is the repository root:
#   docker build -f deploy/hub.Dockerfile -t donor-hub .
FROM node:22-alpine AS web
WORKDIR /web
COPY hub-web/package.json hub-web/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
COPY hub-web/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 XDG_CACHE_HOME=/tmp/cache
WORKDIR /srv
# What lays out the brief as a PDF, and letters its own font lacks
RUN apt-get update && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core fonts-lohit-deva && fc-cache -f && rm -rf /var/lib/apt/lists/*
COPY process-sdk/ /srv/process-sdk/
COPY engine/ /srv/engine/
COPY processes/ /srv/processes/
COPY feeds/ /srv/feeds/
COPY hub-api/ /srv/hub-api/
# The research process is a separate package: to swap it, copy and install another one here and set
# HUB_PROCESSES / HUB_PROCESS (see docs/research-process.md). hub-api is editable so migrations/ stay beside hub/.
RUN pip install /srv/process-sdk /srv/engine /srv/processes/hni-networth /srv/feeds && pip install -e /srv/hub-api
COPY --from=web /web/dist /srv/web
ENV HUB_STATIC_DIR=/srv/web
WORKDIR /srv/hub-api
EXPOSE 8000
USER nobody
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["uvicorn", "hub.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
