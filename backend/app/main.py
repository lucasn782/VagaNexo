import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import OperationalError as PsycopgOperationalError
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError, TimeoutError

from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.profiles import router as profiles_router
from app.api.routes.resume_documents import router as resume_documents_router
from app.auth.exceptions import AuthError
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.profile.exceptions import ProfileEngineError
from app.resume_import.exceptions import ResumeImportError

logger = logging.getLogger(__name__)


def _is_transient_database_unavailable(exc: SQLAlchemyError) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    if not isinstance(exc, OperationalError):
        return False

    original = exc.orig
    sqlstate = getattr(original, "sqlstate", None)
    if sqlstate is None:
        return isinstance(original, PsycopgOperationalError)
    return sqlstate.startswith("08") or sqlstate in {
        "55P03",  # lock_not_available after lock_timeout
        "57014",  # query_canceled after statement_timeout
        "57P01",  # admin_shutdown
        "57P02",  # crash_shutdown
        "57P03",  # cannot_connect_now
    }


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging()
    logger.info("Starting %s", settings.app_name)
    yield
    logger.info("Stopping %s", settings.app_name)


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-MFA-Request", "Accept"],
    )
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(profiles_router)
    application.include_router(resume_documents_router)

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # FastAPI's default validation handler includes invalid input values in
        # its error list. Authentication payloads commonly contain passwords,
        # tokens, and second factors, so redact every auth route consistently.
        if request.url.path.startswith("/api/v1/auth/"):
            return JSONResponse(
                status_code=422,
                content={"detail": "invalid authentication request"},
                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
            )
        return await request_validation_exception_handler(request, exc)

    @application.exception_handler(AuthError)
    async def handle_auth_error(
        _request: Request,
        exc: AuthError,
    ) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @application.exception_handler(ProfileEngineError)
    async def handle_profile_error(
        _request: Request,
        exc: ProfileEngineError,
    ) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @application.exception_handler(ResumeImportError)
    async def handle_resume_import_error(
        _request: Request,
        exc: ResumeImportError,
    ) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @application.exception_handler(IntegrityError)
    async def handle_integrity_error(
        _request: Request,
        _exc: IntegrityError,
    ) -> JSONResponse:
        logger.warning("Integrity error while handling a request")
        return JSONResponse(
            status_code=409,
            content={"detail": "request conflicts with existing data"},
        )

    @application.exception_handler(SQLAlchemyError)
    async def handle_database_error(
        _request: Request,
        exc: SQLAlchemyError,
    ) -> JSONResponse:
        if _is_transient_database_unavailable(exc):
            logger.warning("Database temporarily unavailable (%s)", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={"detail": "service temporarily unavailable"},
                headers={"Retry-After": "1", "Cache-Control": "no-store"},
            )
        logger.error("Database error while handling a request (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"detail": "database operation failed"},
        )

    return application


app = create_app()
