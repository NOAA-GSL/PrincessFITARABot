"""Regression test: ensure removed infrastructure stays removed.

PR 3 removed minio + redis (unused). This test catches accidental
re-introduction via config-field reintroduction.
"""
from app.config import Settings


def test_settings_has_no_minio_fields() -> None:
    s = Settings()
    for field in ("MINIO_ENDPOINT", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY",
                  "MINIO_BUCKET", "MINIO_SECURE"):
        assert not hasattr(s, field), f"Settings should not have {field} (PR 3 removed)"


def test_settings_has_no_redis_fields() -> None:
    s = Settings()
    assert not hasattr(s, "REDIS_URL"), "Settings should not have REDIS_URL (PR 3 removed)"
