"""Shared pytest fixtures.

Key isolation concerns:
- `store._conn()` is `@lru_cache`d and resolves the DB path from `CC_SIDECAR_HOME`.
  We must set the env var *and* clear the cache (and close the old connection)
  so each test gets a fresh, isolated SQLite file under tmp_path.
"""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_session() -> Path:
    """Path to the checked-in脱敏 sample JSONL session."""
    return FIXTURES / "sample_session.jsonl"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A freshly-isolated `store` module backed by a temp SQLite DB.

    Yields the imported module so tests call `store.add_memo(...)` etc.
    """
    monkeypatch.setenv("CC_SIDECAR_HOME", str(tmp_path))

    from cc_sidecar import store as store_mod

    # Drop any connection created by a prior test (lru_cache holds it open).
    store_mod._conn.cache_clear()
    try:
        yield store_mod
    finally:
        # Close the connection bound to this temp DB, then clear cache so the
        # next test re-initializes against its own tmp_path.
        try:
            store_mod._conn().close()
        except Exception:
            pass
        store_mod._conn.cache_clear()
