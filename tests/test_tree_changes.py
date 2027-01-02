"""Tests for emc2p/tree_changes.py: what counts as a change of a node, and which lines each object of a
file gets, above all where the change views and the review builder once disagreed.

Components
----------
- how: How is a wrong answer about what differs caught before any page shows the answer?
- how_parent: emc2p.tree_changes
"""
import subprocess

import pytest

from emc2p.entity_graph import add_inline_diffs, diff_trees
from emc2p.tree_changes import CodeChanges, diff_rows, node_changes, own_lines

THEN = '''import functools

LIMIT = 1


@functools.cache
def first():
    return 1


# about the second
def second():
    return 2


class Box:
    """Holds."""

    @property
    def size(self):
        return 1

    @size.setter
    def size(self, value):
        pass

    kind = "box"
'''
NOW = (THEN.replace("@functools.cache", "@functools.lru_cache").replace("# about the second", "# on the second")
       .replace("        return 1\n", "        return 3\n").replace("LIMIT = 1", "LIMIT = 1\nMORE = 2"))


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """Two commits, ``then`` and ``now``, with a file that was renamed, and a checkout that has moved on."""
    repo = tmp_path / "demo"
    (repo / "docs").mkdir(parents=True)
    (repo / "m.py").write_text(THEN)
    (repo / "broken.py").write_text("def f(:\n    1\n")
    (repo / "docs/how.yaml").write_text("a:\n    - how: How?\nb:\n    - how: How b?\n")
    (repo / "docs/old name.py").write_text("def kept():\n    return 1\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "remote", "add", "origin", "https://github.com/o/demo.git")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "then")
    _git(repo, "tag", "then")
    (repo / "m.py").write_text(NOW)
    (repo / "broken.py").write_text("def f(:\n    2\n")
    (repo / "docs/how.yaml").write_text("a:\n    - how: How?\nb:\n    - how: How so?\n")
    _git(repo, "mv", "docs/old name.py", "new_name.py")
    _git(repo, "commit", "-qam", "now")
    _git(repo, "tag", "now")
    (repo / "m.py").write_text(NOW.replace("return 2", "return 22"))
    (repo / "fresh.py").write_text("x = 1\n")
    return repo


def _lines(rows):
    return [kind + text for kind, _, _, text in rows or [] if kind in ("+", "-")]


def _tree(**nodes):
    node = lambda name, **more: dict(name=name, question=None, description=None, note=None, location=None, components={}, children=[]) | more
    return dict(root="m", nodes={i: node(i, **more) for i, more in nodes.items()})


def test_each_kind_of_node_change_says_what_was_before():
    old = _tree(m=dict(children=["a", "b", "gone"]), a=dict(question="How A?"), b=dict(children=["x"]), x={}, gone={})
    new = _tree(m=dict(children=["a", "b", "new"]), a=dict(question="How?", children=["x"]), b=dict(location="b.py"), x={}, new={})
    new["nodes"]["b"]["components"] = {"topic": [{"prompt": "P"}]}
    assert node_changes(old, new) == {
        "a": ("changed", {"question": "How A?"}), "b": ("changed", {"location": None, "components": ["topic"]}),
        "x": ("changed", {"parents": ["b"]}), "new": ("added", {}), "gone": ("removed", {})}


def test_a_description_that_only_breaks_its_lines_elsewhere_is_no_change():
    old, new = (_tree(m=dict(description=text)) for text in ("One two\nthree.", "One\n  two three.\n"))
    assert node_changes(old, new) == {} and diff_trees(old, new)["nodes"]["m"]["change"] is None
    assert node_changes(old, _tree(m=dict(description="One two."))) == {"m": ("changed", {"description": "One two\nthree."})}


def test_own_lines_keep_their_place_in_the_file():
    own = own_lines(THEN)
    assert own["first"] == {6: "@functools.cache", 7: "def first():", 8: "    return 1"}
    assert own["LIMIT"] == {3: "LIMIT = 1"}
    assert "# about the second" in own[""].values() and "# about the second" not in own["first"].values()
    assert list(own["Box"].values()) == ["class Box:", '    """Holds."""', "", '    kind = "box"']
    assert {"        return 1", "        pass"} <= set(own["Box.size"].values())  # a property and its setter


def test_rows_are_numbered_in_both_texts():
    old, new = {1: "a", 2: "b", 3: "c"}, {11: "a", 12: "x", 15: "c"}
    assert diff_rows(old, new) == [("@", 1, 11, ""), (" ", 1, 11, "a"), ("-", 2, 12, "b"), ("+", 3, 12, "x"), (" ", 3, 15, "c")]
    assert diff_rows(None, {4: "a"}) == [("+", 4, 4, "a")] and diff_rows({4: "a"}, None) == [("-", 4, 4, "a")]
    assert diff_rows({1: "a"}, {1: "a", 2: "b"})[-1] == ("+", 2, 2, "b") and diff_rows({}, None) == []


def test_a_change_belongs_to_one_object_only(repo):
    code = CodeChanges(repo, "then", "now")
    assert _lines(code.rows("m.py", "first")) == ["-@functools.cache", "+@functools.lru_cache"]  # the decorator is not the previous object's
    assert code.rows("m.py", "second") is None  # the comment above it is the file's
    assert _lines(code.rows("m.py", "")) == ["+MORE = 2", "-# about the second", "+# on the second"]
    assert _lines(code.rows("m.py", "Box.size")) == ["-        return 1", "+        return 3"] and code.rows("m.py", "Box") is None
    assert _lines(code.rows("m.py", "second", gone=True)) == ["-def second():", "-    return 2"]


def test_two_commits_are_compared_whatever_the_checkout_holds(repo):
    commits, checkout = CodeChanges(repo, "then", "now"), CodeChanges(repo, "then")
    assert not commits.exists("fresh.py") and "fresh.py" not in commits.changed
    assert checkout.differs("fresh.py") and _lines(checkout.file_rows("fresh.py")) == ["+x = 1"]
    assert _lines(checkout.rows("m.py", "second")) == ["-    return 2", "+    return 22"]


def test_both_names_of_a_renamed_file_differ(repo):
    code = CodeChanges(repo, "then", "now")
    assert code.differs("new_name.py") and code.differs("docs/old name.py") and code.differs("docs")
    assert _lines(code.rows("docs/old name.py", "kept")) == ["-def kept():", "-    return 1"]


def test_a_file_that_does_not_parse_is_compared_as_a_whole(repo):
    code = CodeChanges(repo, "then", "now")
    assert _lines(code.rows("broken.py", "")) == ["-    1", "+    2"] and code.rows("broken.py", "f") is None


def test_a_folder_gets_a_summary_and_no_lines(repo):
    rows = CodeChanges(repo, "then", "now").file_rows("docs")
    assert any("how.yaml" in text for _, _, _, text in rows) and not _lines(rows)


def test_change_views_show_each_node_its_own_lines(repo):
    sha = {tag: _git(repo, "rev-parse", tag) for tag in ("then", "now")}
    url = lambda tag, rest: dict(source_url=f"https://github.com/o/demo/blob/{sha[tag]}/{rest}")
    then, now = THEN.splitlines(), NOW.splitlines()
    at = lambda lines, text: lines.index(text) + 1
    old = _tree(m=dict(kind="module", children=["first", "second", "b"], **url("then", "m.py")), first=url("then", f"m.py#L{at(then, 'def first():')}"),
                second=url("then", f"m.py#L{at(then, 'def second():')}"), b=url("then", "docs/how.yaml#L3"), a=url("then", "docs/how.yaml#L1"))
    new = _tree(m=dict(kind="module", question="How?", children=["first", "second", "b"], **url("now", "m.py")),
                first=dict(question="How?", **url("now", f"m.py#L{at(now, 'def first():')}")), b=dict(question="How so?", **url("now", "docs/how.yaml#L3")),
                second=dict(question="How?", **url("now", f"m.py#L{at(now, 'def second():')}")), a=dict(question="How?", **url("now", "docs/how.yaml#L1")))
    nodes = add_inline_diffs(diff_trees(old, new), [str(repo)])["nodes"]
    changed = {i: [r for r in n.get("inline_diff", ()) if r[0] in "+-"] for i, n in nodes.items()}
    assert changed["first"] == [["-", 7, "@functools.cache"], ["+", 7, "@functools.lru_cache"]]
    assert [r[2] for r in changed["m"]] == ["MORE = 2", "# about the second", "# on the second"]  # a module has its own lines too
    assert changed["b"] == [["-", 4, "    - how: How b?"], ["+", 4, "    - how: How so?"]]  # an entry of a YAML file
    assert changed["second"] == changed["a"] == []


def test_undocumented_code_keeps_its_tag_as_a_component():
    old = _tree(m=dict(components={"undocumented": [{"value": None}]}))
    assert node_changes(old, _tree(m=dict(description="Said."))) == {"m": ("changed", {"description": None, "components": ["undocumented"]})}
