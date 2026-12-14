"""Central configuration for tunable emc2p behavior.

Holds the pattern used to identify a YAML-bearing "Components" section
within a Python docstring (see ``emc2p.dataflows.etl.load_python``; a regex
matched against a numpy-style section header: a "Components" line
underlined with dashes), and the how-graph audit's sibling limit (see
``emc2p.entity_graph.audit_how_tree``).

The constants here are fallbacks: a setting that can differ per project is
also recorded as a ``config`` component row in emc2p's builtins (e.g.
``max_children`` on the ``how`` component type), which a project overrides
with a row of its own, and `config_value` reads it from a registry.

Components
----------
- how: How are tunable settings kept in one place?
- how_parent: emc2p_derivation
"""

DOCSTRING_COMPONENTS_PATTERN = r"^[ \t]*Components[ \t]*\n[ \t]*-{3,}[ \t]*$"

# How-graph audit: the most children any node may have; a node with more
# should be broken up into further subtrees. Fallback for the ``max_children``
# config row on the builtin ``how`` component type.
HOW_MAX_CHILDREN = 5


def _to_bool(value) -> bool:
    """Read ``value`` as a bool, accepting the usual YAML/text spellings."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "on", "1")
    return bool(value)


_CASTS = {"int": int, "float": float, "str": str, "bool": _to_bool}


def config_value(registry, entity: str, key: str, default=None):
    """Return the ``key`` setting recorded on `entity` in `registry`, else `default`.

    Reads the registry's ``config`` component rows on every entity `entity`
    resolves to (an entity_id, display alias or path fragment, matched as
    any entity reference is). A project's own row beats a shipped default
    (``is_default``); among rows of the same kind the last one in the
    table wins. The value is cast through the row's ``value_type`` (int,
    float, str or bool) when one is given.

    Parameters
    ----------
    registry : Registry
        The registry to read ``config`` rows from.
    entity : str
        Reference to the entity the setting is attached to, e.g. ``"how"``.
    key : str
        The setting's name, e.g. ``"max_children"``.
    default : optional
        Returned when no matching row exists (typically a constant from
        this module).

    Components
    ----------
    - how: How is one per-project setting looked up, with a built-in fallback?
    - how_parent: emc2p.config
    """
    import pandas as pd

    from .utils import candidate_entity_ids

    if "config" not in registry.component_types or "entity_id" not in registry.component_types:
        return default
    ids = set(candidate_entity_ids(entity, registry.get("entity_id").to_pandas()))
    rows = registry.get("config").to_pandas()
    rows = rows[rows["entity_id"].isin(ids) & (rows["key"] == key)]
    if rows.empty:
        return default
    if "is_default" in rows.columns:
        rows = rows.assign(_d=rows["is_default"].fillna(False).map(_to_bool))
        rows = rows.sort_values("_d", ascending=False, kind="stable")
    row = rows.iloc[-1]
    value, value_type = row["value"], row.get("value_type")
    if pd.isna(value_type) or value_type not in _CASTS:
        return value
    return _CASTS[value_type](value)
