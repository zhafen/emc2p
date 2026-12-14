"""Tests for the ``config`` component type and emc2p.config.config_value.

Components
----------
- how: How are per-project settings and the shipped defaults checked?
- how_parent: emc2p_tooling_tests
"""
import textwrap

import pytest

from emc2p.config import HOW_MAX_CHILDREN, config_value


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
                  value: 3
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
                  value: 3
                  value_type: integer
        """)
    assert [r["field"] for r in _invalid_config_rows(registry)] == ["value_type"]


@pytest.mark.slow
def test_config_value_falls_back_reads_builtin_and_casts(tmp_path):
    registry = _registry(tmp_path, """\
        acme_tool:
            - config:
                  key: ratio
                  value: "0.5"
                  value_type: float
            - config:
                  key: enabled
                  value: "false"
                  value_type: bool
        """)
    assert config_value(registry, "how", "max_children", 99) == HOW_MAX_CHILDREN == 5
    assert config_value(registry, "how", "no_such_key", 99) == 99
    assert config_value(registry, "acme_tool", "ratio") == 0.5
    assert config_value(registry, "acme_tool", "enabled", True) is False


@pytest.mark.slow
def test_config_value_project_row_overrides_builtin_default(tmp_path):
    registry = _registry(tmp_path, """\
        acme_how_settings:
            - same_as: how
            - config:
                  key: max_children
                  value: 7
                  value_type: int
        """)
    assert config_value(registry, "how", "max_children", 99) == 7


def test_config_value_without_config_rows_returns_default():
    class Empty:
        component_types = ["entity_id"]

    assert config_value(Empty(), "how", "max_children", 4) == 4
