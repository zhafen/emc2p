"""The check of a how graph against the folders and files behind it, on small made-up projects.

Components
----------
- how: How is the comparison with the files on disk kept right?
- how_parent: how_structure.check_structure
"""
import textwrap

import pytest

from emc2p.entity_graph import registry_to_how_tree
from emc2p.entity_graph.how_structure import check_structure, structure_lines
from emc2p.registrar import Registrar

IDEAS = """\
    acme_mission:
        - description: Root.
    acme_save:
        - how: How does work get kept?
        - how_parent: acme_mission
    acme_show:
        - how: How does work get seen?
        - how_parent: acme_mission
"""


def _code(parent=None, **functions):
    """Python source of a module placed below `parent`, and functions each placed below their value (None: by containment)."""
    def doc(p, pad=""):
        return f'{pad}"""Text.\n\n{pad}Components\n{pad}----------\n{pad}- how_parent: {p}\n{pad}"""\n' if p else f'{pad}"""Text."""\n'

    return doc(parent) + "".join(f"\n\ndef {name}():\n{doc(p, '    ')}" for name, p in functions.items())


@pytest.fixture
def check(tmp_path, monkeypatch):
    """Write a project's files and check it; returns ``(missing, mismatched, lines)``, the first two by place."""
    def run(files, ideas=""):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".git").mkdir()
        (tmp_path / "graph.yaml").write_text(textwrap.dedent(IDEAS) + textwrap.dedent(ideas))
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        registry = Registrar.from_manifest(["graph.yaml", *(f for f in files if f.endswith(".py"))]).registry
        tree = registry_to_how_tree(registry, root="acme_mission")
        found = check_structure(registry, tree)
        names = {i: n["name"] for i, n in tree["nodes"].items()}
        return ({m["folder"]: names[m["under"]] for m in found["missing"]},
                {m["place"]: (m["container"], dict(m["inside"])) for m in found["mismatched"]},
                structure_lines(registry, tree))
    return run


def test_code_below_its_folder_and_file_is_clean(check):
    missing, wrong, lines = check({
        "pkg/__init__.py": _code("acme_save"),
        "pkg/disk.py": _code("pkg.__init__", write=None, flush="disk.write"),
    })
    assert (missing, wrong) == ({}, {})
    assert len(lines) == 4  # the headings alone


def test_an_idea_between_a_folder_and_its_file_is_not_reported(check):
    missing, wrong, _ = check({
        "pkg/__init__.py": _code("acme_save"),
        "pkg/disk.py": _code("acme_formats", write=None),
    }, ideas="""\
        acme_formats:
            - how: How is a format picked?
            - how_parent: pkg.__init__
    """)
    assert (missing, wrong) == ({}, {})


def test_functions_leaving_their_file_are_reported_once_at_the_top(check):
    _, wrong, lines = check({
        "pkg/__init__.py": _code("acme_save"),
        "pkg/disk.py": _code("pkg.__init__", write=None, draw="acme_show", colour="disk.draw", label="acme_show"),
    })
    assert wrong == {"pkg/disk.py::draw": ("pkg/disk.py", {"function": 1}), "pkg/disk.py::label": ("pkg/disk.py", {})}
    assert [line for line in lines if line.startswith("misplaced")] == [
        "misplaced_function pkg/disk.py::draw, pkg/disk.py::label (with 1 function(s))"]


def test_a_stray_file_is_reported_with_what_it_holds(check):
    _, wrong, lines = check({
        "pkg/__init__.py": _code("acme_save"),
        "pkg/disk.py": _code("pkg.__init__"),
        "pkg/page.py": _code("acme_show", draw=None),
    })
    assert wrong == {"pkg/page.py": ("pkg", {"function": 1})}
    assert "files: pkg = acme_mission > acme_save > __init__" in lines[3]
    assert "how:   acme_mission > acme_show" in lines[4]


def test_a_stray_subfolder_is_reported_once_for_all_its_files(check):
    _, wrong, _ = check({
        "pkg/__init__.py": _code("acme_save"),
        "pkg/web/__init__.py": _code("acme_show"),
        "pkg/web/page.py": _code("web.__init__", draw=None),
    })
    assert wrong == {"pkg/web": ("pkg", {"file": 1, "function": 1})}


def test_a_folder_with_no_entry_is_listed_with_the_idea_above_its_files(check):
    missing, wrong, _ = check({
        "tools/save/a.py": _code("acme_save"),
        "tools/save/b.py": _code("acme_save"),
        "tools/show.py": _code("acme_show"),
    })
    assert missing == {"tools": "acme_mission", "tools/save": "acme_save"}
    assert wrong == {}


def test_a_stand_in_serves_as_a_folders_entry_and_places_other_files(check):
    missing, wrong, _ = check({
        "tools/a.py": _code("acme_tools"),
        "tools/page.html": "<p>",
        "tools/b.py": _code("acme_show"),
    }, ideas="""\
        acme_tools:
            - source_file: tools
            - how: How is upkeep run by hand?
            - how_parent: acme_save
        acme_page:
            - source_file: tools/page.html
            - how: How is a page laid out?
            - how_parent: acme_show
    """)
    assert missing == {}
    assert wrong == {"tools/b.py": ("tools", {}), "tools/page.html": ("tools", {})}


def test_tests_are_listed_apart_from_code(check):
    _, _, lines = check({"tests/test_disk.py": _code("acme_save"), "tools/a.py": _code("acme_save")})
    assert lines == [
        "== code: 1 folder(s) with no how entry",
        "no_entry           tools (holds 1 files and folders): all below acme_save",
        "== code: 0 place(s) not below what contains them, in 0 group(s)",
        "== tests: 1 folder(s) with no how entry",
        "no_entry           tests (holds 1 files and folders): all below acme_save",
        "== tests: 0 place(s) not below what contains them, in 0 group(s)"]
