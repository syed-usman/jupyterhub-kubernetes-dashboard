"""The FastAPI application: a JSON API plus the built frontend, all under one base URL."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, otel, prom
from .auth import HubAuth
from .collector import Collector
from .config import Settings, get_settings

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    collector = Collector(settings)

    async def lookup(name: str) -> dict | None:
        return await collector.hub.user(name) if collector.hub else None

    auth = HubAuth(settings, lookup=None if settings.demo else lookup)
    base = settings.base_url

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await collector.start()
        otel.setup_metrics(collector)
        log.info("Serving on %s (auth=%s, demo=%s)", base, settings.auth, settings.demo)
        if settings.auth == "none" and not settings.demo:
            log.warning(
                "DASHBOARD_AUTH=none: there is NO login. Anyone who can reach this service, "
                "including through the JupyterHub proxy, sees every user's data."
            )
        yield
        await collector.stop()

    app = FastAPI(
        title="JupyterHub Kubernetes Dashboard",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # The snapshot compresses ~20x; it is fetched every poll interval by every open tab.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.state.collector = collector
    app.state.settings = settings
    otel.setup_tracing(app, settings.namespace)

    api = APIRouter(prefix=f"{base}api", dependencies=[Depends(auth.require_user)])

    @api.get("/snapshot")
    async def snapshot() -> Response:
        if collector.snapshot is None:
            raise HTTPException(503, "Collecting the first snapshot")
        return Response(collector.snapshot.model_dump_json(), media_type="application/json")

    @api.get("/history")
    async def history() -> Response:
        body = "[" + ",".join(p.model_dump_json() for p in collector.history) + "]"
        return Response(body, media_type="application/json")

    @api.get("/me")
    async def me(user: dict = Depends(auth.require_user)) -> dict:  # noqa: B008
        return {
            **user,
            "hub_url": settings.hub_public_prefix,
            "poll_interval": settings.poll_interval,
            "version": __version__,
        }

    app.include_router(api)

    @app.get("/healthz", include_in_schema=False)
    @app.get(f"{base}healthz", include_in_schema=False)
    async def healthz() -> JSONResponse:
        # Fails before the first snapshot and when polling has stalled, so the kubelet
        # restarts a stuck pod instead of it serving old data as if it were live.
        if collector.snapshot is None:
            return JSONResponse({"ok": False, "reason": "no snapshot yet"}, status_code=503)
        if not settings.demo and collector.is_stale():
            return JSONResponse({"ok": False, "reason": "data is stale"}, status_code=503)
        return JSONResponse({"ok": True})

    if settings.metrics_enabled:
        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

        registry = prom.registry(lambda: collector.snapshot)

        # At the root, outside the service prefix: the hub's proxy never routes here, so
        # only in-cluster scrapers (allowed by the NetworkPolicy) can reach it.
        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    @app.get(f"{base}oauth_callback", include_in_schema=False)
    async def oauth_callback(request: Request) -> Response:
        return await auth.callback(request)

    if (STATIC_DIR / "assets").is_dir():
        app.mount(f"{base}assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get(base, include_in_schema=False)
    async def index(request: Request) -> Response:
        if await auth.authenticate(request) is None:
            return auth.login_redirect(request, str(request.url.path))
        index_html = STATIC_DIR / "index.html"
        if not index_html.exists():
            return JSONResponse(
                {"error": "Frontend not built. Run `npm run build` in frontend/."}, 500
            )
        return FileResponse(index_html, headers={"Cache-Control": "no-cache"})

    if base != "/":

        @app.get(base.rstrip("/"), include_in_schema=False)
        async def no_slash() -> Response:
            return Response(status_code=302, headers={"Location": base})

    return app
