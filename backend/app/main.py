import logging
import re

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.errors import DomainError, domain_error_handler
from app.routers import ai, alerts, calendar, devices, insights, me, notifications, platform, push, reservations, spaces, staff, telemetry
from app.routers import settings as settings_routes
from app.routers import installation



class MaskToken(logging.Filter):
    """uvicorn's access log records the query string: hide the calendar feed token."""

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"token=[^&\s]*", "token=***", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(MaskToken())
# httpx logs each request URL at INFO; a calendar URL is a secret read key.
logging.getLogger("httpx").setLevel(logging.WARNING)
settings = get_settings()
if settings.dev_fake_user and settings.oidc_issuer:
    logging.getLogger(__name__).warning("DEV_FAKE_USER is ignored: OIDC_ISSUER is set")
# Under /api/: the front's nginx only forwards /api/* to the backend.
app = FastAPI(title="OptiSpace API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.add_exception_handler(DomainError, domain_error_handler)
for module in (
    me, calendar, settings_routes, spaces, reservations, alerts, notifications, push, devices, insights, telemetry, staff, ai, installation, platform,
):
    app.include_router(module.router, prefix="/api/v1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3001"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Probed by the deployment; kept out of the public API docs.
@app.get("/health", include_in_schema=False)
async def health_check():
    return {"status": "healthy"}

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
