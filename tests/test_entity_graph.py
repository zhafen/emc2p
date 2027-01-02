"""Tests for emc2p.entity_graph on a small fake registry (fast, no ETL).

Components
----------
- how: How are the graph viewers checked?
- how_parent: emc2p_tooling_tests
"""

import json
import re
import subprocess
import textwrap

import pandas as pd
import pytest

from emc2p.entity_graph import registry_to_graph, render_graph_html, write_graph


class _Table:
    def __init__(self, rows):
        self._df = pd.DataFrame(rows)

    def to_pandas(self):
        return self._df.copy()


class FakeRegistry:
    def __init__(self, tables):
        self._tables = {k: _Table(v) for k, v in tables.items()}
        self.component_types = list(tables)

    def get(self, t):
        return self._tables[t]


def _entity(eid, key):
    return dict(value=eid, display_key=key, display_alias=key, path=f"f.{key}", filepath="f.yaml")


def _registry():
    return FakeRegistry({
        "entity_id": [_entity("e1", "a"), _entity("e2", "b")],
        "description": [
            dict(entity_id="e1", value="A thing", component_index=0, _source="x", modifier=None),
            dict(entity_id="e2", value=float("nan"), component_index=0, _source="x", modifier=None),
        ],
        "parent": [dict(entity_id="e2", parent_eid="e1", component_index=0)],
        "dangling": [dict(entity_id="e1", other_eid="missing", component_index=0)],
        "invalid_field": [dict(entity_id="e1", value="ignored")],
    })


def test_nodes_carry_entity_metadata_and_components():
    nodes = {n["id"]: n for n in registry_to_graph(_registry())["nodes"]}
    assert set(nodes) == {"e1", "e2"}
    assert nodes["e1"]["name"] == "a" and nodes["e1"]["file"] == "f.yaml"
    desc = next(c for c in nodes["e1"]["components"] if c["type"] == "description")
    assert desc["fields"] == {"value": "A thing"}


def test_nan_fields_and_internal_columns_are_dropped():
    nodes = {n["id"]: n for n in registry_to_graph(_registry())["nodes"]}
    desc = next(c for c in nodes["e2"]["components"] if c["type"] == "description")
    assert desc["fields"] == {}


def test_eid_fields_become_edges_only_for_known_targets():
    assert registry_to_graph(_registry())["edges"] == [dict(source="e2", target="e1", type="parent")]


def test_invalid_field_is_skipped():
    nodes = registry_to_graph(_registry())["nodes"]
    assert all(c["type"] != "invalid_field" for n in nodes for c in n["components"])


def test_render_embeds_data_and_escapes_script_close():
    html = render_graph_html(dict(nodes=[dict(id="x", name="</script>")], edges=[]))
    assert "/*__DATA__*/null" not in html
    assert "\\u003c/script>" in html and '"id":"x"' in html


def test_data_with_a_comment_and_a_script_tag_leaves_the_pages_own_script_alone():
    # A browser that meets "<!--" and then "<script" inside a script reads on past its closing tag.
    from emc2p.entity_graph import render_tree_html

    html = render_tree_html({"root": "r", "nodes": {"r": dict(name="<!-- <script> </script>", question=None, children=[])}})
    data = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert "<" not in data and json.loads(data)["nodes"]["r"]["name"] == "<!-- <script> </script>"


def test_write_graph_json_vs_html(tmp_path):
    j = write_graph(_registry(), tmp_path / "g.json")
    assert set(json.loads(j.read_text())) == {"nodes", "edges"}
    h = write_graph(_registry(), tmp_path / "sub" / "g.html")
    assert "<title>Entity Graph</title>" in h.read_text()


@pytest.mark.slow
def test_question_component_defaults_to_open(tmp_path):
    from emc2p.registrar import Registrar

    (tmp_path / "t.yaml").write_text("topic:\n    - question: Ship it?\n")
    nodes = registry_to_graph(Registrar.from_manifest([str(tmp_path)]).registry)["nodes"]
    q = next(c for n in nodes for c in n["components"] if c["type"] == "question")
    assert q["fields"] == {"value": "Ship it?", "status": "open"}


@pytest.mark.slow
def test_question_component_keeps_suggestion(tmp_path):
    from emc2p.registrar import Registrar

    (tmp_path / "t.yaml").write_text(
        "topic:\n    - question:\n          value: Ship it?\n          suggestion: Ship it\n")
    nodes = registry_to_graph(Registrar.from_manifest([str(tmp_path)]).registry)["nodes"]
    q = next(c for n in nodes for c in n["components"] if c["type"] == "question")
    assert q["fields"] == {"value": "Ship it?", "suggestion": "Ship it", "status": "open"}


@pytest.mark.slow
def test_registry_to_how_tree(tmp_path):
    from emc2p.entity_graph import registry_to_how_tree, render_how_tree_html
    from emc2p.registrar import Registrar

    (tmp_path / "t.yaml").write_text(textwrap.dedent("""\
        mission:
            - description: Root.
        part_a:
            - description: A.
            - how: How A?
            - how_parent: mission
        part_b:
            - description: B.
            - how: How B?
            - how_parent: mission
            - tests:
                  value: part_a
        part_c:
            - description: C.
            - how: How C?
            - how_parent:
                  value: part_a
                  note: Reused.
        test:
            - parent: directed_relation
            - field:
                  source: {type: entity_ref}
                  value: {type: entity_ref}
        tests:
            - parent: directed_relation
            - field:
                  value: {type: entity_ref}
        index:
            - test:
                  - source: part_b
                    value: part_c
        """))
    (tmp_path / "m.py").write_text(textwrap.dedent('''\
        """A module.

        Components
        ----------
        - how: How M?
        - how_parent: part_b
        """


        def f():
            """A function, under m by containment."""


        X = 1
        '''))
    (tmp_path / "v.yaml").write_text(textwrap.dedent("""\
        m__X:
            - description: A variable, under m by its source_file.
            - source_file: m.py::X
        """))
    tree = registry_to_how_tree(Registrar.from_manifest([str(tmp_path)]).registry)
    nodes = tree["nodes"]
    root = nodes[tree["root"]]
    assert root["name"] == "mission"
    # Every node carries its full entity path, however its name is shortened.
    assert root["path"].endswith("t.yaml:mission")
    assert {n["name"]: n["path"] for n in nodes.values()}["f"].endswith("m.f")
    assert [nodes[c]["question"] for c in root["children"]] == ["How A?", "How B?"]
    a, b = (nodes[c] for c in root["children"])
    assert [nodes[c]["name"] for c in a["children"]] == ["part_c"]
    c = nodes[a["children"][0]]
    assert c["note"] == "Reused."
    assert [nodes[t]["name"] for t in c["tests"]] == ["part_b"]
    assert c["hand_tests"] == []
    assert [nodes[t]["name"] for t in a["hand_tests"]] == ["part_b"] == [nodes[t]["name"] for t in a["tests"]]
    m = nodes[b["children"][0]]
    assert m["question"] == "How M?"
    assert sorted(nodes[x]["name"] for x in m["children"]) == ["f", "m__X"]
    assert "<title>X</title>" in render_how_tree_html(tree, title="X")


def test_is_validated_location():
    from emc2p.entity_graph import _is_validated_location

    assert _is_validated_location("tests/test_human_validated/test_scenarios/race/test_scenario.py::test_x")
    assert _is_validated_location("tests/test_acceptance.py::test_x")
    assert _is_validated_location("tests/test_dataflows/test_human_validated_examples.py")
    assert not _is_validated_location("tests/test_core.py::test_human_validated_thing")
    assert not _is_validated_location(None)


@pytest.mark.slow
def test_registry_to_how_tree_joins_projects(tmp_path):
    """A downstream project adopts an upstream entity via same_as; several roots get a virtual root."""
    from emc2p.entity_graph import registry_to_how_tree
    from emc2p.registrar import Registrar

    (tmp_path / "up").mkdir()
    (tmp_path / "down").mkdir()
    (tmp_path / "up" / "u.yaml").write_text(textwrap.dedent("""\
        up_mission:
            - description: Up.
        up_part:
            - how: How part?
            - how_parent: up_mission
        """))
    (tmp_path / "down" / "d.yaml").write_text(textwrap.dedent("""\
        down_mission:
            - description: Down.
        down_need:
            - how_parent: down_mission
        adopt_up_part:
            - same_as: up_part
            - how_parent: down_need
        """))
    reg = Registrar.from_manifest([str(tmp_path / "up"), str(tmp_path / "down")]).registry
    tree = registry_to_how_tree(reg)
    nodes = tree["nodes"]
    assert tree["root"] == "__how_root__"
    assert sorted(nodes[r]["name"] for r in nodes["__how_root__"]["children"]) == ["down_mission", "up_mission"]
    part = next(i for i, n in nodes.items() if n["name"] == "up_part")
    parents = sorted(nodes[i]["name"] for i, n in nodes.items() if part in n["children"])
    assert parents == ["down_need", "up_mission"]
    assert registry_to_how_tree(reg, root="up_mission")["nodes"][part]["question"] == "How part?"


def test_audit_how_tree_flags_self_and_child_references():
    from emc2p.entity_graph import audit_how_tree

    def node(name, q, children=()):
        return dict(name=name, question=q, children=list(children))

    tree = {"root": "m", "nodes": {
        "m": node("acme_mission", "How do people get value?", ["s", "x"]),
        "s": node("acme_save_file", "How are saved files written for the world?", ["w"]),
        "w": node("write_world", "How does the world get to disk?"),
        "x": node("export", "How does export work?"),
    }}
    found = {(v["name"], v["rule"]) for v in audit_how_tree(tree)}
    assert found == {
        ("acme_save_file", "self_reference"),   # "saved files" names save_file
        ("acme_save_file", "child_reference"),  # "written ... world" names write_world
        ("export", "self_reference"),
    }


def test_audit_how_tree_flags_nodes_with_too_many_children():
    from emc2p.entity_graph import audit_how_tree

    kids = [f"k{i}" for i in range(4)]
    tree = {"root": "m", "nodes": {
        "m": dict(name="acme_mission", question=None, children=["a", "b"]),
        "a": dict(name="wide", question="How do people get value?", children=kids),
        "b": dict(name="narrow", question="How is work done?", children=kids[:3]),
        **{k: dict(name=k, question=None, children=[]) for k in kids},
    }}
    found = [(v["name"], v["rule"], v["detail"]) for v in audit_how_tree(tree, max_children=3)]
    assert found == [("wide", "max_children", "4 children > 3")]


def test_audit_how_reads_field_validators_from_the_registry(tmp_path):
    from emc2p.entity_graph import audit_how
    from emc2p.registrar import Registrar

    (tmp_path / "t.yaml").write_text(textwrap.dedent("""\
        acme_mission:
            - description: Root.
        good:
            - how: How does the world get saved?
            - how_parent: acme_mission
        bad_form:
            - how: What now?
            - how_parent: acme_mission
        pronoun:
            - how: How is it done?
            - how_parent: acme_mission
        """))
    _, found = audit_how(Registrar.from_manifest([str(tmp_path)]).registry, root="acme_mission")
    assert sorted((v["name"], v["rule"]) for v in found) == [("bad_form", "how_form"), ("pronoun", "pronoun")]


def test_audit_how_flags_a_how_on_an_option_unless_allowed(tmp_path):
    from emc2p.entity_graph import audit_how
    from emc2p.registrar import Registrar

    (tmp_path / "t.yaml").write_text(textwrap.dedent("""\
        acme_mission:
            - description: Root.
        need:
            - how: How does the ball get kicked?
            - how_parent: acme_mission
        option_asked:
            - how: How is a kick aimed low?
            - how_parent: need
            - solution:
                  value: need
                  selected: false
        option_allowed:
            - how: How is a kick curved?
            - how_parent: need
            - solution:
                  value: need
                  selected: true
            - asks_own_how: true
        option_silent:
            - how_parent: need
            - solution: need
        needs_of_option:
            - how: How is a curved kick measured?
            - how_parent: option_allowed
            - dependence: need
        candidate_need:
            - how: How is a kick timed?
            - how_parent: need
            - requirement: need
        rival_need:
            - how_parent: acme_mission
            - requirement: need
        sole_implementation:
            - how: How is a kick recorded?
            - how_parent: acme_mission
            - solution: needs_of_option
        """))
    _, found = audit_how(Registrar.from_manifest([str(tmp_path)]).registry, root="acme_mission")
    assert sorted((v["name"], v["rule"], v["detail"]) for v in found) == [
        ("candidate_need", "option_how", "requirement"), ("option_asked", "option_how", "solution")]


@pytest.mark.slow
def test_audit_how_honours_a_project_max_children_config_row(tmp_path):
    from emc2p.entity_graph import audit_how
    from emc2p.registrar import Registrar

    kids = "".join(f"""
        kid{i}:
            - how: How does part {i} get done?
            - how_parent: wide""" for i in range(4))
    (tmp_path / "t.yaml").write_text(textwrap.dedent("""\
        acme_mission:
            - description: Root.
        wide:
            - how: How do people get value?
            - how_parent: acme_mission""") + textwrap.dedent(kids) + textwrap.dedent("""
        acme_how_settings:
            - same_as: how
            - config:
                  key: max_children
                  value: "3"
                  value_type: int
        """))
    _, found = audit_how(Registrar.from_manifest([str(tmp_path)]).registry, root="acme_mission")
    assert [(v["name"], v["rule"], v["detail"]) for v in found] == [("wide", "max_children", "4 children > 3")]


def test_how_coverage_lists_tracked_files_no_node_represents(tmp_path):
    import subprocess
    from emc2p.entity_graph import how_coverage, registry_to_how_tree
    from emc2p.registrar import Registrar

    (tmp_path / "graph.yaml").write_text(textwrap.dedent("""\
        acme_mission:
            - description: Root.
        acme_docs:
            - source_file: docs
            - how: How do people learn the tool?
            - how_parent: acme_mission
        """))
    (tmp_path / "m.py").write_text('"""M.\n\nComponents\n----------\n- how: How does work get done?\n'
                                   '- how_parent: acme_mission\n"""\nX = 1\n')
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# Guide\n")
    (tmp_path / "notes.txt").write_text("a\nb\n")
    (tmp_path / "empty.py").write_text("")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)

    registry = Registrar.from_manifest([str(tmp_path / "graph.yaml"), str(tmp_path / "m.py")]).registry
    tree = registry_to_how_tree(registry, root="acme_mission")
    assert how_coverage(registry, tree, [tmp_path]) == [dict(file=str(tmp_path / "notes.txt"), lines=2)]


@pytest.mark.slow
def test_emc2p_how_graph_passes_audit():
    import sys
    from pathlib import Path
    from emc2p.entity_graph import audit_how, how_coverage
    from emc2p.registrar import Registrar

    repo = Path(__file__).parents[1]
    sys.path.insert(0, str(repo / "apps" / "entity_graph"))
    from build_how_tree import expand

    paths = expand([str(repo / "docs" / "how_graph")]
                   + [f"py:{repo / d}" for d in ("emc2p", "apps", "scripts", "tests")])
    registry = Registrar.from_manifest(paths).registry
    tree, found = audit_how(registry, root="emc2p_mission")
    assert found == []
    assert how_coverage(registry, tree, [repo]) == []


@pytest.mark.slow
def test_undocumented_code_is_in_the_how_tree_and_breaks_no_rule(tmp_path, monkeypatch):
    """Classes, functions, methods and tests without a docstring hang from what contains them, an undocumented module too.

    Components
    ----------
    - how: How is the place of code that says nothing checked?
    - how_parent: how_tree._place_modules
    """
    from emc2p.entity_graph import audit_how, is_undocumented, registry_to_how_tree
    from emc2p.registrar import Registrar

    monkeypatch.chdir(tmp_path)
    files = {
        "graph.yaml": """\
            acme_mission:
                - description: Root.
            acme_checks:
                - source_file: tests
                - how: How is each test told apart?
                - how_parent: acme_mission
            """,
        "pkg/__init__.py": """\
            '''The package.

            Components
            ----------
            - how: How does work get done?
            - how_parent: acme_mission
            '''
            """,
        "pkg/bare.py": "class Box:\n    def size(self):\n        '''Its size.'''\n\n    def _fill(self):\n        pass\n\n\ndef work():\n    pass\n",
        "pkg/sub/__init__.py": "",
        "pkg/sub/deep.py": "def dig():\n    pass\n",
        # More tests than max_children, and one named after what the other file's docstring refers to.
        "tests/test_bare.py": "".join(f"def test_{i}():\n    def inner():\n        pass\n\n\n" for i in range(7)) + "def test_work_helper():\n    pass\n",
        "tests/test_told.py": "'''Told, but with no parent of its own.'''\n\n\ndef test_told():\n    pass\n",
        "pkg/helper.py": "'''Helper.\n\nComponents\n----------\n- how: How do others join in?\n- how_parent: bare.work\n'''\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(textwrap.dedent(text))
    registry = Registrar.from_manifest([p for p in files]).registry
    tree, found = audit_how(registry, root="acme_mission")
    nodes = tree["nodes"]
    parents = {n["path"].split(":")[1]: sorted(nodes[p]["name"] for p in nodes if i in nodes[p]["children"]) for i, n in nodes.items()}
    assert {k: v for k, v in parents.items() if "test_bare." not in k} == {
        "acme_mission": [], "acme_checks": ["acme_mission"], "pkg.__init__": ["acme_mission"],
        "pkg.bare": ["__init__"], "pkg.bare.Box": ["bare"], "pkg.bare.Box.size": ["Box"], "pkg.bare.Box._fill": ["Box"],
        "pkg.bare.work": ["bare"], "pkg.helper": ["work"], "pkg.sub.deep": ["__init__"], "pkg.sub.deep.dig": ["deep"],
        "tests.test_bare": ["acme_checks"], "tests.test_told": ["acme_checks"], "tests.test_told.test_told": ["test_told"],
    }
    assert sorted(k for k in parents if "test_bare." in k) == [*(f"tests.test_bare.test_{i}" for i in range(7)), "tests.test_bare.test_work_helper"]
    documented = {n["name"] for n in nodes.values() if not is_undocumented(n)}
    assert documented == {"acme_mission", "acme_checks", "__init__", "size", "helper", "test_told"}
    assert found == []
    assert registry_to_how_tree(registry)["nodes"].keys() >= nodes.keys()


@pytest.mark.slow
def test_every_definition_in_this_repo_is_in_the_how_tree(monkeypatch):
    """Counted apart from the loader: each class, function and method in the syntax trees, but for what is inside a function.

    Components
    ----------
    - how: How is the graph held to covering all code, tests included?
    - how_parent: how_tree.registry_to_how_tree
    """
    import ast
    from pathlib import Path
    from emc2p.entity_graph import registry_to_how_tree
    from emc2p.registrar import Registrar

    repo = Path(__file__).parents[1]
    monkeypatch.chdir(repo)
    files = sorted(str(p) for d in ("emc2p", "apps", "scripts", "tests") for p in Path(d).rglob("*.py"))

    def names(node, above):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                yield f"{above}.{child.name}"
                if isinstance(child, ast.ClassDef):
                    yield from names(child, f"{above}.{child.name}")
            else:
                yield from names(child, above)

    written = {f"{f}:{name}" for f in files for name in names(ast.parse(Path(f).read_text()), f[:-3].replace("/", "."))}
    tree = registry_to_how_tree(Registrar.from_manifest(["docs/how_graph", *files]).registry, root="emc2p_mission")
    assert len(written) > 1500 and written - {n.get("path") for n in tree["nodes"].values()} == set()


def test_registry_to_tree_nests_topics_with_components_and_open_questions(tmp_path):
    from emc2p.entity_graph import registry_to_tree, render_tree_html
    from emc2p.registrar import Registrar

    (tmp_path / "topics.yaml").write_text(textwrap.dedent("""\
        viewer:
            data:
                - description: The viewer.
                - topic:
                      prompt: Generalize the viewer.
                      prompt_time: "2026-12-13T01:00:00Z"
            status_field:
                - topic:
                      prompt: Should status say who responds?
                      prompt_time: "2026-12-13T01:05:00Z"
                - question:
                      value: Keep two statuses?
                - question:
                      value: Done already?
                      answer: Yes.
                      status: answered
        """))
    reg = Registrar.from_manifest([str(tmp_path)]).registry
    tree = registry_to_tree(reg, subtitle="topic", child_noun="subtopic")
    nodes = tree["nodes"]
    root = nodes[tree["root"]]
    assert root["name"] == "viewer" and root["description"] == "The viewer."
    assert root["question"] == "Generalize the viewer."
    assert tree["child_noun"] == "subtopic"
    (kid,) = root["children"]
    k = nodes[kid]
    assert k["name"] == "status_field" and k["open_questions"] == 1
    assert root["path"].endswith("topics.yaml:viewer") and k["path"] == root["path"] + ".status_field"
    (topic,) = k["components"]["topic"]
    assert topic["prompt_time"] == "2026-12-13T01:05:00Z" and "response" not in topic
    assert [q["status"] for q in k["components"]["question"]] == ["open", "answered"]
    html = render_tree_html(tree, "Topics")
    assert "<title>Topics</title>" in html and "Should status say who responds?" in html


def test_registry_to_tree_roots_include_childless_entities_with_subtitle_rows(tmp_path):
    """Flat topics (no parent, no children) are roots when they carry a subtitle row."""
    from emc2p.entity_graph import registry_to_tree
    from emc2p.registrar import Registrar

    (tmp_path / "topics.yaml").write_text(textwrap.dedent("""\
        combat:
            - topic:
                  prompt: One attack?
                  prompt_time: "2026-12-13T01:00:00Z"
        viewer:
            - topic:
                  prompt: Mobile friendly?
                  prompt_time: "2026-12-13T01:05:00Z"
        pro:
            - description: Not a topic.
        """))
    reg = Registrar.from_manifest([str(tmp_path)]).registry
    tree = registry_to_tree(reg, subtitle="topic", child_noun="subtopic")
    root = tree["nodes"][tree["root"]]
    assert sorted(tree["nodes"][c]["name"] for c in root["children"]) == ["combat", "viewer"]


LOUD = [{"type": "question", "when": {"status": ["open", None]}, "emphasise": "open question"}]


def test_render_tree_html_makes_open_questions_stand_out():
    import re
    from emc2p.entity_graph import render_tree_html

    tree = {"root": "r", "nodes": {"r": dict(name="r", question=None, children=[], open_questions=1)}, "rules": LOUD}
    html = render_tree_html(tree, "Q")
    # Page-level banner that jumps (cycling) to the next node with an open question.
    assert '<button id="qnav" hidden></button>' in html
    assert "function nextQuestion()" in html and "qnav.addEventListener('click', nextQuestion)" in html
    # Badges and card treatments: what needs someone here vs. only below.
    assert 'data-tone="attention"' in html and 'data-below="attention"' in html
    assert '.kid[data-tone="attention"]' in html and ".kid[data-below]" in html
    # Tabs carry a per-view count.
    assert 'class="tabq"' in html
    # An older payload's count alone, with no question listed, still marks the node.
    node = _page_data(html)["nodes"]["r"]
    assert node["tone"] == "attention" and node["badges"] == [dict(text="open question", tone="attention", count=1)]
    # The filled warning colour is defined for both themes.
    assert len(re.findall(r"--q-fill: #", html)) == 3 and len(re.findall(r"--q-on: #", html)) == 3
    assert "qcount" not in html


def _page_data(html):
    import re

    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_resolve_style_lets_later_rules_override_and_covers_matched_fields():
    from emc2p.entity_graph.component_styles import DEFAULT_STYLES, resolve_style

    def tone(t, extra=(), **row):
        return resolve_style(DEFAULT_STYLES + list(extra), t, row).get("tone")

    assert tone("question", value="A?") is tone("question", value="A?", status="open") is None  # a view's rules emphasise it
    assert tone("question", value="A?", status="answered") == "quiet"
    assert tone("question", value="A?", status="parked") is None
    assert tone("topic", prompt="P") == tone("topic", prompt="P", response="") == "pending"
    assert tone("topic", prompt="P", response="R") is None
    assert tone("solution", value="need", selected=True) == "good"
    assert tone("solution", value="need", selected=False) == tone("solution", value="need") == "quiet"
    assert resolve_style(DEFAULT_STYLES, "colour", {"value": "red"}) == {}
    # The label says what the matched field says, so that field isn't listed again; an absent one is nothing to hide.
    assert resolve_style(DEFAULT_STYLES, "question", {"value": "A?", "status": "open"})["said"] == ["status"]
    assert "said" not in resolve_style(DEFAULT_STYLES, "question", {"value": "A?"})
    # A caller's rule comes later: it can set a new type's look, or clear a default.
    plain = {"type": "solution", "when": {"selected": None, "date": None}, "tone": None, "label": None, "badge": None}
    assert resolve_style(DEFAULT_STYLES + [plain], "solution", {"value": "need"}) == {}
    assert tone("solution", [plain], value="need", date="2026-01-01") == "quiet"
    # Labels for fields add up; an attention style always has a badge to count by.
    both = [{"type": "t", "labels": {"a": "A"}}, {"labels": {"b": ""}}, {"type": ["s", "t"], "tone": "attention"}]
    assert resolve_style(both, "t", {}) == {"labels": {"a": "A", "b": ""}, "tone": "attention", "badge": "t"}


def test_style_rules_with_unknown_keys_or_tones_are_refused():
    from emc2p.entity_graph import render_tree_html

    for bad in ({"type": "t", "colour": "red"}, {"type": "t", "tone": "loud"}):
        with pytest.raises(ValueError, match="style rule"):
            render_tree_html({"root": "r", "nodes": {"r": dict(name="r", children=[])}, "styles": [bad]})


def test_entity_look_follows_from_its_components():
    from emc2p.entity_graph import render_trees_html

    def node(**comps):
        return dict(name="n", question=None, children=[], components=comps)

    nodes = {
        "open": node(solution=[{"value": "x", "selected": True}], topic=[{"prompt": "P"}],
                     question=[{"value": "A?", "status": "open"}, {"value": "B?"}, {"value": "C?", "status": "answered"}]),
        "answered": node(question=[{"value": "C?", "status": "answered"}]),
        "waiting": node(topic=[{"prompt": "P"}], question=[{"value": "C?", "status": "answered"}]),
        "chosen": node(solution=[{"value": "x"}, {"value": "y", "selected": True}]),
        "plain": node(note=[{"value": "N"}]),
        "blocked": node(ticket=[{"state": "blocked"}]),
    }
    tree = {"root": "open", "nodes": nodes, "rules": LOUD, "styles": [
        {"type": "ticket", "when": {"state": "blocked"}, "tone": "attention", "badge": "blocked ticket"}]}
    before = json.dumps(tree)
    view, other = (v["tree"] for v in _page_data(render_trees_html([("A", tree), ("B", {"root": "open", "nodes": nodes})]))["views"])
    assert json.dumps(tree) == before  # the caller's tree is left as it was
    look = {i: (n["tone"], [(b["text"], b["count"]) for b in n["badges"]]) for i, n in view["nodes"].items()}
    assert look == {
        "open": ("attention", [("open question", 2), ("✓ selected", 1)]),
        "answered": ("quiet", []),
        "waiting": ("pending", []),
        "chosen": ("good", [("✓ selected", 1)]),
        "plain": (None, []),
        "blocked": ("attention", [("blocked ticket", 1)]),
    }
    assert other["nodes"]["blocked"]["tone"] is None  # a tree's rules are its own
    quiet = other["nodes"]["open"]  # by default an open question is an ordinary, labelled box
    assert quiet["tone"] == "pending" and [b["text"] for b in quiet["badges"]] == ["✓ selected"]
    assert other["component_styles"][quiet["components"]["question"][0]["_style"]]["label"] == "Open question"
    row = view["nodes"]["blocked"]["components"]["ticket"][0]
    assert view["component_styles"][row["_style"]]["badge"] == "blocked ticket"


def test_older_payload_fields_become_components_once():
    from emc2p.entity_graph import render_tree_html

    old = dict(name="n", question=None, children=[], description="D.", note="N.", open_questions=1,
               components={"question": [{"value": "A?", "status": "open"}]})
    new = dict(old, open_questions=0, components={"description": [{"value": "D.", "_index": 0}], "link": [{"value": "x", "note": "N."}]})
    nodes = _page_data(render_tree_html({"root": "o", "nodes": {"o": old, "n": new, "bare": dict(name="b", children=[])}, "rules": LOUD}))["nodes"]
    texts = {i: {t: [r["value"] for r in rows] for t, rows in n["components"].items()} for i, n in nodes.items()}
    assert texts == {"o": {"question": ["A?"], "description": ["D."], "note": ["N."]},
                     "n": {"description": ["D."], "link": ["x"]}, "bare": {}}
    assert nodes["o"]["badges"][0]["count"] == 1  # the listed question, not that and the count
    assert "_index" not in nodes["o"]["components"]["description"][0]


def test_component_index_is_left_out_where_it_does_not_identify_a_row():
    from emc2p.entity_graph import registry_to_tree

    def row(eid, i, **f):
        return dict(entity_id=eid, component_index=i, **f)

    ids = [_entity(i, i) for i in ("a", "b", "c", "d")]
    ids[2]["filepath"] = "c.py"
    tree = registry_to_tree(FakeRegistry({
        "entity_id": ids,
        "parent": [row("a", 0, parent_eid="x")],
        "field": [row("a", 1, value="own", is_inherited=False), row("a", 2, value="taken", is_inherited=True)],
        "note": [row("a", 2, value="kept"), row("a", 4, value="one"), row("b", 0, value="mine"), row("c", 0, value="doc")],
        "todo": [row("a", 4, value="two"), row("b", 1, value="theirs")],
        "same_as": [row("b", 0, value="b")],
        "loose": [dict(entity_id="d", value="no index at all")],
        "invalid_field": [row("a", 1, value="reported")],
    }), root=["f.a", "f.b", "f.c", "f.d"])
    got = {(i, r["value"]): r.get("_index") for i, n in tree["nodes"].items() for rows in n["components"].values() for r in rows}
    assert got == {("a", "own"): 1, ("a", "taken"): None, ("a", "kept"): 2, ("a", "one"): None, ("a", "two"): None,
                   ("b", "mine"): None, ("b", "theirs"): None, ("b", "b"): None, ("c", "doc"): None,
                   ("d", "no index at all"): None}


@pytest.mark.slow
def test_component_index_finds_the_item_in_the_yaml_list(tmp_path):
    import yaml

    from emc2p.entity_graph import registry_to_how_tree, registry_to_tree
    from emc2p.registrar import Registrar

    text = textwrap.dedent("""\
        kitchen:
            data:
                - description: A kitchen.
                - seasonal
                - topic:
                      prompt: Plan it.
                - how: How is bread made?
            oven:
                - parent: tool
                - topic:
                      prompt: Which one?
                - question: A deck oven?
                - how_parent: kitchen
                - topic:
                      prompt: Where?
        tool:
            - description: Something used.
        """)
    (tmp_path / "k.yaml").write_text(text)
    data = yaml.safe_load(text)
    lists = {"kitchen": data["kitchen"]["data"], "oven": data["kitchen"]["oven"], "tool": data["tool"]}
    registry = Registrar.from_manifest([str(tmp_path)]).registry
    found = {}
    for tree in (registry_to_tree(registry, root=["kitchen", "tool"]), registry_to_how_tree(registry, root="kitchen")):
        for n in tree["nodes"].values():
            for t, rows in n["components"].items():
                for r in rows:
                    item = lists[n["name"].rsplit(".", 1)[-1]][r["_index"]]
                    assert t == (item if isinstance(item, str) else next(iter(item)))
                    if t == "topic":
                        assert r["prompt"] == item["topic"]["prompt"]
                    found.setdefault(n["name"].rsplit(".", 1)[-1], set()).add(r["_index"])
    assert found == {"kitchen": {0, 1, 2, 3}, "oven": {1, 2, 3, 4}, "tool": {0}}  # oven's 0 is its parent row


def test_render_trees_html_embeds_every_view_behind_a_switch():
    import json
    import re
    from emc2p.entity_graph import render_trees_html

    def tree(name):
        return {"root": "r", "nodes": {"r": dict(name=name, question=None, children=[])}}

    html = render_trees_html([("Topics", tree("t")), ("How", tree("h"))], "Both")
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert [v["label"] for v in data["views"]] == ["Topics", "How"]
    assert data["views"][1]["tree"]["nodes"]["r"]["name"] == "h"
    assert "<title>Both</title>" in html and 'id="tabs"' in html


def test_diff_trees_marks_added_removed_changed_and_moved_nodes():
    from emc2p.entity_graph import diff_trees

    def node(name, q=None, children=()):
        return dict(name=name, question=q, description=None, note=None, location=None,
                    components={}, children=list(children))

    old = {"root": "m", "nodes": {
        "m": node("mission", children=["a", "b", "gone"]),
        "a": node("a", "How A?"), "b": node("b", "How B?", children=["x"]),
        "x": node("x"), "gone": node("gone", children=["gone_kid"]), "gone_kid": node("gone_kid"),
    }}
    new = {"root": "m", "nodes": {
        "m": node("mission", children=["a", "b", "new"]),
        "a": node("a", "How is A done?", children=["x"]), "b": node("b", "How B?"),
        "x": node("x"), "new": node("new"),
    }}
    tree = diff_trees(old, new)
    n = tree["nodes"]
    assert tree["diff"] is True and tree["root"] == "m"
    assert {i: v["change"] for i, v in n.items()} == {
        "m": None, "a": "changed", "b": None, "x": "changed",
        "new": "added", "gone": "removed", "gone_kid": "removed"}
    assert n["a"]["was"] == {"question": "How A?"}
    assert n["x"]["was"] == {"parents": ["b"]}
    assert n["m"]["children"] == ["a", "b", "new", "gone"]
    assert n["gone"]["children"] == ["gone_kid"] and n["b"]["children"] == []


def test_diff_trees_links_each_change_to_its_lines_in_the_github_diff():
    import hashlib

    from emc2p.entity_graph import diff_trees

    gh, base, head = "https://github.com/o/r", "a" * 40, "b" * 40

    def node(name, q, url=None):
        return dict(name=name, question=q, description=None, note=None, location=None,
                    components={}, children=[], source_url=url)

    old = {"root": "m", "nodes": {"m": dict(node("m", None, f"{gh}/blob/{base}/m.py#L1"), children=["a", "gone"]),
                                  "a": node("a", "How A?", f"{gh}/blob/{base}/pkg/a.py#L3"),
                                  "gone": node("gone", "How G?", f"{gh}/blob/{base}/pkg/g.py#L9")}}
    new = {"root": "m", "nodes": {"m": dict(node("m", None, f"{gh}/blob/{head}/m.py#L1"), children=["a", "new"]),
                                  "a": node("a", "How is A done?", f"{gh}/blob/{head}/pkg/a.py#L4"),
                                  "new": node("new", "How N?", f"{gh}/blob/{head}/pkg/n.py#L7")}}
    n = diff_trees(old, new)["nodes"]
    anchor = lambda path: "#diff-" + hashlib.sha256(path.encode()).hexdigest()
    compare = f"{gh}/compare/{base}...{head}"
    assert n["new"]["diff_url"] == compare + anchor("pkg/n.py") + "R7"
    assert n["gone"]["diff_url"] == compare + anchor("pkg/g.py") + "L9"
    assert n["a"]["diff_url"] == compare + anchor("pkg/a.py")
    assert "diff_url" not in n["m"]


def test_add_inline_diffs_gives_each_change_its_own_lines_of_the_git_diff(tmp_path):
    import subprocess

    from emc2p.entity_graph import add_inline_diffs, diff_trees

    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True, check=True).stdout.strip()

    git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    git("remote", "add", "origin", "https://github.com/o/r.git")
    f = tmp_path / "m.py"
    f.write_text("def a():\n    return 1\n\n\ndef b():\n    return 2\n")
    git("add", "."); git("commit", "-qm", "one"); base = git("rev-parse", "HEAD")
    f.write_text("def a():\n    return 10\n\n\ndef b():\n    return 2\n\n\ndef c():\n    return 3\n")
    git("commit", "-qam", "two"); head = git("rev-parse", "HEAD")
    gh = "https://github.com/o/r"

    def node(name, q, sha, line):
        return dict(name=name, question=q, description=None, note=None, location=None, components={},
                    children=[], source_url=f"{gh}/blob/{sha}/m.py#L{line}")

    old = {"root": "a", "nodes": {"a": dict(node("a", "How A?", base, 1), children=["b"]), "b": node("b", "How B?", base, 5)}}
    new = {"root": "a", "nodes": {"a": dict(node("a", "How is A done?", head, 1), children=["b", "c"]),
                                  "b": node("b", "How B?", head, 5), "c": node("c", "How C?", head, 9)}}
    n = add_inline_diffs(diff_trees(old, new), [str(tmp_path)])["nodes"]
    assert ["-", 2, "    return 1"] in n["a"]["inline_diff"] and ["+", 2, "    return 10"] in n["a"]["inline_diff"]
    assert all(r[1] < 5 for r in n["a"]["inline_diff"])  # stops before b's line
    assert ["+", 9, "def c():"] in n["c"]["inline_diff"]
    assert "inline_diff" not in n["b"]


def test_mark_how_only_flags_changes_that_only_add_or_move_how_data():
    from emc2p.entity_graph import mark_how_only

    nodes = {
        "parent": dict(change="changed", inline_diff=[[" ", 1, "def f():"], ["+", 2, '    - how_parent: grp']]),
        "dict": dict(change="changed", inline_diff=[["+", 3, '        __iacs__ = {'], ["+", 4, '            "how": "How?",'], ["+", 5, "        }"]]),
        "moved": dict(change="changed", was={"parents": ["x"]}),
        "group": dict(change="added", location="docs/how.yaml", inline_diff=[["+", 1, "grp:"], ["+", 2, "    - description: A group."],
                                                                            ["+", 3, "    - how: How?"]]),
        "reflowed": dict(change="changed", inline_diff=[["-", 5, '    """Does f."""'], ["+", 5, '    """Does f.'], ["+", 6, ""],
                                                       ["+", 7, "    Components"], ["+", 8, "    ----------"],
                                                       ["+", 9, "    - how_parent: grp"], ["+", 10, '    """']]),
        "reparented": dict(change="changed", inline_diff=[["-", 7, "    - how_parent: old"], ["+", 7, "    - how_parent: new"]]),
        "code": dict(change="changed", inline_diff=[["+", 2, "    return 2"], ["+", 3, "    - how: How?"]]),
        "reworded": dict(change="changed", was={"parents": ["x"], "description": "old"}),
        "newfunc": dict(change="added", location="m.py::g", inline_diff=[["+", 1, "    - how: How?"]]),
    }
    n = mark_how_only({"root": "parent", "nodes": nodes})["nodes"]
    assert {k for k, d in n.items() if d.get("how_only")} == {"parent", "dict", "moved", "group", "reflowed", "reparented"}


def _sig_tree(q="How A?", kids=("a",)):
    def node(name, q=None, children=()):
        return dict(name=name, question=q, description=None, note=None, location=None,
                    components={}, children=list(children))
    return {"root": "m", "nodes": {"m": node("mission", children=list(kids)), "a": node("a", q)}}


def test_diff_trees_signs_each_change_by_its_content():
    from emc2p.entity_graph import diff_trees

    base = {"root": "m", "nodes": {"m": _sig_tree(kids=())["nodes"]["m"]}}
    first = diff_trees(_sig_tree("How A?"), _sig_tree("How is A done?"))["nodes"]
    again = diff_trees(_sig_tree("How A?"), _sig_tree("How is A done?"))["nodes"]
    further = diff_trees(_sig_tree("How A?"), _sig_tree("How is A done now?"))["nodes"]
    added = diff_trees(base, _sig_tree("How A?"))["nodes"]
    removed = diff_trees(_sig_tree("How A?"), base)["nodes"]
    sig = first["a"]["change_sig"]
    assert isinstance(sig, str) and len(sig) == 12
    assert again["a"]["change_sig"] == sig  # identical change: the "Viewed" check holds
    assert further["a"]["change_sig"] != sig  # a new change to the node: the check resets
    assert len({sig, added["a"]["change_sig"], removed["a"]["change_sig"]}) == 3
    assert "change_sig" not in first["m"]  # unchanged nodes carry no signature


def test_diff_trees_ignores_a_different_or_missing_path():
    from emc2p.entity_graph import diff_trees

    def with_paths(tree, prefix):
        return dict(tree, nodes={i: dict(n, path=f"{prefix}:{i}") for i, n in tree["nodes"].items()})

    def changes(old, new):
        return {i: (n["change"], n.get("change_sig"), n.get("was")) for i, n in diff_trees(old, new)["nodes"].items()}

    a, b = _sig_tree("How A?"), _sig_tree("How B?")
    assert {c for c, _, _ in changes(a, with_paths(a, "f")).values()} == {None}  # an older tree has no paths
    assert {c for c, _, _ in changes(with_paths(a, "e"), with_paths(a, "f")).values()} == {None}
    # A real change keeps the signature it had before nodes carried paths, so "Viewed" checks hold.
    assert changes(with_paths(a, "e"), with_paths(b, "f")) == changes(a, b)
    gone = _sig_tree(kids=())
    del gone["nodes"]["a"]
    assert changes(with_paths(a, "e"), with_paths(gone, "f")) == changes(a, gone)


def test_diff_trees_ignores_moved_components_and_rows_a_node_also_holds_as_fields():
    from emc2p.entity_graph import diff_trees

    def tree(**comps):
        t = _sig_tree("How A?")
        t["nodes"]["a"]["components"] = comps
        return t

    older = tree(topic=[{"prompt": "P"}])  # built before components carried an index, or listed the question
    newer = tree(topic=[{"prompt": "P", "_index": 3}], how=[{"value": "How A?", "_index": 0, "_in_fields": True}])
    edited = tree(topic=[{"prompt": "Q", "_index": 3}])
    assert diff_trees(older, newer)["nodes"]["a"]["change"] is None
    a, b = (diff_trees(t, edited)["nodes"]["a"] for t in (older, newer))
    assert a["was"] == b["was"] == {"components": ["topic"]} and a["change_sig"] == b["change_sig"]


def test_render_tree_html_has_a_button_that_copies_the_entity_path():
    from emc2p.entity_graph import render_tree_html

    html = render_tree_html(_sig_tree(), "D")
    assert "!path || (type && index === undefined) ? ''" in html  # no path (older data) or no index: no button (data_viewer.js)
    for hook in ("data-copy=", "entity path of", "component path of", "navigator.clipboard.writeText", "document.execCommand('copy')",
                 "Copy the path from here", 'id="said" class="vh" role="status" aria-live="polite"'):
        assert hook in html


def test_render_diff_tree_has_viewed_checks_and_progress():
    from emc2p.entity_graph import diff_trees, render_tree_html

    html = render_tree_html(diff_trees(_sig_tree("How A?"), _sig_tree("How B?")), "D")
    for hook in ('"Changes only"', "const counted = id", '"Hide viewed"', 'id="viewprog"', 'data-viewed=', "change_sig", "localStorage", "of ${m} change",
                 "deep(q) - deep(p)", "Click to jump to the deepest one."):
        assert hook in html


def test_render_tree_html_has_bookmarks():
    from emc2p.entity_graph import render_tree_html, render_trees_html

    html = render_tree_html(_sig_tree(), "D")
    # A toggle per node, a panel listing them, and storage per page title.
    for hook in ('id="bmbtn"', 'id="bmpanel"', "data-mark=", "aria-pressed=", "emc2p.bookmarks:${document.title}",
                 "addEventListener('storage'", "no longer on the page", "No bookmarks yet", "isn’t keeping bookmarks"):
        assert hook in html
    # The toggle sits beside the card's button, never inside it, on child cards and link cards alike.
    assert "after: col ? '' : acts(id, viewBox(id))" in html and "</button>${after}</div>" in html
    assert "go ›</span></button>${acts(id)}</div>" in html
    # The synthetic roots that join several top-level nodes aren't nodes to bookmark.
    assert "SYNTH.includes(id) ? ''" in html and "SYNTH = ['__tree_root__', '__how_root__']" in html
    # Stored text is escaped before it goes into the page.
    assert "esc(name)" in html and "${m.name}" not in html
    assert 'id="bmpanel"' in render_trees_html([("A", _sig_tree()), ("B", _sig_tree())], "Both")


def _git_repo(path, remote):
    """A one-commit git checkout at `path` whose origin is `remote`; returns its HEAD."""
    import subprocess

    def git(*a):
        return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("remote", "add", "origin", remote)
    git("add", ".")
    git("commit", "-qm", "init")
    return git("rev-parse", "HEAD")


def test_source_url_pins_commit_and_picks_blob_tree_and_line(tmp_path):
    from emc2p.entity_graph.source_links import source_url

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text("X = 1\n")
    sha = _git_repo(tmp_path, "git@github.com:acme/widget.git")
    base = "https://github.com/acme/widget"
    assert source_url(tmp_path / "pkg" / "m.py", 1) == f"{base}/blob/{sha}/pkg/m.py#L1"
    assert source_url(tmp_path / "pkg" / "m.py") == f"{base}/blob/{sha}/pkg/m.py"
    assert source_url(tmp_path / "pkg", 3) == f"{base}/tree/{sha}/pkg"
    assert source_url(tmp_path / "missing.py", 2) is None
    repos = {str(tmp_path): dict(url="https://github.com/other/repo", commit="abc123")}
    assert source_url(tmp_path / "pkg" / "m.py", 1, repos) == "https://github.com/other/repo/blob/abc123/pkg/m.py#L1"


def test_definition_line_finds_python_yaml_and_plain_names(tmp_path):
    from emc2p.entity_graph.source_links import definition_line

    (tmp_path / "m.py").write_text(textwrap.dedent('''\
        """Doc mentioning Thing.go first."""
        LIMIT = 3


        class Thing:
            size: int = 0

            @property
            def go(self):
                run.call(LIMIT)
        '''))
    (tmp_path / "t.yaml").write_text(textwrap.dedent("""\
        other:
            - description: mentions sub
        top:
            data:
                - description: x
            sub:
                - topic: y
        """))
    py, y = tmp_path / "m.py", tmp_path / "t.yaml"
    assert [definition_line(py, n) for n in ("LIMIT", "Thing", "Thing.size", "Thing.go")] == [2, 5, 6, 9]
    assert definition_line(py, "run.call") == 10  # not a definition: the first mention
    assert definition_line(py, "nowhere") is None
    assert [definition_line(y, n) for n in ("other", "top", "top.sub")] == [1, 3, 6]


@pytest.mark.slow
def test_add_source_urls_links_each_kind_of_node(tmp_path):
    from emc2p.entity_graph import registry_to_how_tree
    from emc2p.entity_graph.source_links import add_source_urls
    from emc2p.registrar import Registrar

    app, lib = tmp_path / "app", tmp_path / "lib"
    (app / "docs").mkdir(parents=True)
    (lib / "lib").mkdir(parents=True)
    (lib / "lib" / "core.py").write_text("\n\ndef helper():\n    pass\n")
    (app / "docs" / "guide.md").write_text("# Guide\n")
    (app / "graph.yaml").write_text(textwrap.dedent("""\
        acme_mission:
            - description: Root.
        acme_docs:
            - source_file: docs
            - how: How do people learn the tool?
            - how_parent: acme_mission
        acme_helper:
            - source_file: lib:lib/core.py::helper
            - how: How is shared work reused?
            - how_parent: acme_mission
        """))
    (app / "m.py").write_text(textwrap.dedent('''\
        """M.

        Components
        ----------
        - how: How does work get done?
        - how_parent: acme_mission
        """


        def f():
            """F."""
        '''))
    app_sha = _git_repo(app, "https://github.com/acme/app.git")
    lib_sha = _git_repo(lib, "https://github.com/acme/lib")
    registry = Registrar.from_manifest([str(app / "graph.yaml"), str(app / "m.py")]).registry
    tree = add_source_urls(registry, registry_to_how_tree(registry, root="acme_mission"))
    urls = {n["name"]: n.get("source_url") for n in tree["nodes"].values()}
    a = f"https://github.com/acme/app/blob/{app_sha}"
    assert urls["acme_mission"] == f"{a}/graph.yaml#L1"
    assert urls["acme_docs"] == f"https://github.com/acme/app/tree/{app_sha}/docs"
    assert urls["acme_helper"] == f"https://github.com/acme/lib/blob/{lib_sha}/lib/core.py#L3"
    assert urls["m"] == f"{a}/m.py"
    assert urls["f"] == f"{a}/m.py#L10"


def test_render_tree_html_has_a_source_link_that_does_not_navigate():
    from emc2p.entity_graph import render_tree_html

    tree = dict(root="a", child_noun="child", nodes={"a": dict(
        name="a", kind="function", description=None, question=None, note=None, location="m.py::a",
        source_url="https://github.com/o/r/blob/abc/m.py#L1", children=[], tests=[], hand_tests=[], validated=False)})
    html = render_tree_html(tree)
    assert "https://github.com/o/r/blob/abc/m.py#L1" in html
    assert 'class="src" href="${esc(n.source_url)}" target="_blank" rel="noopener"' in html
    assert "e.target.closest('.viewed, a[href]')" in html


def _registry_builder():
    from emc2p.entity_graph import registry_view
    return registry_view


def test_registry_tree_app_is_a_thin_wrapper_over_the_package():
    import sys
    from pathlib import Path

    from emc2p.entity_graph import registry_view

    sys.path.insert(0, str(Path(__file__).parents[1] / "apps" / "entity_graph"))
    import build_registry_tree
    assert build_registry_tree.world_tree is registry_view.world_tree
    assert build_registry_tree.save_sources is registry_view.save_sources


def test_the_page_script_parses_and_has_a_desktop_layout(tmp_path):
    from emc2p.entity_graph import render_tree_html

    html = render_tree_html(_sig_tree(), "D")
    for k, script in enumerate(re.findall(r"<script>(.*?)</script>", html, re.S)):
        (tmp_path / f"{k}.js").write_text(script)
        done = subprocess.run(["node", "--check", str(tmp_path / f"{k}.js")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
    # Columns only in a window wide enough for them, with a switch back to one column that is remembered.
    assert "matchMedia('(min-width: 1000px) and (min-height: 480px)')" in html and 'id="layout"' in html and "'emc2p.layout'" in html
    # What is below the open node fills the pane as cards; only the levels above that node are columns.
    assert "WIDE ? overHtml(kids, d)" in html and "path.slice(0, -1).map(" in html and '<div class="crows">' in html


def test_render_tree_html_inlines_the_shared_data_viewer():
    from emc2p.entity_graph import DATA_VIEWER_PLACEHOLDER, data_viewer_js, render_tree_html

    js = data_viewer_js()
    assert js.startswith("// The registry data viewer") and "</script" not in js
    html = render_tree_html({"root": "r", "nodes": {"r": dict(name="r", question=None, children=[])}}, "T")
    assert DATA_VIEWER_PLACEHOLDER not in html and "const DataViewer = (() =>" in html
    # The page's own script builds on it rather than keeping a copy.
    assert html.index("const DataViewer") < html.index("DataViewer.filterState(N, ROOT, rules, ON, pathTo, ruleRows)")
    assert "DataViewer.stepHtml(" in html and "DataViewer.kidHtml(" in html and "DataViewer.compsHtml(" in html
    assert "DataViewer.index(VIEWS[v].tree.nodes, VIEWS[v].tree.root)" in html


def _run_data_viewer(script: str):
    """Run `script` under node with DataViewer defined; return what it prints, parsed as JSON."""
    import shutil
    import subprocess

    from emc2p.entity_graph import DATA_VIEWER_PATH

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node], input=DATA_VIEWER_PATH.read_text() + "\n" + script, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_data_viewer_shows_rows_as_of_a_time_collapsing_current_value_types():
    got = _run_data_viewer("""
      const rows = [['rock', 'position', 1, {x: 0}], ['rock', 'position', 5, {x: 2}], ['rock', 'object', null, {type: 'rock'}],
                    ['rock', 'hit', 2, {by: 'a'}], ['rock', 'hit', 6, {by: 'b'}], ['rock', 'description', 1, {value: 'A rock.'}],
                    ['tree', 'position', 4, {x: 9}], ['ev', 'event', null, {start_time: 3}]];
      const tree = DataViewer.treeFromRows(rows, {name: 'w', collapse: ['position', 'description'], born: {ev: 3}});
      const at = (t, all) => DataViewer.nodesAt(tree, t, all);
      console.log(JSON.stringify({
        root: tree.nodes[tree.root].children,
        t3: at(3, false), t9: at(9, false).rock.components, all9: at(9, true).rock.components,
        st: DataViewer.filterState(at(9, false), tree.root, [{type: '*', filter: 'only'}], new Set(['position']), id => [tree.root, id]).MATCH.size,
      }));""")
    assert got["root"] == ["rock", "tree", "ev"]
    # By time 3: the tree (first row at 4) isn't there yet; the event (born 3) is; the rock has its rows so far.
    assert set(got["t3"]) == {"__tree_root__", "rock", "ev"} and got["t3"]["__tree_root__"]["children"] == ["rock", "ev"]
    rock3 = got["t3"]["rock"]
    # The description is one of its components (a box like any other), and also its text.
    assert rock3["components"] == {"position": [{"x": 0, "time": 1}], "object": [{"type": "rock"}], "hit": [{"by": "a", "time": 2}],
                                   "description": [{"value": "A rock.", "time": 1}]}
    assert rock3["description"] == "A rock."
    # A current-value type keeps only its latest row; an accumulating one keeps every row; all history keeps both.
    assert got["t9"]["position"] == [{"x": 2, "time": 5}] and len(got["t9"]["hit"]) == 2
    assert len(got["all9"]["position"]) == 2
    assert got["st"] == 2  # rock and tree hold a position


def test_an_own_hide_filter_drops_only_what_matches_with_all_below():
    """Undocumented code is hidden without taking along the documented code around and inside it.

    Components
    ----------
    - how: How is a page kept from flooding with undocumented code?
    - how_parent: emc2p.entity_graph.component_styles.styled_tree
    """
    from emc2p.entity_graph.component_styles import DEFAULT_RULES, check_styles

    rule = next(r for r in DEFAULT_RULES if r["type"] == "undocumented")
    assert rule["on"]
    got = _run_data_viewer("""
      const bare = {undocumented: [{value: ''}]}, N = {
        r: {children: ['told', 'cls', 'lone']}, told: {children: ['f', 'g'], components: {description: [{value: 'd'}]}},
        f: {children: [], components: bare}, g: {children: [], components: {}},
        cls: {children: ['m', 'n'], components: bare}, m: {children: [], components: {}}, n: {children: [], components: bare},
        lone: {children: ['x'], components: bare}, x: {children: [], components: bare}};
      const rule = %s, ix = DataViewer.index(N, 'r');
      const st = on => DataViewer.filterState(N, 'r', [rule], new Set(on), ix.pathTo);
      console.log(JSON.stringify({on: [...st([rule.label]).SHOWN], off: st([]).SHOWN, dropped: [...st([rule.label]).DROPPED]}));""" % json.dumps(rule))
    assert set(got["on"]) | {"r"} == {"r", "told", "g", "cls", "m"}
    assert got["off"] is None and set(got["dropped"]) == {"f", "n", "lone", "x"}
    with pytest.raises(ValueError, match="own"):
        check_styles([], [{"type": "a", "label": "A", "filter": "only", "own": True}])


def test_data_viewer_shows_a_retracted_row_only_with_all_history_and_marked():
    got = _run_data_viewer("""
      const rows = [['rock', 'position', 1, {x: 0}, null], ['rock', 'position', 5, {x: 2}, null, 1]];
      const tree = DataViewer.treeFromRows(rows, {name: 'w', collapse: ['position']});
      const at = all => DataViewer.nodesAt(tree, 9, all).rock;
      console.log(JSON.stringify({now: at(false).components, all: at(true).components,
        html: DataViewer.compsHtml({id: 'rock', name: 'rock'}, at(true).components, {}, new Set())}));""")
    assert got["now"] == {"position": [{"x": 0, "time": 1}]}
    assert got["all"] == {"position": [{"x": 0, "time": 1}, {"x": 2, "time": 5, "_retracted": True}]}
    assert got["html"].count('class="cbox crow retracted"') == 1 and got["html"].count("<b>retracted</b>") == 1


def test_data_viewer_shares_markup_with_the_topics_page():
    got = _run_data_viewer("""
      const N = {r: {name: 'r', children: ['a', 'b']}, a: {name: 'a', children: [], components: {position: [{x: 1, _index: 0}]}},
                 b: {name: 'b', children: [], components: {description: [{value: 'd'}], question: [{value: 'Why?', status: 'open', _style: 0}]}}};
      const styles = [{tone: 'attention', label: 'Open question', anchor: 'q', said: ['status']}];
      const ix = DataViewer.index(N, 'r'), st = DataViewer.filterState(N, 'r', [{type: '*', filter: 'only'}], new Set(['position']), ix.pathTo);
      console.log(JSON.stringify({kids: ix.KIDS.r, path: ix.pathTo('a'), bar: DataViewer.filterBarHtml(st, new Set(['position']), 'r'),
        kid: DataViewer.kidHtml({id: 'b', depth: 1, name: 'b', miss: true}),
        a: DataViewer.compsHtml({id: 'a', path: 'f.yaml:a', name: 'a'}, N.a.components, null, new Set()),
        b: DataViewer.compsHtml({id: 'b', name: 'b'}, N.b.components, styles, new Set())}));""")
    assert got["kids"] == ["a", "b"] and got["path"] == ["r", "a"]
    assert 'data-filter="description"' in got["bar"] and 'aria-pressed="true"' in got["bar"] and "Showing 1 of 2 with position" in got["bar"]
    assert 'class="kid fmiss"' in got["kid"] and 'data-id="b"' in got["kid"]
    # Every component is a box of the same parts; a styled one takes its tone, label and anchor from its style.
    assert got["a"].startswith('<details class="csec comp" data-comp="position" open><summary>position</summary><div class="crows"><div class="cbox crow" id="position-a-0">')
    assert 'data-copy="f.yaml:a#0"' in got["a"] and '<span class="fk">x</span><span class="fv">1</span>' in got["a"]
    assert '<div class="cbox crow" id="q-b-0" data-tone="attention">' in got["b"] and "<b>Open question</b>" in got["b"]
    assert "status" not in got["b"] and "data-copy" not in got["b"]


def test_registry_tree_reads_one_source_preferring_the_current_world_export(tmp_path):
    b = _registry_builder()
    save = tmp_path / "save"
    save.mkdir()
    (save / "scenario.yaml").write_text("a: []\n")
    assert b.save_sources(save) == [save / "scenario.yaml"]
    (save / "world_history").mkdir()
    (save / "world_history" / "w.yaml").write_text("a: []\n")
    assert b.save_sources(save) == [save / "world_history" / "w.yaml"]
    (save / "world" / "sub").mkdir(parents=True)
    (save / "world" / "sub" / "w.yml").write_text("a: []\nb: []\n")
    assert b.save_sources(save) == [save / "world" / "sub" / "w.yml"]
    assert b.top_level_keys(b.save_sources(save) + [save / "scenario.yaml"]) == ["a", "b"]


@pytest.mark.slow
def test_registry_tree_lists_every_entity_with_its_components(tmp_path):
    b = _registry_builder()
    save = tmp_path / "data" / "my_save"
    (save / "world").mkdir(parents=True)
    (save / "scenario.yaml").write_text("stale: []\n")
    (save / "world" / "world.yaml").write_text(textwrap.dedent("""\
        rock:
        - description: A grey rock.
        - position: {x: 1.0, y: 2.0, z: 0.0}
        desk:
          pen:
          - object: {type: pen}
        god:
        - parent: desk
        """))
    builtins = tmp_path / "builtins.yaml"
    builtins.write_text(textwrap.dedent("""\
        position:
        - description: Where an entity is.
        - component_type
        - field:
            x: {type: float}
            y: {type: float}
            z: {type: float}
        """))
    tree = b.world_tree(save, builtins)
    nodes = tree["nodes"]
    root = nodes[tree["root"]]
    assert tree["rules"] == [{"type": "*", "filter": "only"}]
    assert root["name"].startswith("my_save")
    by_name = {n["name"]: i for i, n in nodes.items()}
    assert "stale" not in by_name and "position" not in by_name  # world/ only; builtins aren't world entities
    # Leaves are kept, not only entities with children.
    assert set(root["children"]) == {by_name["rock"], by_name["desk"]}
    rock = nodes[by_name["rock"]]
    assert rock["description"] == "A grey rock." and rock["components"]["position"][0]["x"] == 1.0
    # A top-level key with its own parent row lives under that parent, not under the root too.
    assert nodes[by_name["desk"]]["children"] == [by_name["pen"], by_name["god"]]
    assert nodes[by_name["pen"]]["components"]["object"] == [{"type": "pen", "_index": 0}]
    # A made-up root is no entity, so it has no entity path, even over a single top-level one.
    assert nodes[by_name["pen"]]["path"].endswith(":desk.pen") and not root.get("path")
    # Rows can be left out by component, or by a field's value; the rest of the entity stays.
    fewer = b.world_tree(save, builtins, hide=("position", "object.type=pen", "object.type=nothing"))["nodes"]
    assert not any("position" in n["components"] for n in fewer.values())
    assert "object" not in fewer[by_name["pen"]]["components"] and fewer[by_name["rock"]]["description"] == "A grey rock."
    (save / "world" / "world.yaml").write_text("desk:\n  pen:\n  - object: {type: pen}\n")
    single = b.world_tree(save, builtins)
    assert single["root"] == "__tree_root__" and not single["nodes"]["__tree_root__"].get("path")


def test_view_rules_with_unknown_parts_are_refused_and_default_to_quiet_filters():
    from emc2p.entity_graph.component_styles import DEFAULT_RULES, styled_tree

    tree = {"root": "r", "nodes": {"r": dict(name="r", children=[])}}
    assert styled_tree(tree)["rules"] == DEFAULT_RULES and not any(r.get("emphasise") for r in DEFAULT_RULES)
    for bad in ({"type": "t", "colour": "red"}, {"label": "x"}, {"type": "t", "filter": "some", "label": "x"},
                {"type": "t", "filter": "only"}, {"type": "change", "emphasise": "change"}):
        with pytest.raises(ValueError, match="view rule"):
            styled_tree({**tree, "rules": [bad]})


def test_filter_rules_keep_or_hide_nodes_by_component_and_condition():
    got = _run_data_viewer("""
      const node = (children, components = {}) => ({name: 'n', children, components});
      // r > a > (b, c), r > d > e, r > f
      const N = {r: node(['a', 'd', 'f']), a: node(['b', 'c'], {change: [{viewed: true}]}), b: node([], {change: [{viewed: true}]}),
        c: node([], {change: [{viewed: false}], question: [{value: '?'}]}), d: node(['e']), e: node([], {change: [{viewed: true}]}),
        f: node([], {question: [{value: '?', status: 'answered'}]})};
      const rules = [{type: 'question', when: {status: ['open', null]}, label: 'open', filter: 'only'}, {type: 'change', label: 'changed', filter: 'only'},
        {type: 'change', when: {viewed: true}, label: 'viewed', filter: 'hide'}, {type: 'change', bold: true}, {type: 'nothing', label: 'none', filter: 'hide'}];
      const ix = DataViewer.index(N, 'r'), list = s => s && [...s].filter(i => i !== 'r').sort().join('');
      const run = (...on) => { const st = DataViewer.filterState(N, 'r', rules, new Set(on), ix.pathTo); return [list(st.MATCH), list(st.SHOWN)]; };
      const st = DataViewer.filterState(N, 'r', rules, new Set(['changed']), ix.pathTo);
      console.log(JSON.stringify({off: run(), open: run('open'), changed: run('changed'), viewed: run('viewed'), both: run('changed', 'viewed'),
        narrow: st.narrow(r => r.type !== 'change').SHOWN, bar: DataViewer.filterBarHtml(st, new Set(['changed']), 'r')}));""")
    assert got["off"] == [None, None]
    assert got["open"] == ["c", "ac"]  # the match and what is above it
    assert got["changed"] == ["abce", "abcde"]
    assert got["viewed"] == [None, "acf"]  # a stays for c below it; d goes with e, though unchanged itself
    assert got["both"] == ["ac", "ac"] and got["narrow"] is None
    assert got["bar"].count('class="chip"') == 3 and 'data-filter="none"' not in got["bar"]  # nothing of that type to hide
    assert "Has component" not in got["bar"] and "Showing 4 of 6 with changed" in got["bar"]


def _commons(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("apps/entity_graph")
    import build_commons

    (tmp_path / "t.json").write_text(json.dumps({"root": "r", "nodes": {"r": dict(name="r", children=["a"]), "a": dict(name="a", children=[])}}))
    config = {"title": "C", "search": 'a "b"', "tabs": [{"name": "One Tab", "build": f"cp {tmp_path}/t.json {{out}}", "rules": LOUD},
                                                        {"name": "Tower", "page": "tower.html", "build": "touch {out}"}]}
    return build_commons, config, tmp_path / "out"


def test_commons_page_is_built_from_its_config(monkeypatch, tmp_path):
    b, config, out = _commons(monkeypatch, tmp_path)
    page = b.build_commons(config, out)
    data = _page_data(page)
    assert [v["label"] for v in data["views"]] == ["One Tab"] and data["pages"] == [{"label": "Tower", "href": "tower.html"}]
    assert data["views"][0]["tree"]["rules"] == LOUD
    assert '<title>C</title>\n<meta name="claude:search" content="a &quot;b&quot;">' in page
    assert (out / "one_tab.json").exists() and (out / "tower.html").exists()


def test_commons_build_fails_on_any_tab_it_cannot_build(monkeypatch, tmp_path):
    b, config, out = _commons(monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="One Tab.*to reuse"):
        b.build_commons(config, out, reuse={"One Tab"})
    b.build_commons(config, out)
    config["tabs"][0]["build"] = "false"
    with pytest.raises(RuntimeError, match="One Tab"):
        b.build_commons(config, out)
    assert "One Tab" in b.build_commons(config, out, reuse={"One Tab"})  # the last good file is kept
    for bad in ("true", f"cp {tmp_path}/empty.json {{out}}"):  # writes nothing; writes a tree of just a root
        (tmp_path / "empty.json").write_text('{"root": "r", "nodes": {"r": {}}}')
        config["tabs"][0]["build"] = bad
        with pytest.raises(RuntimeError, match="nothing written|no nodes below"):
            b.build_commons(config, out)


def test_commons_diff_tabs_are_named_after_their_branch(monkeypatch, tmp_path):
    b, config, out = _commons(monkeypatch, tmp_path)
    repo = tmp_path / "work"
    repo.mkdir()
    (repo / "f").write_text("x")
    sha = _git_repo(repo, "https://github.com/acme/app.git")
    subprocess.run(["git", "-C", str(repo), "checkout", "-qb", "claude/now"], check=True)
    monkeypatch.setattr(b, "REPO", repo)
    diffs = {"tabs": [{"diff": ".", "key": "Changes"}, {"diff": "claude/other"}]}
    now, other = b.name_diffs(diffs)["tabs"]
    assert now["name"] == "claude/now" and now["build"].endswith(" --changes {out}") and now["key"] == "Changes"
    assert other["name"] == "claude/other" and other["build"].endswith(" --branch claude/other {out}")
    assert [t["name"] for t in b.name_diffs(diffs, "claude/other")["tabs"]] == ["claude/other"]  # one tab per branch
    assert [t["name"] for t in b.name_diffs({"tabs": [{"diff": ".", "repo": "app"}, {"diff": "claude/other", "repo": "lib"}]})["tabs"]] == [
        "app: claude/now", "lib: claude/other"]
    since = {"tabs": [{"diff": "claude/now", "since": "main", "key": "Changes"}]}
    [tab] = b.name_diffs(since, "claude/now")["tabs"]  # kept when it is checked out: no `diff: .` tab shows it
    assert tab["name"] == "claude/now" and tab["build"].endswith(" --branch claude/now {out} main")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "--detach", sha], check=True)
    with pytest.raises(RuntimeError, match="--branch"):
        b.name_diffs(diffs)
    # The page shows the branch's name and keeps readers' marks under the tab's key.
    config["tabs"][0].update(name="claude/now", key="Changes")
    data = _page_data(b.build_commons(config, out))
    assert (data["views"][0]["label"], data["views"][0]["key"]) == ("claude/now", "Changes") and (out / "claude_now.json").exists()


def test_commons_tab_shows_only_what_is_under_its_root(monkeypatch, tmp_path):
    b, _, _ = _commons(monkeypatch, tmp_path)
    nodes = {k: {"name": k.upper(), "children": c} for k, c in {"top": ["a", "b"], "a": ["shared"], "b": ["shared"], "shared": ["a"]}.items()}
    out = tmp_path / "tree.json"
    out.write_text(json.dumps({"root": "top", "nodes": nodes, "diff": True}))
    got = b.read_tree({"root": "A"}, out)
    assert got["root"] == "a" and list(got["nodes"]) == ["a", "shared"] and got["diff"]
    with pytest.raises(RuntimeError, match="0 nodes named GONE"):
        b.read_tree({"root": "GONE"}, out)


def test_commons_config_lists_every_tab_with_valid_rules():
    import yaml
    from emc2p.entity_graph.component_styles import check_styles

    config = yaml.safe_load(open("apps/entity_graph/commons.yaml"))
    assert config["title"] == "Commons"  # the key of every reader's saved marks
    assert [t.get("key") or t["name"] for t in config["tabs"]] == [  # the keys of every reader's saved marks
        "Conversation topics", "Integration", "World registry", "Agents of Glass", "Changes", "Open branches", "Infrastructure tower"]
    assert all(t.get("since", "main") == "main" for t in config["tabs"])  # the only other start build_how_graph.sh takes
    assert all("diff" in t or "{out}" in t["build"] for t in config["tabs"])
    for t in config["tabs"]:
        check_styles([], t.get("rules", []))


def test_rich_text_escapes_first_and_keeps_prices_and_shell_text_plain():
    got = _run_data_viewer(r"""
      const R = DataViewer.richText, H = DataViewer.hasMath;
      console.log(JSON.stringify({
        html: R('<script>alert(1)</script> **bold** and <b onclick="x">no</b>'),
        tex: R('$<img src=x onerror=alert(1)>$'),
        price: R('It costs $5 or $10, and $5-$10.'), shell: R('Run `echo $HOME` or echo $HOME/$PATH.'),
        esc: R('A plain \\$ sign'), split: R('$a\n\nb$'),
        md: R('**Setup.** one\ntwo\n\n- *x* item\n- second\n\n1. first'),
        has: [H('$1$ and $2$'), H('$$W = \\tfrac12 mv^2$$'), H('$5 or $10'), H('$HOME'), H('a\\$b$'), H('plain')],
      }));""")
    # Raw HTML never gets through, in text or inside math: it shows as text.
    assert "<script>" not in got["html"] and "&lt;script&gt;" in got["html"] and "<strong>bold</strong>" in got["html"]
    assert "<b " not in got["html"] and "&lt;b onclick" in got["html"]
    assert "<img" not in got["tex"]
    # Without Temml on the page, math is its TeX as code; prices, shell variables and \$ stay text.
    assert got["price"] == "<p>It costs $5 or $10, and $5-$10.</p>"
    assert got["shell"] == "<p>Run <code>echo $HOME</code> or echo $HOME/$PATH.</p>"
    assert got["esc"] == "<p>A plain $ sign</p>"
    assert "tex" not in got["split"]  # a pair across a blank line is not math
    assert got["md"] == ("<p><strong>Setup.</strong> one<br>two</p><ul><li><em>x</em> item</li><li>second</li></ul>"
                         "<ol><li>first</li></ol>")
    assert got["has"] == [True, True, False, False, False, False]


def test_rich_text_typesets_math_with_temml_and_the_page_inlines_it_only_when_needed():
    from emc2p.entity_graph import MATH_DIR, has_math, render_tree_html

    temml = (MATH_DIR / "temml.min.js").read_text()
    got = _run_data_viewer(temml + r"""
      ;globalThis.temml = temml;
      const R = DataViewer.richText;
      console.log(JSON.stringify([R('Mass $m_1$ here:\n$$e = \\sqrt{\\varphi_1 e_1^2}$$'), R('$\\notacommand$')]));""")
    assert '<span class="mathi"><math' in got[0] and '<span class="mathd"><math' in got[0] and 'display="block"' in got[0]
    assert got[1] == '<p><code class="tex">$\\notacommand$</code></p>'  # TeX Temml can't read stays readable
    assert has_math({"a": ["x", {"b": "so $e_1$ is"}]}) and not has_math(["$5 or $10", "$HOME/$PATH", 3])

    def page(text):
        return render_tree_html({"root": "r", "nodes": {"r": dict(name="r", question=None, children=[],
                                                                  components={"topic": [{"prompt": "p", "response": text}]})}})
    plain, rich = page("costs $5 or $10"), page("so $e_1^2$")
    assert "var temml" not in plain and "<!--__MATH__-->" not in plain and "font/woff2;base64" not in plain
    assert "var temml" in rich and "data:font/woff2;base64," in rich and rich.count("</script") == plain.count("</script") + 1
    assert '"rich":["prompt","response"]' in rich


def test_work_state_schema_keeps_a_history():
    import yaml
    from pathlib import Path

    import emc2p

    spec = yaml.safe_load((Path(emc2p.__file__).parent / "builtins" / "auditing.yaml").read_text())["work_state"]
    assert "component_type" in spec
    fields = next(c["field"] for c in spec if isinstance(c, dict) and "field" in c)
    assert fields["value"]["range"] == ["new", "in progress", "in review", "blocked", "done", "removed"]
    assert fields["time"]["time_dimension"] is True and fields["time"]["nullable"] is True


@pytest.mark.slow
def test_registry_to_tree_takes_a_topics_latest_work_state_as_its_state(tmp_path):
    from emc2p.entity_graph import registry_to_tree
    from emc2p.registrar import Registrar

    (tmp_path / "topics.yaml").write_text(textwrap.dedent("""\
        naming:
            - topic:
                  prompt: Pick a name.
                  prompt_time: "2026-12-20T00:00:00Z"
                  response: Illacc.
            - work_state:
                  value: done
                  time: "2026-12-26T00:00:00Z"
            - work_state:
                  value: in review
                  time: "2026-12-25T00:00:00Z"
        viewer:
            - topic:
                  prompt: Colour topics.
                  prompt_time: "2026-12-25T00:00:00Z"
        """))
    reg = Registrar.from_manifest([str(tmp_path)]).registry
    nodes = registry_to_tree(reg, subtitle="topic")["nodes"]
    naming = next(n for n in nodes.values() if n["name"] == "naming")
    viewer = next(n for n in nodes.values() if n["name"] == "viewer")
    assert naming["state"] == "done" and "state" not in viewer
    rows = naming["components"]["work_state"]
    assert [r["value"] for r in rows] == ["in review", "done"] and rows[0]["_past"] and "_past" not in rows[1]


def test_work_state_styles_colour_by_current_state_only():
    from emc2p.entity_graph import render_tree_html
    from emc2p.entity_graph.component_styles import DEFAULT_STYLES, resolve_style, styled_tree

    style = lambda **row: resolve_style(DEFAULT_STYLES, "work_state", row)
    assert style(value="in review")["tone"] == "good" and style(value="in review")["badge"] == "in review"
    assert style(value="done")["tone"] == "quiet" and style(value="blocked")["tone"] == "pending"
    assert "tone" not in style(value="in progress") and "badge" not in style(value="in progress")
    # An earlier row is history: it keeps its box but no longer colours or badges the topic.
    past = style(value="in review", _past=True)
    assert "tone" not in past and "badge" not in past and past["label"] == "Earlier state"
    node = lambda *rows: dict(name="t", question=None, children=[], state=rows[-1]["value"],
                              components={"work_state": list(rows)})
    tree = {"root": "r", "nodes": {"r": node({"value": "in review", "_past": True}, {"value": "done"}),
                                   "a": node({"value": "in review"})}}
    out = styled_tree(tree)["nodes"]
    assert out["r"]["tone"] == "quiet" and [b["text"] for b in out["r"]["badges"]] == ["done"]
    assert out["a"]["badges"] == [dict(text="in review", tone="good", count=1)]
    html = render_tree_html(tree, "T")
    # Cards and path rows carry their state, which has its own colours, a filled pill, and a filter with a count.
    assert "data-state=\"${esc(N[id].state)}\"" in html and '[data-state="in review"] { --s: var(--ok)' in html
    assert 'data-state-badge="in review"' in html and '"label":"In review"' in html


def test_an_agent_working_tag_shows_beside_the_topics_name_and_has_a_filter(tmp_path):
    from emc2p.entity_graph import registry_to_tree, render_tree_html
    from emc2p.registrar import Registrar

    f = tmp_path / "topics.yaml"
    f.write_text("colours:\n    - question:\n          value: Which one?\n          status: open\n"
                 "    - agent_working: Comparing two palettes\nshapes:\n    - question:\n          value: Round?\n          status: open\n")
    tree = registry_to_tree(Registrar.from_manifest([str(f)]).registry, root=["colours", "shapes"])
    data = _page_data(render_tree_html(tree, "T"))
    nodes = {n["name"]: n for n in data["nodes"].values()}
    assert nodes["colours"]["badges"] == [dict(text="agent working", tone="pending", count=1)]
    assert nodes["shapes"]["badges"] == [] and nodes["shapes"]["tone"] is None
    row = nodes["colours"]["components"]["agent_working"][0]
    assert row["value"] == "Comparing two palettes"
    assert data["component_styles"][row["_style"]]["label"] == "Agent working"
    assert {"type": "agent_working", "label": "Agent working", "filter": "only"} in data["rules"]


def test_image_rows_carry_their_file_as_a_data_uri(tmp_path):
    from emc2p.entity_graph import registry_to_tree
    from emc2p.entity_graph.source_links import add_images
    from emc2p.registrar import Registrar

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.svg").write_text("<svg/>")
    (tmp_path / "secret.svg").write_text("<svg/>")
    (repo / "t.yaml").write_text(textwrap.dedent("""\
        shown:
            - image: {value: a.svg, alt: A circle, caption: One circle}
        plain:
            - image: missing.svg
            - image: t.yaml
            - image: ../secret.svg
        """))
    _git_repo(repo, "https://github.com/acme/app.git")
    registry = Registrar.from_manifest([str(repo)]).registry
    rows = {n["name"]: n["components"].get("image") for n in add_images(registry, registry_to_tree(registry, root=["shown", "plain"]))["nodes"].values()}
    assert rows["shown"][0]["_src"] == "data:image/svg+xml;base64,PHN2Zy8+" and rows["shown"][0]["alt"] == "A circle"
    assert len(rows["plain"]) == 3 and not any("_src" in r for r in rows["plain"])


def test_image_box_shows_the_picture_escaped_and_only_from_a_data_uri():
    got = _run_data_viewer("""
      const box = row => DataViewer.boxHtml({id: 'n', name: 'n'}, 'image', row, 0, {}, new Set());
      console.log(JSON.stringify([box({value: 'a.svg', alt: 'x" onerror="y', caption: 'C', _src: 'data:image/png;base64,AA=='}),
        box({value: 'a.svg', _src: 'https://example.com/a.svg'}), box({value: 'a.svg'})]));""")
    assert '<img src="data:image/png;base64,AA==" alt="x&quot; onerror=&quot;y">' in got[0]
    assert ">C</" in got[0] and "a.svg" not in got[0]
    assert all("<img" not in h and "a.svg" in h for h in got[1:])


def test_url_field_opens_only_a_web_address():
    got = _run_data_viewer("""
      const box = row => DataViewer.boxHtml({id: 'n', name: 'n'}, 'citation', row, 0, {}, new Set());
      console.log(JSON.stringify([box({title: 'A', url: 'https://example.com/a"b'}), box({title: 'A', url: 'https://example.com/' + 'x'.repeat(90)}), box({title: 'A', url: 'javascript:alert(1)'})]));""")
    assert 'href="https://example.com/a&quot;b" target="_blank" rel="noopener">https://example.com/a&quot;b</a>' in got[0]
    assert "<a " in got[1]
    assert "<a " not in got[2] and "javascript:alert(1)" in got[2]


def test_commons_config_can_give_bookmarks(monkeypatch, tmp_path):
    b, config, out = _commons(monkeypatch, tmp_path)
    config["bookmarks"] = [{"tab": "One Tab", "node": "a"}]
    assert _page_data(b.build_commons(config, out))["bookmarks"] == [{"view": "One Tab", "id": "a", "name": "a"}]
    for bad in ({"tab": "One Tab", "node": "gone"}, {"tab": "No Tab", "node": "a"}):
        config["bookmarks"] = [bad]
        with pytest.raises(RuntimeError, match="names 0 nodes"):
            b.build_commons(config, out)


def test_how_tree_places_every_component_type_definition(tmp_path):
    """A definition nobody placed hangs under what it is nested in, or its file's stand-in, and is marked as one."""
    from emc2p.entity_graph import registry_to_how_tree
    from emc2p.registrar import Registrar

    (tmp_path / "schema").mkdir()
    (tmp_path / "schema" / "types.yaml").write_text(
        "group:\n    data:\n        - how: How are kinds kept together?\n        - how_parent: app_schema\n"
        "    nested:\n        - component_type\n        - field:\n            value:\n                type: str\n"
        "loose:\n    - component_type\n    - field:\n        value:\n            type: str\n")
    (tmp_path / "how.yaml").write_text(
        "app_mission:\n    - description: The app.\n"
        "app_schema:\n    - source_file: schema/types.yaml\n    - how: How are facts defined?\n    - how_parent: app_mission\n")
    registry = Registrar.from_manifest([str(tmp_path / "how.yaml"), str(tmp_path / "schema" / "types.yaml")]).registry
    nodes = {n["name"]: n for n in registry_to_how_tree(registry, root="app_mission")["nodes"].values()}
    ids = {n["path"]: n["name"] for n in nodes.values()}
    assert len(ids) == len(nodes)
    assert {n: x.get("defines") for n, x in nodes.items()} == {
        "app_mission": None, "app_schema": None, "group": None, "group.nested": "nested", "loose": "loose"}
    assert len(nodes["app_schema"]["children"]) == 2 and len(nodes["group"]["children"]) == 1


def test_component_types_filter_covers_only_the_tabs_own_repository(monkeypatch, tmp_path):
    b, _, _ = _commons(monkeypatch, tmp_path)
    node = lambda repo, **more: {"name": repo, "children": [], "source_url": f"https://github.com/acme/{repo}/blob/abc/t.yaml#L1", **more}
    out = tmp_path / "tree.json"
    out.write_text(json.dumps({"root": "r", "nodes": {"r": {"name": "r", "children": ["a", "b"]},
                                                      "a": node("app", defines="x"), "b": node("lib", defines="y")}}))
    marked = lambda tab: [k for k, n in b.read_tree(tab, out)["nodes"].items() if "defines" in n]
    assert marked({"repo": "app"}) == ["a"] and marked({}) == ["a", "b"]


def test_only_an_only_filter_can_be_flat():
    from emc2p.entity_graph.component_styles import check_styles

    check_styles([], [{"type": "ticket", "label": "Tickets", "filter": "only", "flat": True}])
    with pytest.raises(ValueError, match="flat"):
        check_styles([], [{"type": "ticket", "label": "Tickets", "filter": "hide", "flat": True}])
