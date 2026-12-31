"""Tests for emc2p/tree_games/floors.py, and for what the build puts inside each building, on small made-up files.

Components
----------
- how: How is the reading of floors, rooms and streets checked?
- how_parent: tree_games.floors.floors
"""

from emc2p.tree_games import build as games
from emc2p.tree_games import floors as inside

SHOP = '''"""A shop."""
import os
from . import tools
from demo.pkg.stock import count


def open_shop():
    """Open ``the`` doors.

    More about doors.
    """


class Till:
    drawer = 1

    def add(self): ...

    def total(self): ...


async def close(): ...
'''


def names(rel, text):
    return [floor["n"] for floor in inside.floors(rel, text)]


def test_functions_and_classes_are_floors_and_methods_are_rooms():
    found = inside.floors("pkg/shop.py", SHOP)
    assert [(f["n"], f["k"], f["r"]) for f in found] == [("open_shop", "function", []), ("Till", "class", ["add", "total"]), ("close", "function", [])]
    assert found[0]["d"] == "Open the doors." and found[0]["l"] == 5


def test_files_without_functions_get_floors_from_what_is_at_their_top_level():
    assert names("a.yaml", "# note\nfirst:\n    inner: 1\n- item\n'second one': 2\nurl: http://x\n") == ["first", "second one", "url"]
    assert names("a.md", "# Title\n\ntext\n\n```bash\n# no heading\n```\n\n## Use\n### Detail\n") == ["Title", "Use"]
    assert inside.floors("a.md", "# Title\n\nWhat it is.\n")[0]["d"] == "What it is."
    assert names("a.css", "/* ---- buttons ---- */\n.a { b: c }\n/* cards */\n") == ["buttons", "cards"]
    assert names("a.toml", "x = 1\n[tool.one]\n[[tool.two]]\n") == ["tool.one", "tool.two"]
    assert names("a.json", '{"b": 1, "a": {"c": 2}}') == ["b", "a"]
    assert names("a.tf", 'resource "kind" "name" {\n}\nlocals {\n}\n') == ["resource kind name", "locals"]


def test_a_script_has_its_functions_and_components_as_floors():
    text = ("const LIMIT = 3;\nexport function Card() {\n}\nexport const pick = (a: number) => a;\nexport default class Shelf {\n}\n"
            "async function load() {\n}\nconst sum = LIMIT + (1);\n")
    assert [(f["n"], f["k"]) for f in inside.floors("a.tsx", text)] == [("Card", "function"), ("pick", "function"), ("Shelf", "class"), ("load", "function")]


def test_a_file_that_tells_nothing_or_does_not_parse_has_no_floors():
    assert inside.floors("a.csv", "x,y\n1,2\n") == inside.floors("a.py", "def broken(:\n") == inside.floors("a.json", "{") == inside.floors("a.json", "[1]") == []


def test_floors_of_one_building_have_names_of_their_own():
    assert names("a.md", "# Use\n# Use\n# Use\n") == ["Use", "Use (2)", "Use (3)"]


def test_a_very_tall_building_is_cut_and_says_by_how_much():
    floor = dict(n="f", k="class", l=1, d="", r=[f"m{i}" for i in range(inside.MOST_ROOMS + 3)])
    kept, over = inside.cut([floor] * (inside.MOST_FLOORS + 2))
    assert len(kept) == inside.MOST_FLOORS and over == 2
    assert len(kept[0]["r"]) == inside.MOST_ROOMS and kept[0]["m"] == 3 and "d" not in kept[0]


def test_imports_lead_to_files_of_the_same_repository():
    texts = {"demo/pkg/shop.py": SHOP, "demo/pkg/tools.py": "import demo.pkg.shop\n", "demo/pkg/stock.py": "from .tools import x\nfrom .stock import y\n",
             "src/lib/a.py": "from lib.b import z\n", "src/lib/b.py": "", "web/a.ts": 'import { b } from "./b";\nimport x from "react";\n', "web/b/index.ts": 'export * from "../a.js";\n'}
    assert inside.imports(texts) == {"demo/pkg/shop.py": ["demo/pkg/stock.py", "demo/pkg/tools.py"], "demo/pkg/tools.py": ["demo/pkg/shop.py"],
                                     "demo/pkg/stock.py": ["demo/pkg/tools.py"], "src/lib/a.py": ["src/lib/b.py"], "web/a.ts": ["web/b/index.ts"], "web/b/index.ts": ["web/a.ts"]}


def test_buildings_get_floors_questions_and_streets(tmp_path):
    repo = tmp_path / "demo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg/shop.py").write_text(SHOP.replace("demo.pkg.stock", "pkg.stock"))
    (repo / "pkg/stock.py").write_text("x = 1\n")
    node = lambda name, kind, location=None, children=(), **more: dict(
        name=name, kind=kind, location=location, children=list(children), question=f"How is {name} done?", description="", path=f"demo/how.yaml:{name}", **more)
    how = dict(root="m", nodes=dict(
        m=node("mission", "concept", children=["shop", "stock"], components={"bookmark": [{}]}), stock=node("stock", "module", "demo/pkg/stock.py"),
        shop=node("shop", "module", "demo/pkg/shop.py", ["till"], components={"bookmark": [{}]}), till=node("Till", "class", "demo/pkg/shop.py::Till")))
    data = games.build_data(how, [repo])
    shop, stock = data["pieces"]
    assert [f["n"] for f in shop["floors"]] == ["open_shop", "Till", "close"]
    assert shop["floors"][1]["q"] == "How is Till done?" and "q" not in shop["floors"][0]
    assert shop["streets"] == ["demo/pkg/stock.py"] and not {"floors", "streets", "over", "mark"} & set(stock)
    assert data["nodes"]["m"]["mark"] == shop["mark"] == 1
