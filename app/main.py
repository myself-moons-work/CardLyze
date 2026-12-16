"""CardLyze V2 FastAPI application entry point."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Response, status
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.routers.sql_preview import router as sql_preview_router
from app.routers.v2 import router as v2_router
from app.security import SecurityHeadersMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logging.getLogger("app").setLevel(logging.INFO)

logger = logging.getLogger(__name__)


def check_host_binding() -> None:
    """Verify application is running on loopback interface unless explicitly allowed."""
    host = settings.HOST.strip().lower()
    is_loopback = host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")
    if not is_loopback:
        if not settings.ALLOW_NON_LOOPBACK:
            raise RuntimeError(
                f"Refusing to start on non-loopback host '{settings.HOST}'. "
                "CardLyze binds to 127.0.0.1 by default. Set ALLOW_NON_LOOPBACK=1 to override."
            )
        logger.warning(
            "WARNING: CardLyze is running on non-loopback host '%s'. "
            "Ensure it sits behind an authenticated HTTPS reverse proxy.",
            settings.HOST,
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup host-binding check."""
    check_host_binding()
    yield


app = FastAPI(
    title="CardLyze V2",
    description="Enriched PostgreSQL TMS-ATM Surveillance & Verification Platform",
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)


@app.get("/api/health")
async def health_check():
    """Service health check endpoint."""
    return {"status": "ok"}


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(v2_router)
app.include_router(sql_preview_router)

static_dir = Path(__file__).resolve().parent / "static"
if static_dir.exists():
    app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
