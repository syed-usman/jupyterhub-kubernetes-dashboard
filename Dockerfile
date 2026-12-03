# Base images are pinned by digest; Dependabot keeps them current.
ARG NODE_IMAGE=node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a
ARG PYTHON_IMAGE=python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

# --- build the frontend ---------------------------------------------------------
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# vite writes into ../backend/jupyterhub_k8s_dashboard/static
RUN mkdir -p ../backend/jupyterhub_k8s_dashboard && npm run build

# --- install the backend into a virtualenv ---------------------------------------
FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /src
# Dependencies first, in their own layer, so source changes don't reinstall them.
COPY backend/pyproject.toml ./
RUN mkdir jupyterhub_k8s_dashboard && touch jupyterhub_k8s_dashboard/__init__.py \
    && pip install ".[otel]" && pip uninstall -y jupyterhub-k8s-dashboard
COPY backend/jupyterhub_k8s_dashboard ./jupyterhub_k8s_dashboard
COPY --from=ui /src/backend/jupyterhub_k8s_dashboard/static ./jupyterhub_k8s_dashboard/static
RUN pip install --no-deps . \
    && pip uninstall -y pip setuptools wheel 2>/dev/null; true

# --- runtime ----------------------------------------------------------------------
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH
COPY --from=build /opt/venv /opt/venv
USER 65534:65534
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/healthz', timeout=4)"]
CMD ["jupyterhub-k8s-dashboard"]

LABEL org.opencontainers.image.title="JupyterHub Kubernetes Dashboard" \
      org.opencontainers.image.description="Read-only operations dashboard for Zero to JupyterHub" \
      org.opencontainers.image.source="https://github.com/syed-usman/jupyterhub-kubernetes-dashboard" \
      org.opencontainers.image.licenses="BSD-3-Clause"
