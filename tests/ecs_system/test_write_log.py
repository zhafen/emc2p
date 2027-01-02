"""Tests for the registry's write log: every merge recorded, rows retracted
(never deleted), and rewinds done (and undone) from the log.

Components
----------
- how: How are the write log, retraction and rewind checked?
- how_parent: tests.ecs_system.__init__
"""
import ibis
import pandas as pd
import pytest

from emc2p.registry import Registry

_STR = pd.StringDtype()


def _batch(**tables: dict) -> Registry:
    conn = ibis.duckdb.connect()
    for name, cols in tables.items():
        conn.create_table(name, pd.DataFrame(cols))
    return Registry(conn, {name: conn.table(name) for name in tables})


def _schema() -> Registry:
    return _batch(
        entity_id={"value": ["def1", "e1", "e2"], "display_alias": ["status_reading", "e1", "e2"],
                   "path": ["t:status_reading", "t:e1", "t:e2"],
                   "display_key": ["status_reading", "e1", "e2"], "filepath": ["t", "t", "t"]},
        field={"entity_id": ["def1", "def1"], "value": ["as_of", "status"], "time_dimension": [True, False]},
    )


def _reading(entity: str, as_of: str, status: str) -> Registry:
    return _batch(status_reading={
        "entity_id": [entity], "component_index": [0], "modifier": pd.array([None], dtype=_STR),
        "as_of": [as_of], "status": [status]})


def _status(registry: Registry, entity: str = "e1") -> str | None:
    df = registry.view_current("status_reading").to_pandas()
    rows = df[df["entity_id"] == entity]
    return rows.iloc[0]["status_reading.status"] if len(rows) else None


def _key(registry: Registry, status: str) -> tuple[str, str]:
    rows = registry.rows("status_reading")
    return ("status_reading", rows.loc[rows["status"] == status, "_row"].iloc[0])


@pytest.fixture
def registry() -> Registry:
    """Entries 1-4: schema, e1 open (t=1), e2 open (t=1), e1 closed (t=2)."""
    r = Registry(ibis.duckdb.connect(), {})
    r.merge(_schema(), author="loader")
    r.merge(_reading("e1", "2024-01-01", "open"), author="player", world_time=1)
    r.merge(_reading("e2", "2024-03-01", "pending"), author="player", world_time=1)
    r.merge(_reading("e1", "2024-06-01", "closed"), author="world_soul", world_time=2.5)
    return r


class TestWriteLog:
    """Every merge appends one entry: when, who, which tables, which rows.

    Components
    ----------
    - how_parent: ecs_system.test_write_log
    """

    def test_each_merge_is_one_entry(self, registry):
        log = registry.write_log()
        assert list(log["entry_id"]) == [1, 2, 3, 4]
        assert list(log["kind"]) == ["write"] * 4
        assert list(log["author"]) == ["loader", "player", "player", "world_soul"]
        assert log["world_time"].iloc[3] == "2.5"
        assert log["wall_time"].notna().all()
        assert log["tables"].iloc[3] == "status_reading"
        assert set(log["tables"].iloc[0].split(",")) == {"entity_id", "field"}

    def test_log_columns_are_never_null_typed(self):
        """A write with no author, world time or note (all-null optional fields)
        still inserts concretely typed columns; Postgres rejects null-typed ones."""
        r = Registry(ibis.duckdb.connect(), {})
        r.merge(_schema())
        r.retract(entries=[1])
        for name in ("_write_log", "_write_log_rows"):
            schema = r._con.table(name).schema()
            assert not schema.null_fields, (name, schema)
            assert set(schema.types) <= {ibis.dtype("int64"), ibis.dtype("string")}

    def test_rows_added_are_logged(self, registry):
        rows = registry.write_log_rows(4)
        assert list(rows["component_type"]) == ["status_reading"]
        assert rows["row_key"].iloc[0] == _key(registry, "closed")[1]

    def test_log_tables_are_not_component_types(self, registry):
        assert not any(t.startswith("_") for t in registry.component_types)

    def test_baseline_entry_for_data_written_before_logging(self):
        r = _batch(**{"entity_id": {"value": ["e1"], "display_key": ["e1"]}})
        r.merge(_batch(note={"entity_id": ["e1"], "value": ["hi"]}), author="player")
        log = r.write_log()
        assert list(log["kind"]) == ["baseline", "write"]
        assert list(r.write_log_rows(1)["component_type"]) == ["entity_id"]

    def test_empty_log_left_by_a_failed_write_still_gets_a_baseline(self):
        r = _batch(**{"entity_id": {"value": ["e1"], "display_key": ["e1"]}})
        r._con.create_table("_write_log", schema=ibis.schema({"entry_id": "int64", "kind": "string", "author": "string",
                            "wall_time": "string", "world_time": "string", "tables": "string", "note": "string"}))
        r.merge(_batch(note={"entity_id": ["e1"], "value": ["hi"]}))
        assert list(r.write_log()["kind"]) == ["baseline", "write"]

    def test_log_and_retractions_survive_save_and_reload(self, registry, tmp_path):
        registry.retract(rows=[_key(registry, "closed")], author="player")
        path = tmp_path / "r.duckdb"
        registry.to_database(path)
        reloaded = Registry.from_database(path)
        assert len(reloaded.write_log()) == 5
        assert _status(reloaded) == "open"
        assert not any(t.startswith("_") for t in reloaded.component_types)


class TestRetraction:
    """Retracting marks rows; the rows stay in the registry.

    Components
    ----------
    - how_parent: ecs_system.test_write_log
    """

    def test_retracted_row_leaves_current_state_but_not_history(self, registry):
        entry = registry.retract(rows=[_key(registry, "closed")], author="world_soul", note="wrong")
        assert entry == 5
        assert _status(registry) == "open"
        assert len(registry.view("status_reading").to_pandas()) == 3
        assert len(registry.get("status_reading").to_pandas()) == 3

    def test_retraction_is_logged(self, registry):
        registry.retract(rows=[_key(registry, "closed")], author="player", world_time=3)
        last = registry.write_log().iloc[-1]
        assert (last["kind"], last["author"], last["world_time"]) == ("retract", "player", "3")
        assert list(registry.write_log_rows(5)["action"]) == ["retract"]

    def test_rows_flags_retracted(self, registry):
        registry.retract(rows=[_key(registry, "closed")])
        rows = registry.rows("status_reading")
        assert rows.set_index("status")["_retracted"].to_dict() == {
            "open": False, "pending": False, "closed": True}

    def test_retracting_non_time_dimension_row(self, registry):
        registry.retract(rows=[_key(registry, "pending")])
        assert _status(registry, "e2") is None
        assert registry.safe_view_current("status_reading").to_pandas()["entity_id"].tolist() == ["e1"]

    def test_retracting_a_retraction_undoes_it(self, registry):
        entry = registry.retract(rows=[_key(registry, "closed")])
        registry.retract(entries=[entry])
        assert _status(registry) == "closed"

    def test_rewriting_a_retracted_row_restores_it(self, registry):
        registry.retract(rows=[_key(registry, "closed")])
        registry.merge(_reading("e1", "2024-06-01", "closed"), author="player")
        assert _status(registry) == "closed"

    def test_unknown_row_or_entry_raises(self, registry):
        with pytest.raises(ValueError):
            registry.retract(rows=[("status_reading", "nope")])
        with pytest.raises(ValueError):
            registry.retract(entries=[99])
        with pytest.raises(ValueError):
            registry.retract()

    def test_retracted_rows_describe_rows_for_display(self, registry):
        registry.retract(rows=[_key(registry, "closed")])
        assert registry.retracted_rows() == [{
            "alias": "e1", "component": "status_reading",
            "fields": {"as_of": "2024-06-01", "status": "closed"}, "n": 0}]


    def test_live_views_keep_history_without_retracted_rows(self, registry):
        registry.retract(rows=[_key(registry, "closed")])
        assert set(registry.view_live("status_reading").to_pandas()["status_reading.status"]) == {"open", "pending"}
        assert registry.safe_view_live("nope").to_pandas().empty
        assert "closed" not in registry.view_entity("e1") and "open" in registry.view_entity("e1")


class TestRewind:
    """Rewinding retracts every entry after a point, and can itself be undone.

    Components
    ----------
    - how_parent: ecs_system.test_write_log
    """

    def test_rewind_hides_later_writes(self, registry):
        entry = registry.rewind(2, author="player")
        assert _status(registry) == "open"
        assert _status(registry, "e2") is None
        assert registry.write_log().iloc[-1]["kind"] == "retract"
        assert set(registry.write_log_rows(entry)["target_entry"]) == {3, 4}
        assert len(registry.get("status_reading").to_pandas()) == 3

    def test_rewind_can_be_undone(self, registry):
        entry = registry.rewind(2)
        registry.retract(entries=[entry])
        assert _status(registry) == "closed"
        assert _status(registry, "e2") == "pending"

    def test_rewind_restores_rows_retracted_after_the_point(self, registry):
        registry.retract(rows=[_key(registry, "closed")])
        registry.rewind(4)
        assert _status(registry) == "closed"

    def test_rewind_keeps_rows_also_written_before_the_point(self, registry):
        registry.merge(_reading("e2", "2024-03-01", "pending"), author="player")  # restated, entry 5
        registry.rewind(4)
        assert _status(registry, "e2") == "pending"

    def test_write_log_marks_rewound_entries_inactive(self, registry):
        registry.rewind(2)
        assert registry.write_log()["active"].tolist() == [True, True, False, False, True]


@pytest.mark.slow
class TestRegistrarWriteLog:
    """Through the Registrar: writes logged with author and world time, and
    retracted rows left out of the collapsed export only.

    Components
    ----------
    - how_parent: ecs_system.test_write_log
    """

    _SCHEMA = (
        "status_reading:\n"
        "    data:\n"
        "        - field:\n"
        "              as_of:\n"
        "                  type: float\n"
        "                  time_dimension: true\n"
        "              status:\n"
        "                  type: str\n"
    )

    def test_retract_and_rewind_through_registrar(self, tmp_path):
        from emc2p.registrar import Registrar

        a = Registrar()
        a.update(yaml_strings={"s": self._SCHEMA}, author="loader")
        first = a.update(yaml_strings={"s": "cat:\n- status_reading:\n    status: open\n"}, time=1.0, author="player")
        a.update(yaml_strings={"s": "cat:\n- status_reading:\n    status: closed\n"}, time=2.0, author="world_soul")
        log = a.write_log()
        assert list(log["author"])[-2:] == ["player", "world_soul"]
        assert list(log["world_time"])[-2:] == ["1.0", "2.0"]

        rows = a.registry.rows("status_reading")
        closed = rows.loc[rows["status"] == "closed", "_row"].iloc[0]
        a.retract(rows=[("status_reading", closed)], author="player")
        a.export_manifest(tmp_path / "world")
        a.export_manifest(tmp_path / "world_history", collapse_time_dimension=False)
        world = "".join(p.read_text() for p in (tmp_path / "world").glob("*.yaml"))
        history = "".join(p.read_text() for p in (tmp_path / "world_history").glob("*.yaml"))
        assert "closed" not in world and "open" in world
        assert "closed" in history

        undo = a.rewind(first, author="player")
        assert a.view_current("status_reading").to_pandas()["status_reading.status"].tolist() == ["open"]
        a.retract(entries=[undo])
        assert a.view_current("status_reading").to_pandas()["status_reading.status"].tolist() == ["open"]
        assert len(a.registry.get("status_reading").to_pandas()) == 2

    def _reload(self, a, tmp_path):
        """A fresh registrar loaded from `a`'s full-history export and write log."""
        from emc2p.registrar import Registrar

        a.export_manifest(tmp_path / "history", collapse_time_dimension=False)
        b = Registrar()
        b.update(yaml_strings={"s": (tmp_path / "history" / "s.yaml").read_text()})
        b.registry.restore_write_log(a.registry.dump_write_log())
        return b

    def test_log_and_retractions_survive_export_and_reload(self, tmp_path):
        """A row restated after its retraction reads the same as the retracted one; only the later stays live."""
        from emc2p.registrar import Registrar

        a = Registrar()
        a.update(yaml_strings={"s": self._SCHEMA}, author="loader")
        first = a.update(yaml_strings={"s": "cat:\n- status_reading:\n    status: open\n"}, time=1.0, author="player")
        wrong = a.update(yaml_strings={"s": "cat:\n- status_reading:\n    status: closed\n"}, time=1.0, author="player")
        again = a.update(
            yaml_strings={"s": "cat:\n- description: A cat.\n- status_reading:\n    status: closed\n"}, time=1.0)
        rows = a.registry.write_log_rows(wrong)
        key = rows.loc[rows["component_type"] == "status_reading", "row_key"].iloc[0]
        a.retract(rows=[("status_reading", key)], note="oops")
        assert [r["n"] for r in a.registry.retracted_rows()] == [0]

        b = self._reload(a, tmp_path)
        cols = ["entry_id", "kind", "author", "wall_time", "world_time", "tables", "note", "active"]
        assert b.write_log()[cols].fillna("").equals(a.write_log()[cols].fillna(""))
        assert b.registry.retracted_rows() == a.registry.retracted_rows()
        current = lambda r: r.view_current("status_reading").to_pandas()["status_reading.status"].tolist()
        assert current(a) == current(b) == ["closed"]
        b.retract(entries=[again])
        assert current(b) == ["open"]
        b.rewind(first)
        assert current(b) == ["open"]
        assert len(b.registry.get("status_reading").to_pandas()) == 3

    def test_restoring_a_log_over_later_writes_raises(self):
        from emc2p.registrar import Registrar

        a = Registrar()
        a.update(yaml_strings={"s": self._SCHEMA})
        a.update(yaml_strings={"s": "cat:\n- status_reading:\n    status: open\n"}, time=1.0)
        with pytest.raises(ValueError):
            a.registry.restore_write_log(a.registry.dump_write_log())

    def test_builtin_schema_rows_are_not_logged(self):
        from emc2p.registrar import Registrar

        a = Registrar()
        entry = a.update(yaml_strings={"s": "cat:\n- description: A cat.\n"})
        rows = a.registry.write_log_rows(entry)
        assert len(rows[rows["component_type"] == "description"]) == 1
        assert len(rows[rows["component_type"] == "entity_id"]) == 1
