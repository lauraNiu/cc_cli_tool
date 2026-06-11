"""Tests for cc_sidecar.jsonl (Claude session parsing) and paths.encode_cwd."""

from __future__ import annotations

from cc_sidecar import jsonl
from cc_sidecar.paths import encode_cwd


# ── paths.encode_cwd ─────────────────────────────────────────────────────────


def test_encode_cwd_replaces_slash_and_underscore():
    # Both `/` and `_` become `-`; dots are preserved.
    assert encode_cwd("/a/b_c/my_bar.x") == "-a-b-c-my-bar.x"


def test_encode_cwd_resolves_to_absolute():
    out = encode_cwd("/tmp/demo-proj")
    assert out.startswith("-")
    assert "/" not in out


# ── extract_code_blocks ──────────────────────────────────────────────────────


def test_extract_code_blocks_backtick_and_tilde():
    md = "intro\n\n```python\nprint('x')\n```\n\nmiddle\n\n~~~js\nconsole.log(1)\n~~~\n"
    blocks = jsonl.extract_code_blocks(md)
    assert len(blocks) == 2
    assert blocks[0].lang == "python"
    assert blocks[0].code == "print('x')"
    assert blocks[0].index == 1
    assert blocks[1].lang == "js"
    assert blocks[1].code == "console.log(1)"
    assert blocks[1].index == 2


def test_extract_code_blocks_strips_fence_only():
    md = "```\nno-lang\n```"
    blocks = jsonl.extract_code_blocks(md)
    assert len(blocks) == 1
    assert blocks[0].lang == ""
    assert blocks[0].code == "no-lang"


def test_extract_code_blocks_empty_when_none():
    assert jsonl.extract_code_blocks("just prose, no fences") == []


# ── iter_assistant_messages ──────────────────────────────────────────────────


def test_iter_assistant_skips_sidechain_and_tooluse_only(sample_session):
    msgs = jsonl.get_assistant_messages(sample_session)
    uuids = [m.uuid for m in msgs]
    # a1 (text+thinking), a3 (text+tool_use), a4 (text) kept.
    assert uuids == ["a1", "a3", "a4"]
    # a2 was tool_use only -> skipped; s1 was sidechain -> skipped.
    assert "a2" not in uuids
    assert "s1" not in uuids


def test_assistant_text_excludes_thinking(sample_session):
    a1 = next(m for m in jsonl.get_assistant_messages(sample_session) if m.uuid == "a1")
    assert "让我想想" not in a1.text  # thinking block dropped
    assert "print('hello')" in a1.text
    assert a1.model == "claude-opus-4"


def test_has_tool_use_flag(sample_session):
    by_uuid = {m.uuid: m for m in jsonl.get_assistant_messages(sample_session)}
    assert by_uuid["a3"].has_tool_use is True  # had a tool_use block
    assert by_uuid["a4"].has_tool_use is False


# ── iter_user_messages ───────────────────────────────────────────────────────


def test_iter_user_only_string_prompts(sample_session):
    users = list(jsonl.iter_user_messages(sample_session))
    texts = [u.text for u in users]
    # u1 and u3 are string prompts; u2 was a tool_result list -> skipped.
    assert texts == ["帮我写一个 hello world", "谢谢"]


# ── nth_from_last_assistant ──────────────────────────────────────────────────


def test_nth_from_last_assistant(sample_session):
    assert jsonl.nth_from_last_assistant(sample_session, 1).uuid == "a4"
    assert jsonl.nth_from_last_assistant(sample_session, 3).uuid == "a1"


def test_nth_from_last_out_of_range(sample_session):
    assert jsonl.nth_from_last_assistant(sample_session, 99) is None
    assert jsonl.nth_from_last_assistant(sample_session, 0) is None


# ── session_usage ────────────────────────────────────────────────────────────


def test_session_usage_aggregates_all_assistant(sample_session):
    u = jsonl.session_usage(sample_session)
    # Sums across a1,a2,a3,a4 AND the sidechain s1 (session_usage counts every
    # assistant line, including sidechain — it is a raw token tally).
    # input: 100+10+20+15+1 = 146
    assert u.input_tokens == 146
    # output: 50+5+8+3+1 = 67
    assert u.output_tokens == 67
    # cache_read: 2000+0+500+100+0 = 2600
    assert u.cache_read == 2600
    # cache_creation: 300
    assert u.cache_creation == 300
    # message_count counts each assistant line: a1,a2,a3,a4,s1 = 5
    assert u.message_count == 5
