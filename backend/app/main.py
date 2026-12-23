from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.database import Database
from app.errors import register_error_handlers
from app.interfaces import Integrations
from app.request_limits import UploadSizeLimit
from app.services.csv_service import CSV_MAX_BYTES
from app.routers import admin, auth, calls, stats, webhooks
from app.scheduler_runtime import SchedulerRuntime
from app.schemas import Health


def create_app(settings: Settings | None = None, integrations: Integrations | None = None) -> FastAPI:
    settings = settings or Settings()
    integrations = integrations or Integrations()
    database = Database(settings.database_url.get_secret_value())
    scheduler = SchedulerRuntime(settings.scheduler_enabled, settings.scheduler_lock_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            scheduler.start(integrations.scheduler, database)
            yield
        finally:
            try:
                await scheduler.stop()
            finally:
                await database.close()

    app = FastAPI(title="Voice Agent Call Queue", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.integrations = integrations
    app.state.scheduler = scheduler
    register_error_handlers(app)
    app.add_middleware(UploadSizeLimit, max_bytes=CSV_MAX_BYTES + 64 * 1024)
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )

    api = APIRouter(prefix="/api")
    for router in (auth.router, calls.router, stats.router, admin.router, webhooks.router):
        api.include_router(router)

    @api.get("/health", response_model=Health, tags=["operations"])
    def health(request: Request, response: Response):
        try:
            with request.app.state.database.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            reachable = True
        except SQLAlchemyError:
            reachable = False
        healthy = reachable and (not scheduler.enabled or scheduler.running)
        if not healthy:
            response.status_code = 503
        return Health(
            status="ok" if healthy else "degraded", database="reachable" if reachable else "unreachable",
            scheduler_enabled=scheduler.enabled, scheduler_running=scheduler.running,
            scheduler_last_tick_at=scheduler.last_tick_at, scheduler_heartbeat_age_seconds=scheduler.heartbeat_age,
        )

    app.include_router(api)
    return app

