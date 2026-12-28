# syntax=docker/dockerfile:1
# Three images from one recipe: "node" keeps bytes, "vault" runs everything else, and "site" is a demonstration
# for the internet with all of it in one container. It comes last, because hosting services build the last one.
# Base images are fixed by digest, as this project advises others to do. Renew them with
#   docker buildx imagetools inspect python:3.11-slim --format '{{json .Manifest.Digest}}'

# What it makes is the same on every kind of processor, so it runs on the one that is here.
FROM --platform=$BUILDPLATFORM node:24-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS console
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

# 3.11, because the sample program that the demo rebuilds asks for it.
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS python

FROM python AS packages
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --disable-pip-version-check uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/afterlife UV_PYTHON_DOWNLOADS=never
WORKDIR /build
# The packages change less often than the code, so they get a layer of their own.
COPY server/pyproject.toml server/uv.lock server/README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project --extra postgres
COPY server/src src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-editable --extra postgres

FROM python AS base
# Security updates that are newer than the base image. Nothing here installs packages any more.
RUN apt-get update && apt-get upgrade --yes && rm -rf /var/lib/apt/lists/* && python -m pip uninstall --yes wheel setuptools pip
RUN useradd --system --uid 10001 --home-dir /data afterlife && install -d -o afterlife -g afterlife -m 0700 /data /keys
COPY --from=packages /opt/afterlife /opt/afterlife
ENV PATH=/opt/afterlife/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001
VOLUME /data

FROM base AS node
ENV AFTERLIFE_NODE_DATA=/data
EXPOSE 8500
HEALTHCHECK --interval=10s --timeout=4s --start-period=20s --start-interval=1s \
  CMD ["python", "-c", "import os, urllib.request as r; r.urlopen(r.Request('http://127.0.0.1:8500/health', headers={'authorization': 'Bearer ' + os.environ['AFTERLIFE_NODE_SECRET']}), timeout=3)"]
CMD ["uvicorn", "--factory", "afterlife.node.app:from_environment", "--host", "0.0.0.0", "--port", "8500", "--log-level", "warning"]

FROM base AS vault
COPY --from=console /web/dist /app/web
COPY samples /app/samples
COPY docs/measurements.json /app/measurements.json
ENV AFTERLIFE_DATA=/data AFTERLIFE_WEB_ROOT=/app/web AFTERLIFE_SAMPLES=/app/samples AFTERLIFE_MEASUREMENTS=/app/measurements.json
EXPOSE 8400
HEALTHCHECK --interval=10s --timeout=4s --start-period=40s --start-interval=1s \
  CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8400/healthz', timeout=3)"]
CMD ["afterlife", "serve", "--host", "0.0.0.0"]

# Visitors can look and change nothing. The archive is made here, once, so that every copy of this image shows the
# same one and starts quickly. That puts its signing key in the image: it protects made-up content and nothing else.
FROM vault AS filled
# Unusual ports, because some services build on a network where the usual ones are taken.
RUN ["afterlife", "demo", "--public", "--prepare", "--no-open", "--data", "/tmp/site", "--port", "28400"]

FROM vault AS site
COPY --from=filled --chown=10001:10001 /tmp/site /app/site
# Some services let a container write to /tmp only. With a signing key of its own this is a real site with accounts,
# which keeps everything in a database. Without one it is the demonstration.
CMD ["sh", "-c", "if [ -n \"$AFTERLIFE_SITE_KEY\" ]; then exec afterlife site --port ${PORT:-8400}; fi; rm -rf /tmp/site && cp -r /app/site /tmp/site && exec afterlife demo --public --no-open --data /tmp/site --port ${PORT:-8400}"]
HEALTHCHECK --interval=10s --timeout=4s --start-period=60s --start-interval=1s \
  CMD ["python", "-c", "import os, urllib.request as r; r.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8400') + '/healthz', timeout=3)"]
