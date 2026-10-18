"""Dashboard routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from autofix_os.dashboard.template import get_dashboard_html

dashboard_router = APIRouter(tags=["dashboard"])


@dashboard_router.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    """Serve the minimal AutoFix OS web dashboard."""
    return HTMLResponse(content=get_dashboard_html(), status_code=200)


@dashboard_router.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Root endpoint serves dashboard."""
    return HTMLResponse(content=get_dashboard_html(), status_code=200)
