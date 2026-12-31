"""The open branches of a repository, their nesting, and how long each has been open.

Components
----------
- how: How is the reckoning of unmerged work checked?
- how_parent: entity_graph.open_branches
"""
import os
import subprocess

import pytest

from emc2p.entity_graph.open_branches import branches_tree, open_branches


@pytest.fixture
def repo(tmp_path):
    origin, here, day = tmp_path / "origin.git", tmp_path / "app", iter(range(1, 29))

    def git(*args):
        when = f"2026-01-{next(day):02}T12:00:00+00:00" if args[0] in ("commit", "merge") else "2026-01-01T12:00:00+00:00"
        env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=here, env=env, check=True, capture_output=True, text=True).stdout

    def commit(name):
        (here / name).write_text(name)
        git("add", name)
        git("commit", "-qm", f"Add {name}")

    here.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    git("init", "-qb", "main")
    git("remote", "add", "origin", str(origin))
    commit("start")                                    # 1
    git("checkout", "-qb", "done")
    commit("done")                                     # 2
    git("checkout", "-qb", "base", "main")
    commit("base")                                     # 3
    git("checkout", "-qb", "side", "main")
    commit("side")                                     # 4
    git("checkout", "-qb", "stacked", "base")
    commit("stacked")                                  # 5
    git("merge", "-q", "--no-ff", "-m", "Take side", "side")  # 6
    git("checkout", "-qb", "squashed", "main")
    commit("squashed")                                 # 7
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "Take done", "done")  # 8
    commit("squashed")                                 # 9: the same change, as its own commit
    git("push", "-q", "origin", "--all")
    return here, git


def test_a_branch_is_open_since_its_own_first_commit_and_knows_the_one_it_started_from(repo):
    found = open_branches(repo[0])
    assert set(found) == {"base", "side", "stacked", "squashed"}  # not done: it is merged
    assert {b: (f["opened"][:10], f["last"][:10], f["parent"]) for b, f in found.items()} == {
        "base": ("2026-01-03", "2026-01-03", None), "side": ("2026-01-04", "2026-01-04", None),
        "stacked": ("2026-01-05", "2026-01-06", "base"), "squashed": ("2026-01-07", "2026-01-07", None)}
    assert found["side"]["merged_into"] == ["stacked"] and found["base"]["merged_into"] == []
    assert [b for b, f in found.items() if f["landed"]] == ["squashed"]
    assert found["base"]["behind"] == 3


def test_a_branch_deleted_on_origin_is_not_listed_though_its_ref_is_still_here(repo):
    here, git = repo
    git("fetch", "-q", "origin")
    subprocess.run(["git", "-C", str(here.parent / "origin.git"), "branch", "-qD", "side"], check=True)
    assert "side" not in open_branches(here) and "side" in open_branches(here, fetch=False)
    git("remote", "set-url", "origin", str(here.parent / "gone.git"))
    with pytest.raises(RuntimeError, match="git fetch"):
        open_branches(here)


def test_the_tree_lists_the_longest_open_first_and_dates_every_branch(repo):
    from emc2p.entity_graph import render_trees_html

    tree = branches_tree([repo[0]])
    nodes = tree["nodes"]
    app = nodes[nodes[tree["root"]]["children"][0]]
    kids = [nodes[c] for c in app["children"]]
    assert app["name"] == "app" and [k["name"] for k in kids] == ["base", "side", "stacked", "squashed"]
    assert [nodes[c]["name"] for c in kids[0]["children"]] == ["stacked"]  # a link: its place is below the repository
    assert kids[0]["ages"][0]["text"] == "open {}" and kids[0]["ages"][0]["since"].startswith("2026-01-03T12:00:00")
    page = render_trees_html([("Open branches", tree)], "T")
    assert "already in main" in page and "Take side" in page
