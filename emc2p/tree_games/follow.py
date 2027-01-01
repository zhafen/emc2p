"""The tree builder's page on 127.0.0.1, showing the game of a progress file as it goes on.

The page that :func:`serve` hands out is the built page with the progress of the file put in, which tells its
script to keep the progress there and not in the browser. It asks for the file's state every moment, and sends
what the player changes on it: places go through :meth:`emc2p.tree_games.rules.Game.put`, as those of
:mod:`emc2p.tree_games.moves` do. Other pages in the folder, such as the review builder, are handed out as they are.

Components
----------
- how: How does the page in a browser keep step with moves made by command?
- how_parent: emc2p.tree_games.moves
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from emc2p.tree_games.moves import opened, read_page
from emc2p.tree_games.rules import BLANK, Game

DATA = '<script type="application/json" id="data">'
OWN = ("page", "log")  # entries of the progress file that the page has no use for


def snapshot(page: Path, progress: Path, change: dict | None = None) -> dict:
    """The progress for the page to show, after ``change`` from it is written, if any: ``saved``, and ``rev`` and
    ``page``, which differ once the progress or the page has changed.

    Components
    ----------
    - how: How are the browser and the file brought to the same state?
    - how_parent: emc2p.tree_games.follow
    """
    revs = dict(rev=str(progress.stat().st_mtime_ns) if progress.exists() else "", page=str(page.stat().st_mtime_ns))
    with opened(read_page(page), progress) as game:  # a write after this line makes ``rev`` too old, so the page asks again and misses nothing
        if change is not None:
            take(game, change)
        saved = {k: v for k, v in game.saved.items() if k not in OWN}
    return dict(saved=saved, **revs)


def take(game: Game, change: dict) -> None:
    """Write what the player changed on the page: under ``v`` and ``m`` single places, by repository and mark, null
    for one that was taken off, and every other entry of the progress as a whole. A place that is no
    longer possible, since the tree has changed meanwhile, is passed over, and the page gets the tree as it is.

    Components
    ----------
    - how: How does a click on the page reach the progress file?
    - how_parent: emc2p.tree_games.follow
    """
    for field in (*BLANK, "b", "old", "gone"):
        if field in change and field not in ("v", "m"):
            game.saved[field] = change[field]
    games = {}
    for view in game.data["repos"]:
        one = game if view is game.view else Game(game.data, game.saved, view["name"])
        games[one.key] = one
    game.saved["repo"] = change["repo"] if change.get("repo") in {one.view["name"] for one in games.values()} else game.view["name"]
    places = [(bag, key, mark, entry) for bag in "vm" for key, marks in change.get(bag, {}).items() for mark, entry in marks.items()]
    for bag, key, mark, entry in places:
        if entry is None and key in games:
            games[key].write(bag, mark, None)
        elif entry is None:
            game.saved[bag].get(key, {}).pop(mark, None)
    for bag, key, mark, entry in places:
        one, piece = games.get(key), mark.partition("#")[0]
        if entry is None or not one or piece not in one.known or mark != (one.mark if bag == "v" else one.change_mark)(piece) or (bag == "v") != (piece in one.grows):
            continue
        try:
            one.put(piece, entry["a"] if bag == "v" else entry)
        except ValueError:
            continue
    if "held" in change:
        now = next(one for one in games.values() if one.view["name"] == game.saved["repo"])
        game.saved["held"] = change["held"] if change["held"] in now.pile() else None


def followed(page: Path, progress: Path) -> str:
    """The page with the progress put in. Raises ValueError for a page built before pages could follow a file.

    Components
    ----------
    - how: How does the page learn that a file holds the progress?
    - how_parent: emc2p.tree_games.follow
    """
    text = page.read_text()
    if "window.FOLLOW" not in text:
        raise ValueError(f"{page} was built by an earlier version and can't follow a progress file: build it again")
    state = json.dumps(snapshot(page, progress), ensure_ascii=False).replace("<", "\\u003c")
    return text.replace(DATA, f"<script>window.FOLLOW = {state};</script>\n{DATA}", 1)


def server(page: Path, progress: Path, port: int = 0) -> ThreadingHTTPServer:
    """A server on 127.0.0.1, not started yet; port 0 takes a free one. It answers only requests addressed to
    this computer, and takes changes only as JSON, so that no other web site can read or play the game.

    Components
    ----------
    - how: How are the page and the progress handed to a browser on the same computer only?
    - how_parent: emc2p.tree_games.follow
    """
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code: int, body: str = "", kind: str = "application/json") -> None:
            raw = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def local(self) -> bool:
            return self.headers.get("Host") in {f"{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}

        def do_GET(self) -> None:
            path, _, query = self.path.partition("?")
            name = unquote(path).lstrip("/") or page.name
            if not self.local():
                self.reply(403)
            elif name == "progress":
                now = f"{page.stat().st_mtime_ns}.{progress.stat().st_mtime_ns if progress.exists() else ''}"
                self.reply(204) if query == now else self.reply(200, json.dumps(snapshot(page, progress)))
            elif name == page.name:
                self.reply(200, followed(page, progress), "text/html")
            elif name in {other.name for other in page.parent.glob("*.html")}:
                self.reply(200, (page.parent / name).read_text(), "text/html")
            else:
                self.reply(404)

        def do_POST(self) -> None:
            if not self.local() or self.path != "/progress" or self.headers.get("Content-Type") != "application/json":
                self.reply(403)
                return
            change = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.reply(200, json.dumps(snapshot(page, progress, change)))

        def log_message(self, *args: object) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(page: Path, progress: Path, port: int) -> None:
    """Hand out the page until interrupted.

    Components
    ----------
    - how: How is the page put up from the command line?
    - how_parent: emc2p.tree_games.follow
    """
    followed(page, progress)  # a page that can't follow is refused before anything is served
    with server(page, progress, port) as running:
        print(f"http://127.0.0.1:{running.server_port}/ follows {progress}", flush=True)
        try:
            running.serve_forever()
        except KeyboardInterrupt:
            pass
