"""Tests for apps/topic_audit/audit_topics.py, the prompt-to-topic-row check.

Components
----------
- how: How is the check that each conversation prompt has a discussions row tested?
- how_parent: emc2p_architecture_manifest
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "apps" / "topic_audit"))
from audit_topics import extract_prompts, main  # noqa: E402

HUMAN = {"kind": "human"}


def _user(ts, content, **extra):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": content}, **extra}


ENTRIES = [
    _user("2026-12-21T10:00:00Z", "First prompt <system-reminder>noise</system-reminder>", origin=HUMAN),
    _user("2026-12-21T10:01:00Z", [{"type": "tool_result", "tool_use_id": "x", "content": [
        {"type": "text", "text": "ok\n" "The user sent a new message while you were working:\n"
         "Mid-turn note\n\nThis is how Claude Code surfaces it"}]}]),
    _user("2026-12-21T10:02:00Z", "Stop hook feedback: check-in", isMeta=True),
    _user("2026-12-21T10:03:00Z", "<task-notification>done</task-notification>",
          origin={"kind": "task-notification"}),
    _user("2026-12-21T10:04:00Z", "Summary of earlier", isCompactSummary=True),
    {"type": "attachment", "timestamp": "2026-12-21T11:00:00Z", "attachment": {
        "type": "queued_command", "commandMode": "prompt", "origin": HUMAN,
        "prompt": "Queued prompt", "timestamp": "2026-12-21T11:00:00Z"}},
    {"type": "attachment", "timestamp": "2026-12-21T11:01:00Z", "attachment": {
        "type": "queued_command", "commandMode": "prompt", "origin": {"kind": "peer"},
        "prompt": "From a peer"}},
    _user("2026-12-21T12:00:00Z", [{"type": "text", "text": "Late prompt"}], origin=HUMAN),
    {"type": "assistant", "timestamp": "2026-12-21T12:00:01Z", "message": {"content": "hi"}},
]

DISCUSSIONS = """\
some_topic:
    - topic:
          prompt: First
          prompt_time: '2026-12-21T10:10:00Z'
          response: null
    - question:
          value: Open?
          status: open
other_topic:
    - parent: some_topic
    - topic:
          prompt: Queued
          prompt_time: '2026-12-21T11:10:00Z'
          response: null
"""


def _files(tmp_path, entries=ENTRIES):
    t = tmp_path / "t.jsonl"
    t.write_text("".join(json.dumps(e) + "\n" for e in entries) + "not json\n")
    d = tmp_path / "d.yaml"
    d.write_text(DISCUSSIONS)
    return ["--transcript", str(t), "--discussions", str(d)]


def test_extracts_only_genuine_prompts():
    prompts = extract_prompts(json.dumps(e) for e in ENTRIES)
    assert [(p["text"], p["source"]) for p in prompts] == [
        ("First prompt", "prompt"), ("Mid-turn note", "midturn"),
        ("Queued prompt", "queued"), ("Late prompt", "prompt")]


def test_legacy_entries_without_origin_use_heuristics():
    entries = [_user("2026-12-21T10:00:00Z", "Plain prompt"),
               _user("2026-12-21T10:01:00Z", "<command-name>/x</command-name>"),
               _user("2026-12-21T10:02:00Z", "[Request interrupted by user]")]
    assert [p["text"] for p in extract_prompts(json.dumps(e) for e in entries)] == ["Plain prompt"]


def test_reports_uncovered_and_exits_1(tmp_path, capsys):
    assert main(_files(tmp_path)) == 1
    out = capsys.readouterr().out
    assert "Late prompt" in out and "First prompt" not in out and "Queued prompt" not in out
    assert "1 of 4 prompt(s) uncovered" in out


def test_window_boundary(tmp_path, capsys):
    # First and Queued prompts sit 10 min from their rows: uncovered at 9 minutes.
    assert main(_files(tmp_path) + ["--window", "9", "--json"]) == 1
    texts = [u["text"] for u in json.loads(capsys.readouterr().out)["uncovered"]]
    assert texts == ["First prompt", "Queued prompt", "Late prompt"]


def test_since_filters_and_exits_0(tmp_path, capsys):
    entries = ENTRIES[:-2]
    assert main(_files(tmp_path, entries) + ["--since", "2026-12-21T10:30:00Z", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["prompts"] == 1 and result["uncovered"] == []
