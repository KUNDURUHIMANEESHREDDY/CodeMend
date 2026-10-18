"""FastAPI application entrypoint."""

from __future__ import annotations

from fastapi import FastAPI

from autofix_os.api.routes import router
from autofix_os.dashboard.routes import dashboard_router

app = FastAPI(title="AutoFix OS", version="0.1.0")
app.include_router(dashboard_router)
app.include_router(router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "autofix-os"}