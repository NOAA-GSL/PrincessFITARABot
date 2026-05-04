"""Tests for DELETE /api/packages/{package_id}."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write_package(output_dir: Path, package_id: str, intake_id: str = "PR-100") -> Path:
    """Helper to create a minimal package directory with package.json."""
    pkg_dir = output_dir / "packages" / package_id
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": package_id,
        "intake_id": intake_id,
        "requisition_number": intake_id,
        "procurement_name": "Test procurement",
        "status": "completed",
        "documents": [],
        "created_at": "2026-04-02T00:00:00",
    }))
    return pkg_dir


def test_delete_package_happy_path(client: TestClient, temp_output_dir: Path) -> None:
    """DELETE returns 200 and removes the package directory."""
    pkg_dir = _write_package(temp_output_dir, "pkg-PR-100")

    response = client.delete("/api/packages/pkg-PR-100")

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Package pkg-PR-100 and its source intake/quote deleted"
    assert not pkg_dir.exists()


def test_delete_package_not_found(client: TestClient, temp_output_dir: Path) -> None:
    """DELETE on a non-existent package id returns 404."""
    response = client.delete("/api/packages/pkg-does-not-exist")

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()
