"""FastAPI application entrypoint."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from autofix_os.api.auth_routes import router as auth_router
from autofix_os.api.routes import router
from autofix_os.api.workspace_routes import router as workspace_router
from autofix_os.dashboard.routes import dashboard_router

app = FastAPI(title="CodeMend", version="0.1.0")
app.include_router(dashboard_router)
app.include_router(router)
app.include_router(workspace_router)
app.include_router(auth_router)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "autofix-os"}