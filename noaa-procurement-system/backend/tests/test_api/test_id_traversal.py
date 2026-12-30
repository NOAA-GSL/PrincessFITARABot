"""An id that becomes a file or directory name must be one plain name.

Every request here would, before the fix, remove or read something outside the
record it names. All of it happens inside pytest's temporary directory: each
test checks where OUTPUT_DIR points before it sends anything.
"""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import identity
from app.config import get_settings

BOB, ADMIN = {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}


@pytest.fixture
def out(client: TestClient, temp_output_dir: Path, tmp_path: Path) -> Path:
    """The temporary output directory, holding one intake, one package and one quote."""
    base = Path(get_settings().OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    (base / "sessions" / "intake-PR-1.json").write_text(json.dumps({"id": "PR-1"}))
    pkg = base / "packages" / "pkg-PR-1"
    pkg.mkdir()
    (pkg / "package.json").write_text(json.dumps({"id": "pkg-PR-1", "intake_id": "PR-1"}))
    (base / "quote-analysis" / "abcd1234.json").write_text(json.dumps({"quote_id": "abcd1234"}))
    return base


def _intact(base: Path) -> bool:
    return ((base / "sessions" / "intake-PR-1.json").is_file()
            and (base / "packages" / "pkg-PR-1" / "package.json").is_file()
            and (base / "quote-analysis" / "abcd1234.json").is_file()
            and (base / "uploads").is_dir())


@pytest.mark.parametrize("package_id", ["%2e%2e", "%2e", "..", "."])
def test_delete_with_a_dot_name_removes_nothing(client: TestClient, out: Path, package_id: str) -> None:
    r = client.delete(f"/api/packages/{package_id}")
    assert r.status_code in (404, 405)          # never a deletion; a client may fold ".." away itself
    assert _intact(out)


def test_dot_names_are_not_packages(client: TestClient, out: Path) -> None:
    for package_id in ("%2e%2e", "%2e"):
        assert client.delete(f"/api/packages/{package_id}").status_code == 404
        assert client.get(f"/api/packages/{package_id}").status_code == 404
        assert client.get(f"/api/packages/{package_id}/download").status_code == 404
    assert _intact(out)


def test_delete_refuses_a_directory_that_is_not_directly_under_packages(client: TestClient, out: Path) -> None:
    """A link under packages/ that points elsewhere is not a package."""
    (out / "packages" / "link").symlink_to(out / "sessions", target_is_directory=True)
    r = client.delete("/api/packages/link")
    assert r.status_code == 404
    assert r.json() == {"detail": "Package not found: link"}
    assert _intact(out)


def test_deleting_a_package_does_not_follow_a_quote_id_out_of_the_quote_folder(
    client: TestClient, out: Path
) -> None:
    """The intake's quote_id is client-editable text; it must not name another file."""
    other = out / "sessions" / "intake-OTHER.json"
    other.write_text(json.dumps({"id": "OTHER"}))
    (out / "sessions" / "intake-PR-1.json").write_text(
        json.dumps({"id": "PR-1", "quote_id": "../sessions/intake-OTHER"}))
    assert client.delete("/api/packages/pkg-PR-1").status_code == 200
    assert not (out / "packages" / "pkg-PR-1").exists()
    assert other.is_file()


def test_deleting_a_package_does_not_follow_an_intake_id_out_of_the_sessions_folder(
    client: TestClient, out: Path
) -> None:
    victim = out / "quote-analysis" / "abcd1234.json"
    (out / "sessions" / "intake-x").mkdir()
    (out / "packages" / "pkg-PR-1" / "package.json").write_text(
        json.dumps({"id": "pkg-PR-1", "intake_id": "x/../../quote-analysis/abcd1234"}))
    assert client.delete("/api/packages/pkg-PR-1").status_code == 200
    assert victim.is_file()


@pytest.mark.parametrize("intake_id", ["../packages/pkg-PR-1/package", "x/../PR-1", "", "..", "a\\b", "a\x00b"])
def test_generate_takes_only_a_plain_intake_id(client: TestClient, out: Path, intake_id: str) -> None:
    before = sorted(p.name for p in (out / "packages").iterdir())
    r = client.post("/api/packages/generate", json={"intake_id": intake_id})
    assert r.status_code == 404
    # An id that could never be a record's is not repeated; one that could be, and names nothing, is.
    named = identity.plain_name(intake_id)
    assert r.json() == {"detail": f"Intake not found: {intake_id}" if named else "Intake not found"}
    assert sorted(p.name for p in (out / "packages").iterdir()) == before


def test_plain_name() -> None:
    for good in ("pkg-PR-1", "PR 9 (rev 2)", "a.b", ".hidden", "PR#9", "A" * 200):
        assert identity.plain_name(good)
    for bad in ("", ".", "..", "a/b", "../x", "a\x00b", "A" * 201, "a\ud800b", None, 3):
        assert not identity.plain_name(bad)
    # A backslash is refused where it splits a path (tests/test_api/test_ids_and_file_names.py) and in a new
    # number; a record already stored under an id that holds one must stay reachable.
    assert identity.plain_name("a\\b") == (os.sep != "\\")
    for new in ("a\\b", "a\nb", "a\tb", "A" * 197):
        assert not identity.new_intake_id_ok(new)
    assert identity.new_intake_id_ok("PR#9-(rev-2)") and identity.new_intake_id_ok("A" * 196)


def test_quote_ids_are_held_to_the_generated_shape(out: Path) -> None:
    settings = get_settings()
    assert identity.quote_record("abcd1234", settings) == {"quote_id": "abcd1234"}
    assert identity.quote_record("../sessions/intake-PR-1", settings) is None
    assert identity.intake_record("../quote-analysis/abcd1234", settings) is None
    assert identity.package_record("../packages/pkg-PR-1", settings) is None


def test_with_sign_in_on_a_dot_name_is_nobodys_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])
    assert not identity.package_allowed("..", "bob@noaa.gov", s)
    assert not identity.package_allowed(".", "bob@noaa.gov", s)
    for who in (BOB, ADMIN):
        assert client.delete("/api/packages/%2e%2e", headers=who).status_code == 404
        assert client.delete("/api/packages/%2e", headers=who).status_code == 404
    assert _intact(out)
