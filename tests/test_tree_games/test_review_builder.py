"""Tests for the review builder of emc2p/tree_games/build.py: a small git repository with a commit
to compare with, a how tree of that commit and a how tree of now, and what the page gets of the two.

Components
----------
- how: How is the review builder's choice of what stands and what is to place checked?
- how_parent: emc2p.tree_games.build.build_review_data
"""

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "emc2p" / "tree_games" / "build.py"
_spec = importlib.util.spec_from_file_location("build_tree_games_review", SCRIPT)
games = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(games)

CORE_THEN = '''"""The core.

Components
----------
- how: How is core done?
"""
import os

LIMIT = 3


def load():
    """Load."""
    return os.getcwd()


def run():
    """Run.

    Components
    ----------
    - how: How is run done?
    """
    return load()


class Loader:
    """Reads."""

    def read(self):
        return 1

    def close(self):
        return None


def old_fn():
    return "gone"
'''
CORE_NOW = (CORE_THEN.replace("LIMIT = 3", "LIMIT = 5").replace("return os.getcwd()", "return os.getcwd() + os.sep")
            .replace("How is run done?", "How is run started?").replace("        return 1\n", "        return 2\n")
            .replace('\n\ndef old_fn():\n    return "gone"\n', "")
            + "\n\ndef fresh():\n" + "".join(f"    step_{i} = {i}\n" for i in range(70)) + "    return step_0\n")
THEN = {
    "pkg/core.py": CORE_THEN,
    "pkg/helpers.py": "x = 1\n",
    "pkg/shared.py": "y = 2\nz = 3\n",
    "static/page.html": "<p>old</p>\n",
    "tests/test_core.py": "def test_core():\n    assert True\n",
}
NOW = {"pkg/core.py": CORE_NOW, "static/page.html": "<p>new</p>\n<script>1</script><!-- note -->\n"}


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def make_repo(root: Path) -> Path:
    """A repository ``demo`` under ``root``: THEN committed and tagged ``base``, NOW in the checkout, uncommitted."""
    repo = root / "demo"
    for rel, text in THEN.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "--no-verify", "-m", "start")
    _git(repo, "tag", "base")
    for rel, text in NOW.items():
        (repo / rel).write_text(text)
    return repo


def _node(name, kind="concept", children=(), location=None, question=None, description=None):
    return dict(name=name, kind=kind, question=f"How is {name} done?" if question is None else question,
                description=description or f"About {name}.", location=location, children=list(children),
                path=f"demo/{location.partition('::')[0].removeprefix('demo/')}:{name}" if kind != "concept" and location else f"demo/docs/how.yaml:{name}")


def how_then() -> dict:
    """The how tree of the commit: ``helpers`` hangs in a group below ``core``; ``old_fn`` and ``old_note`` are still there."""
    code = "demo/pkg/core.py"
    nodes = {
        "root": _node("how graph", children=["mission"]),
        "mission": _node("demo_mission", children=["engine", "checks"]),
        "engine": _node("demo_engine", children=["core", "shared", "page"]),
        "checks": _node("demo_checks", children=["test_core", "old_note"]),
        "core": _node("core", "module", ["load", "run", "Loader", "core_group", "old_fn"], code),
        "load": _node("load", "function", location=f"{code}::load", question=""),
        "run": _node("run", "function", location=f"{code}::run"),
        "Loader": _node("Loader", "class", ["read"], f"{code}::Loader", question=""),
        "read": _node("read", "function", location=f"{code}::Loader.read", question=""),
        "old_fn": _node("old_fn", "function", location=f"{code}::old_fn", question=""),
        "core_group": _node("demo_core_group", children=["helpers"]),
        "helpers": _node("helpers", "module", [], "demo/pkg/helpers.py"),
        "shared": _node("shared", "module", [], "demo/pkg/shared.py"),
        "page": _node("demo_page", "file", location="static/page.html"),
        "test_core": _node("test_core", "module", [], "demo/tests/test_core.py"),
        "old_note": _node("demo_old_note"),
    }
    nodes["root"]["path"] = None
    return {"root": "root", "nodes": nodes}


def how_now() -> dict:
    """The how tree of the checkout: a new branch with a new function below, ``helpers`` moved to the
    checks, two questions reworded, one description changed, ``old_fn`` and ``old_note`` gone."""
    how = how_then()
    nodes = how["nodes"]
    nodes["new_branch"] = _node("demo_new_branch", children=["fresh"])
    nodes["fresh"] = _node("fresh", "function", location="demo/pkg/core.py::fresh", question="")
    nodes["engine"]["children"].append("new_branch")
    nodes["engine"]["description"] = "About demo_engine, said anew."
    nodes["core"]["children"].remove("old_fn")
    nodes["core_group"]["children"].remove("helpers")
    nodes["core_group"]["question"] = "How is the core kept in groups?"
    nodes["checks"]["children"] = ["test_core", "helpers"]
    nodes["run"]["question"] = "How is run started?"
    del nodes["old_fn"], nodes["old_note"]
    return how


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


def _review(repo, since="base", old=True, how=None):
    return games.build_review_data(how or how_now(), [repo], since, how_then() if old else None)


def _why(data):
    return {i: p["r"] for i, p in data["review"]["pieces"].items()}


def test_own_sources_gives_each_object_its_own_text():
    own = games.own_sources(CORE_THEN)
    assert set(own) == {"", "LIMIT", "load", "run", "Loader", "Loader.read", "Loader.close", "old_fn"}
    assert own["Loader.read"] == "    def read(self):\n        return 1"
    assert own["Loader"] == 'class Loader:\n    """Reads."""'  # a class owns what is outside its methods
    assert "def load" not in own[""] and "LIMIT = 3" in own[""] and "\n\n\n" not in own[""]
    assert own["LIMIT"] == "LIMIT = 3"
    assert games.own_sources("def broken(:\n") is None


def test_decorators_belong_to_the_function_below():
    own = games.own_sources("import functools\n\n@functools.cache\ndef f():\n    return 1\n")
    assert own["f"].startswith("@functools.cache\ndef f") and "cache" not in own[""]


def test_every_kind_of_difference_is_told_apart(repo):
    assert _why(_review(repo)) == {
        "core": ["code"],  # LIMIT is the file's own line
        "load": ["code"],
        "run": ["reworded", "code"],  # only the how line of the docstring differs
        "read": ["code"],
        "core_group": ["reworded"],
        "helpers": ["moved"],
        "page": ["code"],
        "new_branch": ["new"],
        "fresh": ["new"],
        "engine": ["described"],
    }


def test_what_is_the_same_is_no_piece(repo):
    pieces = _review(repo)["review"]["pieces"]
    # Loader's method changed, Loader's own lines didn't; close, shared and the tests are as they were.
    assert not {"Loader", "shared", "test_core", "checks", "mission"} & set(pieces)


def test_the_tree_and_its_piles_are_those_of_the_tree_builder(repo):
    data = _review(repo)
    block = data.pop("review")
    assert data == games.build_tree_data(how_now(), [repo])
    assert set(block) == {"ref", "how", "repos", "pieces", "gone"}
    assert block["ref"] == "base" and block["how"] is True
    assert re.fullmatch(r"[0-9a-f]{9}", block["repos"]["demo"]["commit"])


def test_a_piece_carries_the_diff_of_its_own_lines(repo):
    pieces = _review(repo)["review"]["pieces"]
    assert pieces["load"]["x"].split("\n") == ["@@", " def load():", '     """Load."""', "-    return os.getcwd()", "+    return os.getcwd() + os.sep"]
    assert "-    - how: How is run done?" in pieces["run"]["x"] and "+    - how: How is run started?" in pieces["run"]["x"]
    assert pieces["core"]["x"].split("\n")[:5] == ["@@", " import os", " ", "-LIMIT = 3", "+LIMIT = 5"] and "old_fn" not in pieces["core"]["x"]
    assert "-<p>old</p>" in pieces["page"]["x"] and "+<script>1</script><!-- note -->" in pieces["page"]["x"]
    assert pieces["core_group"]["x"].split("\n") == ["@@", "-How is demo_core_group done?", "+How is the core kept in groups?"]
    assert pieces["core_group"]["wq"] == "How is demo_core_group done?" and pieces["run"]["wq"] == "How is run done?"
    assert "x" not in pieces["helpers"] and pieces["helpers"]["was"] == ["core_group"]
    assert "x" not in pieces["new_branch"]


def test_a_note_is_kept_beside_the_diff_and_changes_no_mark(repo):
    plain = _review(repo)["review"]["pieces"]
    noted = games.build_review_data(how_now(), [repo], "base", how_then(), notes={"load": "It ends in a slash."})["review"]["pieces"]
    assert noted["load"] == {**plain["load"], "s": "It ends in a slash."}
    assert {i: p for i, p in noted.items() if i != "load"} == {i: p for i, p in plain.items() if i != "load"}


def test_a_small_change_keeps_its_whole_diff(repo):
    data = _review(repo)
    assert "m" not in data["review"]["pieces"]["fresh"] and data["review"]["repos"]["demo"]["cut"]["more"] == 0


def test_a_long_diff_is_cut_and_says_by_how_much(repo, monkeypatch):
    monkeypatch.setattr(games, "DIFF_LINES", (60, 40))
    data = _review(repo)
    fresh, cut = data["review"]["pieces"]["fresh"], data["review"]["repos"]["demo"]["cut"]
    lines = fresh["x"].split("\n")
    assert len(lines) == 60 and lines[0] == "+def fresh():" and fresh["m"] == 12
    assert cut == dict(lines=60, width=games.DIFF_WIDTH, pieces=1, more=12)


def test_the_cap_drops_until_all_diffs_fit_the_page(repo, monkeypatch):
    monkeypatch.setattr(games, "DIFF_BUDGET", 600)
    data = _review(repo)
    cut = data["review"]["repos"]["demo"]["cut"]
    assert cut["lines"] < 60 and cut["pieces"] >= 1
    assert all(len(p.get("x", "").split("\n")) <= cut["lines"] for p in data["review"]["pieces"].values())
    out, about = games.cut_diffs({"a": ["+" + "x" * 500, "+b"]})
    assert out["a"][0].split("\n")[0].endswith("…") and len(out["a"][0].split("\n")[0]) == games.DIFF_WIDTH and about["more"] == 0


def test_pieces_that_left_the_tree_are_listed_with_what_went(repo):
    gone = _review(repo)["review"]["gone"]
    assert [g["id"] for g in gone["demo"]] == ["old_note", "old_fn"]
    note, fn = gone["demo"]
    assert fn["x"] == '-def old_fn():\n-    return "gone"' and fn["k"] == "function" and fn["n"] == "old_fn" and fn["f"] == "demo/pkg/core.py"
    assert fn["under"] == ["How is core done?"] and fn["on"] == ["core.py"]
    assert note["q"] == "How is demo_old_note done?" and note["under"] == ["How is demo_checks done?"] and "x" not in note


def test_a_piece_that_changes_again_gets_a_new_mark(repo):
    before = {i: p["h"] for i, p in _review(repo)["review"]["pieces"].items()}
    (repo / "pkg/core.py").write_text(CORE_NOW.replace("os.sep", "os.pathsep"))
    after = {i: p["h"] for i, p in _review(repo)["review"]["pieces"].items()}
    assert after["load"] != before["load"]  # the same reasons, another diff
    assert {i for i in before if after[i] == before[i]} == set(before) - {"load"}
    how = how_now()
    how["nodes"]["new_branch"]["question"] = "How is anything new done?"
    assert _review(repo, how=how)["review"]["pieces"]["new_branch"]["h"] != before["new_branch"]


def test_a_ref_that_names_no_commit_leaves_everything_standing(repo):
    block = _review(repo, since="no/such-ref")["review"]
    assert block["pieces"] == {} and block["gone"] == {}
    assert "no/such-ref" in block["repos"]["demo"]["note"] and "commit" not in block["repos"]["demo"]


def test_without_the_how_tree_of_then_only_code_is_compared(repo):
    data = _review(repo, old=False)
    assert data["review"]["how"] is False and data["review"]["gone"] == {}
    assert _why(data) == {"core": ["code"], "load": ["code"], "run": ["code"], "read": ["code"], "page": ["code"], "fresh": ["new"]}


def test_committed_changes_and_new_files_count_like_edits(repo):
    (repo / "pkg/extra.py").write_text("def more():\n    return 1\n")
    (repo / "pkg/helpers.py").write_text("x = 2\n")
    _git(repo, "add", "pkg/helpers.py", "pkg/core.py")
    _git(repo, "commit", "-q", "--no-verify", "-m", "more")
    how = how_now()
    how["nodes"]["extra"] = _node("extra", "module", ["more"], "demo/pkg/extra.py")
    how["nodes"]["more"] = _node("more", "function", location="demo/pkg/extra.py::more", question="")
    how["nodes"]["checks"]["children"].append("extra")
    why, pieces = _why(_review(repo, how=how)), _review(repo, how=how)["review"]["pieces"]
    assert why["helpers"] == ["moved", "code"] and why["load"] == ["code"]
    assert why["extra"] == ["new"] and why["more"] == ["new"] and pieces["more"]["x"] == "+def more():\n+    return 1"


def test_a_folder_that_a_branch_stands_for_is_compared_as_a_whole(repo):
    how, then = how_now(), how_then()
    for tree in (how, then):
        tree["nodes"]["pkg_dir"] = _node("demo_pkg", "file", location="pkg")
        tree["nodes"]["checks"]["children"].append("pkg_dir")
    piece = games.build_review_data(how, [repo], "base", then)["review"]["pieces"]["pkg_dir"]
    assert piece["r"] == ["code"] and "pkg/core.py" in piece["x"]


def _embedded(page):
    blocks = re.findall(r'<script type="application/json" id="data">(.*?)</script>', page, re.S)
    assert len(blocks) == 1
    return json.loads(blocks[0])


def build_pages(repo: Path, out: Path, *extra: str) -> None:
    """The two pages for the repository, with the how tree of the commit beside the one of now."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "now.json").write_text(json.dumps(how_now()))
    (out / "then.json").write_text(json.dumps(how_then()))
    games.main([str(out), str(out / "now.json"), str(repo), "--since", "base", "--since-how", str(out / "then.json"), *extra])


def test_the_build_writes_the_review_builder_beside_the_tree_builder(repo, tmp_path):
    build_pages(repo, tmp_path / "pages")
    pages = {name: (tmp_path / "pages" / name).read_text() for name in games.LINKS.values()}
    assert list(pages) == ["index.html", "review.html"]
    for name, page in pages.items():
        assert page.startswith("<!DOCTYPE html>") and "/*DATA*/" not in page
        assert not re.search(r"<!--(OTHER|ONLY|NOT|/NOT)", page)
        assert sorted(re.findall(r'<a href="([^"]+\.html)"', page)) == sorted({*pages, "city.html"} - {name})  # a link to each other page
    assert "<title>Tree builder</title>" in pages["index.html"] and "Review builder" not in pages["index.html"]
    assert "<title>Review builder</title>" in pages["review.html"] and "<title>Tree builder</title>" not in pages["review.html"]
    assert "review" not in _embedded(pages["index.html"])
    assert _embedded(pages["index.html"]) == games.build_tree_data(how_now(), [repo])
    assert _embedded(pages["review.html"]) == json.loads(json.dumps(games.build_review_data(how_now(), [repo], "base", how_then())))


def test_every_page_offers_each_start_and_marks_its_own(repo, tmp_path):
    def choice(page):  # what "Start from" says: the start the page is, and the address of each other by name
        nav, = re.findall(r'<nav class="starts".*?</nav>', page, re.S)
        here, = re.findall(r'<span aria-current="page">([^<]+)</span>', nav)
        return here, {name: file for file, name in re.findall(r'<a href="([^"]+)">([^<]+)</a>', nav)}, nav

    _git(repo, "tag", "later/one", "base")
    build_pages(repo, tmp_path / "pages", "--since", "later/one")
    files = {"The ground": "index.html", "base": "review.html", "later/one": "review-later-one.html", "The bare city": "city.html"}
    pages = {name: (tmp_path / "pages" / file).read_text() for name, file in files.items()}
    for name, page in pages.items():
        here, others, nav = choice(page)
        assert here == name and others == {n: f for n, f in files.items() if n != name}
        assert "--since base --since later/one --since REF</code>" in nav and re.search(r"Up to demo: \S+ at [0-9a-f]{7,}\.", nav)
        assert page.index("<nav") < page.index('id="scene"')  # above the tree
    ground, first, more, _ = (_embedded(page) for page in pages.values())
    assert "review" not in ground and "id" not in first["review"] and more["review"]["id"] == "later/one"  # so the progress of each is kept apart
    assert (first["review"]["how"], more["review"]["how"], more["review"]["ref"]) == (True, False, "later/one")
    assert first["nodes"] == more["nodes"] == ground["nodes"]  # all lead up to the same tree


def test_a_page_built_without_starts_offers_none(tmp_path):
    games.embed(games.TREE_TEMPLATE, {}, tmp_path / "page.html", {"review": "elsewhere.html"})
    page = (tmp_path / "page.html").read_text()
    assert "<nav" not in page and "<!--STARTS" not in page and '<a href="elsewhere.html">' in page


def test_starts_have_files_of_their_own_and_names_cannot_break_the_page():
    assert list(games.start_files(["main", "a/b", "a-b", "a/b", "v1.0"]).values()) == ["review.html", "review-a-b.html", "review-a-b~2.html", "review-v1.0.html"]
    nav = games.starts_html([dict(name="<b>", file="index.html"), dict(name="x&y", file="o.html")], "index.html", "<i>", "a < b")
    assert "&lt;b&gt;" in nav and "x&amp;y" in nav and "<i>" not in nav and "a &lt; b" in nav


def test_more_old_trees_than_starts_is_an_error(repo, tmp_path):
    (tmp_path / "now.json").write_text(json.dumps(how_now()))
    with pytest.raises(SystemExit):
        games.main([str(tmp_path), str(tmp_path / "now.json"), str(repo), "--since-how", "a.json", "--since-how", "b.json"])


def test_a_diff_cannot_end_or_hide_the_end_of_the_script_element(repo, tmp_path):
    build_pages(repo, tmp_path / "pages")
    page = (tmp_path / "pages" / "review.html").read_text()
    start = page.index('<script type="application/json" id="data">') + len('<script type="application/json" id="data">')
    block = page[start:page.index("\n", start)]
    assert block.endswith("</script>") and "</" not in block[:-len("</script>")] and "<!--" not in block
    assert "+<script>1</script><!-- note -->" in json.loads(block[:-len("</script>")])["review"]["pieces"]["page"]["x"]


def test_both_pages_of_the_template_meet_the_rules_for_a_published_page(repo, tmp_path):
    build_pages(repo, tmp_path / "pages")
    for name in ("index.html", "review.html"):
        page = (tmp_path / "pages" / name).read_text()
        assert re.match(r'<!DOCTYPE html>\s*<html[^>]*>\s*<head>\s*<meta charset="utf-8">\s*<title>[^<]+</title>\s*'
                        r'<meta name="claude:search" content="[^"]{80,}">\s*<meta name="viewport"', page)
        head = page.partition("</head>")[0]
        assert len(re.findall(r"<title>", head)) == 1 and len(re.findall(r'name="claude:search"', head)) == 1


def test_the_code_may_be_in_a_repository_without_a_tree_of_its_own(tmp_path):
    """The graph is in one repository, and a branch stands for two files of another."""
    code = make_repo(tmp_path)
    graph = tmp_path / "graph"
    graph.mkdir()
    _git(graph, "init", "-q", "-b", "main")
    _git(graph, "commit", "-q", "--no-verify", "--allow-empty", "-m", "start")
    nodes = {"root": _node("how graph", children=["mission"]), "mission": _node("graph_mission", children=["core", "same"]),
             "core": _node("core", "file", location="demo/pkg/core.py"), "same": _node("same", "file", location="demo/pkg/shared.py")}
    for node in nodes.values():
        node["path"] = f"graph/how.yaml:{node['name']}"
    nodes["core"]["files"] = ["demo/pkg/core.py", "demo/static/page.html"]
    how = {"root": "root", "nodes": nodes}
    data = games.build_review_data(how, [graph, code], "then", how, commits={"graph": "HEAD", "demo": "base"})
    assert _why(data) == {"core": ["code"]}
    diff = data["review"]["pieces"]["core"]["x"]
    assert "  pkg/core.py" in diff and "+LIMIT = 5" in diff
