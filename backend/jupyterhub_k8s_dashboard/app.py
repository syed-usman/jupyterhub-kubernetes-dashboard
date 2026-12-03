"""The FastAPI application: a JSON API plus the built frontend, all under one base URL."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, otel
from .auth import HubAuth
from .collector import Collector
from .config import Settings, get_settings

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    collector = Collector(settings)
    auth = HubAuth(settings)
    base = settings.base_url

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await collector.start()
        otel.setup_metrics(collector)
        log.info("Serving on %s (auth=%s, demo=%s)", base, settings.auth, settings.demo)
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
    async def me(request: Request) -> dict:
        user = auth.current_user(request) or {}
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
        ready = collector.snapshot is not None
        return JSONResponse({"ok": ready}, status_code=200 if ready else 503)

    @app.get(f"{base}oauth_callback", include_in_schema=False)
    async def oauth_callback(request: Request) -> Response:
        return await auth.callback(request)

    if (STATIC_DIR / "assets").is_dir():
        app.mount(f"{base}assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get(base, include_in_schema=False)
    async def index(request: Request) -> Response:
        if auth.current_user(request) is None:
            return auth.login_redirect(str(request.url.path))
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
