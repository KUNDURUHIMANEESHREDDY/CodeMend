"""Dashboard package."""

from autofix_os.dashboard.routes import dashboard_router
from autofix_os.dashboard.template import get_dashboard_html

__all__ = ["dashboard_router", "get_dashboard_html"]
