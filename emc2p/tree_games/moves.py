#!/usr/bin/env python3
"""Play the tree builder from the command line, one short command a move.

    uv run python -m emc2p.tree_games.moves [--page PAGE.html] [--progress FILE.json] COMMAND ...

    state [BRANCH] [--depth N]   the counts, what is held, and the tree from the mission or from BRANCH
    next [PIECE]                 pick up PIECE, or any whose parent is on the tree
    place PARENT [--piece PIECE] [--anyway] [--next]
                                 grow the held piece there; --anyway although the graph disagrees,
                                 --next picks up another one once it is grown
    back                         put the held piece back in the pile
    undo                         take back the last placement, and hold that piece again
    load MOVES.json              grow a list of [piece, parent] pairs, in any order; - reads standard input
    serve [--port N]             show the page on 127.0.0.1, following the progress file (:mod:`emc2p.tree_games.follow`)

PAGE is a page that emc2p.tree_games.build or apps/branch_review/build.py wrote. The progress file remembers
it, so only the first command needs it. That file is ``build/tree_game.json`` by default, and holds what the
page keeps in the browser, in the same form. A name can be given loosely ("dev tooling"), and as the end of a
dotted path where several branches share it.

On ``city.html`` (:mod:`emc2p.tree_games.city`) the pieces are whole files, named by path, and PARENT is an idea, or a package by its folder.
``next`` goes through the code files first and then the tests. Give that game a progress file of its own::

    uv run python -m emc2p.tree_games.moves --progress build/city.json --page PAGES/city.html next
    uv run python -m emc2p.tree_games.moves --progress build/city.json place "dev tooling" --next

The functions take the page's data (:func:`read_page`) and the path of the progress file, and return a
dictionary, which :func:`show` turns into the few lines that are printed.

Components
----------
- how: How does a player take a turn with one short command?
- how_parent: emc2p_tree_builder
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import random
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from emc2p.tree_games.rules import CODE, Game

PROGRESS = Path("build/tree_game.json")
CHOICES, LISTED = 4, 8  # parents suggested for a piece; branches listed when a name fits several
FLOORS = 6  # functions and classes of a file that are named when it is picked up
WORDS = 110  # longest question printed for a branch that is not the piece in hand, in characters


def read_page(page: Path) -> dict:
    """The data in a built page. Raises ValueError when the file is no page of the tree builder.

    Components
    ----------
    - how: How is the tree got back out of a built page?
    - how_parent: emc2p.tree_games.moves.main
    """
    found = re.search(r'<script type="application/json" id="data">(.*?)</script>', Path(page).read_text(), re.S)
    if not found:
        raise ValueError(f"{page} is no page of the tree builder")
    return json.loads(found[1])


@contextmanager
def opened(data: dict, progress: Path) -> Iterator[Game]:
    """The game as the progress file has it. What is changed inside the ``with`` block is written back at its end,
    unless an error is raised there. Another process waits meanwhile, so no move is lost.

    Components
    ----------
    - how: How can a command and the served page write one file without losing a move?
    - how_parent: emc2p.tree_games.moves.place
    """
    progress = Path(progress)
    progress.parent.mkdir(parents=True, exist_ok=True)
    with open(progress.with_name(progress.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        text = progress.read_text() if progress.exists() else "{}"
        game = Game(data, json.loads(text))
        if game.saved.get("held") not in game.pile():
            game.saved["held"] = None
        yield game
        game.note()
        new = json.dumps(game.saved, ensure_ascii=False)
        if new != text:
            part = progress.with_name(progress.name + ".part")
            part.write_text(new)
            os.replace(part, progress)


def _path(game: Game, branch: str) -> str:
    return game.nodes[branch].get("p", [0, ""])[1]


def _reachable(game: Game) -> list[str]:
    """The branches that a player can name: all of them, but in the city not the code in the files.

    Components
    ----------
    - how: How is a typed name kept from matching code inside a file?
    - how_parent: emc2p.tree_games.moves.find
    """
    everyone = [game.root, *game.branches]
    return [b for b in everyone if game.nodes[b]["k"] not in CODE] if game.city else everyone


def _file(game: Game, piece: str) -> str:
    """The path of a building in its repository.

    Components
    ----------
    - how: How is a building told from others in print?
    - how_parent: emc2p.tree_games.moves.handle
    """
    return game.files[game.nodes[piece]["f"]].partition("/")[2]


def _folder(game: Game, branch: str) -> str:
    """The path in its repository of a package that stands as a branch in the city, and empty for any other branch.

    Components
    ----------
    - how: How are two packages of one name told apart in print?
    - how_parent: emc2p.tree_games.moves.handle
    """
    return game.source(branch).partition("/")[2].rstrip("/") if game.city and game.takes(branch) else ""


def _flat(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def handle(game: Game, branch: str) -> str:
    """The name of a branch, with as much of its dotted path as tells it from others of that name. In the city a file goes by its path.

    Components
    ----------
    - how: How are two branches of the same name told apart in print?
    - how_parent: emc2p.tree_games.moves.show
    """
    if not game.takes(branch) and game.nodes[branch]["k"] not in CODE:
        return _file(game, branch)
    everyone, name = _reachable(game), game.nodes[branch]["n"]
    same = [b for b in everyone if b != branch and game.nodes[b]["n"] == name]
    if not same:
        return name
    if _folder(game, branch):  # tests/testing/ and not testing.__init__
        parts = _folder(game, branch).split("/")
        tails = ("/".join(parts[-n:]) for n in range(1, len(parts) + 1))
        return next((tail + "/" for tail in tails if not any(f"/{_folder(game, b)}".endswith("/" + tail) for b in same)), name)
    parts = _path(game, branch).split(".")
    for n in range(1, len(parts) + 1):
        tail = ".".join(parts[-n:])
        if len(tail) >= len(name) and not any(("." + _path(game, b)).endswith("." + tail) for b in same):
            return tail
    return f"{name} ({branch})"


def find(game: Game, text: str, among: Iterable[str]) -> str:
    """The branch that a loosely written name means: its id, name or path, else the words of its name, question or
    path. The closest kind of match counts, and there those of ``among`` go first; a single branch that is not
    among them is returned too, for the caller to say why it won't do. Raises ValueError when none fits, or several.

    Components
    ----------
    - how: How is a spoken or half-remembered name matched to one branch?
    - how_parent: emc2p.tree_games.moves.place
    """
    among, whole, words = set(among), _flat(text), re.findall(r"[a-z0-9]+", text.lower())
    name = lambda b: game.nodes[b]["n"]
    tests = [lambda b: text.strip() == b or text.strip().endswith(f"({b})"),
             lambda b: _flat(name(b)) == whole,
             lambda b: _flat(name(b).rpartition(".")[2]) == whole or _flat(game.title(b)) == whole,
             lambda b: ("." + _path(game, b).lower()).endswith("." + text.strip().lower()),
             lambda b: all(w in _flat(name(b)) for w in words),
             lambda b: all(w in _flat(game.title(b)) for w in words),
             lambda b: all(w in _flat(_path(game, b)) for w in words)]
    if game.city:
        file = lambda b: "/".join(["", *filter(None, [_folder(game, b) if game.takes(b) else _file(game, b)])]).lower()
        tests[4:4] = [lambda b: _flat(name(b)).endswith(whole)]  # "ai access", without the name of the repository that ideas start with
        tests[1:1] = [lambda b: file(b).endswith("/" + text.strip().lower().rstrip("/")), lambda b: file(b) != "" and _flat(file(b).rpartition("/")[2]) == whole]
    for test in tests if words else ():
        hits = [b for b in _reachable(game) if test(b)]
        hits = [b for b in hits if b in among] or hits
        if len(hits) == 1:
            return hits[0]
        if hits:
            more = f" and {len(hits) - LISTED} more" if len(hits) > LISTED else ""
            raise ValueError(f"{len(hits)} {'names' if game.city else 'branches'} match “{text}”: " + ", ".join(handle(game, b) for b in hits[:LISTED]) + more)
    raise ValueError(f"no {'idea or file' if game.city else 'branch'} matches “{text}”")


def _clip(text: str) -> str:
    return text if len(text) <= WORDS else text[:WORDS].rsplit(" ", 1)[0] + " …"


def _counts(game: Game) -> dict:
    out = dict(grown=game.grown(), total=len(game.todo), waiting=len(game.waits))
    return out | dict(parts=game.tested()) if game.city else out


def contents(game: Game, piece: str) -> dict:
    """What a building holds: its ``file``, the number of ``lines``, None for a folder or what has none, ``counts`` by kind, and the
    ``floors``, its functions and classes in the order of the file, each class with the number of its methods.

    Components
    ----------
    - how: How does a player who can't see the page learn what is in a file?
    - how_parent: emc2p.tree_games.moves.next_piece
    """
    inside = lambda b: [x for c in game.kids[b] for x in (c, *inside(c))]
    kinds = Counter("class" if game.nodes[b]["k"] == "class" else "function" for b in inside(piece))
    floors = [(game.nodes[b]["n"], len(inside(b)) if game.nodes[b]["k"] == "class" else 0) for b in game.kids[piece]]
    return dict(file=_file(game, piece), lines=game.nodes[piece].get("o", [None])[0], folder="s" in game.nodes[piece], counts=dict(kinds), floors=floors)


def choices(game: Game, piece: str) -> list[str]:
    """A few branches of the tree that a piece could grow from, in no telling order: one that the graph has it on,
    where that stands, among those that share the most words with the piece.

    Components
    ----------
    - how: How are likely parents offered without showing which one is right?
    - how_parent: emc2p.tree_games.moves.next_piece
    """
    def words(b: str) -> set[str]:
        node = game.nodes[b]
        said = re.findall(r"[a-z]{4,}", " ".join([node["n"], game.title(b), node.get("d", "")]).lower().replace("_", " "))
        return {w[:6] for w in said}  # enough of a word to match its other forms

    right = [p for p in game.parents[piece] if game.stands(p)]
    others = [b for b in [game.root, *game.at] if (game.takes(b) if game.city else game.kids[b]) and b not in game.parents[piece]]
    common, mine = Counter(w for b in others for w in words(b)), words(piece)
    others.sort(key=lambda b: (-sum(1 / common[w] for w in words(b) & mine), b))
    out = right[:1] + others[:CHOICES - len(right[:1])]
    random.Random(piece).shuffle(out)  # the same order when asked again
    return out


def _hold(game: Game, name: str | None, last: str | None = None) -> dict:
    """Pick up a named piece, or any that can be grown now, and tell about it. In the city it is the one that follows
    the piece in hand, or else ``last``.

    Components
    ----------
    - how: How is a branch picked up and described?
    - how_parent: emc2p.tree_games.moves.next_piece
    """
    pile, held = game.pile(), game.saved["held"]
    if name:
        piece = find(game, name, pile)
        if piece not in pile:
            raise ValueError(_why_not(game, piece))
    elif game.city:
        piece = game.following(held or last)
        if piece is None:
            return dict(note="Every building is placed.")
    else:
        ready = game.ready()
        ready = [p for p in ready if p != held] or ready
        if not ready:
            return dict(note=f"None of the {len(pile)} branches in the pile can be grown now." if pile else "The tree is whole.")
        piece = random.choice(ready)
    game.saved["held"] = piece
    node, title, name = game.nodes[piece], game.title(piece), handle(game, piece)
    out = dict(name=name, question=title if title != node["n"] else "", about=node.get("d", ""),
               stands=any(map(game.stands, game.parents[piece])),
               choices=[dict(name=handle(game, b), question=_clip(game.title(b))) for b in choices(game, piece)])
    if game.city:
        out |= dict(question=node.get("q", ""), about=_clip(out["about"]), contents=contents(game, piece))
    return dict(piece=out)


def _why_not(game: Game, branch: str) -> str:
    """Why a branch can't be picked up.

    Components
    ----------
    - how: How is a refusal worded for a player?
    - how_parent: emc2p.tree_games.moves.next_piece
    """
    name = handle(game, branch)
    if branch in game.waits:
        return f"{name} comes back with {handle(game, game.waits[branch])}, which is in the pile"
    if branch in game.grows:
        return f"{name} is {'placed' if game.city else 'grown'} already, on {handle(game, game.at[branch])}"
    if game.city:
        return f"{name} is an idea, and only files are to place" if game.takes(branch) else f"{name} stands from the start, on {handle(game, game.at[branch])}"
    return f"{name} is not one to grow"


def state(data: dict, progress: Path, around: str | None = None, depth: int = 2) -> dict:
    """The counts, the piece in hand, and what stands within ``depth`` steps out from the mission or from the branch ``around``.

    Components
    ----------
    - how: How does a player who can't see the page learn what stands?
    - how_parent: emc2p.tree_games.moves
    """
    with opened(data, progress) as game:
        top = find(game, around, [game.root, *game.at]) if around else game.root
        if not game.stands(top):
            raise ValueError(f"{handle(game, top)} is not on the tree yet")
        hung: dict[str, list[str]] = {}
        for p, a in game.at.items():
            if not game.city or game.nodes[p]["k"] not in CODE:
                hung.setdefault(a, []).append(p)
        rows = []

        def walk(x: str, out: int) -> None:
            hidden = 0
            if out == depth:
                queue = [x]
                for y in queue:
                    queue.extend(hung.get(y, ()))
                hidden = len(queue) - 1
            rows.append(dict(name=handle(game, x), out=out, hidden=hidden))
            for c in hung.get(x, ()) if out < depth else ():
                walk(c, out + 1)

        walk(top, 0)
        held = game.saved["held"]
        return dict(counts=_counts(game), held=handle(game, held) if held else None,
                    path=[handle(game, x) for x in reversed(game.chain(top))], tree=rows)


def next_piece(data: dict, progress: Path, piece: str | None = None) -> dict:
    """Pick up the named piece, or one whose parent stands, in place of the one in hand. Gives its name, question
    and description, and :func:`choices`.

    Components
    ----------
    - how: How is the next branch handed to the player?
    - how_parent: emc2p.tree_games.moves
    """
    with opened(data, progress) as game:
        return _hold(game, piece)


def place(data: dict, progress: Path, parent: str, piece: str | None = None, anyway: bool = False, then_next: bool = False) -> dict:
    """Grow the piece in hand, or the named one, on ``parent`` if the graph has it there or ``anyway``. Otherwise
    it stays in hand, and the answer hints at where to look. ``then_next`` picks up another piece once it is grown.

    Components
    ----------
    - how: How is a player's answer judged and carried out?
    - how_parent: emc2p.tree_games.moves
    """
    with opened(data, progress) as game:
        if piece:
            _hold(game, piece)
        p = game.saved["held"]
        if not p:
            raise ValueError("no piece is held: pick one up with next, or name it")
        at = find(game, parent, [game.root, *game.at])
        if not game.takes(at):
            raise ValueError(f"{handle(game, at)} is a file: a building goes on an idea")
        if not game.stands(at):
            raise ValueError(f"{handle(game, at)} is not on the tree yet")
        right = at in game.parents[p]
        out = dict(name=handle(game, p), at=handle(game, at), right=right, grown=right or anyway) | (dict(city=True) if game.city else {})
        if not out["grown"]:
            return out | dict(hint=game.hint(p, at))
        rec = [handle(game, x) for x in game.parents[p] if game.stands(x)]
        before = game.grown()
        game.put(p, at)
        out |= dict(back=game.grown() - before - 1, more=game.more(at), counts=_counts(game))
        if not right:
            out["recorded"] = rec
        return out | (_hold(game, None, p) if then_next else {})


def put_back(data: dict, progress: Path) -> dict:
    """Put the piece in hand back in the pile.

    Components
    ----------
    - how: How does a player let go of a branch?
    - how_parent: emc2p.tree_games.moves.main
    """
    with opened(data, progress) as game:
        held, game.saved["held"] = game.saved["held"], None
        return dict(note=f"{handle(game, held)} is back in the pile." if held else "No piece was held.")


def undo(data: dict, progress: Path) -> dict:
    """Take back the last placement, made here or on the page. A piece that is in the pile again is in hand again.

    Components
    ----------
    - how: How does a player take back a slip?
    - how_parent: emc2p.tree_games.moves.place
    """
    with opened(data, progress) as game:
        p = game.undo()
        if p is None:
            return dict(note="There is no placement to take back.")
        loose = p in game.pile()
        if loose:
            game.saved["held"] = p
        where = "in hand again" if loose else f"on {handle(game, game.at[p])} again" if p in game.at else "off the tree"
        return dict(note=f"Taken back: {handle(game, p)} is {where}.", counts=_counts(game))


def load(data: dict, progress: Path, moves: Iterable[tuple[str, str]]) -> dict:
    """Grow each piece of ``moves``, pairs of a piece and its parent in any order, where the pair says, also where
    the graph disagrees. Returns how many were grown and, under ``left``, the pairs that could not be, with the reason.

    Components
    ----------
    - how: How is a game that was played elsewhere carried over?
    - how_parent: emc2p.tree_games.moves.main
    """
    with opened(data, progress) as game:
        todo, left, done = [], [], 0
        for piece, parent in moves:
            try:
                todo.append((find(game, piece, game.todo), find(game, parent, game.kids)))
            except ValueError as error:
                left.append(f"{piece} on {parent}: {error}")
        while ready := [(p, a) for p, a in todo if game.stands(a)]:
            for p, a in ready:
                if p in game.pile():
                    game.put(p, a)
                    done += 1
                elif game.at.get(p) != a:
                    left.append(f"{handle(game, p)} on {handle(game, a)}: {_why_not(game, p)}")
            todo = [pair for pair in todo if pair not in ready]
        left += [f"{handle(game, p)} on {handle(game, a)}: the parent is not on the tree" for p, a in todo]
        return dict(loaded=done, left=left, counts=_counts(game))


def _inside(held: dict) -> list[str]:
    """What is in a building, in a line on its size and one that names a few floors, the largest classes first.

    Components
    ----------
    - how: How is a whole file described in a line or two?
    - how_parent: emc2p.tree_games.moves.show
    """
    size = "A folder" if held["folder"] else f"{held['lines']} lines" if held["lines"] else "Empty, or not text"
    kinds = [f"{n} {kind if n == 1 else kind + ('es' if kind == 'class' else 's')}" for kind, n in sorted(held["counts"].items())]
    floors = [name + (f" with {n}" if n else "") for name, n in sorted(held["floors"], key=lambda floor: -floor[1])]
    more = f" and {len(floors) - FLOORS} more" if len(floors) > FLOORS else ""
    return [", ".join([size, *kinds]) + "."] + ([f"Floors: {', '.join(floors[:FLOORS])}{more}."] if floors else [])


def show(out: dict) -> str:
    """What one of these functions returned, in a few lines.

    Components
    ----------
    - how: How is an answer kept short enough to read on every move?
    - how_parent: emc2p.tree_games.moves.main
    """
    lines, first = [], []
    city = "city" in out or "parts" in out.get("counts", {})
    plural = lambda n, more="": f"{n} {more}{'building' if city else 'branch'}{'' if n == 1 else 's' if city else 'es'}"
    if "hint" in out:
        lines.append(f"Not on {out['at']}. {out['hint']} Still holding {out['name']}.")
    elif "grown" in out:
        first.append((f"Transplanted with {plural(out['back'])}" if out["back"] else "Placed" if city else "Grown") + (f" on {out['at']}." if out["right"] else f" on {out['at']}, as a move of yours."))
        if not out["right"]:
            first.append(f"The graph has it on {' or '.join(out['recorded'])}." if out["recorded"] else "The graph has it on a branch that is still in the pile.")
        if out["more"]:
            first.append(f"The graph has {plural(out['more'], 'more ')} here.")
    if "loaded" in out:
        first.append(f"{'Placed' if city else 'Grew'} {plural(out['loaded'])}.")
    elif "note" in out and "grown" not in out:
        first.append(out["note"])
    if counts := out.get("counts"):
        if city:
            (code, done, size), (_, tests, of) = counts["parts"]
            first.append(f"{done} of {size} {code} placed, {tests} of {of} tests." + (" Only tests are left." if done == size and tests < of else ""))
        else:
            first.append(f"{counts['grown']} of {counts['total']} grown" + (f", {counts['waiting']} waiting on a transplant." if counts["waiting"] else "."))
    if "tree" in out:
        first.append(f"Holding {out['held']}." if out["held"] else "Nothing held.")
    if first:
        lines.append(" ".join(first))
    if "tree" in out:
        if out["path"]:
            lines.append(" > ".join(out["path"]) + " >")
        lines += ["  " * row["out"] + row["name"] + (f" (+{row['hidden']})" if row["hidden"] else "") for row in out["tree"]]
    lines += [f"Not grown: {line}" for line in out.get("left", ())]
    if "note" in out and "grown" in out:
        lines.append(out["note"])
    if piece := out.get("piece"):
        lines.append(f"Holding {piece['name']}" + (f": {piece['question']}" if piece["question"] else ""))
        lines += [f"  {piece['about']}"] if piece["about"] else []
        lines += [f"  {line}" for line in _inside(piece["contents"])] if "contents" in piece else []
        lines.append("Perhaps on:" if piece["stands"] else "Its parent is still in the pile. On the tree, and alike:")
        lines += [f"- {c['name']}" + (f": {c['question']}" if c["question"] != c["name"] else "") for c in piece["choices"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    """Run one command and print its answer.

    Components
    ----------
    - how: How are the moves run from a shell?
    - how_parent: emc2p.tree_games.moves
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--page", type=Path, help="the built page; the progress file remembers it")
    parser.add_argument("--progress", type=Path, default=PROGRESS, help=f"the progress file (default: {PROGRESS})")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("state", help="the counts, what is held, and what stands")
    one.add_argument("around", nargs="?", metavar="BRANCH", help="start from this branch, not the mission")
    one.add_argument("--depth", type=int, default=2, help="steps out to show (default: 2)")
    one = commands.add_parser("next", help="pick up a piece")
    one.add_argument("piece", nargs="?", help="this one, not any whose parent stands")
    one = commands.add_parser("place", help="grow the held piece on a branch")
    one.add_argument("parent")
    one.add_argument("--piece", help="this one, not the held one")
    one.add_argument("--anyway", action="store_true", help="also where the graph disagrees")
    one.add_argument("--next", action="store_true", dest="then_next", help="pick up another once it is grown")
    commands.add_parser("back", help="put the held piece back")
    commands.add_parser("undo", help="take back the last placement")
    one = commands.add_parser("load", help="grow a list of [piece, parent] pairs")
    one.add_argument("moves", type=argparse.FileType(), help="a JSON file, or - for standard input")
    one = commands.add_parser("serve", help="show the page, following the progress file")
    one.add_argument("--port", type=int, default=8750)
    args = vars(parser.parse_args(argv))
    command, page, progress = args.pop("command"), args.pop("page"), args.pop("progress")
    try:
        kept = json.loads(progress.read_text()).get("page") if progress.exists() else None
        if not (page or kept):
            parser.error("the progress file names no page yet: give --page once")
        page = (page or Path(kept)).resolve()
        data = read_page(page)
        if str(page) != kept:
            with opened(data, progress) as game:
                game.saved["page"] = str(page)
        if command == "serve":
            from emc2p.tree_games.follow import serve
            serve(page, progress, args["port"])
            return
        if command == "load":
            args["moves"] = json.load(args["moves"])
        run = dict(state=state, next=next_piece, place=place, back=put_back, undo=undo, load=load)[command]
        print(show(run(data, progress, **args)))
    except (ValueError, OSError) as error:
        sys.exit(f"{error}")


if __name__ == "__main__":
    main()
