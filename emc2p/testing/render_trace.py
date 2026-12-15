"""Render a live-test session trace (the `.jsonl` a `trace_dir`-configured
session writes) into a readable, self-contained HTML report: one entry
per turn, tool calls paired with their results, errors flagged.

Normalizes the two trace shapes session drivers write into one common
`Turn` sequence before rendering, detected per event rather than once
for the whole file (see `parse_trace`'s own docstring for why a single
file can mix both):

- `mcp_client_session.py`'s flat format (`driver="mcp_client"`, and any
  nested in-process call sharing a `trace_path` via `run_tool_calling_loop`).
- The raw Anthropic Messages `stream-json` protocol `headless_session.py`
  passes through verbatim (`driver="claude"`/`"copilot"`) -- a `tool_use`
  block's result arrives in a *later* event, correlated by `tool_use_id`.

Any base64-encoded-JSON tool-call argument (e.g. story-simulator's own
`resume_token`) is decoded and shown alongside the raw call -- generic,
not keyed to any one project's token format.

CLI: `uv run python -m emc2p.testing.render_trace trace.jsonl -o report.html`
Library: `parse_trace()`/`render_html()`.

Components
----------
- how: How is a live session's trace read and shown?
- how_parent: emc2p_live_testing_kit
"""

from __future__ import annotations

import argparse
import base64
import binascii
import dataclasses
import html
import json
import sys
from pathlib import Path
from typing import Any, Iterator


@dataclasses.dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] | str
    # (label, decoded value) pairs -- any argument value that turned out
    # to be base64-encoded JSON, decoded for display alongside the raw call.
    decoded: list[tuple[str, Any]] = dataclasses.field(default_factory=list)
    # A native subagent's own turns, if this tool_use spawned one (see
    # render_trace_follows_task_notification / _attach_subagent_subtrace) --
    # None for an ordinary tool call that never spawned a subagent.
    subtrace: "list[Turn] | None" = None


@dataclasses.dataclass
class Turn:
    kind: str  # "user" | "assistant" | "tool_result" | "system" | "final"
    text: str = ""
    tool_calls: list[ToolCall] = dataclasses.field(default_factory=list)
    tool_name: str = ""
    is_error: bool = False
    # Who produced this turn, e.g. "keyed_subagent" -- set only when the
    # writer (see `run_tool_calling_loop`'s own `trace_actor`) stamped an
    # explicit "actor" key on the event; "" for an ordinary top-level
    # session turn or an older trace written before this field existed.
    # Deliberately not inferred from tool-name conventions (an MCP
    # dispatch prefix versus a bare name) -- that was a reader-side guess,
    # not something the trace itself stated.
    actor: str = ""
    # *Why* this turn happened, e.g. "resolve_event" vs. "plan_events" --
    # a caller-supplied label for which of possibly several call sites
    # produced the prompt this turn is answering (see `run_tool_calling_loop`'s
    # own `trace_origin`). Distinct from `actor` (who is answering):
    # a single actor can serve requests from several different origins.
    # "" when the writer didn't stamp one.
    origin: str = ""


# ─── Parsing ──────────────────────────────────────────────────────────


def parse_trace(path: Path) -> list[Turn]:
    """Read a trace file and return its turns, oldest first.

    Detected per event, not once for the whole file: a nested in-process
    call (e.g. a keyed_subagent-style responder's own
    `run_tool_calling_loop`) writes `mcp_client_session.py`'s flat
    "simple format" via its own `trace_path` even when the surrounding
    session is itself real Anthropic stream-json (`driver="claude"`/
    `"copilot"`) -- see `single_shared_trace_file` -- so one file can
    genuinely mix both shapes, not just be one or the other. An
    unparseable line is skipped, not fatal.

    Components
    ----------
    - how: How is a trace file read?
    """
    lines = [line for line in path.read_text().splitlines() if line.strip()]
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return _normalize_events(events)


def iter_tool_calls(turns: list[Turn]) -> Iterator[ToolCall]:
    """Yield every `ToolCall` in `turns`, recursing into each one's own
    `subtrace` (a native subagent's own turns, or an actor like
    keyed_subagent sharing this trace_path -- see `Turn.actor`/`origin`).

    A caller checking "did tool X get called anywhere in this trace"
    needs this, not `[tc for t in turns for tc in t.tool_calls]`: that
    flat form only sees a top-level call's own immediate tool_calls,
    silently missing anything nested one level down inside a subtrace --
    exactly where a keyed_subagent-style responder's own calls live.

    Components
    ----------
    - how: How are all tool calls listed, subagents included?
    """
    for turn in turns:
        for tc in turn.tool_calls:
            yield tc
            if tc.subtrace:
                yield from iter_tool_calls(tc.subtrace)


def _is_simple_format_event(event: dict[str, Any]) -> bool:
    """True for `mcp_client_session.py`'s own flat shape, false for a raw
    Anthropic stream-json event -- the two are told apart by whether
    "message" is present as a dict, the one field the flat format never has.

    Components
    ----------
    - how_parent: emc2p_trace_normalizing
    """
    return event.get("type") in ("user", "assistant", "tool_result") and not isinstance(
        event.get("message"), dict
    )


def _simple_format_turn(event: dict[str, Any]) -> Turn | None:
    """One `mcp_client_session.py`-shaped event -> `Turn`, or None for an
    unrecognized `type` (mirrors `_normalize_events`'s own anthropic-side
    tolerance of events it doesn't handle).

    Components
    ----------
    - how_parent: emc2p_trace_normalizing
    """
    kind = event.get("type")
    actor = event.get("actor") or ""
    origin = event.get("origin") or ""
    if kind == "user":
        return Turn(kind="user", text=event.get("content") or "", actor=actor, origin=origin)
    if kind == "assistant":
        tool_calls = []
        for tc in event.get("tool_calls") or []:
            args = _try_parse_json(tc.get("arguments", "")) or tc.get("arguments", "")
            tool_calls.append(ToolCall(name=tc.get("name", ""), arguments=args, decoded=_decode_blobs(args)))
        return Turn(
            kind="assistant", text=event.get("content") or "", tool_calls=tool_calls, actor=actor, origin=origin
        )
    if kind == "tool_result":
        return Turn(
            kind="tool_result",
            text=str(event.get("content", "")),
            tool_name=event.get("name", ""),
            is_error=bool(event.get("is_error")),
            actor=actor,
            origin=origin,
        )
    return None


def _normalize_events(events: list[dict[str, Any]]) -> list[Turn]:
    """Turn a possibly-mixed event stream into `Turn`s, oldest first.

    `tool_names` maps `tool_use` id to name, since a stream-json
    `tool_result` block only carries the id. `tool_calls_by_id` maps that
    same id to the actual `ToolCall` object built for it, so a later
    `task_notification` event (see `_attach_subagent_subtrace`) can attach
    a native subagent's own turns directly onto it.

    A writer sharing this trace_path from *inside* an outer tool call --
    e.g. keyed_subagent's own nested `run_tool_calling_loop`, dispatched
    while the outer `advance_simulation` call is still awaiting its own
    result -- interleaves its "actor"-stamped events into this same flat
    file, in between that outer call and its eventual result (the outer
    dispatch doesn't return, and so can't write its own result event,
    until the nested call finishes). Left flat, a reader sees the outer
    call followed immediately by a long, unrelated exchange and no result
    in sight, which reads as the result having gone missing rather than
    just being much further down. `emit` buffers a contiguous run of
    actor-stamped turns and, once the file returns to unstamped ("host")
    events, attaches them as `subtrace` on whichever host ToolCall was
    still awaiting its result when the run began -- tracked via
    `pending_tool_calls`, a FIFO queue of not-yet-resulted host
    ToolCalls (safe because a dispatch loop always awaits one tool's
    result before issuing the next, so at most the head of this queue is
    ever actually in flight). This gives an actor's nested exchange the
    same "subagent trace" nesting `_attach_subagent_subtrace` already
    gives a native subagent's own turns, so the outer call's result
    renders right after its call either way.

    Components
    ----------
    - how_parent: emc2p_trace_normalizing
    """
    turns: list[Turn] = []
    tool_names: dict[str, str] = {}
    tool_calls_by_id: dict[str, ToolCall] = {}
    pending_tool_calls: list[ToolCall] = []
    actor_buffer: list[Turn] = []

    def flush_actor_buffer() -> None:
        # No host ToolCall was actually awaiting this run (e.g. a trace
        # that's nothing but a nested exchange, no outer call at all) --
        # fall back to surfacing the turns directly rather than silently
        # dropping them.
        nonlocal actor_buffer
        if not actor_buffer:
            return
        if pending_tool_calls:
            pending_tool_calls[0].subtrace = actor_buffer
        else:
            turns.extend(actor_buffer)
        actor_buffer = []

    def emit(turn: Turn) -> None:
        if turn.actor:
            actor_buffer.append(turn)
            return
        flush_actor_buffer()
        turns.append(turn)
        pending_tool_calls.extend(turn.tool_calls)
        if turn.kind == "tool_result" and pending_tool_calls:
            pending_tool_calls.pop(0)

    for event in events:
        if _is_simple_format_event(event):
            turn = _simple_format_turn(event)
            if turn is not None:
                emit(turn)
            continue
        etype = event.get("type")
        if etype == "result":
            emit(Turn(kind="final", text=str(event.get("result", ""))))
            continue
        if etype == "system" and event.get("subtype") == "task_notification":
            _attach_subagent_subtrace(event, tool_calls_by_id)
            continue
        message = event.get("message")
        if etype == "system" or message is None:
            continue
        content = message.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        if etype == "assistant":
            text_parts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
            tool_calls = []
            for b in blocks:
                if b.get("type") != "tool_use":
                    continue
                tool_use_id = b.get("id", "")
                tool_names[tool_use_id] = b.get("name", "")
                args = b.get("input") or {}
                tool_call = ToolCall(name=b.get("name", ""), arguments=args, decoded=_decode_blobs(args))
                tool_calls_by_id[tool_use_id] = tool_call
                tool_calls.append(tool_call)
            emit(Turn(kind="assistant", text="\n".join(p for p in text_parts if p), tool_calls=tool_calls))
        elif etype == "user":
            for b in blocks:
                if b.get("type") == "tool_result":
                    result_content = b.get("content")
                    if isinstance(result_content, list):
                        result_text = "\n".join(
                            part.get("text", "") for part in result_content if part.get("type") == "text"
                        )
                    else:
                        result_text = str(result_content or "")
                    emit(
                        Turn(
                            kind="tool_result",
                            text=result_text,
                            tool_name=tool_names.get(b.get("tool_use_id", ""), ""),
                            is_error=bool(b.get("is_error")),
                        )
                    )
                elif b.get("type") == "text" and b.get("text"):
                    emit(Turn(kind="user", text=b["text"]))
    # The file can end mid-nested-run (e.g. a trace captured while its
    # session was still live) -- flush whatever's left rather than
    # dropping it.
    flush_actor_buffer()
    return turns


def _attach_subagent_subtrace(event: dict[str, Any], tool_calls_by_id: dict[str, ToolCall]) -> None:
    """A `task_notification` event names the `tool_use_id` that spawned a
    native subagent (the connected CLI's own "Agent" tool) and an
    `output_file` holding that subagent's own isSidechain-tagged turns --
    confirmed by tests/test_native_subagent_sidechain.py (story-simulator).
    Attach the parsed result onto the matching
    ToolCall's own `subtrace`, so a renderer can show it nested exactly
    the way a keyed_subagent call's own subtrace would be.

    Silently does nothing if the notification doesn't name a tool_use_id
    this stream actually saw, or if the output_file it names doesn't
    exist -- a trace reader should never crash just because a subagent's
    own output happened to be cleaned up or was never captured.

    Components
    ----------
    - how_parent: emc2p_trace_normalizing
    """
    tool_call = tool_calls_by_id.get(event.get("tool_use_id"))
    output_file = event.get("output_file")
    if tool_call is None or not output_file:
        return
    output_path = Path(output_file)
    if not output_path.exists():
        return
    sub_events: list[dict[str, Any]] = []
    for line in output_path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            sub_events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    tool_call.subtrace = _normalize_events(sub_events)


def _try_parse_json(value: Any) -> Any:
    if not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None


def _decode_blobs(value: Any, path: str = "") -> list[tuple[str, Any]]:
    """Recursively find every string leaf in `value` that's base64-encoded
    JSON, and return (dotted-path, decoded-value) for each.

    Components
    ----------
    - how_parent: emc2p_trace_rendering
    """
    found: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            found.extend(_decode_blobs(v, f"{path}.{k}" if path else k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            found.extend(_decode_blobs(v, f"{path}[{i}]"))
    elif isinstance(value, str) and len(value) >= 24:
        try:
            decoded_bytes = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
            decoded = json.loads(decoded_bytes.decode("utf-8"))
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return found
        if isinstance(decoded, (dict, list)):
            found.append((path, decoded))
    return found


# ─── Rendering ────────────────────────────────────────────────────────

_STEP_LABELS = {
    "user": "user",
    "assistant": "assistant",
    "tool_result": "tool result",
    "final": "final result",
}


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=False)


def _render_decoded_value(value: Any) -> str:
    """Paragraphs for a list of strings (the common "prior free-text
    answers" shape); indented JSON otherwise.

    Components
    ----------
    - how_parent: emc2p_trace_rendering
    """
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        return "".join(f"<p>{_esc(v)}</p>" for v in value)
    return f"<pre>{_esc(json.dumps(value, indent=2))}</pre>"


def _render_tool_call(tc: ToolCall) -> str:
    args_text = tc.arguments if isinstance(tc.arguments, str) else json.dumps(tc.arguments, indent=2)
    parts = [
        '<div class="tool-call">',
        f'<div class="tool-call-name">→ <span class="tool-name">{_esc(tc.name)}</span></div>',
        '<details class="blob"><summary>arguments</summary>',
        f'<div class="blob-content"><pre>{_esc(args_text)}</pre></div></details>',
    ]
    for label, decoded in tc.decoded:
        where = f" ({_esc(label)})" if label else ""
        parts.append(
            f'<details class="blob"><summary>decoded payload{where}</summary>'
            f'<div class="blob-content">{_render_decoded_value(decoded)}</div></details>'
        )
    if tc.subtrace:
        # A native subagent's own turns (attached by
        # _attach_subagent_subtrace) never carry an actor -- only a
        # nested in-process call sharing this trace_path (e.g.
        # keyed_subagent) does -- so use its name here when there is one,
        # falling back to the generic label otherwise.
        actors = {t.actor for t in tc.subtrace if t.actor}
        origins = {t.origin for t in tc.subtrace if t.origin}
        actor_label = next(iter(actors)) if len(actors) == 1 else "subagent"
        label = f"{actor_label} ({next(iter(origins))}) trace" if len(origins) == 1 else f"{actor_label} trace"
        # Open by default, unlike "arguments"/"decoded payload" above --
        # a nested exchange (a native subagent's own turns, or an actor
        # like keyed_subagent sharing this trace_path) is usually the
        # actual substance of what happened during this call, not
        # optional inspection detail. Collapsed, it reads as if nothing
        # happened between the call and its result.
        parts.append(
            f'<details class="blob" open><summary>{_esc(label)}</summary>'
            f'<div class="blob-content subtrace-content"><ol class="timeline">{_render_steps(tc.subtrace)}</ol></div></details>'
        )
    parts.append("</div>")
    return "".join(parts)


def _render_steps(turns: list[Turn]) -> str:
    """The `<li>` items for one turn sequence -- shared by the top-level
    timeline and, recursively, by any nested subagent subtrace.

    Components
    ----------
    - how_parent: emc2p_trace_rendering
    """
    step_html: list[str] = []
    for i, turn in enumerate(turns, start=1):
        css_kind = "err" if turn.is_error else turn.kind
        kind_label = _STEP_LABELS.get(turn.kind, turn.kind)
        body = [f'<div class="step-kind">{_esc(kind_label)}'
                + (f' · <span class="tool-name">{_esc(turn.tool_name)}</span>' if turn.tool_name else "")
                + (f' <span class="actor-tag">{_esc(turn.actor)}</span>' if turn.actor else "")
                + (f' <span class="origin-tag">{_esc(turn.origin)}</span>' if turn.origin else "")
                + "</div>"]
        if turn.text:
            body.append(f'<div class="step-text">{_esc(turn.text)}</div>')
        for tc in turn.tool_calls:
            body.append(_render_tool_call(tc))
        step_html.append(
            f'<li class="step {css_kind}"><div class="step-num">{i}</div>'
            f'<div class="step-body">{"".join(body)}</div></li>'
        )
    return "".join(step_html)


def render_html(turns: list[Turn], *, title: str, source_label: str, driver: str | None = None) -> str:
    n_errors = sum(1 for t in turns if t.kind == "tool_result" and t.is_error)
    n_tool_calls = sum(len(t.tool_calls) for t in turns)

    return f"""<title>{_esc(title)}</title>
<style>
{_CSS}
</style>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Manrope:wght@500;600;700;800&family=IBM+Plex+Mono:wght@400;500;600&display=swap">
<div class="page">
  <header class="report-head">
    <div class="eyebrow">rendered live-test trace</div>
    <h1>{_esc(title)}</h1>
    <div class="meta-row">
      {f'<span class="pill">driver: {_esc(driver)}</span>' if driver else ''}
      <span class="pill mono-pill">{_esc(source_label)}</span>
      <span class="pill">{len(turns)} entries</span>
      <span class="pill">{n_tool_calls} tool calls</span>
      {f'<span class="pill fail">{n_errors} error{"s" if n_errors != 1 else ""}</span>' if n_errors else ''}
    </div>
  </header>
  <section>
    <ol class="timeline">
      {_render_steps(turns)}
    </ol>
  </section>
</div>
"""


_CSS = """
:root {
  --bg: #f5f6f9; --surface: #ffffff; --surface-2: #edeff4; --border: #dde1ea;
  --text: #1b212c; --text-muted: #5b6577; --accent: #3552d1;
  --ok: #1f9d63; --ok-soft: #e6f7ee; --err: #b8342f; --err-soft: #fdeceb;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #12151c; --surface: #1a1f29; --surface-2: #212734; --border: #2c3444;
    --text: #e6e9f0; --text-muted: #98a1b3; --accent: #8fa0ff;
    --ok: #4ade9a; --ok-soft: #17281f; --err: #ff8078; --err-soft: #331d1e;
  }
}
:root[data-theme="dark"] {
  --bg: #12151c; --surface: #1a1f29; --surface-2: #212734; --border: #2c3444;
  --text: #e6e9f0; --text-muted: #98a1b3; --accent: #8fa0ff;
  --ok: #4ade9a; --ok-soft: #17281f; --err: #ff8078; --err-soft: #331d1e;
}
* { box-sizing: border-box; }
body { background: var(--bg); color: var(--text); font-family: 'Manrope', ui-sans-serif, system-ui, sans-serif; line-height: 1.5; }
.page { max-width: 860px; margin: 0 auto; padding: 48px 24px 96px; }
header.report-head { display: flex; flex-direction: column; gap: 10px; margin-bottom: 32px; padding-bottom: 28px; border-bottom: 1px solid var(--border); }
.eyebrow { font-size: 12.5px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--text-muted); }
h1 { font-size: 26px; font-weight: 800; letter-spacing: -0.01em; margin: 0; text-wrap: balance; word-break: break-word; }
.meta-row { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 6px; }
.pill { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 5px 12px; font-size: 13px; font-weight: 600; border: 1px solid var(--border); background: var(--surface); color: var(--text-muted); }
.pill.fail { background: var(--err-soft); border-color: transparent; color: var(--err); }
.pill.mono-pill { font-family: 'IBM Plex Mono', ui-monospace, monospace; font-weight: 500; word-break: break-all; }
.timeline { list-style: none; margin: 0; padding: 0; position: relative; }
.timeline::before { content: ""; position: absolute; left: 17px; top: 8px; bottom: 8px; width: 1px; background: var(--border); }
.step { position: relative; padding-left: 48px; margin-bottom: 18px; }
.step:last-child { margin-bottom: 0; }
.step-num { position: absolute; left: 0; top: 0; width: 34px; height: 34px; border-radius: 50%; background: var(--surface); border: 1px solid var(--border); display: flex; align-items: center; justify-content: center; font-family: 'IBM Plex Mono', ui-monospace, monospace; font-size: 13px; font-weight: 600; color: var(--text-muted); }
.step.assistant .step-num { color: var(--accent); border-color: color-mix(in srgb, var(--accent) 40%, var(--border)); }
.step.err .step-num { color: var(--err); border-color: color-mix(in srgb, var(--err) 45%, var(--border)); background: var(--err-soft); }
.step.tool_result .step-num { color: var(--ok); border-color: color-mix(in srgb, var(--ok) 45%, var(--border)); background: var(--ok-soft); }
.step-body { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
.step-kind { font-size: 11.5px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--text-muted); margin-bottom: 6px; }
.step-kind .tool-name { text-transform: none; letter-spacing: 0; }
.actor-tag { display: inline-block; text-transform: none; letter-spacing: 0; font-weight: 700; font-size: 10.5px; padding: 1px 8px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--border); color: var(--accent); }
.origin-tag { display: inline-block; text-transform: none; letter-spacing: 0; font-weight: 600; font-size: 10.5px; padding: 1px 8px; border-radius: 999px; background: transparent; border: 1px dashed var(--border); color: var(--text-muted); }
.tool-name { font-family: 'IBM Plex Mono', ui-monospace, monospace; color: var(--accent); }
.step.err .tool-name { color: var(--err); }
.step-text { font-size: 14.5px; white-space: pre-wrap; word-break: break-word; }
.tool-call { margin-top: 8px; }
.tool-call-name { font-size: 13.5px; margin-bottom: 4px; }
details.blob { margin-top: 8px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-2); }
details.blob > summary { cursor: pointer; padding: 7px 12px; font-size: 12px; font-weight: 600; color: var(--text-muted); list-style: none; }
details.blob > summary::-webkit-details-marker { display: none; }
details.blob > summary::before { content: "▸ "; }
details.blob[open] > summary::before { content: "▾ "; }
.blob-content { padding: 0 14px 12px; font-family: 'IBM Plex Mono', ui-monospace, monospace; font-size: 12.5px; color: var(--text); max-height: 340px; overflow-y: auto; }
/* A nested exchange (subagent/keyed_subagent) can run to hundreds of
   turns -- arguments/decoded-payload blobs above stay compact, but this
   one gets a much taller scrolling window so a reader can actually
   browse it instead of scrolling a few lines at a time. */
.blob-content.subtrace-content { max-height: 1400px; font-size: 13.5px; }
.blob-content pre { margin: 0; white-space: pre-wrap; word-break: break-word; }
.blob-content p { margin: 0 0 .8em; font-family: 'Manrope', sans-serif; white-space: pre-wrap; }
.blob-content p:last-child { margin-bottom: 0; }
"""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Render a live-test session trace to an HTML report.")
    parser.add_argument("trace_path", type=Path, help="Path to the .jsonl trace file.")
    parser.add_argument("--output", "-o", type=Path, default=None, help="Write HTML here instead of stdout.")
    parser.add_argument("--title", default=None, help="Report title (default: the trace file's own name).")
    parser.add_argument(
        "--driver",
        default=None,
        help="The outer session's driver (e.g. 'mcp_client', 'claude', 'copilot') -- "
        "not recoverable from the trace file's own content, so the caller supplies it.",
    )
    args = parser.parse_args(argv)

    turns = parse_trace(args.trace_path)
    title = args.title or args.trace_path.stem
    output = render_html(turns, title=title, source_label=str(args.trace_path), driver=args.driver)

    if args.output:
        args.output.write_text(output)
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        print(output)


if __name__ == "__main__":
    main()
