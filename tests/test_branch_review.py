"""Tests for apps/branch_review/build.py: how a branch of the tree says what to compare, which branch
shows a changed test that has none of its own, and what the settings promise.

Components
----------
- how: How is the page that walks through a git branch checked?
- how_parent: apps.branch_review.build.gather
"""
import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

from emc2p.tree_games import build as games

SCRIPT = Path(__file__).resolve().parents[1] / "apps/branch_review/build.py"
_spec = importlib.util.spec_from_file_location("branch_review_build", SCRIPT)
branch_review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(branch_review)


def _node(name, path, location=None, files=(), kind="concept", children=()):
    return dict(name=name, kind=kind, question=f"How is {name} done?", description="", path=path, location=location, children=list(children),
                components={"source_file": [{"value": f} for f in files]} if files else {})


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "demo"
    run = lambda *args: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", *args], check=True, capture_output=True)
    (repo / "conf").mkdir(parents=True)
    (repo / "core.py").write_text("X = 1\n\n\nclass Box:\n    def size(self):\n        return 1\n\n\ndef test_box():\n    assert True\n")
    (repo / "conf/a.yaml").write_text("a: 1\n")
    (repo / "conf/b.yaml").write_text("b: 1\n")
    run("init", "-q", "-b", "main")
    run("add", ".")
    run("commit", "-q", "--no-verify", "-m", "start")
    run("tag", "base")
    (repo / "core.py").write_text("X = 1\n\n\nclass Box:\n    def size(self):\n        return 2\n\n\ndef test_box():\n    assert 1\n")
    (repo / "conf/a.yaml").write_text("a: 2\n")
    (repo / "conf/b.yaml").write_text("b: 2\n")
    return repo


def _how():
    return dict(root="mission", nodes={
        "mission": _node("demo_mission", "demo/how.yaml:demo_mission", children=["core", "conf"]),
        "core": _node("core", "demo/core.py:demo.core", "demo/core.py", kind="module", children=["Box"]),
        "Box": _node("Box", "demo/core.py:demo.core.Box", "demo/core.py::Box", kind="class"),
        "conf": _node("demo_conf", "demo/how.yaml:demo_conf", "conf", ["conf"], kind="file")})


def _pieces(repo, whole=()):
    changed = ["conf/a.yaml", "conf/b.yaml", "core.py"]
    old, how = branch_review.with_files(_how(), "demo"), branch_review.with_files(_how(), "demo", changed, whole)
    branch_review.add_unplaced(how, old, repo, "base")
    return games.build_review_data(how, [repo], "base", old)["review"]["pieces"]


def test_code_without_a_branch_shows_with_what_is_around_it(repo):
    pieces = _pieces(repo)
    assert "core.py::Box.size" in pieces["Box"]["x"] and "+        return 2" in pieces["Box"]["x"]
    assert "core.py::test_box" in pieces["core"]["x"] and "+    assert 1" in pieces["core"]["x"]
    assert "return 2" not in pieces["core"]["x"]


def test_a_folder_shows_the_lines_of_its_changed_files_or_only_their_list(repo):
    assert "+a: 2" in _pieces(repo)["conf"]["x"] and "+b: 2" in _pieces(repo)["conf"]["x"]
    assert "+a: 2" not in _pieces(repo, ["conf"])["conf"]["x"] and "a.yaml" in _pieces(repo, ["conf"])["conf"]["x"]


def test_python_code_that_also_stands_for_a_file_compares_both():
    how = _how()
    how["nodes"]["core"]["components"] = {"source_file": [{"value": "conf/a.yaml"}]}
    how["nodes"]["Box"]["components"] = {"source_file": [{"value": "conf/b.yaml"}]}
    nodes = branch_review.with_files(how, "demo")["nodes"]
    assert nodes["core"]["files"] == ["core.py::", "conf/a.yaml"]
    assert nodes["Box"]["files"] == ["core.py::Box", "conf/b.yaml"]


def test_a_key_must_mean_exactly_one_branch():
    nodes = _how()["nodes"]
    assert branch_review.find(nodes, "core.Box") == "Box" and branch_review.find(nodes, "demo_conf") == "conf"
    with pytest.raises(ValueError, match="0 branches"):
        branch_review.find(nodes, "Crate")
    nodes["other"] = _node("Box", "demo/other.py:demo.other.Box")
    with pytest.raises(ValueError, match="2 branches"):
        branch_review.find(nodes, "Box")


def test_every_review_has_its_settings_and_a_sentence_for_each_key():
    for name, one in yaml.safe_load((SCRIPT.parent / "reviews.yaml").read_text()).items():
        assert {"title", "base", "head", "since", "groups"} <= one.keys(), name
        texts = [text for group in one["groups"] for text in group["changes"].values()]
        assert texts and all(isinstance(text, str) and text.endswith(".") for text in texts)


def test_the_page_has_its_own_name_groups_and_saved_progress(repo, tmp_path):
    how = branch_review.with_files(_how(), "demo")
    data = games.build_review_data(how, [repo], "base", how)
    for piece in data["review"]["pieces"].values():
        piece["g"] = 0
    data["review"] |= dict(id="demo.branch", groups=["Main <things>"])
    plain, named = tmp_path / "plain.html", tmp_path / "named.html"
    games.embed(games.TREE_TEMPLATE, data, plain, variant="review")
    games.embed(games.TREE_TEMPLATE, data, named, variant="review", title="Demo & more")
    assert "<title>Review builder</title>" in plain.read_text()
    page = named.read_text()
    assert "<title>Demo &amp; more</title>" in page and "</svg>Demo &amp; more" in page and "</svg>Review builder" not in page
    assert '"review-builder.v1" + (R.id ? "." + R.id : "")' in page


def test_one_build_starts_from_the_ground_from_the_base_and_from_any_ref(repo, tmp_path, monkeypatch, capsys):
    run = lambda *args: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", *args], check=True, capture_output=True)
    run("checkout", "-q", "-b", "work")
    run("commit", "-qa", "--no-verify", "-m", "more")
    run("remote", "add", "origin", "https://github.com/someone/demo.git")
    run("tag", "early", "base")
    run("commit", "-q", "--no-verify", "--allow-empty", "-m", "end")
    def whole():
        how = _how()
        how["nodes"]["core"]["children"] = [*how["nodes"]["core"]["children"], "lone"]
        how["nodes"]["lone"] = _node("test_box", "demo/core.py:demo.core.test_box") | dict(components={"undocumented": [{"value": ""}]})
        return how
    monkeypatch.setattr(branch_review, "tree_at", lambda repo, commit, beside: (branch_review.copy_at(repo, commit, beside), whole()))
    monkeypatch.setattr(branch_review, "REPO", repo)
    one = dict(title="Demo changes", base="main", head="work", since="main, before", starts={"early": "the early days"},
               groups=[dict(title="All", changes={"core.Box": "It is bigger."})])
    pages = branch_review.gather("work", one, repo, ["work~1", "early"])
    assert [(p["name"], p["file"]) for p in pages] == [("The ground", "index.html"), ("main, before", "review.html"),
                                                       ("the early days", "review-early.html"), ("work~1", "review-work-1.html"), ("The bare city", "city.html")]
    ground, first, early, late, bare = (page["data"] for page in pages)
    named = lambda data: [node["n"] for node in data["nodes"].values()]
    assert "test_box" in named(bare) and not any("test_box" in named(d) for d in (ground, first, early, late))
    assert "review" not in ground and "city" not in ground and bare["city"] and [d["review"]["id"] for d in (first, early, late)] == ["demo.work", "demo.work.early", "demo.work.work~1"]
    assert first["review"]["groups"] == ["All", branch_review.REST] and first["review"]["pieces"]["Box"]["s"] == "It is bigger."
    assert "groups" not in early["review"] and early["review"]["pieces"].keys() == first["review"]["pieces"].keys() and not late["review"]["pieces"]
    assert "no sentence on what changed: demo.core" in capsys.readouterr().out
    with pytest.raises(subprocess.CalledProcessError):
        branch_review.gather("work", one, repo, ["nowhere"])


def test_saved_progress_goes_by_the_main_checkout_in_any_worktree(repo, tmp_path):
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(tmp_path / "elsewhere")], check=True, capture_output=True)
    assert branch_review.repo_name(tmp_path / "elsewhere") == branch_review.repo_name(repo) == "demo"
