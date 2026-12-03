"""
Phase 0 Smoke Tests for TrackPhish Enhanced.
Verifies all modules in ml_pipeline and backend import cleanly and /health returns 200.
"""
import importlib
import pathlib
from fastapi.testclient import TestClient


def test_all_modules_import():
    """Verify every Python module in ml_pipeline and backend imports without errors."""
    root = pathlib.Path(__file__).resolve().parent.parent
    modules = []
    for pkg in ("ml_pipeline", "backend"):
        for py_file in sorted((root / pkg).rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            rel = py_file.relative_to(root).with_suffix("")
            mod_name = ".".join(rel.parts)
            if mod_name.endswith(".__init__"):
                mod_name = mod_name[: -len(".__init__")]
            modules.append(mod_name)

    assert len(modules) > 0
    for mod in modules:
        imported = importlib.import_module(mod)
        assert imported is not None


def test_health_endpoint():
    """Verify FastAPI /health endpoint returns HTTP 200 and expected payload."""
    from backend.main import app

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert "database" in body
