"""Application entry point: wires settings, logging, middleware, routes and Inngest."""

import inngest.fast_api
from fastapi import FastAPI

from policylens.api.v1 import build_router
from policylens.core.errors import install_error_handlers
from policylens.core.logging import configure_logging
from policylens.core.middleware import RequestIdMiddleware
from policylens.core.settings import get_settings
from policylens.workflows import FUNCTIONS, inngest_client

settings = get_settings()
configure_logging(settings.log_level)

app = FastAPI(title="PolicyLens")
app.add_middleware(RequestIdMiddleware)
install_error_handlers(app)
_router = build_router(inngest_client)
app.include_router(_router, prefix="/api/v1")
app.include_router(_router, prefix="/api", include_in_schema=False)  # legacy alias until the frontend moves

inngest.fast_api.serve(app, inngest_client, FUNCTIONS)
