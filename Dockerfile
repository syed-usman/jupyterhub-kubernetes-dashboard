# --- build the frontend ---------------------------------------------------------
FROM --platform=$BUILDPLATFORM node:22-alpine AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# vite writes into ../backend/jupyterhub_k8s_dashboard/static
RUN mkdir -p ../backend/jupyterhub_k8s_dashboard && npm run build

# --- runtime ----------------------------------------------------------------------
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/ ./
COPY --from=ui /src/backend/jupyterhub_k8s_dashboard/static ./jupyterhub_k8s_dashboard/static
RUN pip install ".[otel]" && rm -rf build
USER 65534:65534
EXPOSE 8000
CMD ["jupyterhub-k8s-dashboard"]

LABEL org.opencontainers.image.title="JupyterHub Kubernetes Dashboard" \
      org.opencontainers.image.description="Read-only operations dashboard for Zero to JupyterHub" \
      org.opencontainers.image.source="https://github.com/syed-usman/jupyterhub-kubernetes-dashboard" \
      org.opencontainers.image.licenses="BSD-3-Clause"
