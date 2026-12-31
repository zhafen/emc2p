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
    uncovered = out.split("Check by meaning")[0]
    assert "Late prompt" in uncovered and "First prompt" not in uncovered and "Queued prompt" not in out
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


MARKER = "The user sent a new message while you were working:"
FOOTER = "This is how Claude Code surfaces messages the user sends mid-turn."
RELAY_NOTE = ("<system-reminder>\nThe first line after this note came from a voice call that the user "
              "started from this session.\n</system-reminder>\n\n")
RELAY_PREFIX = "Spoken on a voice call, by a caller who may not know of the latest messages above: "


def _extract(*entries):
    return extract_prompts(json.dumps(e) for e in entries)


def _voice(ts, content, said_at=None):
    return {"type": "system", "subtype": "voice_call_talk", "timestamp": ts, "isMeta": True,
            "content": content, "origin": {"kind": "voice-call", "saidAt": said_at or ts}}


def _queued(ts, text, note=RELAY_NOTE):
    return {"type": "attachment", "timestamp": ts, "attachment": {
        "type": "queued_command", "commandMode": "prompt", "origin": HUMAN, "timestamp": ts,
        "prompt": [{"type": "text", "text": note}, {"type": "text", "text": text}]}}


def _tool(ts, text, stdout=None):
    return _user(ts, [{"type": "tool_result", "tool_use_id": "x", "content": text}],
                 toolUseResult={"stdout": text if stdout is None else stdout})


def test_spoken_only_prompts_are_found_at_the_time_said():
    prompts = _extract(
        _voice("2026-12-21T10:00:30Z", "User (voice): Paint the shed green", "2026-12-21T10:00:05Z"),
        _voice("2026-12-21T10:00:31Z", "Claude (voice): Shall I paint the door too?"),
        _voice("2026-12-21T10:01:00Z", "[A HEADER]\nUser (voice): Yes\nand the roof\n"
               "Claude (voice): Right.\nOn it.\nUser (voice): Thanks"))
    assert [(p["text"], p["source"], p["spoken"]) for p in prompts] == [
        ("Paint the shed green", "voice", True), ("Yes\nand the roof", "voice", True),
        ("Thanks", "voice", True)]
    assert prompts[0]["time"].isoformat() == "2026-12-21T10:00:05+00:00"


def test_spoken_prompts_that_were_passed_on_count_once():
    prompts = _extract(
        _voice("2026-12-21T10:00:00Z", "User (voice): Water the plants."),
        _queued("2026-12-21T10:00:01Z", RELAY_PREFIX + "Water the plants."),
        # One message on its own turn joining two utterances, without the prefix.
        _voice("2026-12-21T10:10:00Z", "User (voice): Also feed the cat."),
        _voice("2026-12-21T10:10:05Z", "User (voice): Then lock the gate."),
        _user("2026-12-21T10:10:06Z", RELAY_NOTE + "Also feed the cat. Then lock the gate.", origin=HUMAN))
    assert [(p["text"], p["source"], p["spoken"]) for p in prompts] == [
        ("Water the plants.", "queued", True),
        ("Also feed the cat. Then lock the gate.", "prompt", True)]


def test_spoken_prompts_like_a_passed_on_one_are_kept_unless_they_repeat_it():
    prompts = _extract(
        _queued("2026-12-21T10:00:01Z", RELAY_PREFIX + "Water the plants."),
        _voice("2026-12-21T10:00:00Z", "User (voice): Water the plants."),
        _voice("2026-12-21T10:01:00Z", "User (voice): Water the plants."),  # said again, not passed on
        _voice("2026-12-21T11:00:00Z", "User (voice): Water the plants."),  # an hour later
        _queued("2026-12-21T12:00:01Z", RELAY_PREFIX + "Yes, move the bench."),
        _voice("2026-12-21T12:00:00Z", "User (voice): Yes"),
        # Typed, so not a passed-on copy.
        _user("2026-12-21T13:00:01Z", "Sweep the porch", origin=HUMAN),
        _voice("2026-12-21T13:00:00Z", "User (voice): Sweep the porch"))
    assert [(f"{p['time']:%H:%M}", p["source"]) for p in prompts] == [
        ("10:00", "queued"), ("10:01", "voice"), ("11:00", "voice"),
        ("12:00", "voice"), ("12:00", "queued"), ("13:00", "voice"), ("13:00", "prompt")]


def test_long_prompts_with_the_same_start_are_told_apart():
    form = "The same opening of a form. " * 10
    entries = [_user(f"2026-12-21T1{k}:00:00Z", form + end, origin=HUMAN) for k, end in enumerate(("one", "two", "two"))]
    assert [p["text"][-3:] for p in extract_prompts(map(json.dumps, entries))] == ["one", "two"]


def test_quoted_midturn_marker_is_not_a_prompt():
    script = Path(__file__).parents[1] / "apps" / "topic_audit" / "audit_topics.py"
    notice = f"{MARKER}\nQuoted note\n\n{FOOTER}"
    assert _extract(
        _tool("2026-12-21T10:00:00Z", script.read_text()),
        _tool("2026-12-21T10:01:00Z", Path(__file__).read_text()),
        _tool("2026-12-21T10:02:00Z", f"notes.md says:\n{MARKER}\nno footer here"),
        _tool("2026-12-21T10:03:00Z", f"{notice}\nmore of the file", stdout=""),
        _tool("2026-12-21T10:04:00Z", f"a whole notice in the tool's own output\n{notice}")) == []


def test_genuine_midturn_notices_after_tool_output_are_kept():
    def notice(text):
        return f"<system-reminder>\n{MARKER}\n{text}\n\n{FOOTER}\n</system-reminder>"

    source = f'MIDTURN = "{MARKER}"\nprint(MIDTURN)'
    prompts = _extract(
        _tool("2026-12-21T10:00:00Z", f"{source}\n{notice('Use the blue one')}\n{notice('No, two lines:' + chr(10) * 2 + 'red')}",
              stdout=source),
        _tool("2026-12-21T10:01:00Z", "ok\n" + notice(RELAY_NOTE + RELAY_PREFIX + "Ring the bell"), stdout="ok"))
    assert [(p["text"], p["source"], p["spoken"]) for p in prompts] == [
        ("Use the blue one", "midturn", False), ("No, two lines:\n\nred", "midturn", False),
        ("Ring the bell", "midturn", True)]


BUSY = [
    _user("2026-12-21T10:05:00Z", "Plant some beans", origin=HUMAN),
    _voice("2026-12-21T10:08:00Z", "User (voice): Fix the squeaky door"),
    _user("2026-12-21T10:30:00Z", "Oil the hinges", origin=HUMAN),
]
BUSY_ROWS = """\
garden:
    - topic:
          prompt: What should be planted?
          prompt_time: '2026-12-21T10:04:00Z'
    - question:
          value: Which beans?
          prompt_time: '2026-12-21T10:06:00Z'
hinges:
    - topic:
          prompt: Oil them
          prompt_time: '2026-12-21T10:40:00Z'
"""


def _busy(tmp_path, entries=BUSY, rows=BUSY_ROWS):
    args = _files(tmp_path, entries)
    (tmp_path / "d.yaml").write_text(rows)
    return args


def test_prompt_near_only_claimed_rows_is_listed_to_check_by_meaning(tmp_path, capsys):
    assert main(_busy(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "(spoken) Fix the squeaky door" in out
    assert out.index("garden: Which beans?") < out.index("garden: What should be planted?")
    assert "Oil" not in out and "Plant some" not in out
    assert "0 of 3 prompt(s) uncovered, 1 to check by meaning" in out


def test_strict_exits_1_on_prompts_to_check_by_meaning(tmp_path, capsys):
    assert main(_busy(tmp_path) + ["--strict"]) == 1
    assert main(_busy(tmp_path, [BUSY[0], BUSY[2]]) + ["--strict"]) == 0


def test_json_adds_check_by_meaning_beside_the_existing_keys(tmp_path, capsys):
    late = _voice("2026-12-21T15:00:00Z", "User (voice): Sweep the porch")
    assert main(_busy(tmp_path, BUSY + [late]) + ["--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["prompts"] == 4 and result["covered"] == 3
    assert result["uncovered"] == [{"time": "2026-12-21T15:00:00+00:00", "source": "voice",
                                    "text": "Sweep the porch", "spoken": True}]
    [check] = result["check_by_meaning"]
    assert check["text"] == "Fix the squeaky door"
    assert [r["prompt"] for r in check["rows"]] == ["Which beans?", "What should be planted?"]


def test_rows_claim_only_inside_the_window_and_before_since(tmp_path, capsys):
    # The far row is nearest to the last prompt but too far off to claim it, and the near row
    # belongs to the prompt before --since.
    entries = [_user("2026-12-21T10:00:00Z", "Plant some beans", origin=HUMAN),
               _user("2026-12-21T10:10:00Z", "Fix the squeaky door", origin=HUMAN)]
    rows = ("garden:\n    - topic: {prompt: Beans, prompt_time: '2026-12-21T10:01:00Z'}\n"
            "attic:\n    - topic: {prompt: Dust, prompt_time: '2026-12-22T10:00:00Z'}\n")
    assert main(_busy(tmp_path, entries, rows) + ["--since", "2026-12-21T10:05:00Z", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert [p["text"] for p in result["check_by_meaning"]] == ["Fix the squeaky door"]
    assert [r["prompt"] for r in result["check_by_meaning"][0]["rows"]] == ["Beans"]
