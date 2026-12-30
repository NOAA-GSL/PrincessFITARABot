"""Tests for the GET /api/files/{path} download route."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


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


# ── what is kept in a package's folder for the app itself ───────────────────

RECORD = {"id": "pkg-PR-1", "intake_id": "PR-1", "requisition_number": "PR-1", "procurement_name": "Laptops",
          "status": "completed", "documents": [], "created_at": "2026-12-02T00:00:00", "owner_email": "ann@noaa.gov",
          "generation": "0123456789abcdef0123456789abcdef", "last_attempt_error": "what went wrong inside"}
KEPT = ["package.json", ".pending.json", ".package.json.x1y2z3.tmp", ".hidden.pdf", ".kept/inside.pdf",
        "deeper/.kept/inside.pdf", "deeper/package.json"]


@pytest.mark.parametrize("who", [None, "ann@noaa.gov", "admin@noaa.gov"], ids=["sign-in off", "its owner", "an administrator"])
def test_the_record_and_dot_names_in_a_package_are_not_served(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, who: str | None
) -> None:
    """The record says how the package came to be (its generation, what the last error was), not what it holds."""
    headers = {}
    if who is not None:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
        monkeypatch.setattr(get_settings(), "ADMIN_EMAILS", ["admin@noaa.gov"])
        headers = {"X-User": who}
    pkg = temp_output_dir / "packages" / "pkg-PR-1"
    (pkg / ".kept").mkdir(parents=True)
    (pkg / "deeper" / ".kept").mkdir(parents=True)
    for name in KEPT:
        (pkg / name).write_text(json.dumps(RECORD))
    (pkg / "IGCE.xlsx").write_bytes(b"a document")
    (pkg / "deeper" / "doc.pdf").write_bytes(b"a document")
    missing = client.get("/api/files/packages/pkg-PR-1/not-there.pdf", headers=headers)
    assert missing.status_code == 404
    for name in KEPT:
        r = client.get(f"/api/files/packages/pkg-PR-1/{name}", headers=headers)
        assert (r.status_code, r.json()) == (404, missing.json()), name
        assert "generation" not in r.text
    # Reached another way, it is the same file and the same answer: by a link under a name of its own...
    (pkg / "alias.pdf").symlink_to(pkg / "package.json")
    r = client.get("/api/files/packages/pkg-PR-1/alias.pdf", headers=headers)
    assert (r.status_code, r.json()) == (404, missing.json()) and "generation" not in r.text
    # ...and by a path that climbs back to it.
    r = client.get("/api/files/packages/pkg-PR-1/deeper/..%2Fpackage.json", headers=headers)
    assert r.status_code == 404 and "generation" not in r.text
    # The documents themselves are served as before, and so is the record's own view.
    assert client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx", headers=headers).content == b"a document"
    assert client.get("/api/files/packages/pkg-PR-1/deeper/doc.pdf", headers=headers).content == b"a document"
    shown = client.get("/api/packages/pkg-PR-1", headers=headers)
    assert shown.status_code == 200 and "generation" not in shown.json() and "last_attempt_error" not in shown.json()


def test_an_administrator_still_reaches_a_document_of_a_package_that_was_moved_aside(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(get_settings(), "ADMIN_EMAILS", ["admin@noaa.gov"])
    aside = temp_output_dir / "packages" / ".replaced" / "pkg-PR-1-20261208T000000000000Z"
    aside.mkdir(parents=True)
    (aside / "doc.pdf").write_bytes(b"theirs")
    (aside / "package.json").write_text(json.dumps(RECORD))
    admin = {"X-User": "admin@noaa.gov"}
    assert client.get(f"/api/files/packages/.replaced/{aside.name}/doc.pdf", headers=admin).content == b"theirs"
    assert client.get(f"/api/files/packages/.replaced/{aside.name}/package.json", headers=admin).status_code == 404


# ── a package's files are served only while its record says it is ready ─────

def _a_package(temp_output_dir: Path, status: object) -> Path:
    pkg = temp_output_dir / "packages" / "pkg-PR-1"
    (pkg / "deeper").mkdir(parents=True)
    (pkg / "IGCE.xlsx").write_bytes(b"a document")
    (pkg / "pkg-PR-1.zip").write_bytes(b"the documents")
    (pkg / "deeper" / "doc.pdf").write_bytes(b"a document")
    (pkg / "package.json").write_text(json.dumps({**RECORD, "status": status}))
    return pkg


IN_A_PACKAGE = ["IGCE.xlsx", "pkg-PR-1.zip", "deeper/doc.pdf"]


@pytest.mark.parametrize("who", [None, "ann@noaa.gov", "admin@noaa.gov"], ids=["sign-in off", "its owner", "an administrator"])
@pytest.mark.parametrize("status", ["failed", "generating", "pending", None, 7])
def test_the_files_of_a_package_that_is_not_ready_are_not_served(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, who: str | None, status: object
) -> None:
    """After a publish that failed part-way the folder holds files of two generations: none of them is a document."""
    headers = {}
    if who is not None:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
        monkeypatch.setattr(get_settings(), "ADMIN_EMAILS", ["admin@noaa.gov"])
        headers = {"X-User": who}
    _a_package(temp_output_dir, status)
    missing = client.get("/api/files/packages/pkg-PR-1/not-there.pdf", headers=headers)
    assert missing.status_code == 404
    for name in IN_A_PACKAGE:
        r = client.get(f"/api/files/packages/pkg-PR-1/{name}", headers=headers)
        assert (r.status_code, r.json()) == (404, missing.json()), name


@pytest.mark.parametrize("status", ["completed", "validated"])
def test_the_files_of_a_ready_package_are_served_and_only_to_those_who_may_see_it(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    pkg = _a_package(temp_output_dir, status)
    for name in IN_A_PACKAGE:
        assert client.get(f"/api/files/packages/pkg-PR-1/{name}").content == (pkg / name).read_bytes()
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(get_settings(), "ADMIN_EMAILS", ["admin@noaa.gov"])
    for name in IN_A_PACKAGE:
        for allowed in ("ann@noaa.gov", "admin@noaa.gov"):
            assert client.get(f"/api/files/packages/pkg-PR-1/{name}", headers={"X-User": allowed}).status_code == 200
        assert client.get(f"/api/files/packages/pkg-PR-1/{name}", headers={"X-User": "bob@noaa.gov"}).status_code == 404


def test_what_is_not_in_a_package_is_served_whatever_a_record_nearby_says(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a package's own folder is judged by its record: other files, and a folder with no record, as before."""
    _a_package(temp_output_dir, "failed")
    (temp_output_dir / "packages" / "loose.pdf").write_bytes(b"loose")
    (temp_output_dir / "quotes").mkdir()
    (temp_output_dir / "quotes" / "quote.pdf").write_bytes(b"a quote")
    (temp_output_dir / "quotes" / "package.json").write_text(json.dumps({**RECORD, "status": "failed"}))
    bare = temp_output_dir / "packages" / "pkg-PR-2"
    bare.mkdir()
    (bare / "IGCE.xlsx").write_bytes(b"no record beside it")
    broken = temp_output_dir / "packages" / "pkg-PR-3"
    broken.mkdir()
    (broken / "IGCE.xlsx").write_bytes(b"a record that cannot be read")
    (broken / "package.json").write_text("{not json")
    aside = temp_output_dir / "packages" / ".replaced" / "pkg-PR-1-20261208T000000000000Z"
    aside.mkdir(parents=True)
    (aside / "doc.pdf").write_bytes(b"theirs")
    (aside / "package.json").write_text(json.dumps({**RECORD, "status": "failed"}))
    served = {"packages/loose.pdf": b"loose", "quotes/quote.pdf": b"a quote",
              "packages/pkg-PR-2/IGCE.xlsx": b"no record beside it",
              "packages/pkg-PR-3/IGCE.xlsx": b"a record that cannot be read",
              f"packages/.replaced/{aside.name}/doc.pdf": b"theirs"}
    for path, content in served.items():
        assert client.get(f"/api/files/{path}").content == content, path
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(get_settings(), "ADMIN_EMAILS", ["admin@noaa.gov"])
    for path, content in served.items():
        assert client.get(f"/api/files/{path}", headers={"X-User": "admin@noaa.gov"}).content == content, path


def test_a_package_file_is_looked_up_off_the_event_loop(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading the record and looking at the folder block: done on the loop, they hold up every other request."""
    import asyncio

    from app.api.routes import files

    pkg = temp_output_dir / "packages" / "pkg-PR-1"
    pkg.mkdir(parents=True)
    (pkg / "IGCE.xlsx").write_bytes(b"a document")
    (pkg / "package.json").write_text(json.dumps({"id": "pkg-PR-1", "status": "completed", "documents": []}))
    real, on_the_loop = files.current_record, []

    def read(package_dir: Path) -> dict | None:
        try:
            asyncio.get_running_loop()
            on_the_loop.append(True)
        except RuntimeError:                # no loop runs in this thread: a worker thread
            on_the_loop.append(False)
        return real(package_dir)

    monkeypatch.setattr(files, "current_record", read)
    assert client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx").content == b"a document"
    assert on_the_loop == [False]


# ── what cannot be read just now is not what is not there (B-N1) ────────────

CANNOT_READ = {"detail": "The file could not be read just now. Try again shortly."}


@pytest.mark.parametrize("name", ["package.json", ".pending.json"])
def test_a_file_is_not_served_while_its_packages_record_cannot_be_read(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Read as a folder with no record, the files of a package that is not ready were served to whoever may see it."""
    from tests import faults

    pkg = _a_package(temp_output_dir, "failed")
    (pkg / ".pending.json").write_text(json.dumps({"generation": "one", "started_at": "2026-12-01T00:00:00+00:00"}))
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / name)
    for document in IN_A_PACKAGE:
        r = client.get(f"/api/files/packages/pkg-PR-1/{document}")
        assert (r.status_code, r.json()) == (503, CANNOT_READ), document
    assert fault.calls == len(IN_A_PACKAGE)
    fault.over()
    assert client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx").status_code == 404


def test_a_file_that_cannot_be_looked_at_is_an_error_not_a_file_that_is_not_there(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests import faults

    pkg = _a_package(temp_output_dir, "completed")
    (temp_output_dir / "packages" / "loose.pdf").write_bytes(b"loose")
    fault = faults.fail(monkeypatch, "stat", lambda p: p.name in ("IGCE.xlsx", "loose.pdf"), times=2)
    for path in ("packages/pkg-PR-1/IGCE.xlsx", "packages/loose.pdf"):
        r = client.get(f"/api/files/{path}")
        assert (r.status_code, r.json()) == (503, CANNOT_READ), path
    assert client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx").content == (pkg / "IGCE.xlsx").read_bytes()
    assert client.get("/api/files/packages/loose.pdf").content == b"loose"
    assert fault.calls >= 2
    # What the filesystem says is not there, and what is no file, are still "not found".
    for path in ("packages/pkg-PR-1/nothing.pdf", "packages/pkg-PR-1/IGCE.xlsx/inside.pdf", "packages/pkg-PR-1/deeper",
                 "packages/pkg-PR-1/" + "a" * 5000):
        assert client.get(f"/api/files/{path}").status_code == 404, path[:40]


def test_a_link_that_leads_round_in_a_circle_is_no_file(client: TestClient, temp_output_dir: Path) -> None:
    """Nothing about it changes by asking again: "not found", as before, and not "could not be read just now".

    On every Python: before 3.13 ``Path.resolve()`` raised RuntimeError for such a link, and the answer was a 500.
    """
    pkg = _a_package(temp_output_dir, "completed")
    (pkg / "round.pdf").symlink_to(pkg / "round.pdf")
    (pkg / "one.pdf").symlink_to(pkg / "other.pdf")
    (pkg / "other.pdf").symlink_to(pkg / "one.pdf")
    (temp_output_dir / "loop").symlink_to(temp_output_dir / "loop")
    for path in ("packages/pkg-PR-1/round.pdf", "packages/pkg-PR-1/one.pdf", "packages/pkg-PR-1/round.pdf/inside.pdf",
                 "loop", "loop/packages/pkg-PR-1/IGCE.xlsx"):
        assert client.get(f"/api/files/{path}").status_code == 404, path
    assert client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx").status_code == 200


def _may_not_enter() -> OSError:
    return PermissionError(13, "Permission denied")


def test_a_path_into_a_place_the_server_may_not_enter_is_followed_no_further_and_is_outside_the_output_directory(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused as any other address outside it: asking again changes nothing, so it is no "try again shortly"."""
    from tests import faults

    private = temp_output_dir.parent / "private"
    private.mkdir()
    (private / "secret.txt").write_text("nope")
    fault = faults.fail(monkeypatch, "lstat", lambda p: private in p.parents, error=_may_not_enter)
    for path in ("..%2Fprivate%2Fsecret.txt", "..%2Fprivate%2Fdeeper%2Fsecret.txt",
                 "packages%2F..%2F..%2Fprivate%2Fsecret.txt"):
        r = client.get(f"/api/files/{path}")
        assert (r.status_code, r.json()) == (400, {"detail": "Invalid file path"}), path
    assert fault.calls >= 3


def test_a_file_inside_the_output_directory_that_the_server_may_not_look_at_is_still_an_error_of_the_disk(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Following no further leaves the address as it was written: inside, and then looked at as any file is."""
    from tests import faults

    locked = temp_output_dir / "locked"
    locked.mkdir()
    (locked / "inside.pdf").write_bytes(b"inside")
    for call in ("lstat", "stat"):
        faults.fail(monkeypatch, call, lambda p: p == locked / "inside.pdf", error=_may_not_enter)
    r = client.get("/api/files/locked/inside.pdf")
    assert (r.status_code, r.json()) == (503, CANNOT_READ)
