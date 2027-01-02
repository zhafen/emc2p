"""Derive step: resolve entity_ref fields to entity ids and build the parent hierarchy.

Components
----------
- how: How do written references become links between entities?
- how_parent: emc2p_reference_linking
"""
from functools import cache

import pandas as pd
import ibis
import ibis.expr.types as ir
from hamilton.function_modifiers import extract_fields

from ...registry import Registry
from ...utils import dhash, entity_matcher, flagged_component_type_names, undocumented_ids


INPUT_COMPONENT_TYPES = ["field", "entity_id"]


@extract_fields({ct: ir.Table for ct in INPUT_COMPONENT_TYPES})
def components(registry: Registry) -> dict:
    """Give access to the components needed by this dataflow.

    Returns all registry components (not just INPUT_COMPONENT_TYPES) so that
    ``components_with_resolved_paths`` can resolve entity_ref fields across
    every component type.

    Components
    ----------
    - how: How does resolution get input tables?
    """
    return registry._components


def fields_of_type_entity_ref(entity_id: ir.Table, field: ir.Table) -> dict[str, list[str]]:
    """Return a mapping of component_type -> [field_names] for entity_ref fields.

    Parameters
    ----------
    field : ir.Table
        The field component table from the registry.
    entity_id : ir.Table
        The entity_id component table from the registry.

    Returns
    -------
    dict[str, list[str]]
        E.g. ``{"solution": ["target"]}``

    Components
    ----------
    - how: How are reference fields found?
    """
    derived_field_df = field.to_pandas()
    entity_id_df = entity_id.to_pandas()

    entity_ref_fields = derived_field_df[derived_field_df["type"] == "entity_ref"]
    id_to_key = entity_id_df.set_index("value")["display_key"]

    result: dict[str, list[str]] = {}
    for _, row in entity_ref_fields.iterrows():
        comp_type = id_to_key.get(row["entity_id"])
        if comp_type:
            result.setdefault(comp_type, []).append(row["value"])
    return result


def implicit_parent_target_types(components: dict) -> set[str]:
    """Component type names marked ``implicit_parent: true`` in the
    ``component_type`` table (see auditing.yaml's ``requirement``/
    ``solution``) -- an empty entity_ref field on an entity of one of these
    types implicitly targets the owning entity's own hierarchy parent
    instead of staying unresolved, e.g. a childless ``- requirement`` (no
    ``of:`` target) means "this entity is a requirement of its parent", per
    iacs.yaml's own implied_relationship_with_comp note.

    Components
    ----------
    - how: How are references that default to the owner's parent found?
    - how_parent: emc2p_parent_resolution
    """
    return flagged_component_type_names(components, "implicit_parent")


@extract_fields(dict(parent=ir.Table))
def components_with_resolved_paths(
    entity_id: ir.Table,
    components: dict,
    fields_of_type_entity_ref: dict[str, list[str]],
    parent_from_hierarchy: ir.Table,
    implicit_parent_target_types: set[str],
) -> dict:
    """Return all components, with entity_ref fields resolved to ``{field}_eid`` columns.

    Every component from the registry is included in the result.  For component
    types listed in ``fields_of_type_entity_ref``, each named field gets a
    companion ``{field}_eid`` column containing the resolved entity ID
    (``None`` if 0 or 2+ candidates match). For component types in
    ``implicit_parent_target_types`` (``requirement``/``solution``, by
    default), an empty field value resolves to the owning entity's own
    hierarchy parent instead of staying unresolved.

    Parameters
    ----------
    entity_id : ir.Table
        The entity_id component table from the registry.
    components : dict
        The full components dict from the registry.
    fields_of_type_entity_ref : dict[str, list[str]]
        Mapping of component_type -> list of field names with entity_ref type.
    parent_from_hierarchy : ir.Table
        Hierarchy-implied parent per entity, keyed by ``entity_id`` ->
        ``parent_eid``. Used as the implicit target for empty values of a
        type in ``implicit_parent_target_types``.
    implicit_parent_target_types : set[str]
        Component type names whose empty entity_ref field should default to
        the owning entity's own hierarchy parent.

    Returns
    -------
    dict
        All components, with resolved ``{field}_eid`` columns added where applicable.

    Components
    ----------
    - how: How are references resolved to ids?
    """
    entity_id_df = entity_id.to_pandas()
    hierarchy_parent_by_entity = (
        parent_from_hierarchy.to_pandas().set_index("entity_id")["parent_eid"].to_dict()
    )

    match = entity_matcher(entity_id_df, undocumented_ids(components))

    @cache  # code names the same few targets over and over
    def resolve_ref(ref: str) -> str | None:
        candidates = match(ref)
        return candidates[0] if len(candidates) == 1 else None

    result: dict = dict(components)
    for comp_type, field_names in fields_of_type_entity_ref.items():
        if comp_type not in result:
            continue
        df = result[comp_type].to_pandas()
        implicit_parent_target = comp_type in implicit_parent_target_types
        for field_name in field_names:
            if field_name not in df.columns:
                continue

            def resolve(val, owner_entity_id):
                if pd.isna(val) or val == "":
                    if implicit_parent_target:
                        return hierarchy_parent_by_entity.get(owner_entity_id)
                    return None
                return resolve_ref(str(val))

            df[f"{field_name}_eid"] = df.apply(
                lambda row, _field_name=field_name: resolve(row[_field_name], row["entity_id"]),
                axis=1,
            ).astype("string")
        result[comp_type] = ibis.memtable(df)
    return result


def parent_from_hierarchy(entity_id: ir.Table) -> ir.Table:
    """Convert the entity paths in entity_id_table into parent-child relationships.

    Produces hierarchy-implied parent-child rows: every nested entity (whose
    entity path contains a dot after the file-id separator) is a child of the
    entity at the path one level up.

    Parameters
    ----------
    entity_id : ir.Table
        One row per entity with columns ``value``, ``path``, ``display_key``, ``filepath``.

    Returns
    -------
    ir.Table
        A table with columns ``entity_id``, ``component_index``, ``modifier``,
        ``parent_eid``, ``is_primary``.

    Components
    ----------
    - how: How does nesting in a file become parenthood?
    - how_parent: emc2p_parent_resolution
    """
    df_spine = entity_id.to_pandas()
    df_spine = df_spine.rename(columns={"value": "entity_id"})
    df_spine["entity_path"] = df_spine["path"]

    def has_parent(entity_path):
        sep = entity_path.find(":")
        name_part = entity_path[sep + 1:] if sep != -1 else entity_path
        return "." in name_part

    def get_parent_path(entity_path):
        sep = entity_path.find(":")
        if sep != -1:
            file_id, name_part = entity_path[:sep], entity_path[sep + 1:]
            return f"{file_id}:{name_part.rsplit('.', 1)[0]}"
        return entity_path.rsplit(".", 1)[0]

    spine_pairs = df_spine[["entity_id", "entity_path"]].dropna().drop_duplicates()
    nested = spine_pairs[spine_pairs["entity_path"].apply(has_parent)].copy()

    if nested.empty:
        hierarchy = pd.DataFrame(
            [],
            columns=["entity_id", "component_index", "modifier", "parent_eid", "is_primary"],
        )
    else:
        nested["parent_eid"] = nested["entity_path"].apply(
            lambda ep: dhash(get_parent_path(ep))
        )
        nested["component_index"] = -1
        nested["modifier"] = pd.NA
        nested["is_primary"] = True
        hierarchy = nested[
            ["entity_id", "component_index", "modifier", "parent_eid", "is_primary"]
        ].drop_duplicates()

    return ibis.memtable(hierarchy)


def updated_parent(
    entity_id: ir.Table, parent: ir.Table, parent_from_hierarchy: ir.Table
) -> ir.Table:
    """Combine the parents from the hierarchy with the ones from the resolved components.

    Components
    ----------
    - how: How are nested and declared parents combined?
    - how_parent: emc2p_parent_resolution
    """
    df_spine = entity_id.to_pandas()
    df_spine = df_spine.rename(columns={"value": "entity_id"})
    key_to_id = (
        df_spine[["entity_id", "display_key"]]
        .dropna()
        .drop_duplicates(subset=["entity_id", "display_key"])
        .drop_duplicates(subset=["display_key"])
        .set_index("display_key")["entity_id"]
        .to_dict()
    )

    df_parent = parent.to_pandas()
    df_hierarchy = parent_from_hierarchy.to_pandas()

    if not df_parent.empty and "value" in df_parent.columns:
        df_exp = df_parent.copy()
        df_exp = df_exp.dropna(subset=["value"])
        df_exp["parent_eid"] = df_exp["value"].map(key_to_id)
        df_exp["is_primary"] = False
        df_exp = df_exp.dropna(subset=["parent_eid"])
        explicit_cols = ["entity_id", "component_index", "modifier", "parent_eid", "is_primary"]
        for col in explicit_cols:
            if col not in df_exp.columns:
                df_exp[col] = pd.NA
        explicit = df_exp[explicit_cols].drop_duplicates()
    else:
        explicit = pd.DataFrame(
            [],
            columns=["entity_id", "component_index", "modifier", "parent_eid", "is_primary"],
        )

    combined = (
        pd.concat([df_hierarchy, explicit], ignore_index=True)
        .drop_duplicates()
        .reset_index(drop=True)
    )
    combined["entity_id"] = combined["entity_id"].astype(pd.StringDtype())
    combined["modifier"] = combined["modifier"].astype(pd.StringDtype())
    combined["parent_eid"] = combined["parent_eid"].astype(pd.StringDtype())
    combined["component_index"] = combined["component_index"].astype("int64")
    return ibis.memtable(combined)


def resolved_registry(
    registry: Registry,
    updated_parent: ir.Table,
    components_with_resolved_paths: dict,
) -> Registry:
    """Store resolved paths and updated parent back into the registry.

    Components
    ----------
    - how: How are resolved links stored back?
    """
    registry.update({**components_with_resolved_paths, "parent": updated_parent})
    return registry


FINAL_VAR = "resolved_registry"
