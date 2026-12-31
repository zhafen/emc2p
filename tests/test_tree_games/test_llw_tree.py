"""Tests for emc2p/tree_games/llw_tree.js, the drawing of a hierarchy as a tree, run in node: one script lays
out and draws a few small trees, and the checks below read what the script reports.

Components
----------
- how: How is the drawing of the tree checked?
- how_parent: emc2p_tree_drawing
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[2] / "emc2p" / "tree_games" / "llw_tree.js"

SCRIPT = r"""
const LLW = require(process.argv[process.argv.length - 1]);
const file = (id, lines, shape) => ({ id, file: { lines, shape } });
const wave = n => Array.from({ length: n }, (_, i) => 20 + (i * 37) % 80);
// a town: branches that end in rows of files, one branch without any file, one file without an outline
const town = () => ({ id: "root", children: [
  { id: "a", children: [file("a1", 12, wave(5)), file("a2", 300, wave(48)), file("a3", 2500, wave(32)), { id: "a-sub", children: [file("as1", 40, wave(9)), file("as2", 80, wave(40))] }] },
  { id: "b", children: [file("b1", 5, wave(3)), file("b2", 90000, wave(48)), file("b3", 0), file("b4", 700, wave(20)), file("b5", 60, wave(30))] },
  { id: "c", children: [{ id: "c-bare", children: [] }, file("c1", 150, wave(11)), { id: "below", file: { lines: 9 }, children: [{ id: "inside", children: [] }] }] },
  { id: "bare", children: [] } ] });
// a wood: every node a limb, the weights all different
const wood = name => ({ id: "root", children: [
  { id: "heavy", children: [{ id: "h1", children: [{ id: "h1a" }, { id: "h1b" }, { id: "h1c" }] }, { id: name || "h2", children: [{ id: "h2a" }, { id: "h2b" }] }, { id: "h3" }] },
  { id: "mid", children: [{ id: "m1" }, { id: "m2" }, { id: "m3", file: { lines: 10 } }] },
  { id: "light", children: [{ id: "l1" }] }, { id: "tip" } ] });
const chain = { id: "c0", children: [{ id: "c1", children: [{ id: "c2", children: [{ id: "c3", children: [{ id: "c4" }] }] }] }] };
const out = {};
out.town = LLW.layout(town(), { leaves: "buildings" });
out.townAgain = JSON.stringify(LLW.layout(town(), { leaves: "buildings" })) === JSON.stringify(out.town);
out.wood = LLW.layout(wood());
out.woodAgain = JSON.stringify(LLW.layout(wood())) === JSON.stringify(out.wood);
out.renamed = LLW.layout(wood("other name"));
out.chain = LLW.layout(chain);
out.tiny = LLW.layout({ id: "one", children: [{ id: "two" }] });
out.heights = [0, 1, 9, 10, 11, 50, 200, 1000, 2999, 3000, 50000].map(n => [n, LLW.buildingHeight(n)]);
out.defaults = LLW.DEFAULTS;
const label = id => `<${id}> & "quoted"`;
out.svgTown = LLW.render(out.town, { label, title: "A town" });
out.svgTownAgain = LLW.render(LLW.layout(town(), { leaves: "buildings" }), { label, title: "A town" }) === out.svgTown;
out.svgWood = LLW.render(out.wood, { label });
out.svgPart = LLW.render(out.wood, { visible: new Set(["root", "heavy", "h1", "h1b", "mid"]), label });
out.svgList = LLW.render(out.wood, { visible: ["root", "heavy", "h1", "h1b", "mid"], label }) === out.svgPart;
out.svgPred = LLW.render(out.wood, { visible: id => ["root", "heavy", "h1", "h1b", "mid"].includes(id), label }) === out.svgPart;
out.svgHi = LLW.render(out.wood, { highlight: "h1b", fresh: "h1b", classOf: id => id === "h1b" ? "f" : "" });
out.svgTownPart = LLW.render(out.town, { visible: ["root", "a", "a2", "b"], highlight: "a2", ghost: ["a1"] });
out.svgPaper = LLW.render(out.tiny, { palette: { paper: "var(--sky)", wood: "#123456", highlight: "red;}<x" }, style: true });
out.svgBare = LLW.render(out.tiny);
out.svgAdd = LLW.render(out.wood, { visible: ["h1a"], fragment: true });
out.path = LLW.pathTo(out.wood, "h1b");
out.housePath = LLW.pathTo(out.town, "as1");
const tipOf = (L, id) => L.limbs[L.at[id]].p.slice(6);
out.hitTip = LLW.hit(out.wood, ...tipOf(out.wood, "h1b"));
out.hitHidden = LLW.hit(out.wood, ...tipOf(out.wood, "h1b"), { visible: ["root", "heavy", "h1"] });
out.hitFar = LLW.hit(out.wood, 1e6, 1e6, { radius: 10 });
const b2 = out.town.buildings[out.town.housesAt.b2];
out.hitHouse = LLW.hit(out.town, b2.x, b2.y - b2.h / 2);
const tall = floors => ({ lines: 200, floors });
const block = { id: "root", children: [{ id: "s", children: [{ id: "t0", file: tall([]) }, { id: "t3", file: tall([1, 4, 1]) }, { id: "t99", file: tall(Array(99).fill(2)) }] }, { id: "u", children: [file("old", 100, wave(9)), { id: "t1", file: tall([1]) }] }] };
out.block = LLW.layout(block, { leaves: "buildings" });
out.svgBlock = LLW.render(out.block, { lit: (id, i) => id === "t3" && i === 1 });
out.towerAgain = JSON.stringify(LLW.tower("t3", 5, 9, tall([1, 4, 1]))) === JSON.stringify(LLW.tower("t3", 5, 9, tall([1, 4, 1])));
out.hashes = ["a", "b", "a"].map(id => LLW.hash(id, "skew"));
console.log(JSON.stringify(out));
"""


def _run():
    return subprocess.run(["node", "-e", SCRIPT, str(MODULE)], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def out():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    return json.loads(_run())


def _limbs(layout):
    return {limb["id"]: limb for limb in layout["limbs"]}


def _kids(layout):
    kids = {}
    for limb in layout["limbs"]:
        kids.setdefault(limb["parent"], []).append(limb)
    return kids


def test_the_same_tree_gives_the_same_picture_byte_for_byte(out):
    assert out["townAgain"] and out["woodAgain"] and out["svgTownAgain"]
    assert _run() == _run()  # and in another process too
    source = MODULE.read_text()
    assert "Math.random" not in source and "Date" not in source and "document" not in source


def test_the_tunables_are_the_ones_named(out):
    d = out["defaults"]
    assert (d["levelRatio"], d["goldenAngle"], d["pipeExponent"], d["buildingGap"]) == (0.8, 137.5, 0.4, 0.25)
    assert (d["angleBase"], d["angleLean"], d["heightMin"], d["heightMax"], d["bands"]) == (31, 14, 54, 144, 32)
    assert d["minRefLeaves"] > 1


def test_a_hash_of_the_id_stands_in_for_chance(out):
    first, other, again = out["hashes"]
    assert first == again != other and 0 <= first < 1 and 0 <= other < 1


def test_buildings_in_a_row_keep_a_gap_and_never_overlap(out):
    town = out["town"]
    gap = out["defaults"]["buildingGap"] * town["unit"]
    rows = {}
    for house in town["buildings"]:
        rows.setdefault(house["parent"], []).append(house)
    assert {k: len(v) for k, v in rows.items()} == {"a": 3, "a-sub": 2, "b": 5, "c": 2}
    for houses in rows.values():
        assert len({h["y"] for h in houses}) == 1  # one level row
        houses.sort(key=lambda h: h["x"])
        for left, right in zip(houses, houses[1:]):
            assert (right["x"] - right["w"] / 2) - (left["x"] + left["w"] / 2) >= gap - 0.02


def test_rows_of_different_branches_do_not_overlap_either(out):
    town, rows = out["town"], {}
    for h in town["buildings"]:
        box = rows.setdefault(h["parent"], [h["x"] - h["w"] / 2, h["y"] - h["h"], h["x"] + h["w"] / 2, h["y"]])
        box[:] = [min(box[0], h["x"] - h["w"] / 2), min(box[1], h["y"] - h["h"]), max(box[2], h["x"] + h["w"] / 2), max(box[3], h["y"])]
    boxes = list(rows.values())
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def test_a_row_sits_at_the_tip_of_the_branch_that_holds_the_files(out):
    town, limbs = out["town"], _limbs(out["town"])
    for row in town["rows"]:
        tip = limbs[row["id"]]["p"][6:]
        assert row["y"] == tip[1] and row["x0"] <= tip[0] <= row["x1"]


def test_nothing_below_a_file_is_drawn_among_buildings(out):
    town = out["town"]
    assert "inside" not in town["at"] and "below" not in town["at"] and "below" in town["housesAt"]
    assert set(town["at"]) == {"root", "a", "a-sub", "b", "c", "c-bare", "bare"}
    assert {limb["id"] for limb in town["limbs"] if limb["bud"]} == {"c-bare", "bare"}  # a bare twig where no file hangs


def test_among_buds_every_node_is_a_limb_and_every_leaf_ends_in_a_bud(out):
    wood = out["wood"]
    assert wood["buildings"] == [] and wood["rows"] == [] and len(wood["limbs"]) == 17
    kids = _kids(wood)
    assert {limb["id"] for limb in wood["limbs"] if limb["bud"]} == {limb["id"] for limb in wood["limbs"] if limb["id"] not in kids}
    assert _limbs(wood)["root"]["weight"] == 11 and _limbs(wood)["heavy"]["weight"] == 6  # weight is the number of leaves


def test_a_parent_is_at_least_as_thick_as_any_limb_it_holds(out):
    for layout in (out["town"], out["wood"], out["chain"]):
        limbs = _limbs(layout)
        for limb in layout["limbs"]:
            if limb["parent"] is not None:
                assert limbs[limb["parent"]]["width"] >= limb["width"] > 0


def test_width_follows_the_load_by_the_pipe_exponent(out):
    wood, d = _limbs(out["wood"]), out["defaults"]
    ratio = wood["h1"]["width"] / wood["heavy"]["width"]
    assert ratio == pytest.approx((3 / 6) ** d["pipeExponent"], abs=0.02)
    # a small tree is measured against the reference load: the trunk is thinner than a full tree's
    tiny = _limbs(out["tiny"])["one"]
    assert tiny["width"] / out["tiny"]["trunk"] == pytest.approx(d["trunkRatio"] * (1 / d["minRefLeaves"]) ** d["pipeExponent"], rel=0.05)
    town = _limbs(out["town"])
    assert town["b"]["load"] > town["c"]["load"] and town["b"]["width"] > town["c"]["width"]  # load is what the buildings weigh


def test_the_heaviest_child_carries_straight_on(out):
    for layout in (out["wood"], out["town"]):
        limbs = _limbs(layout)
        for parent, kids in _kids(layout).items():
            if parent is None:
                continue
            assert [k["rank"] for k in kids] == list(range(len(kids)))
            assert all(a["weight"] >= b["weight"] for a, b in zip(kids, kids[1:]))
            first, up = kids[0], limbs[parent]["p"]
            assert first["p"][:2] == up[6:] and first["heading"] == limbs[parent]["heading"]
            # leaves along the parent's heading: the first stretch runs on from the parent's last
            ax, ay, bx, by = up[6] - up[4], up[7] - up[5], first["p"][2] - first["p"][0], first["p"][3] - first["p"][1]
            assert abs(ax * by - ay * bx) <= 0.02 * (abs(ax) + abs(ay)) * (abs(bx) + abs(by)) and ax * bx + ay * by > 0
            for side in kids[1:]:
                turn = abs(side["heading"] - limbs[parent]["heading"])
                assert 31 - 4.01 <= turn <= 31 + 14 + 4.01 or abs(side["heading"]) == out["defaults"]["maxHeading"]


def test_each_level_is_four_fifths_of_the_level_below(out):
    chain = out["chain"]["limbs"]
    assert [limb["id"] for limb in chain] == ["c0", "c1", "c2", "c3", "c4"]
    for lower, upper in zip(chain, chain[1:]):
        assert upper["length"] / lower["length"] == pytest.approx(0.8, abs=0.001)
        assert upper["base"] / lower["base"] == pytest.approx(0.8, abs=0.001)
    for layout in (out["wood"], out["town"]):
        for limb in layout["limbs"]:
            assert limb["base"] == pytest.approx(layout["trunk"] * 0.8 ** limb["depth"], abs=0.02)


def test_the_height_of_the_tree_grows_with_the_root_of_the_leaves(out):
    assert out["wood"]["trunk"] == pytest.approx(out["defaults"]["trunkLength"] * 11 ** 0.5, abs=0.01)
    assert out["chain"]["trunk"] == pytest.approx(out["defaults"]["trunkLength"], abs=0.01)


def test_a_limb_grows_with_the_share_of_the_parents_leaves(out):
    wood = _limbs(out["wood"])
    assert wood["heavy"]["length"] > wood["mid"]["length"] * 0.95 and wood["h1"]["length"] > wood["h3"]["length"]


def test_building_height_grows_with_the_log_of_the_lines(out):
    heights = [h for _, h in out["heights"]]
    assert all(54 <= h <= 144 for h in heights) and heights == sorted(heights)
    assert heights[0] == 54 and heights[-1] == 144 and len(set(heights[3:10])) == 7
    by_lines = dict(out["heights"])
    assert by_lines[1000] - by_lines[200] == pytest.approx((by_lines[200] - by_lines[50]) * 1.161, rel=0.01)  # log 5 over log 4
    for house in out["town"]["buildings"]:
        assert 54 <= house["h"] <= 144


def test_a_building_is_thirty_two_bands_of_the_files_own_outline(out):
    houses = {h["id"]: h for h in out["town"]["buildings"]}
    for house in houses.values():
        assert len(house["bands"]) == 32 and all(0 <= b <= 1 for b in house["bands"])
        assert len(house["outline"]) == 32 * 8  # a step per band, on either side
        xs, ys = house["outline"][0::2], house["outline"][1::2]
        assert min(ys) == pytest.approx(house["y"] - house["h"], abs=0.02) and max(ys) == house["y"]
        assert house["x"] - house["w"] / 2 - 0.01 <= min(xs) and max(xs) <= house["x"] + house["w"] / 2 + 0.01
        assert house["door"]["y"] + house["door"]["h"] == pytest.approx(house["y"], abs=0.02)
    wave = [20 + (i * 37) % 80 for i in range(32)]
    assert houses["a3"]["bands"] == [round(w / max(wave), 2) for w in wave]  # each band a share of the widest
    assert houses["a1"]["bands"][0] == houses["a1"]["bands"][5] != houses["a1"]["bands"][7]  # five slices spread over the bands
    assert houses["b3"]["bands"] == houses["below"]["bands"] and houses["b3"]["h"] == 54  # no outline: the plain small building


def test_another_id_changes_only_what_the_hash_decides(out):
    before, after = out["wood"], out["renamed"]
    assert len(before["limbs"]) == len(after["limbs"])
    below = {"h2", "h2a", "h2b"}
    for a, b in zip(before["limbs"], after["limbs"]):
        for key in ("depth", "rank", "weight", "load", "width", "base", "bud"):
            assert a[key] == b[key]
        if a["id"] in below:
            assert a["p"][:2] == b["p"][:2] if a["id"] == "h2" else True
        else:
            assert a == b  # everything not on or below the renamed limb is where it was
    assert _limbs(before)["h2"]["p"] != after["limbs"][before["at"]["h2"]]["p"]


def test_what_is_visible_never_moves_anything(out):
    def shapes(svg):
        return dict(re.findall(r'<path class="llw-limb[^"]*" data-id="([^"]+)" d="([^"]+)"', svg))

    def box(svg):
        return re.search(r'viewBox="([^"]+)"', svg).group(1)

    whole, part = shapes(out["svgWood"]), shapes(out["svgPart"])
    assert set(part) == {"root", "heavy", "h1", "h1b", "mid"} and len(whole) == 17
    assert all(whole[i] == d for i, d in part.items()) and box(out["svgWood"]) == box(out["svgPart"])
    assert out["svgList"] and out["svgPred"]  # a set, a list and a function say the same
    assert out["svgPart"].count("<circle") == 1  # only the bud of the one visible leaf
    town = out["svgTownPart"]
    assert box(town) == box(out["svgTown"])
    assert re.findall(r'<g class="llw-building[^"]*" data-id="([^"]+)"', town) == ["a1", "a2"]
    assert 'class="llw-building llw-ghost" data-id="a1"' in town and town.count("llw-door") == 1
    assert out["svgTown"].count('class="llw-building') == 12 and out["svgTown"].count("llw-plank") == 4
    assert town.count("llw-plank") == 1  # a deck only under what stands


def test_the_svg_names_each_piece_and_escapes_what_the_caller_writes(out):
    svg = out["svgWood"]
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" class="llw" viewBox="') and svg.endswith("</svg>")
    assert svg.count("<title>") == 17 and "<title>&#60;h1b&#62; &#38; &#34;quoted&#34;</title>" in svg and "<h1b>" not in svg
    assert 'role="img" aria-label="A town"' in out["svgTown"]
    assert '<path class="llw-wall"' in out["svgTown"] and "<title>&#60;a2&#62;" in out["svgTown"]


def test_colours_come_from_the_caller(out):
    bare = out["svgBare"]
    assert "#" not in bare and "style" not in bare and "llw-paper" not in bare  # classes only: the page's own rules colour the tree
    paper = out["svgPaper"]
    assert 'style="--llw-paper:var(--sky);--llw-wood:#123456;--llw-highlight:redx;"' in paper
    assert '<rect class="llw-paper"' in paper and "<style>.llw-limb{" in paper
    for old in ("#DFF2FB", "#0E3A5E", "#365658", "#5DAECF", "#CD5680", "#4C7C69"):
        assert old.lower() not in MODULE.read_text().lower()  # the blue palette was dropped
    assert not re.search(r"flower|foliage|blossom", MODULE.read_text(), re.I)


def test_a_fragment_is_only_the_pieces_asked_for_to_add_to_a_drawing_that_stands(out):
    add = out["svgAdd"]
    assert add.startswith('<g class="llw-wood"><path class="llw-limb" data-id="h1a" d="') and "<svg" not in add
    assert add.count("<path") == 1 and add.count("<circle") == 1
    assert re.search(r'data-id="h1a" d="([^"]+)"', add).group(1) in out["svgWood"]  # the same shape as in the whole drawing


def test_the_highlight_runs_from_a_piece_down_to_the_root(out):
    assert out["path"] == ["h1b", "h1", "heavy", "root"] and out["housePath"] == ["as1", "a-sub", "a", "root"]
    svg = out["svgHi"]
    assert set(re.findall(r'class="llw-limb[^"]* llw-hi[^"]*" data-id="([^"]+)"', svg)) == {"h1b", "h1", "heavy", "root"}
    assert re.search(r'<path class="llw-limb f llw-hi llw-new" data-id="h1b" d="[^"]+" style="transform-origin:[-\d.]+px [-\d.]+px">', svg)
    assert re.search(r'<circle class="llw-bud f llw-hi llw-new" data-id="h1b"', svg)
    assert svg.index('data-id="h1b"') > svg.index('data-id="tip"')  # the highlighted path is drawn over the rest
    assert 'class="llw-building llw-hi" data-id="a2"' in out["svgTownPart"]


def test_a_point_finds_the_nearest_piece_in_sight(out):
    assert out["hitTip"] == "h1b" and out["hitHidden"] == "h1" and out["hitFar"] is None and out["hitHouse"] == "b2"


def test_a_file_with_floors_is_a_tower_with_a_row_of_windows_for_each(out):
    towers = {b["id"]: b for b in out["block"]["buildings"]}
    assert out["towerAgain"] and "rows" not in towers["old"] and "bands" in towers["old"]  # without floors: the outline of the text
    assert towers["t0"]["rows"] == [] and [r[:2] for r in towers["t3"]["rows"]] == [[0, 1], [1, 2], [2, 3]]
    assert [r[4] for r in towers["t3"]["rows"]] == [1, 4, 1]  # a window for each room
    shared = towers["t99"]["rows"]  # more floors than fit share rows, and none is left out
    assert len(shared) < 99 and shared[0][0] == 0 and shared[-1][1] == 99 and all(a[1] == b[0] for a, b in zip(shared, shared[1:]))
    assert towers["t0"]["h"] < towers["t3"]["h"] < towers["t99"]["h"] <= out["defaults"]["towerMax"] + 20
    for t in (towers["t0"], towers["t3"], towers["t99"]):
        xs, ys = t["outline"][::2], t["outline"][1::2]
        assert max(ys) == t["y"] and min(ys) >= t["y"] - t["h"] - 0.02 and max(xs) - min(xs) <= t["w"] + 4.1


def test_only_the_floors_said_to_have_light_do(out):
    lit = re.findall(r'<path class="llw-win llw-lit" d="([^"]+)"', out["svgBlock"])
    assert len(lit) == 1 and lit[0].count("M") == 4
    assert out["svgBlock"].count('class="llw-win"') == 3  # what is dark of t3, t99 and t1
    assert "llw-lit" not in out["svgTown"]
