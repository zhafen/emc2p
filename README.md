# emc2p

emc2p is the generic Entity-Component System (ECS) engine originally
developed as part of [`iacs`](https://github.com/zhafen/iacs): a
`Registry`/`Registrar` for storing and querying component data, the ETL
pipeline for loading entity-centered YAML/Python manifests into it and
exporting it back out, and the Hamilton-based dataflow execution system
those pipelines run on.

It has no notion of what the entities and components represent -- domain
concepts like requirements, cost/impact scoring, or architecture
diagramming live in a separate downstream project (`iacs`) that depends
on emc2p and adds its own component definitions and dataflows on top.

## Development

- Use `uv` for Python package management.
- Run tests with `uv run pytest`.
- Enable the repo's git hooks (checked into `.githooks/`, not the default
  `.git/hooks/`, so this is a one-time opt-in per clone):
  ```
  git config core.hooksPath .githooks
  ```
  The pre-commit hook runs `scripts/check-no-downstream-mentions.sh`,
  which fails a commit that names a specific downstream project anywhere
  outside `docs/manifest/history.yaml` -- emc2p is meant to stay usable
  by any downstream project, so its own code/tests/docs shouldn't name
  one (see that script's own comments for which name it currently checks
  for) -- and `scripts/check-pr-size.sh` (also run pre-push), a
  non-blocking nudge when a branch's diff vs. its base grows past 400
  lines/15 files. A Claude Code session applies `core.hooksPath`
  automatically on every boot (`.claude/hooks/session-start.sh`), since
  `.git/config` doesn't survive a fresh container -- the manual command
  above is only needed for an ordinary local clone.

### Code style: comments and docstrings

- A docstring (module/class/function) opens with a summary of 2 lines or
  less, then a blank line, then as much further detail as needed.
- A comment block sitting as the first statement of a function body
  becomes a docstring instead, formatted the same way.
- Any other comment block (a module-level constant, a note mid-function)
  is capped at a 2-line summary -- no continuation paragraph.
- Already-compliant comments/docstrings don't need reformatting just to
  match this convention.

## Registry data viewer

`emc2p/entity_graph/data_viewer.js` is one implementation of a registry
data viewer -- logic and markup only, no style: a drill-down over a
registry's entities, every component row of each, and a component filter
(keep only entities holding every selected type). Pages inline it with
`emc2p.entity_graph.data_viewer_js()` and style its class names
themselves.

- The topics page's World registry tab is built on it (how_tree.html,
  which adds questions, tests and diffs): `apps/entity_graph/build_registry_tree.py`
  writes the tree with `emc2p.entity_graph.registry_view.world_tree`.
- `DataViewer.mount(el, tree)` puts the whole viewer into any element.
  A tree from `DataViewer.treeFromRows(rows, {collapse})` (rows
  `[entity, type, time or null, fields]`) follows `setTime(t)`: rows
  recorded by then, a current-value type cut to its latest row (like a
  save's collapsed `world/` export), or every row with `setAll(true)`.
  story-simulator's world viewer uses this for its Data tab.

## Headless MCP test sessions (Claude + Copilot)

`emc2p.testing.headless_session.HeadlessSession` now supports provider-based
headless clients:

- Default behavior is unchanged (`provider="claude"`).
- Opt in to Copilot with `provider="copilot"`.
- Pass `provider_options` for provider-specific CLI/flag overrides.
- Tool isolation is capability-based: providers that support hard tool stripping
  do so directly; others receive a strict prompt preamble fallback listing the
  allowed MCP tools.

Migration path for downstream users:

1. Keep current tests unchanged for Claude compatibility.
2. Add a second test mode with `provider="copilot"` in your harness.
3. Start with defaults, then add `provider_options` if your Copilot CLI uses
   different argument names.
4. Compare behavior in failure handling, usage metrics, and tool-isolation
   semantics between providers before making Copilot mode required in CI.
