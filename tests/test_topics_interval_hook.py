"""Tests for .claude/hooks/topics-interval.sh, the timed topics-page reminder.

Components
----------
- how: How is the timed reminder to refresh the topics page checked?
- how_parent: emc2p_tooling_tests
"""
import json
import os
import subprocess
import time
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "topics-interval.sh"
ORCH = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Skill", "input": {"skill": "orchestrate"}}]}}


def _run(payload):
    return subprocess.run(["bash", str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, check=False)


def _setup(tmp_path, *, age_s, orchestrate=True):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps(ORCH if orchestrate else {"type": "user"}) + "\n")
    page = tmp_path / "topics_page.html"
    page.write_text("x")
    old = time.time() - age_s
    os.utime(page, (old, old))
    return {"scratchpad_dir": str(tmp_path), "transcript_path": str(transcript)}


def test_prompts_when_page_older_than_ten_minutes(tmp_path):
    out = _run(_setup(tmp_path, age_s=11 * 60))
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["decision"] == "block"


def test_quiet_when_page_fresh(tmp_path):
    assert _run(_setup(tmp_path, age_s=60)).stdout.strip() == ""


def test_quiet_without_orchestrate(tmp_path):
    assert _run(_setup(tmp_path, age_s=3600, orchestrate=False)).stdout.strip() == ""


def test_quiet_when_no_page_built_yet(tmp_path):
    payload = _setup(tmp_path, age_s=3600)
    (tmp_path / "topics_page.html").unlink()
    assert _run(payload).stdout.strip() == ""


def test_quiet_on_its_own_continuation(tmp_path):
    payload = _setup(tmp_path, age_s=3600) | {"stop_hook_active": True}
    assert _run(payload).stdout.strip() == ""
