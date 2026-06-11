"""Tests for cross-session features: find_session, search_messages, and the
_parse_since / _ts_after CLI helpers."""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone

import pytest

from cc_sidecar import jsonl
from cc_sidecar.paths import encode_cwd


# A fake project cwd whose sessions we plant under a temp CLAUDE_HOME.
PROJECT_CWD = "/tmp/demo-proj"


@pytest.fixture
def planted_project(tmp_path, monkeypatch, sample_session):
    """Plant two session JSONLs under a temp ~/.claude/projects/<encoded>/.

    Returns the project cwd string. The newer session is a copy of the sample;
    the older one is a trimmed single-message session, so we can assert ordering.
    """
    monkeypatch.setenv("CLAUDE_HOME", str(tmp_path / "claude"))
    proj_dir = tmp_path / "claude" / "projects" / encode_cwd(PROJECT_CWD)
    proj_dir.mkdir(parents=True)

    # Older session: one assistant text message mentioning a unique token.
    old = proj_dir / "old1234-aaaa.jsonl"
    old.write_text(
        '{"type":"assistant","uuid":"old-a1","sessionId":"old1234-aaaa",'
        '"timestamp":"2026-06-07T09:00:00Z","message":{"role":"assistant",'
        '"model":"claude-opus-4","content":[{"type":"text","text":"这是旧会话里的 ZEBRA 方案"}],'
        '"usage":{"input_tokens":5,"output_tokens":3}}}\n'
    )
    # Newer session: copy the rich sample (mtime will be later since written after).
    new = proj_dir / "new5678-bbbb.jsonl"
    shutil.copy(sample_session, new)

    return PROJECT_CWD


# ── find_session ─────────────────────────────────────────────────────────────


def test_find_session_by_prefix(planted_project):
    p = jsonl.find_session(planted_project, "old1234")
    assert p is not None
    assert p.stem.startswith("old1234")


def test_find_session_no_match(planted_project):
    assert jsonl.find_session(planted_project, "zzzz") is None
    assert jsonl.find_session(planted_project, "") is None


# ── search_messages ──────────────────────────────────────────────────────────


def test_search_spans_all_sessions(planted_project):
    # 'ZEBRA' only exists in the old session.
    hits = jsonl.search_messages(planted_project, "zebra")
    assert len(hits) == 1
    assert hits[0].session_id == "old1234-aaaa"
    assert hits[0].turn == 1
    assert "ZEBRA" in hits[0].snippet


def test_search_case_insensitive_and_snippet(planted_project):
    # 'hello' appears in the sample (new) session's code block.
    hits = jsonl.search_messages(planted_project, "HELLO")
    assert hits
    assert any(h.session_id == "sess-abc" for h in hits)


def test_search_empty_query_returns_empty(planted_project):
    assert jsonl.search_messages(planted_project, "") == []


def test_search_limit_caps_results(planted_project):
    hits = jsonl.search_messages(planted_project, "的", limit=1)
    assert len(hits) <= 1


# ── CLI time helpers ─────────────────────────────────────────────────────────


def test_parse_since_units():
    from cc_sidecar.cli import _parse_since

    now = datetime.now(timezone.utc)
    assert _parse_since("bogus") is None
    assert _parse_since("") is None
    two_h = _parse_since("2h")
    assert two_h is not None
    # Roughly two hours ago (allow 5s slack for test runtime).
    assert abs((now - two_h) - timedelta(hours=2)).total_seconds() < 5


def test_ts_after():
    from cc_sidecar.cli import _ts_after

    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    recent = datetime.now(timezone.utc).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    assert _ts_after(recent, cutoff) is True
    assert _ts_after(old, cutoff) is False
    assert _ts_after("", cutoff) is False
