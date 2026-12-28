"""Generic helpers for checking what a live MCP client actually wrote to
an emc2p registry, alongside `headless_session.HeadlessSession`.

Nothing here knows about any downstream project's own component schema --
a caller names the component types/fields it cares about itself.

Components
----------
- how: How does a test check what the AI actually wrote?
- how_parent: emc2p_result_checking
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import ibis

if TYPE_CHECKING:
    from emc2p.registrar import Registrar

# Intrinsic emc2p bookkeeping component types every entity has, not
# something a model ever chooses to write -- always excluded below.
# "component_type" (the definitions table) is rarely present on an
# ordinary entity -- only one that itself declares a component_type tag
# -- but excluding it here is still correct on the rare occasion it is.
# The full per-instance inventory (Registry.component_instances) is a
# derived view, not a stored component table, so it never shows up in
# `component_types`/this check's own `present` set at all.
_ALWAYS_PRESENT_META_COMPONENTS = {"entity_id", "component_type"}


def schema_exists(dsn: str, schema: str) -> bool:
    """Whether `schema` (an ibis/database-level namespace, not a table's
    column structure) already exists on the database at `dsn`.

    For a live test whose model might narrate a plausible-sounding scene
    without ever actually opening/creating its own registry, this lets a
    caller assert that state was actually created for the exact location
    it expected, before trying to load it -- rather than either silently
    reading whichever schema a connection falls through to when the
    named one doesn't exist, or hitting a confusing raw `ibis` error
    partway through
    loading a nonexistent schema's tables.

    Components
    ----------
    - how: How is a registry's database namespace checked?
    """
    con = ibis.connect(dsn)
    return schema in con.list_databases()


def unexpected_components(registrar: "Registrar", alias: str, expected: set[str]) -> set[str]:
    """Component types currently recorded on `alias` beyond `expected`
    (plus the always-present meta types, `_ALWAYS_PRESENT_META_COMPONENTS`).

    Names *what* got written instead of the intended field when a
    targeted check on one field fails, rather than just noting that the
    intended field is empty -- e.g. a model recording a fact under an
    invented or wrong component name instead of the one a caller expected.
    `expected` should cover both the scenario's starting components and
    whatever a fully correct write is supposed to add; any component type
    showing up outside that set is a plausible misattribution candidate,
    not proof of one -- a legitimate write could add components beyond
    `expected` for reasons unrelated to any bug.

    Components
    ----------
    - how: How are components the AI shouldn't have recorded found?
    """
    row = registrar.safe_view_entities(alias).to_dict()
    present = {
        key.partition(".")[0] for key in row if key not in ("entity_id", "entity_id.display_alias")
    }
    return present - expected - _ALWAYS_PRESENT_META_COMPONENTS


def write_time(registrar: "Registrar", component_type: str, alias: str) -> float | None:
    """The `time` value `component_type` was last written for `alias`
    under its own time_dimension field, or None if nothing's recorded yet.

    Useful as order evidence in a live test that doesn't pace itself one
    step at a time: comparing these recorded times across entities/
    component types confirms each write happened when a caller expected
    it to (e.g. stamped with a particular event's own end_time), not
    guessed independent of it -- regardless of how many actual
    conversation turns the model took to get there.

    Takes `df[...].max()`, not `.iloc[-1]` -- `Registry._view` (what
    `view` calls) never sorts its output, so two accumulated rows for
    the same alias can come back in either order depending on the
    backend's own query plan, even though `view_current` (an explicit
    `ORDER BY time_dimension_field DESC`, see `_current_table`) still
    resolves the right one. `.iloc[-1]` would silently trust that
    unspecified order to also be write order, which isn't guaranteed by
    anything `_view` does.

    Components
    ----------
    - how: How is a component's most recent update moment found?
    """
    df = registrar.view(component_type, alias).to_pandas()
    if df.empty:
        return None
    return float(df[f"{component_type}.time"].max())
