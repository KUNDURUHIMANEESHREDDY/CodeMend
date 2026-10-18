"""Unit tests for the AutoFix OS web dashboard."""

from __future__ import annotations

from fastapi.testclient import TestClient

from autofix_os.dashboard.template import get_dashboard_html
from autofix_os.main import app


def test_get_dashboard_html_contains_critical_components():
    html = get_dashboard_html()
    assert "<!DOCTYPE html>" in html
    assert "AutoFix" in html
    assert "Register Local Repository" in html
    assert "Codebase Findings" in html
    assert "Finding Traceability" in html
    assert "Raw Scanner Evidence" in html
    assert "Repository Audit Trail" in html
    assert "Start Scan" in html


def test_dashboard_routes_serve_html():
    client = TestClient(app)

    # Test /dashboard endpoint
    r_dash = client.get("/dashboard")
    assert r_dash.status_code == 200
    assert "text/html" in r_dash.headers["content-type"]
    assert "AutoFix" in r_dash.text
    assert "finding-detail-panel" in r_dash.text

    # Test / index route
    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "text/html" in r_root.headers["content-type"]
    assert "AutoFix" in r_root.text
