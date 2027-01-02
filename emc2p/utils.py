"""Shared helpers: deterministic entity-id hashing and resolving user-written entity references.

Components
----------
- how: How are entity ids made and references resolved?
- how_parent: emc2p_registry_storage
"""
import hashlib

import pandas as pd

# format_guide.yaml self-documents the EC format spec using the same
# component-tagging conventions as real data, but isn't project data.
FORMAT_GUIDE_BASENAME = "format_guide.yaml"


def non_format_guide_ids(entity_id_table: pd.DataFrame, ids: set) -> set:
    """Return `ids` with any entity sourced from format_guide.yaml removed.

    Components
    ----------
    - how: How is the format guide kept out of project data?
    """
    if "filepath" not in entity_id_table.columns:
        return ids
    excluded = set(
        entity_id_table.loc[
            entity_id_table["filepath"].astype(str).str.endswith(FORMAT_GUIDE_BASENAME),
            "value",
        ]
    )
    return ids - excluded


def dhash(path: str) -> str:
    """Return a deterministic 12-char hex hash.

    Components
    ----------
    - how: How are ids made deterministic?
    """
    return hashlib.sha256(path.encode()).hexdigest()[:12]

def get_id(filepath: str, path: str) -> str:
    """Get the ID from the filepath and path within the file.

    Components
    ----------
    - how: How is an entity's hash computed?
    """

    return dhash(f"{filepath}:{path}")


def flagged_component_type_names(components: dict, flag_column: str) -> set[str]:
    """Return names of component types whose own schema entity declares
    ``<flag_column>: true`` on a ``- component_type: {...}`` tag (e.g.
    ``entity_id``'s own ``skip_on_export: true``, or ``requirement``'s own
    ``implicit_parent: true`` in auditing.yaml).

    A component type's schema entity marks itself by owning a
    ``- component_type: {<flag_column>: true}`` tag component. In the
    ``component_type`` meta table, that tag's own row always has
    ``component_type == "component_type"`` -- it is an instance of the
    ``component_type`` component type itself, not of the type it flags --
    so the flagged type's real name is NOT that row's own ``component_type``
    column; it's the owning entity's own ``display_key``, found by joining
    the row's ``entity_id`` against the ``entity_id`` table.

    Parameters
    ----------
    components : dict
        Dict mapping component type names to ibis Tables, as found on a
        Registry/registrar's ``_components`` or an equivalent ``components``
        dict. Both ``"component_type"`` and ``"entity_id"`` must be present,
        and ``flag_column`` a real column on ``component_type`` -- true for
        any registry built via ``load_manifest`` (``registry()`` requires
        both tables as inputs, and ``load_manifest.component_type_table``
        derives the flag columns from ``component_type``'s own declared
        ``field``s rather than a hardcoded list), and for a hand-built test
        registry (``Registry.from_component_rows``) as long as its fixture
        includes a ``component_type`` table declaring ``flag_column``
        explicitly, even as ``False``, for every relevant type (see
        ``tests.test_dataflows.test_resolve_paths._component_type_rows``).
    flag_column : str
        The boolean column on ``component_type`` to filter by, e.g.
        ``"skip_on_export"``, ``"derived"``, ``"implicit_parent"``.

    Components
    ----------
    - how: How are component types with a given schema flag found?
    """
    ct, entity_id = components["component_type"], components["entity_id"]
    flagged = ct.filter(ct.component_type == "component_type", ct[flag_column])
    return set(flagged.join(entity_id, flagged.entity_id == entity_id.value).display_key.execute())


def undocumented_ids(*registries) -> set[str]:
    """Ids of the entities tagged ``undocumented`` in any of `registries` (each a Registry, its dict of component tables, or None).

    Components
    ----------
    - how_parent: candidate_entity_ids
    """
    out: set[str] = set()
    for registry in registries:
        table = getattr(registry, "_components", registry or {}).get("undocumented")
        if table is not None:
            out |= set(table.to_pandas()["entity_id"])
    return out


def entity_matcher(entity_id_table: pd.DataFrame, undocumented: set[str] = frozenset()):
    """`candidate_entity_ids` for many references to one table: a function from a reference to its candidates.

    The columns are read out once, as plain lists, so resolving every call
    and import in a code base takes a moment rather than a minute.

    Components
    ----------
    - how: How do thousands of references get matched quickly?
    - how_parent: resolve_paths.components_with_resolved_paths
    """
    values = entity_id_table["value"].tolist()
    known, tiers = set(values), ([], [])
    aliases, paths = (entity_id_table[c].tolist() if c in entity_id_table.columns else [None] * len(values)
                      for c in ("display_alias", "path"))
    for value, alias, path in zip(values, aliases, paths):
        tiers[value in undocumented].append((value, alias, path if isinstance(path, str) else ""))

    def match(user_path: str) -> list[str]:
        if user_path in known:
            return [value for value in values if value == user_path]
        for tier in tiers:
            found = ([value for value, alias, _ in tier if isinstance(alias, str) and alias == user_path]
                     or [value for value, _, path in tier if user_path in path])
            if found:
                return found
        return []

    return match


def candidate_entity_ids(
    user_path: str, entity_id_table: pd.DataFrame, undocumented: set[str] = frozenset()
) -> list[str]:
    """Return the entity ID(s) `user_path` identifies.

    Tries three resolutions in order, from most to least exact, each one
    a fallback for when the previous finds nothing:

    1. An exact match against `value` (the entity_id hash itself) —
       `user_path` is returned unchanged as the sole candidate if it's
       already a valid entity_id. Lets any `entity_ref`-typed field (or
       `same_as.value`) reference an entity precisely by hash, the same
       as `same_as.target_entity_id` does explicitly, without a caller
       needing that separate field.
    2. An exact match against `display_alias`, when `entity_id_table` has
       one (every real entity_id table does; callers that pass a bare
       `value`/`path` table — e.g. the older, alias-less tests for this
       function — just skip to the substring fallback). This isn't just
       an optimization: a container entity's own display_alias is always a
       substring of its descendants' full paths too (e.g.
       `"make_cats_happy"` vs. `"make_cats_happy.feed_and_water_cats"`),
       so without it, `user_path` naming a container by its own
       display_alias would resolve as ambiguous with its own children
       instead of uniquely to the container.
    3. Every entity ID whose full `path` contains `user_path` as a
       substring.

    `undocumented` holds the ids of code entities that nothing was written
    about (see `undocumented_ids`). They are candidates only when no other
    entity is one, in resolutions 2 and 3 alike: there are many, often
    named after what they test or wrap, so a written reference would
    otherwise turn ambiguous each time somebody adds a helper or a test.

    Components
    ----------
    - how: How is a written reference matched to entities?
    """
    return entity_matcher(entity_id_table, undocumented)(user_path)
