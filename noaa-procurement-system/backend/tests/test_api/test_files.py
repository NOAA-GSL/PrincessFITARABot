"""Tests for the GET /api/files/{path} download route."""
from pathlib import Path

from fastapi.testclient import TestClient


def test_download_file_returns_200_for_existing_file(client: TestClient, temp_output_dir: Path) -> None:
    pkg_dir = temp_output_dir / "packages" / "pkg-PR-1"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    target = pkg_dir / "IGCE.xlsx"
    target.write_bytes(b"fake-xlsx-bytes")

    response = client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx")
    assert response.status_code == 200
    assert response.content == b"fake-xlsx-bytes"


def test_download_file_returns_404_for_missing_file(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/files/packages/pkg-X/missing.xlsx")
    assert response.status_code == 404


def test_download_file_rejects_path_traversal(client: TestClient, temp_output_dir: Path) -> None:
    # Writing a file outside output_dir to confirm the route would NOT serve it
    secret = temp_output_dir.parent / "secret.txt"
    secret.write_text("nope")

    response = client.get("/api/files/..%2Fsecret.txt")
    assert response.status_code in (400, 404)


def test_download_file_rejects_absolute_path(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/files//etc/passwd")
    # FastAPI routing treats // as a single / so this resolves to /api/files/etc/passwd,
    # which simply won't exist under OUTPUT_DIR; expect 404.
    assert response.status_code in (400, 404)


def test_download_file_rejects_nul_byte(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/files/pkg/%00..%2Fsecret.txt")
    assert response.status_code == 400
