# CLAUDE.md - AI Assistant Instructions for emc2p

See README.md for what this project is and its development basics
(`uv`, `uv run pytest`, the `.githooks` pre-commit hook).

## Commit and push immediately, don't batch or wait for a prompt

Commit (and push) each meaningful change as soon as it's made, rather
than batching several turns' edits together or waiting for explicit
go-ahead first. This project is worked on primarily through ephemeral
cloud/remote sessions now, not long-running local ones -- uncommitted
work sitting in a container risks being lost outright when it's
reclaimed, and diff-based tooling (e.g. the `PreToolUse` hooks in
`.claude/hooks/`) is keyed off git's own state, so batching multiple
turns' changes into one eventual commit can also cause such a check to
silently miss what actually changed turn-by-turn.

## Three test tiers, by cost

- `uv run pytest` (default, no flags) -- fast (~20s). Tests that go
  through the real load_manifest/from_manifest pipeline (Hamilton driver
  construction dominates regardless of manifest size), spin up a real
  MCP-server subprocess, or otherwise individually take 1s+ are marked
  `slow` and excluded by default (see the `slow` marker in
  pyproject.toml). Use this while iterating before a commit.
- `uv run pytest -m "not live"` -- the full suite, `slow` tests included
  but `live` excluded. This is also what CI runs. Run this before merging
  a PR, or after touching something with genuinely broad reach (a
  `registry.py`/`utils.py` helper, a builtins component schema, a base
  class most tests construct through, or anything in `load_manifest.py`/
  `export_manifest.py`'s shared dataflow plumbing). Passing `-m` on the
  command line fully replaces the default marker filter from `addopts`,
  so this isn't additive with "not slow and not live" -- it's a
  completely separate expression that happens to still exclude live.
- `uv run pytest -m live` -- the live-model tests, a separate axis from
  slow/full entirely (real API calls, cost real usage, flaky by nature).
  Run these deliberately and sparingly, never as a side effect of a
  broader invocation -- a bare `uv run pytest` (no `-m`) in an
  environment with a working API key will actually execute them; the
  default `addopts` filter is what keeps that from happening.

**Scope test runs to what changed even within the fast tier; don't run
the full default suite on every edit either.** While iterating on a
specific function/module, run just the test file(s) that exercise it
(e.g. `uv run pytest tests/test_dataflows/test_resolve_paths.py -q`),
narrowing further with `-k` when chasing one failing test. When unsure
what a change affects, grep for the changed function/class name across
`tests/` first to find the real blast radius, rather than defaulting to
a broader run as a substitute for that.

Downstream repos (iacs, story-simulator) pin a specific emc2p commit; a
change here doesn't need to trigger their test suites too unless you're
about to bump their pin to pick it up.

## Keep the conversation topics current, every turn

`docs/manifest/discussions.yaml` is the living record of what's been
discussed (``topic`` rows: prompt, prompt_time, response; open decisions
as ``question`` rows). At the end of every turn that raises a topic or
answers a question, add or update its rows there, rebuild the page, and
republish the Commons artifact (formerly "How Graph & Conversation Topics"). The page also holds
the how graph of each branch in development and other views behind a view switch. One command
builds all of it:

```bash
uv run python apps/entity_graph/build_commons.py OUT_DIR \
  --reuse diffs   # only when no how data changed
```

Its tabs, in order, with what each is built from and what it emphasises
and filters, are listed in ``apps/entity_graph/commons.yaml``: add, change
or drop a tab there, never by a build step of its own. A listed tab that
can't be built fails the build. ``--only TAB`` builds one tab and reuses
the others from ``OUT_DIR``. The World registry tab names the active
story-simulator save there; rebuild it whenever the world changed.

Publish ``OUT_DIR/index.html`` with ``OUT_DIR/tower.html`` and
``OUT_DIR/renders.html`` alongside it (the Artifact tool's ``files``), so
each is a tab of the topics page rather than a page of its own that gets
forgotten. The Render explorer shows existing test renders only: a comment
on one of its empty spaces is a request for that render.

Each ``diff`` tab is the how graph with one branch's changes overlaid
(``diff_trees.py``), named after the branch. It is a branch on origin,
since it left the working branch (``build_how_graph.sh --branch NAME``):
add one to see what another branch changed. With ``since: main`` it shows
everything the branch changed since it left main, and a repository that
lacks the branch shows its checked-out branch's commits since main
instead. There is one diff tab per repository with changes, named after it
(``repo``) and showing only what is under its mission (``root``). emc2p's
shows the integration branch, so emc2p work appears there once it is merged
into that branch and pushed; name the new one there when integration moves
on. story-simulator's shows the working branch. ``diff: .`` is the
working branch (its name comes from git; pass ``--branch NAME`` in a
detached checkout), with uncommitted work, since each repository's
``origin/main`` (the joined build's ``--changes`` mode).
``--reuse diffs`` reuses them all, and
``--since WHEN`` compares to any other point. It's the view for "what
changed": anchored in the how graph rather than in files.
