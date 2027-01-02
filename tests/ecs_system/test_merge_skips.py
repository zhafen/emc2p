"""A merge leaves a table alone when it gains nothing, and still writes when it does.

Components
----------
- how: How are needless rewrites of a table caught?
- how_parent: tests.ecs_system.__init__
"""
import pandas as pd
import pytest

from emc2p.dataflows.etl.export_manifest import _in_write_order
from emc2p.registry import Registry


def _registry(rows):
    return Registry.from_component_rows({"note": pd.DataFrame(rows)})


@pytest.mark.parametrize("incoming, rewritten", [
    ([{"entity_id": "a", "component_index": 0, "value": "x"}], False),
    ([{"entity_id": "a", "component_index": 0, "value": "y"}], True),
    ([{"entity_id": "a", "component_index": 0, "value": "x", "extra": "new"}], True),
])
def test_merge_rewrites_only_tables_that_change(monkeypatch, incoming, rewritten):
    held = _registry([{"entity_id": "a", "component_index": 0, "value": "x"},
                      {"entity_id": "b", "component_index": 0, "value": None}])
    written = []
    update = held.update
    monkeypatch.setattr(held, "update", lambda c: (written.extend(c), update(c)))
    held.merge(_registry(incoming))
    assert ("note" in written) == rewritten
    assert len(held.get("note").to_pandas()) == (3 if rewritten else 2)


def test_time_field_lookup_follows_new_definitions():
    held = Registry.from_component_rows({
        "entity_id": pd.DataFrame([{"value": "p", "display_key": "position"}]),
        "field": pd.DataFrame([{"entity_id": "p", "value": "time", "time_dimension": False}]),
    })
    assert held._time_dimension_field("position") is None
    held.update({"field": pd.DataFrame([{"entity_id": "p", "value": "time", "time_dimension": True}])})
    assert held._time_dimension_field("position") == "time"


def test_write_order_hands_out_each_entitys_own_slots():
    df = pd.DataFrame({
        "entity_id": ["b", "a", "b", "a", "b"],
        "component_index": [4, 0, 1, 2, 3],
        "value": ["b2", "a2", "b3", "a1", "none"],
        "_seq_time": pd.array([1, 9, 2, 5, None], dtype="Int64"),
    })
    out = _in_write_order(df)
    assert list(zip(out["entity_id"], out["component_index"], out["value"])) == [
        ("b", 1, "b2"), ("b", 3, "b3"), ("b", 4, "none"), ("a", 0, "a1"), ("a", 2, "a2")]


def test_a_later_merge_keeps_the_column_order():
    held = _registry([{"entity_id": "z", "component_index": 0, "value": "x"}])
    held.merge(Registry.from_component_rows({"tag": pd.DataFrame([{"entity_id": "a", "component_index": 0, "b": 1}])}))
    before = held.get("tag").columns
    held.merge(Registry.from_component_rows({"tag": pd.DataFrame([{"entity_id": "a", "component_index": 1, "b": 2}])}))
    assert held.get("tag").columns == before
