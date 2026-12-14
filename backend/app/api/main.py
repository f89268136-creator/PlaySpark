from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api import auth, create, play
from app.api.common import ApiError, error_response, request_id
from app.core.config import Settings
from app.core.logging import log
from app.db.session import Database
from app.storage.oss import ObjectStorage, StorageUnavailable


def create_app(settings=None, database=None, storage=None):
    settings = settings or Settings()
    app = FastAPI(title="PlaySpark", version="1.0.0", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.database = database or Database(settings.database_url)
    app.state.storage = storage or ObjectStorage(settings)
    app.state.telemetry_limit = play.TelemetryLimit()

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = request_id()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if request.url.path.startswith(("/api/v1/auth", "/api/v1/create")):
            response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        log("api", "request", requestId=request.state.request_id, method=request.method,
            route=getattr(route, "path", None), result=response.status_code)
        return response

    @app.exception_handler(ApiError)
    async def known_error(request, error):
        return error_response(request, error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, _error):
        return error_response(request, 422, "VALIDATION_ERROR", "请检查提交的内容")

    @app.exception_handler(StorageUnavailable)
    @app.exception_handler(SQLAlchemyError)
    async def dependency_error(request, error):
        log("api", "dependency", requestId=request.state.request_id, result="failed", reason=type(error).__name__)
        return error_response(request, 503, "SERVICE_UNAVAILABLE", "服务暂时不可用，请稍后重试")

    app.include_router(auth.router)
    app.include_router(create.router)
    app.include_router(play.router)
    return app


app = create_app()
