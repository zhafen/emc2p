"""Tests for emc2p/tree_games/pull_request.py, and for game_tree in build.py: a how graph in one small
git repository (``plans``) whose branches stand for files in another (``bakery``).

Components
----------
- how: How is a review across two repositories checked?
- how_parent: emc2p.tree_games.pull_request.pull_request_data
"""
import subprocess

import pytest
import yaml

from emc2p.tree_games import build as games
from emc2p.tree_games.pull_request import REST, pull_request_data, review_base

MISSION = "bread_mission"


def _node(name, files=(), children=()):
    return dict(name=name, question=f"How is {name} done?", description=f"About {name}.", path=f"how.yaml:{name}", location="how.yaml",
                children=list(children), source_url=None, components={"source_file": [{"value": f"bakery:{f}"} for f in files]} if files else {})


@pytest.fixture
def tree():
    return dict(root="all", nodes={
        "all": _node("everything", children=["mission"]),
        "mission": _node(MISSION, children=["bake", "shop"]),
        "bake": _node("bake", children=["dough", "ovens"]),
        "shop": _node("shop", ["shop.ts"], ["dough"]),
        "dough": _node("dough", ["dough.py"]),
        "ovens": _node("ovens", ["dough.py", "oven.py", "heat.bin"])})


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(repo, message, files):
    for name, text in files.items():
        (repo / name).write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", message)


@pytest.fixture
def repos(tmp_path):
    plans, bakery = tmp_path / "plans", tmp_path / "bakery"
    for repo, files in ((plans, {"how.yaml": "a: 1\n"}),
                        (bakery, {"dough.py": "def knead():\n    return 8\n", "oven.py": "heat = 180\n", "shop.ts": "let till;\n", "heat.bin": "\0\1"})):
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _commit(repo, "start", files)
        _git(repo, "remote", "add", "origin", f"https://github.com/someone/{repo.name}.git")
    return [plans, bakery]


def test_the_tree_starts_at_the_mission_and_names_the_repository_of_each_file(tree, repos):
    how = games.game_tree(tree, "plans", MISSION)
    view, = games.build_tree_data(how, repos)["repos"]
    assert (view["name"], view["root"], view["first"]) == ("plans", "mission", ["bake", "shop"])
    assert (how["nodes"]["dough"]["location"], how["nodes"]["dough"]["path"]) == ("bakery/dough.py", "plans/how.yaml:dough")
    assert (how["nodes"]["bake"]["location"], how["nodes"]["bake"]["kind"]) == (None, "concept")
    with pytest.raises(ValueError, match="0 entities are named cake"):
        games.game_tree(tree, "plans", "cake")


def test_what_the_graph_bookmarks_starts_bookmarked(tree, repos):
    tree["nodes"]["bake"]["components"]["bookmark"] = [{"value": "Ask the miller"}]
    nodes = games.build_tree_data(games.game_tree(tree, "plans", MISSION), repos)["nodes"]
    assert {i: node["b"] for i, node in nodes.items() if "b" in node} == {"bake": "Ask the miller"}


def test_the_order_of_the_nodes_changes_nothing(tree, repos):
    turned = dict(tree, nodes=dict(reversed(tree["nodes"].items())))
    one, two = (games.build_tree_data(games.game_tree(t, "plans", MISSION), repos) for t in (tree, turned))
    assert one == two


def test_a_change_shows_inside_functions_and_in_any_file_of_a_branch(tree, repos):
    commits = {repo.name: _git(repo, "rev-parse", "HEAD") for repo in repos}
    (repos[1] / "dough.py").write_text("def knead():\n    return 9\n")
    (repos[1] / "oven.py").write_text("heat = 200\n")
    how = games.game_tree(tree, "plans", MISSION)
    pieces = games.build_review_data(how, repos, "then", how, commits)["review"]["pieces"]
    assert set(pieces) == {"dough", "ovens"} and pieces["dough"]["r"] == ["code"]
    assert "+    return 9" in pieces["dough"]["x"]
    assert "  dough.py" in pieces["ovens"]["x"] and "+heat = 200" in pieces["ovens"]["x"]


def test_a_review_starts_where_the_branch_did_and_on_main_from_what_was_reviewed(repos):
    bakery = repos[1]
    start = _git(bakery, "rev-parse", "HEAD")
    _git(bakery, "checkout", "-q", "-b", "hotter")
    _commit(bakery, "hotter", {"oven.py": "heat = 220\n"})
    _git(bakery, "update-ref", "refs/remotes/origin/main", start)
    assert review_base(bakery, "main") == start
    _git(bakery, "checkout", "-q", "main")
    _git(bakery, "merge", "-q", "--no-ff", "-m", "merge", "hotter")
    _commit(bakery, "later", {})
    _git(bakery, "update-ref", "refs/remotes/origin/main", "main")
    assert review_base(bakery, "main", head="hotter") == start
    assert review_base(bakery, "main~2") == start and review_base(bakery, "main~1") == _git(bakery, "rev-parse", "main~1")


def _read(folder, files):
    """The manifests as a tree, without the registry: each entity's parts say its parent, question and files."""
    nodes = {}
    for file in files:
        for name, parts in yaml.safe_load((folder / file).read_text()).items():
            nodes[name] = _node(name, [part["source_file"].split(":")[1] for part in parts if "source_file" in part])
            for part in parts:
                if "how_parent" in part:
                    nodes[part["how_parent"]]["children"].append(name)
    return games.game_tree(dict(root=MISSION, nodes=nodes), folder.name, MISSION)


def test_a_pull_request_is_reviewed_from_its_commits_with_new_branches_and_notes(repos, capsys):
    plans, bakery = repos
    entry = lambda name, file: f"{name}:\n    - how_parent: {MISSION}\n    - source_file: bakery:{file}\n"
    _commit(plans, "graph", {"how.yaml": f"{MISSION}:\n    - how: How is bread made?\n" + entry("dough", "dough.py"),
                             "waiting.yaml": entry("rye", "rye.py") + entry("cake", "cake.py")})
    (plans / "how.yaml").write_text((plans / "how.yaml").read_text() + entry("ovens", "oven.py"))  # not committed, and still read
    _git(bakery, "checkout", "-q", "-b", "hotter")
    _commit(bakery, "hotter", {"oven.py": "heat = 220\n", "rye.py": "hours = 20\n", "crumbs.py": "left = 1\n"})
    _git(bakery, "checkout", "-q", "main")
    state = lambda: [(_git(repo, "status", "--porcelain", "--branch"), _git(repo, "worktree", "list")) for repo in repos]
    before = state()

    def review(**more):
        data = pull_request_data(plans, bakery, 7, "main", "hotter", read=_read, files=["how.yaml"], unmerged="waiting.yaml", reviewed="main", **more)
        return data, {data["nodes"][i]["n"]: piece for i, piece in data["review"]["pieces"].items()}

    data, pieces = review(notes={"ovens": "They are hotter."})
    assert {name: piece["r"] for name, piece in pieces.items()} == {"ovens": ["code"], "rye": ["new"]}
    assert pieces["ovens"]["s"] == "They are hotter." and "+heat = 220" in pieces["ovens"]["x"] and "+hours = 20" in pieces["rye"]["x"]
    assert data["review"]["repos"]["plans"]["commit"] == _git(bakery, "rev-parse", "main")[:9]
    assert "cake" not in {node["n"] for node in data["nodes"].values()} and "groups" not in data["review"]
    said = capsys.readouterr().out
    assert "on no branch: crumbs.py" in said and "no sentence on what changed: rye" in said
    assert state() == before

    data, pieces = review(groups=[{"title": "Heat", "changes": {"ovens": "They are hotter."}}])
    assert data["review"]["groups"] == ["Heat", REST] and [pieces["ovens"]["g"], pieces["rye"]["g"]] == [0, 1]
    assert pieces["ovens"]["s"] == "They are hotter." and "id" not in data["review"]  # so progress is kept where it was

    with pytest.raises(ValueError, match="nothing changed in"):
        review(notes={"dough": "Nothing."})
