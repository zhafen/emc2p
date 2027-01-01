"""The tree builder played from the command line (emc2p/tree_games/moves.py): the same moves are played by the page's
own script, in node, and by the Python rules, and what each says and keeps is compared. Then the commands, and
the server that lets the page follow.

Components
----------
- how: How are the command line and the browser held to one set of rules?
- how_parent: emc2p.tree_games.rules
"""

import json
import random
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from emc2p.tree_games import build as games
from emc2p.tree_games import follow
from emc2p.tree_games import moves as tools
from emc2p.tree_games.rules import Game

from . import test_tree_builder_page as page_tests
from .test_review_builder import _review, make_repo
from .test_tree_builder_page import _node, play, tree_data, wide_tree


def tangled_tree(seed: int, grow: str | None = None) -> dict:
    """40 branches at random places, a third of them on two parents and some on three."""
    rng = random.Random(seed)
    nodes = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["b0", "b1", "b2"])}
    nodes |= {f"b{i}": _node(f"b{i}") for i in range(40)}
    nodes["root"]["path"] = None
    for i in range(3, 40):
        for parent in {rng.randrange(i) for _ in range(rng.choice([1, 1, 1, 2, 3]))}:
            nodes[f"b{parent}"]["children"].append(f"b{i}")
    return games.build_tree_data({"root": "root", "nodes": nodes}, [Path("demo")], grow)


# One move in the page's script, and what can be seen of the game after it.
PAGE_MOVE = """const seen = [];
for (const [what, p, q] of MOVES) {
  message = { text: "", cls: "", html: "" }; let said = "";
  if (what === "place" || what === "anyway") { held = p; ask = null; attach(q); said = message.text; if (what === "anyway" && ask) { putHere(); said = message.text; } }
  else if (what === "move") doMove(st, p, q);
  else if (what === "off") { delete (st.T.has(p) ? saved.v : saved.m)[st.key][st.T.has(p) ? mk(p) : fkey(p)]; rebuild(st); save(); }
  if (what !== "off") rebuild(st);   // as the page has it once it is loaded again
  snap();
  seen.push({ said, held, at: Object.fromEntries(st.at), grown: got(st), waits: Object.fromEntries(waits(st).by), pile: st.todo.filter(p => inPile(st, p)),
    ready: st.todo.filter(p => inPile(st, p) && isReady(p)), more: Object.fromEntries([st.id, ...st.at.keys()].map(x => [x, st.kidsOf(x).filter(c => inPile(st, c)).length])),
    v: copyOf(saved.v[st.key] || {}), m: copyOf(saved.m[st.key] || {}), w: copyOf(saved.w[st.key] || {}) });
  held = null;
}
return seen;"""


def python_move(data: dict, progress: Path, what: str, p: str, q: str | None) -> dict:
    """The same move through the functions behind the commands, and the same things seen."""
    said = ""
    with tools.opened(data, progress) as game:
        game.saved["held"] = None
    if what in ("place", "anyway"):
        said = tools.place(data, progress, q, p, anyway=what == "anyway")
    else:
        with tools.opened(data, progress) as game:
            if what == "move":
                game.put(p, q)
            else:
                bag, key = ("v", game.mark(p)) if p in game.grows else ("m", game.change_mark(p))
                game.write(bag, key, None)
    saved = json.loads(progress.read_text())
    with tools.opened(data, progress) as game:
        return dict(said=said, held=game.saved["held"], at=game.at, grown=game.grown(), waits=game.waits, pile=game.pile(), ready=game.ready(),
                    more={x: game.more(x) for x in [game.root, *game.at]}, **{bag: saved[bag].get(game.key, {}) for bag in "vmw"})


def random_moves(data: dict, progress: Path, seed: int, count: int = 60) -> tuple[list, list]:
    """Moves chosen by chance as the game goes, most of them right, and what Python makes of each."""
    rng, moves, seen = random.Random(seed), [], []
    for _ in range(count):
        with tools.opened(data, progress) as game:
            pile, up = game.pile(), [game.root, *game.at]
            p = rng.choice(pile) if pile else None
            move = ("place", p, rng.choice(up)) if p else None
            if p and rng.random() < 0.6 and game.ready():
                p = rng.choice(game.ready())
                move = ("place", p, rng.choice([x for x in game.parents[p] if game.stands(x)]))
            elif p and rng.random() < 0.4:
                move = ("anyway", *move[1:])
            elif rng.random() < 0.3:
                p, q = rng.choice(up[1:]), rng.choice(up)
                move = ("move", p, q) if p != q and p not in game.chain(q) and game.at[p] != q else None
            elif rng.random() < 0.2:
                kept = [x for x in game.at if x in game.grows or game.change_mark(x) in game.saved["m"].get(game.key, {})]
                move = ("off", rng.choice(kept), None) if kept else None
        if move:
            moves.append(move)
            seen.append(python_move(data, progress, *move))
    return moves, seen


def same_as_the_page(tmp_path: Path, data: dict, seed: int) -> set[str]:
    """Plays by chance in Python, plays the same on the page, compares after each move, and returns the hints given."""
    moves, ours = random_moves(data, tmp_path / "game.json", seed)
    theirs = play(tmp_path, f"const MOVES = {json.dumps(moves)};" + PAGE_MOVE, data)["result"]
    hints = set()
    for move, mine, page in zip(moves, ours, theirs, strict=True):
        said, text = mine.pop("said"), page.pop("said")
        if said and "hint" in said:
            assert text == said["hint"] + " Press another branch, or:", move
            hints.add(said["hint"])
        elif said:
            start = f"Transplanted{{}} with {said['back']} branch{'' if said['back'] == 1 else 'es'}." if said["back"] else "Grown{}."
            how = "" if said["right"] else " here, as a move of yours" + ("," if said["back"] else "")
            assert text.startswith(start.format(how)), move
            assert (f"The graph has {said['more']} more branch" in text) == bool(said["right"] and said["more"] and mine["pile"]), move
        assert mine == page, move
    return hints


def test_python_and_page_agree_where_branches_have_several_parents(tmp_path):
    hints = set()
    for seed in range(6):
        (tmp_path / str(seed)).mkdir()
        hints |= same_as_the_page(tmp_path / str(seed), tangled_tree(seed), seed)
    assert len(hints) == 6  # every one there is, that of the mission included


def test_python_and_page_agree_on_other_builds(tmp_path):
    below = tangled_tree(5, grow="b2")
    assert below["repos"][0]["stands"]
    for i, data in enumerate((tree_data(), wide_tree(), below, _review(make_repo(tmp_path)))):
        (tmp_path / str(i)).mkdir()
        same_as_the_page(tmp_path / str(i), data, i)


def test_python_goes_on_from_progress_that_the_page_saved(tmp_path):
    data, progress = tree_data(), tmp_path / "game.json"
    out = play(tmp_path, """held = "deep"; attach("left"); held = "leaf_a"; attach("right"); putHere(); save(); return 1;""", data)
    progress.write_text(json.dumps(out["saved"]["tree-builder.v1"]))
    assert tools.state(data, progress)["counts"] == dict(grown=2, total=5, waiting=0)
    after = json.loads(progress.read_text())
    assert {k: after[k] for k in "vmwxef"} == {k: out["saved"]["tree-builder.v1"][k] for k in "vmwxef"}


def test_one_command_places_and_hands_out_the_next(tmp_path, capsys):
    page, progress = tmp_path / "index.html", tmp_path / "game.json"
    games.embed(games.TREE_TEMPLATE, tree_data(), page)

    def run(*args):
        tools.main(["--progress", str(progress), *args])
        return capsys.readouterr().out

    with pytest.raises(SystemExit):
        run("state")
    first = run("--page", str(page), "next", "Deep")
    assert first.startswith("Holding deep: How is deep done?\n  About deep.\nPerhaps on:\n- ")
    assert run("place", "right") == "Not on right. The graph has this somewhere else: a neighbour of here. Still holding deep.\n"
    hit = run("place", "left", "--next").splitlines()  # the page is remembered
    assert hit[0] == "Grown on left. 1 of 5 grown." and hit[1].startswith("Holding ")
    assert run("place", "right", "--piece", "leaf a", "--anyway") == (
        "Grown on right, as a move of yours. The graph has it on deep. The graph has 1 more branch here. 2 of 5 grown.\n")
    assert run("state", "deep") == "2 of 5 grown. Nothing held.\ndemo_mission > left >\ndeep\n"
    assert run("undo") == "Taken back: leaf_a is in hand again. 1 of 5 grown.\n"
    assert run("back") == "leaf_a is back in the pile.\n"
    with pytest.raises(SystemExit, match="3 branches match “leaf”: leaf_a, leaf_b, leaf_c"):
        run("next", "leaf")
    with pytest.raises(SystemExit, match="other is not on the tree yet"):
        run("place", "other", "--piece", "leaf b")
    with pytest.raises(SystemExit, match="deep is grown already, on left"):
        run("next", "deep")


def test_the_choices_hold_a_right_parent_and_do_not_mark_it(tmp_path):
    data, progress = wide_tree(), tmp_path / "game.json"
    data["repos"][0]["stands"] = [b for b in data["repos"][0]["stands"] if b != "ash2"]
    out = tools.next_piece(data, progress, "ash2x")["piece"]
    assert out["stands"] is False and "ash2" not in [c["name"] for c in out["choices"]]
    tools.place(data, progress, "ash", "ash2")
    places = []
    for name in ("ash2x", "ash2y", "ash2z"):
        out = tools.next_piece(data, progress, name) if name == "ash2x" else None
        if out:
            names = [c["name"] for c in out["piece"]["choices"]]
            assert len(names) == tools.CHOICES and names.count("ash2") == 1
            assert all(c.keys() == {"name", "question"} for c in out["piece"]["choices"])
    with tools.opened(tangled_tree(1), tmp_path / "other.json") as game:
        for p in game.ready():
            shown = tools.choices(game, p)
            places.append(next(i for i, b in enumerate(shown) if b in game.parents[p]))
            assert sum(b in game.parents[p] for b in shown) == 1
    assert len(set(places)) > 1  # not always in the same line


def test_a_game_from_elsewhere_is_loaded_in_any_order(tmp_path):
    data, progress = tree_data(), tmp_path / "game.json"
    out = tools.load(data, progress, [("leaf_a", "deep"), ("leaf_b", "right"), ("deep", "left"), ("leaf_c", "other"), ("nothing", "deep")])
    assert out["loaded"] == 3 and len(out["left"]) == 2
    with tools.opened(data, progress) as game:
        assert {p: game.at[p] for p in ("deep", "leaf_a", "leaf_b")} == dict(deep="left", leaf_a="deep", leaf_b="right")
    assert tools.load(data, progress, [("leaf_a", "deep")]) == dict(loaded=0, left=[], counts=dict(grown=3, total=5, waiting=0))


def test_a_failed_command_changes_nothing(tmp_path):
    data, progress = tree_data(), tmp_path / "game.json"
    tools.next_piece(data, progress, "deep")
    before = progress.read_text()
    with pytest.raises(ValueError):
        tools.place(data, progress, "nowhere at all", piece="other")
    assert progress.read_text() == before


@pytest.fixture
def served(tmp_path):
    page, progress = tmp_path / "index.html", tmp_path / "game.json"
    games.embed(games.TREE_TEMPLATE, tree_data(), page)
    running = follow.server(page, progress)
    threading.Thread(target=running.serve_forever, daemon=True).start()

    def ask(path="", body=None, **headers):
        raw = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{running.server_port}/{path}", raw, {"Content-Type": "application/json"} | headers)
        with urllib.request.urlopen(request) as got:
            return got.status, got.read().decode()

    yield ask, tree_data(), progress
    running.shutdown()
    running.server_close()


def test_the_server_gives_the_progress_and_takes_changes(served):
    ask, data, progress = served
    tools.place(data, progress, "left", "deep")
    assert "<script>window.FOLLOW = {" in ask()[1]
    now = json.loads(ask("progress")[1])
    assert ask(f"progress?{now['page']}.{now['rev']}")[0] == 204 and "log" not in now["saved"]
    leaf, other = (f"{b}#{data['nodes'][b]['h']}" for b in ("leaf_a", "other"))
    change = dict(v={"demo": {leaf: {"a": "deep"}, other: {"a": "nowhere"}, "old#123": {"a": "left"}}}, held="leaf_b", f={"demo": {leaf: {"n": "why"}}})
    got = json.loads(ask("progress", change)[1])["saved"]
    assert got["held"] == "leaf_b" and got["f"] == change["f"] and set(got["v"]["demo"]) == {f"deep#{data['nodes']['deep']['h']}", leaf}
    assert tools.undo(data, progress)["note"] == "Taken back: leaf_a is in hand again."


def test_the_server_refuses_other_sites(served):
    ask, _, progress = served
    for path, body, headers in (("progress", None, {"Host": "example.com"}), ("progress", {}, {"Content-Type": "text/plain"}), ("../game.json", None, {})):
        with pytest.raises(urllib.error.HTTPError, match="403|404"):
            ask(path, body, **headers)
    assert not progress.exists()


def test_the_page_sends_only_what_differs(tmp_path):
    out = play(tmp_path, """const from = copyOf(mine()), none = unsent(from, mine()); held = "deep"; const pick = unsent(from, mine()); hang("deep", "left"); snap();
        return { none, pick, grown: unsent(from, mine()), back: unsent(mine(), from) };""")["result"]
    key = f"deep#{tree_data()['nodes']['deep']['h']}"
    assert out["none"] is None and out["pick"] == dict(held="deep", w={})
    assert out["grown"] == dict(v=dict(demo={key: dict(a="left")}), w={}) and out["back"]["v"] == dict(demo={key: None})


def test_a_page_from_an_earlier_version_is_refused(tmp_path):
    (tmp_path / "index.html").write_text("<html></html>")
    with pytest.raises(ValueError, match="build it again"):
        follow.followed(tmp_path / "index.html", tmp_path / "game.json")


def test_a_branch_that_stands_now_but_was_grown_elsewhere_is_a_move(tmp_path):
    data = tree_data()
    data["repos"][0]["stands"] = ["deep"]
    before = dict(v={"demo": {f"deep#{data['nodes']['deep']['h']}": {"a": "right"}}}, w={})
    page = play(tmp_path, "return Object.fromEntries(st.at);", data, {"tree-builder.v1": before})["result"]
    assert Game(data, before).at == page and page["deep"] == "right"


def test_a_browser_that_keeps_nothing_still_shows_the_page(tmp_path, monkeypatch):
    blocked = page_tests.STUBS.replace("getItem: k => store[k] ?? null", 'getItem: k => { throw new Error("blocked"); }')
    assert blocked != page_tests.STUBS
    monkeypatch.setattr(page_tests, "STUBS", blocked)
    assert play(tmp_path, "return [memoryOnly, got(st), FOLLOW];")["result"] == [True, 0, None]
