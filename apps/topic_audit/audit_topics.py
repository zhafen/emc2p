"""Check that every user prompt in a Claude Code transcript has a topic row.

Usage: uv run python apps/topic_audit/audit_topics.py [--discussions YAML]
       [--transcript JSONL] [--since ISO] [--window MINUTES] [--json]

Reads the user's own prompts from a session transcript (default: the newest
``~/.claude/projects/*/*.jsonl``, subagent transcripts excluded) and the
``prompt_time`` of every ``topic``/``question`` row in discussions.yaml
(default ``docs/manifest/discussions.yaml``; read as plain YAML, no manifest
load). A prompt is covered when some row's ``prompt_time`` falls within
``[prompt - window, prompt + window]`` (default 15 minutes), so one row can
cover several prompts. Prints each uncovered prompt and a summary, and exits
1 if any prompt is uncovered, 0 otherwise.

A genuine prompt is a ``user`` entry whose ``origin.kind`` is ``human``, or,
for transcripts without ``origin``, a non-meta ``user`` entry whose text is
not a tool result, compaction summary, hook/command wrapper or notification.
Messages sent mid-turn count too: ``queued_command`` attachments from a
human, and text after "The user sent a new message while you were working:"
inside tool results. ``<system-reminder>`` blocks are stripped.

Components
----------
- how: How is each recorded conversation prompt matched to a discussions row?
- how_parent: emc2p_architecture_manifest
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

MIDTURN = "The user sent a new message while you were working:"
# Text that opens a non-prompt user entry (wrappers, notices, summaries).
NOT_PROMPT = ("<task-notification>", "<command-", "<local-command-", "Stop hook feedback",
              "[Request interrupted", "This session is being continued",
              "Another Claude session sent a message", "Base directory for this skill",
              "<artifact-content-authored-by-others/>", "Caveat:")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def parse_time(value):
    """Parse an ISO 8601 timestamp (``Z`` allowed) into an aware UTC datetime.

    Naive times are taken as UTC.
    

    Components
    ----------
    - how: How are row and transcript times compared on one clock?
    - how_parent: topic_times
    """
    t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _clean(text):
    return REMINDER.sub("", text).strip()


def _texts(content):
    """Return the plain text parts of a message's content, tool results excluded.

    Components
    ----------
    - how: How are the typed words of a message pulled apart from images and tool output?
    - how_parent: extract_prompts
    """
    if isinstance(content, str):
        return [content]
    return [c.get("text", "") for c in content or [] if c.get("type") == "text"]


def _has_image(content):
    return isinstance(content, list) and any(c.get("type") == "image" for c in content)


def _tool_result_texts(content):
    """Yield every text string nested inside a message's tool results.

    Components
    ----------
    - how: How is text inside tool output reached?
    - how_parent: extract_prompts
    """
    for c in content if isinstance(content, list) else []:
        if c.get("type") != "tool_result":
            continue
        inner = c.get("content")
        for part in [inner] if isinstance(inner, str) else inner or []:
            yield part if isinstance(part, str) else part.get("text", "")


def _midturn(text):
    """Extract the user's text from each mid-turn message notice in ``text``.

    Components
    ----------
    - how: How are messages sent while Claude works recovered?
    - how_parent: extract_prompts
    """
    for chunk in text.split(MIDTURN)[1:]:
        msg = re.split(r"\n\n(?:This is how Claude Code surfac|<system-reminder>)", chunk)[0]
        if msg.strip():
            yield _clean(msg)


def extract_prompts(lines):
    """Return ``[{"time", "text", "source"}]`` for the user's own prompts, in time order.

    ``lines`` is an iterable of JSONL lines. Mid-turn copies found in tool
    results are dropped when the same text was already seen as a prompt.
    """
    prompts, seen = [], set()

    def add(ts, text, source):
        key = re.sub(r"\s+", " ", text)[:200]
        if not ts or not text or key in seen:
            return
        seen.add(key)
        prompts.append({"time": parse_time(ts), "text": text, "source": source})

    pending = []
    for line in lines:
        try:
            e = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(e, dict):
            continue
        ts = e.get("timestamp")
        if e.get("type") == "attachment":
            a = e.get("attachment") or {}
            if (a.get("type") == "queued_command" and a.get("commandMode", "prompt") == "prompt"
                    and (a.get("origin") or {}).get("kind") == "human"):
                p = a.get("prompt")
                text = _clean(p if isinstance(p, str) else " ".join(_texts(p)))
                add(a.get("timestamp") or ts, text, "queued")
            continue
        if e.get("type") != "user":
            continue
        content = (e.get("message") or {}).get("content")
        for t in _tool_result_texts(content):
            pending += [(ts, m) for m in _midturn(t)]
        if e.get("isMeta") or e.get("isSynthetic") or e.get("isCompactSummary"):
            continue
        origin = e.get("origin")
        text = _clean("\n".join(_texts(content)))
        if not text and _has_image(content):
            text = "[image]"
        if origin is not None:
            if (origin or {}).get("kind") == "human":
                add(ts, text, "prompt")
        elif text and not text.startswith(NOT_PROMPT) and not any(
                c.get("type") == "tool_result" for c in content if isinstance(content, list)):
            add(ts, text, "prompt")
    for ts, text in pending:
        add(ts, text, "midturn")
    return sorted(prompts, key=lambda p: p["time"])


def topic_times(data):
    """Return the ``prompt_time`` of every ``topic``/``question`` row in discussions data."""
    times = []
    for rows in (data or {}).values():
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            for kind in ("topic", "question"):
                value = row.get(kind)
                if isinstance(value, dict) and value.get("prompt_time"):
                    times.append(parse_time(value["prompt_time"]))
    return sorted(times)


def audit(prompts, times, window_min=15, since=None):
    """Split ``prompts`` (at or after ``since``) into covered and uncovered lists."""
    window = timedelta(minutes=window_min)
    covered, uncovered = [], []
    for p in prompts:
        if since and p["time"] < since:
            continue
        hit = any(abs(t - p["time"]) <= window for t in times)
        (covered if hit else uncovered).append(p)
    return covered, uncovered


def newest_transcript(root=Path.home() / ".claude" / "projects"):
    """Return the most recently modified top-level session transcript, or None.

    Subagent transcripts (under a ``subagents`` directory or named
    ``agent-*.jsonl``) are skipped.
    """
    found = [p for p in root.glob("*/*.jsonl")
             if "subagents" not in p.parts and not p.name.startswith("agent-")]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def main(argv=None):
    """Run the audit from the command line; return the exit code."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--discussions", default="docs/manifest/discussions.yaml")
    ap.add_argument("--transcript")
    ap.add_argument("--since", type=parse_time)
    ap.add_argument("--window", type=float, default=15)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = Path(args.transcript) if args.transcript else newest_transcript()
    if path is None:
        ap.error("no transcript found; pass --transcript")
    with open(path, encoding="utf-8") as f:
        prompts = extract_prompts(f)
    times = topic_times(yaml.safe_load(Path(args.discussions).read_text(encoding="utf-8")))
    covered, uncovered = audit(prompts, times, args.window, args.since)
    total = len(covered) + len(uncovered)
    if args.json:
        print(json.dumps({
            "transcript": str(path), "prompts": total, "covered": len(covered),
            "uncovered": [{"time": p["time"].isoformat(), "source": p["source"],
                           "text": p["text"]} for p in uncovered]}, indent=2))
    else:
        for p in uncovered:
            snippet = re.sub(r"\s+", " ", p["text"])[:120]
            print(f"{p['time']:%Y-%m-%dT%H:%M:%SZ}  {snippet}")
        print(f"{len(uncovered)} of {total} prompt(s) uncovered "
              f"(window ±{args.window:g} min, {len(times)} topic row time(s), {path})")
    return 1 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main())
