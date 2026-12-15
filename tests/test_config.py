"""Tests for the ``config`` component type and its builtin how default.

Components
----------
- how: How are per-project settings and the shipped defaults checked?
- how_parent: emc2p_tooling_tests
"""
import textwrap

import pytest


def _registry(tmp_path, text=None):
    from emc2p.registrar import Registrar

    if text is not None:
        (tmp_path / "t.yaml").write_text(textwrap.dedent(text))
    return Registrar.from_manifest([str(tmp_path)]).registry


def _invalid_config_rows(registry):
    if "invalid_field" not in registry.component_types:
        return []
    bad = registry.get("invalid_field").to_pandas()
    return bad[bad["component_type"] == "config"].to_dict("records")


@pytest.mark.slow
def test_config_component_loads_and_validates(tmp_path):
    registry = _registry(tmp_path, """\
        acme_tool:
            - config:
                  key: retries
                  value: "3"
                  value_type: int
                  description: How often a call is retried.
            - config:
                  key: mode
                  value: fast
        """)
    rows = registry.get("config").to_pandas()
    tool = registry.get_entity_id("acme_tool")
    assert sorted(rows.loc[rows["entity_id"] == tool, "key"]) == ["mode", "retries"]
    assert _invalid_config_rows(registry) == []


@pytest.mark.slow
def test_config_value_type_outside_its_range_is_flagged(tmp_path):
    registry = _registry(tmp_path, """\
        acme_tool:
            - config:
                  key: retries
                  value: "3"
                  value_type: integer
        """)
    assert [r["field"] for r in _invalid_config_rows(registry)] == ["value_type"]


@pytest.mark.slow
def test_builtin_max_children_default_is_five_in_audit_how(tmp_path):
    from emc2p.entity_graph import audit_how

    kids = "".join(f"""
        kid{i}:
            - how: How does part {i} get done?
            - how_parent: wide""" for i in range(6))
    registry = _registry(tmp_path, textwrap.dedent("""\
        acme_mission:
            - description: Root.
        wide:
            - how: How do people get value?
            - how_parent: acme_mission""") + textwrap.dedent(kids) + "\n")
    _, found = audit_how(registry, root="acme_mission")
    assert [(v["name"], v["detail"]) for v in found if v["rule"] == "max_children"] == [("wide", "6 children > 5")]
