from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from driftgate.api.app import attach_static_spa
from driftgate.config import normalize_pg_async_url


def test_normalize_pg_async_url() -> None:
    assert (
        normalize_pg_async_url(
            "postgres://user:pass@host:5432/db?sslmode=require&channel_binding=require"
        )
        == "postgresql+asyncpg://user:pass@host:5432/db?ssl=require"
    )
    assert (
        normalize_pg_async_url("postgresql://user:pass@host:5432/db")
        == "postgresql+asyncpg://user:pass@host:5432/db"
    )
    assert (
        normalize_pg_async_url("sqlite+aiosqlite:///./test.db")
        == "sqlite+aiosqlite:///./test.db"
    )


def test_spa_static_serving_helper(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>DriftGate SPA</body></html>", encoding="utf-8")
    (assets / "main.js").write_text("console.log('ok');", encoding="utf-8")

    local_app = FastAPI()
    attach_static_spa(local_app, str(dist))

    client = TestClient(local_app)
    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "DriftGate SPA" in r_root.text

    r_asset = client.get("/assets/main.js")
    assert r_asset.status_code == 200
    assert "ok" in r_asset.text

    r_api = client.get("/api/nonexistent-route")
    assert r_api.status_code == 404
