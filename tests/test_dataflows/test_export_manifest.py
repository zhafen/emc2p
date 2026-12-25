"""Tests for the export_manifest dataflow.

Components
----------
- how: How is export checked?
- how_parent: emc2p_example_tests
"""

import yaml
import pytest

from emc2p.registrar import Registrar

# Every test here loads a real manifest via Registrar.from_manifest -- the
# Hamilton driver construction that goes through dominates regardless of
# manifest size (see pyproject.toml's own `slow` marker docstring).
pytestmark = pytest.mark.slow


class TestExportManifestSplitsByFile:

    def test_export_manifest_splits_by_file(self, tmp_path):
        """Export should produce one output file per original source file."""
        input_dir = "examples/networks"
        output_dir = str(tmp_path)

        a = Registrar.from_manifest(input_dir)
        a.execute("etl.export_manifest", output_dir=output_dir)

        # One file per original source (builtins excluded)
        output_files = sorted(f.name for f in tmp_path.glob("*.yaml"))
        assert output_files == ["net_AB.yaml", "net_ABCD.yaml"]

        # Entities belong in the correct output file
        with open(tmp_path / "net_AB.yaml") as f:
            ab_data = yaml.safe_load(f)
        with open(tmp_path / "net_ABCD.yaml") as f:
            abcd_data = yaml.safe_load(f)

        assert "subnet_AB" in ab_data
        assert "net_ABCD" in abcd_data
        # No cross-contamination
        assert "subnet_AB" not in abcd_data
        assert "net_ABCD" not in ab_data


class TestPythonSourcedEntitiesExcludedFromExport:
    """Docstring-derived entities have no standalone YAML file to
    round-trip into.

    Including "Components" YAML sections -- they must not appear in
    exported manifest output.
    """

    def test_python_entities_not_written_to_output_dir(self, tmp_path):
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "mod.py").write_text(
            'def my_function():\n'
            '    """Docstring here.\n'
            '\n'
            '    Components\n'
            '    ----------\n'
            '    - todo: We need to implement this.\n'
            '    """\n'
        )
        (input_dir / "req.yaml").write_text(
            "req_a:\n- description: Requirement A\n- requirement\n"
        )
        output_dir = tmp_path / "output"

        a = Registrar.from_manifest(str(input_dir))
        a.execute("etl.export_manifest", output_dir=str(output_dir))

        output_files = sorted(f.name for f in output_dir.glob("*"))
        assert output_files == ["req.yaml"]

        with open(output_dir / "req.yaml") as f:
            data = yaml.safe_load(f)
        assert "req_a" in data
        assert not any("my_function" in key for key in data)


class TestExportManifestCollapsesTimeDimensionedComponents:
    """A component type flagged time_dimension should export only its
    current row per entity, not its full accumulated history.

    A manifest export is a snapshot of current state, not a change log.
    """

    def test_repeated_description_writes_export_only_the_latest(self, tmp_path):
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "thing.yaml").write_text("thing:\n- description: first\n")
        output_dir = tmp_path / "output"

        a = Registrar.from_manifest(str(input_dir))
        a.update(
            yaml_strings={"turn2": "thing:\n- same_as: thing\n- description: second\n"},
            time=2,
        )
        a.execute("etl.export_manifest", output_dir=str(output_dir))

        with open(output_dir / "thing.yaml") as f:
            text = f.read()
        assert "second" in text
        assert "first" not in text

    def test_non_time_dimensioned_component_still_exports_full_history(self, tmp_path):
        """A component type with no time_dimension field is unaffected -- every
        recorded instance is still exported, not just one.
        """
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "thing.yaml").write_text("thing:\n- todo: first todo\n")
        output_dir = tmp_path / "output"

        a = Registrar.from_manifest(str(input_dir))
        a.update(yaml_strings={"turn2": "thing:\n- same_as: thing\n- todo: second todo\n"})
        a.execute("etl.export_manifest", output_dir=str(output_dir))

        with open(output_dir / "thing.yaml") as f:
            text = f.read()
        assert "first todo" in text
        assert "second todo" in text

    def test_collapse_time_dimension_false_exports_full_history(self, tmp_path):
        """Passing collapse_time_dimension=False opts out of collapsing
        entirely, even for a time_dimension'd component type.

        E.g. for a full-history export kept alongside a collapsed
        current-state one.
        """
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "thing.yaml").write_text("thing:\n- description: first\n")
        output_dir = tmp_path / "output"

        a = Registrar.from_manifest(str(input_dir))
        a.update(
            yaml_strings={"turn2": "thing:\n- same_as: thing\n- description: second\n"},
            time=2,
        )
        a.execute("etl.export_manifest", output_dir=str(output_dir), collapse_time_dimension=False)

        with open(output_dir / "thing.yaml") as f:
            text = f.read()
        assert "first" in text
        assert "second" in text

    def test_export_manifest_registrar_method_accepts_collapse_time_dimension(self, tmp_path):
        """Registrar.export_manifest itself exposes the flag, not just the raw dataflow."""
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "thing.yaml").write_text("thing:\n- description: first\n")
        output_dir = tmp_path / "output"

        a = Registrar.from_manifest(str(input_dir))
        a.update(
            yaml_strings={"turn2": "thing:\n- same_as: thing\n- description: second\n"},
            time=2,
        )
        a.export_manifest(output_dir=str(output_dir), collapse_time_dimension=False)

        with open(output_dir / "thing.yaml") as f:
            text = f.read()
        assert "first" in text
        assert "second" in text


class TestExportKeepsWriteOrderForTimeTies:
    """A correction written later at the same time value as an earlier row
    must export after it, so a cold reload of the full-history export (whose
    write order is re-derived from file order) still agrees with the live
    registry about which row is current.
    """

    def test_later_correction_at_same_time_exports_last_and_survives_reload(self, tmp_path):
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "thing.yaml").write_text("thing:\n- todo: placeholder\n")
        output_dir = tmp_path / "output"

        a = Registrar.from_manifest(str(input_dir))
        a.update(yaml_strings={"turn1": (
            "thing:\n- same_as: thing\n"
            "- description: {value: early, time: 1}\n"
            "- description: {value: stale, time: 2}\n"
        )})
        # Same time value, written later, with a lower component_index.
        a.update(yaml_strings={"turn2": (
            "thing:\n- same_as: thing\n- description: {value: fixed, time: 2}\n"
        )})
        live = a.registry.view_current("description", "thing").to_pandas()
        assert live["description.value"].tolist() == ["fixed"]

        a.execute("etl.export_manifest", output_dir=str(output_dir), collapse_time_dimension=False)
        text = (output_dir / "thing.yaml").read_text()
        assert text.index("stale") < text.index("fixed")

        b = Registrar.from_manifest(str(output_dir))
        reloaded = b.registry.view_current("description", "thing").to_pandas()
        assert reloaded["description.value"].tolist() == ["fixed"]


class TestExplicitParentOfTopLevelEntitySurvivesExport:
    """A top-level entity's only ``parent`` row isn't its nesting parent.

    Export nests by stored path, so a declared parent of a top-level entity
    must be written out explicitly, not mistaken for the nesting parent.
    """

    def test_single_parent_of_top_level_entity_round_trips(self, tmp_path):
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        (input_dir / "world.yaml").write_text(
            "commons:\n- description: The commons\n"
            "tree:\n- description: A tree\n- parent: commons\n"
            "house:\n  data:\n  - description: A house\n"
            "  door:\n  - description: A door\n"
        )
        out1 = tmp_path / "out1"
        Registrar.from_manifest(str(input_dir)).export_manifest(out1)
        data = yaml.safe_load((out1 / "world.yaml").read_text())
        assert {"parent": "commons"} in data["tree"]
        # A nested entity's path parent stays implied by nesting.
        assert data["house"]["door"] == [{"description": "A door"}]

        out2 = tmp_path / "out2"
        Registrar.from_manifest(str(out1)).export_manifest(out2)
        assert yaml.safe_load((out2 / "world.yaml").read_text()) == data
