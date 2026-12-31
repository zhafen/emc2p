"""Check that every user prompt in a Claude Code transcript has a topic row.

Usage: uv run python apps/topic_audit/audit_topics.py [--discussions YAML]
       [--transcript JSONL] [--since ISO] [--window MINUTES] [--strict] [--json]

Reads the user's own prompts from a session transcript (default: the newest
``~/.claude/projects/*/*.jsonl``, subagent transcripts excluded) and the
``prompt_time`` of every ``topic``/``question`` row in discussions.yaml
(default ``docs/manifest/discussions.yaml``; read as plain YAML, no manifest
load). Each prompt falls in one of three groups:

- uncovered: no row's ``prompt_time`` is within the window (default 15
  minutes either side). Printed, and the exit code is 1.
- check by meaning: a row is within the window, but every such row is nearer
  in time to another prompt, so it may be about that one instead. Printed
  with the rows near it, for a reader to compare. Changes the exit code only
  with ``--strict``.
- claimed: some row has this prompt as the nearest one. Only counted.

Nearness in time is a hint, not proof: a claimed prompt can still lack a row
of its own when a row's ``prompt_time`` is off. In ``--json``, ``covered``
counts the last two groups together.

A genuine prompt is a ``user`` entry whose ``origin.kind`` is ``human``, or,
for transcripts without ``origin``, a non-meta ``user`` entry whose text is
not a tool result, compaction summary, hook/command wrapper or notification.
Messages sent mid-turn count too: ``queued_command`` attachments from a
human, and complete mid-turn notices the harness put at the end of a tool
result (see ``_midturn``). ``<system-reminder>`` blocks are stripped.

Prompts spoken on a voice call are marked ``(spoken)``: they are transcribed,
so may be misheard, and may be small talk. They come from messages the call's
assistant passed on, and from ``voice_call_talk`` entries for what it didn't.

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
# A whole notice: the marker alone on its line, the message, then the footer.
NOTICE = re.compile(
    rf"^(?:<system-reminder>\n)?{re.escape(MIDTURN)}\n((?:(?!{re.escape(MIDTURN)}).)*?)"
    r"\n\nThis is how Claude Code surfac[^\n]*(?:\n</system-reminder>)?", re.S | re.M)
# What marks a message as passed on from a voice call: a prefix or a reminder.
SPOKEN_PREFIX = re.compile(r"^Spoken on a voice call\b[^:\n]*:\s*")
SPOKEN_NOTE = "came from a voice call that the user started"
SPEAKER = re.compile(r"^(User|Claude) \(voice\):\s*")
# How far apart one utterance's record and its passed-on message can be.
RELAY_GAP = timedelta(minutes=5)
# How many nearby rows the printed report lists for a prompt to check.
ROWS_SHOWN = 5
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
    - how_parent: topic_rows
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


def _midturn(text, tool_output=""):
    """Yield the raw text of each mid-turn message the harness added to ``text``.

    The harness adds whole notices after the tool's own output, so only
    complete ones (marker alone on its line, message, footer) with nothing
    but notices after them count. Source code and quotes that hold the marker
    fail that. ``tool_output`` is the entry's separate record of what the tool
    itself returned, as JSON; a notice also found there was only quoted.

    Components
    ----------
    - how: How are messages sent while Claude works recovered?
    - how_parent: extract_prompts
    """
    for m in NOTICE.finditer(text):
        if NOTICE.sub("", text[m.end():]).strip():
            continue
        if json.dumps(f"{MIDTURN}\n{m[1]}", ensure_ascii=False)[1:-1] not in tool_output:
            yield m[1]


def _utterances(content):
    """Return what the user said in a ``voice_call_talk`` entry, one string per labelled line.

    Lines without a speaker label continue the one before; any above the
    first label are a header and are dropped, as is all Claude said.

    Components
    ----------
    - how: How are the spoken words of the user told apart from the replies on a call?
    - how_parent: extract_prompts
    """
    said, speaker = [], None
    for line in str(content or "").splitlines():
        label = SPEAKER.match(line)
        if label:
            speaker = label[1]
            line = line[label.end():]
            if speaker == "User":
                said.append(line)
        elif speaker == "User":
            said[-1] += "\n" + line
    return [t.strip() for t in said if t.strip()]


def _spoken_only(spoken, relayed):
    """Return the ``spoken`` prompts that no ``relayed`` prompt near in time repeats.

    A relayed message can join several utterances, so one of three words or
    more also counts as repeated when found inside it. Matched words are used
    up: the same thing said twice but passed on once leaves one.

    Components
    ----------
    - how: How is an utterance recorded twice counted once?
    - how_parent: extract_prompts
    """
    def words(text):
        return f" {' '.join(re.findall(r'\w+', text.lower()))} "

    left = [[r["time"], words(r["text"])] for r in relayed]
    only = []
    for p in sorted(spoken, key=lambda p: p["time"]):
        w = words(p["text"])
        for r in sorted(left, key=lambda r: abs(r[0] - p["time"])):
            near = min(abs(r[0] - p["time"]), abs(r[0] - p["recorded"])) <= RELAY_GAP
            if near and (w == r[1] or (len(w.split()) >= 3 and w in r[1])):
                r[1] = r[1].replace(w, " ", 1)
                break
        else:
            only.append({k: v for k, v in p.items() if k != "recorded"})
    return only


def extract_prompts(lines):
    """Return ``[{"time", "text", "source", "spoken"}]`` for the user's own prompts, in time order.

    ``lines`` is an iterable of JSONL lines. Mid-turn copies found in tool
    results are dropped when the same text was already seen as a prompt, and
    ``voice`` prompts (heard on a call) when they were also passed on.
    """
    prompts, seen, spoken = [], set(), {}

    def add(ts, raw, source):
        text = _clean(raw)
        relayed = SPOKEN_NOTE in raw or bool(SPOKEN_PREFIX.match(text))
        text = SPOKEN_PREFIX.sub("", text)
        key = re.sub(r"\s+", " ", text)[:200]
        if not ts or not text or key in seen:
            return
        seen.add(key)
        prompts.append({"time": parse_time(ts), "text": text, "source": source,
                        "spoken": relayed})

    pending = []
    for line in lines:
        try:
            e = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(e, dict):
            continue
        ts = e.get("timestamp")
        if e.get("type") == "system" and e.get("subtype") == "voice_call_talk":
            said_at = (e.get("origin") or {}).get("saidAt") or ts
            for text in _utterances(e.get("content")) if said_at else []:
                spoken[said_at, text] = {
                    "time": parse_time(said_at), "recorded": parse_time(ts or said_at),
                    "text": text, "source": "voice", "spoken": True}
            continue
        if e.get("type") == "attachment":
            a = e.get("attachment") or {}
            if (a.get("type") == "queued_command" and a.get("commandMode", "prompt") == "prompt"
                    and (a.get("origin") or {}).get("kind") == "human"):
                p = a.get("prompt")
                add(a.get("timestamp") or ts, p if isinstance(p, str) else " ".join(_texts(p)), "queued")
            continue
        if e.get("type") != "user":
            continue
        content = (e.get("message") or {}).get("content")
        for t in _tool_result_texts(content):
            if MIDTURN in t:
                own = json.dumps(e.get("toolUseResult"), ensure_ascii=False)
                pending += [(ts, m) for m in _midturn(t, own)]
        if e.get("isMeta") or e.get("isSynthetic") or e.get("isCompactSummary"):
            continue
        origin = e.get("origin")
        raw = "\n".join(_texts(content))
        text = _clean(raw)
        if not text and _has_image(content):
            raw = text = "[image]"
        if origin is not None:
            if (origin or {}).get("kind") == "human":
                add(ts, raw, "prompt")
        elif text and not text.startswith(NOT_PROMPT) and not any(
                c.get("type") == "tool_result" for c in content if isinstance(content, list)):
            add(ts, raw, "prompt")
    for ts, raw in pending:
        add(ts, raw, "midturn")
    prompts += _spoken_only(spoken.values(), [p for p in prompts if p["spoken"]])
    return sorted(prompts, key=lambda p: p["time"])


def topic_rows(data):
    """Return ``[{"time", "entity", "prompt"}]`` for each timed ``topic``/``question`` row, in time order.

    ``prompt`` is a question row's ``value`` when it has no ``prompt``.
    """
    found = []
    for entity, rows in (data or {}).items():
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            for kind in ("topic", "question"):
                value = row.get(kind)
                if isinstance(value, dict) and value.get("prompt_time"):
                    found.append({"time": parse_time(value["prompt_time"]), "entity": str(entity),
                                  "prompt": str(value.get("prompt") or value.get("value") or "")})
    return sorted(found, key=lambda r: r["time"])


def audit(prompts, rows, window_min=15, since=None):
    """Split ``prompts`` (at or after ``since``) into claimed, unclaimed and uncovered lists.

    Each row claims the one prompt nearest to it in time and within the
    window, among all prompts, those before ``since`` included. Several rows can claim one prompt, as one
    prompt often raises several topics. An unclaimed prompt has rows within
    the window, given nearest first under its ``rows`` key, but none claims it.
    """
    window = timedelta(minutes=window_min)
    nearest = [(min(range(len(prompts)), key=lambda i: abs(prompts[i]["time"] - r["time"])), r)
               for r in rows if prompts]
    claims = {i for i, r in nearest if abs(prompts[i]["time"] - r["time"]) <= window}
    claimed, unclaimed, uncovered = [], [], []
    for i, p in enumerate(prompts):
        if since and p["time"] < since:
            continue
        near = sorted((r for r in rows if abs(r["time"] - p["time"]) <= window),
                      key=lambda r: abs(r["time"] - p["time"]))
        if not near:
            uncovered.append(p)
        elif i in claims:
            claimed.append(p)
        else:
            unclaimed.append({**p, "rows": near})
    return claimed, unclaimed, uncovered


def newest_transcript(root=Path.home() / ".claude" / "projects"):
    """Return the most recently modified top-level session transcript, or None.

    Subagent transcripts (under a ``subagents`` directory or named
    ``agent-*.jsonl``) are skipped.
    """
    found = [p for p in root.glob("*/*.jsonl")
             if "subagents" not in p.parts and not p.name.startswith("agent-")]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def _line(item, text, mark=""):
    """Return one report line: the time of ``item``, then ``text`` cut to one short line.

    Components
    ----------
    - how: How is a long prompt kept readable in the printed report?
    - how_parent: audit_topics.main
    """
    return f"{item['time']:%Y-%m-%dT%H:%M:%SZ}  {mark}" + re.sub(r"\s+", " ", text)[:120]


def _as_json(item):
    """Return a prompt or row as JSON-ready data, times as ISO strings.

    Components
    ----------
    - how: How do other programs read the prompts and rows found?
    - how_parent: audit_topics.main
    """
    out = {**item, "time": item["time"].isoformat()}
    if "rows" in item:
        out["rows"] = [_as_json(r) for r in item["rows"]]
    return out


def main(argv=None):
    """Run the audit from the command line; return the exit code."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--discussions", default="docs/manifest/discussions.yaml")
    ap.add_argument("--transcript")
    ap.add_argument("--since", type=parse_time)
    ap.add_argument("--window", type=float, default=15)
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 also when there are prompts to check by meaning")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = Path(args.transcript) if args.transcript else newest_transcript()
    if path is None:
        ap.error("no transcript found; pass --transcript")
    with open(path, encoding="utf-8") as f:
        prompts = extract_prompts(f)
    rows = topic_rows(yaml.safe_load(Path(args.discussions).read_text(encoding="utf-8")))
    claimed, unclaimed, uncovered = audit(prompts, rows, args.window, args.since)
    covered = len(claimed) + len(unclaimed)
    total = covered + len(uncovered)
    if args.json:
        print(json.dumps({
            "transcript": str(path), "prompts": total, "covered": covered,
            "uncovered": [_as_json(p) for p in uncovered],
            "check_by_meaning": [_as_json(p) for p in unclaimed]}, indent=2))
    else:
        for p in uncovered:
            print(_line(p, p["text"], "(spoken) " * p["spoken"]))
        if unclaimed:
            print("\nCheck by meaning (each row near these is nearer to another prompt):")
        for p in unclaimed:
            print(_line(p, p["text"], "(spoken) " * p["spoken"]))
            for r in p["rows"][:ROWS_SHOWN]:
                print("    row " + _line(r, r["prompt"], f"{r['entity']}: "))
            if len(p["rows"]) > ROWS_SHOWN:
                print(f"    and {len(p['rows']) - ROWS_SHOWN} more row(s) in the window")
        print(f"{len(uncovered)} of {total} prompt(s) uncovered, {len(unclaimed)} to check by meaning "
              f"(window ±{args.window:g} min, {len(rows)} topic row time(s), {path})")
    return 1 if uncovered or (args.strict and unclaimed) else 0


if __name__ == "__main__":
    sys.exit(main())
