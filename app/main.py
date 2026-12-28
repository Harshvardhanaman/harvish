import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import setup_logging
from app.core.middleware import register_production_middleware
from app.web.routes import mount_web_ui


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    setup_logging(debug=settings.app_debug)

    app = FastAPI(
        title=settings.app_name,
        debug=settings.app_debug,
        # Hide interactive Swagger docs in production to reduce attack surface.
        docs_url="/docs" if settings.enable_api_docs else None,
        redoc_url="/redoc" if settings.enable_api_docs else None,
        openapi_url="/openapi.json" if settings.enable_api_docs else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    register_error_handlers(app)
    app.include_router(api_router)
    mount_web_ui(app)
    register_production_middleware(app)

    logger = logging.getLogger("harvish")
    logger.info("%s API ready (%s)", settings.app_name, settings.app_env)
    return app


app = create_app()
