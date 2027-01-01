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
const file = (id, floors, rooms) => ({ id, file: { floors: Array.from({ length: floors || 0 }, (_, i) => Array.from({ length: rooms || 1 }, (_, j) => `${id}.${i}.${j}`)) } });
// a town: branches that carry files, one branch without any file, one file with nothing inside
const town = () => ({ id: "root", children: [
  { id: "a", children: [file("a1", 1), file("a2", 3, 4), file("a3", 24, 2), { id: "a-sub", children: [file("as1", 2), file("as2", 5)] }] },
  { id: "b", children: [file("b1", 1), file("b2", 99), file("b3", 0), file("b4", 9), file("b5", 4)] },
  { id: "c", children: [{ id: "c-bare", children: [] }, file("c1", 6), { id: "below", file: { small: true }, children: [{ id: "inside", children: [] }] }] },
  { id: "bare", children: [] } ] });
// a wood: every node a limb, the weights all different
const wood = name => ({ id: "root", children: [
  { id: "heavy", children: [{ id: "h1", children: [{ id: "h1a" }, { id: "h1b" }, { id: "h1c" }] }, { id: name || "h2", children: [{ id: "h2a" }, { id: "h2b" }] }, { id: "h3" }] },
  { id: "mid", children: [{ id: "m1" }, { id: "m2" }, { id: "m3", file: {} }] },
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
out.heights = [1, 2, 5, 12, 24, 40, 99].map(n => LLW.tower("x", 0, 0, file("x", n).file).body);
out.defaults = LLW.DEFAULTS;
const label = id => `<${id}> & "quoted"`;
out.svgTown = LLW.render(out.town, { label, title: "A town" });
out.svgTownAgain = LLW.render(LLW.layout(town(), { leaves: "buildings" }), { label, title: "A town" }) === out.svgTown;
out.svgWood = LLW.render(out.wood, { label });
out.svgPart = LLW.render(out.wood, { visible: new Set(["root", "heavy", "h1", "h1b", "mid"]), label });
out.svgList = LLW.render(out.wood, { visible: ["root", "heavy", "h1", "h1b", "mid"], label }) === out.svgPart;
out.svgPred = LLW.render(out.wood, { visible: id => ["root", "heavy", "h1", "h1b", "mid"].includes(id), label }) === out.svgPart;
out.svgHi = LLW.render(out.wood, { highlight: "h1b", fresh: "h1b", classOf: id => id === "h1b" ? "f" : "" });
out.svgTownPart = LLW.render(out.town, { visible: ["root", "a", "a2", "a2.1.0", "b"], highlight: "a2", classOf: id => id === "a2.1.0" ? "f" : "" });
out.svgPaper = LLW.render(out.tiny, { palette: { paper: "var(--sky)", wood: "#123456", highlight: "red;}<x" }, style: true });
out.svgBare = LLW.render(out.tiny);
out.svgAdd = LLW.render(out.wood, { visible: ["h1a"], fragment: true });
out.path = LLW.pathTo(out.wood, "h1b");
out.housePath = LLW.pathTo(out.town, "as1"); out.windowPath = LLW.pathTo(out.town, "a2.1.0");
const tipOf = (L, id) => L.limbs[L.at[id]].p.slice(6);
out.hitTip = LLW.hit(out.wood, ...tipOf(out.wood, "h1b"));
out.hitHidden = LLW.hit(out.wood, ...tipOf(out.wood, "h1b"), { visible: ["root", "heavy", "h1"] });
out.hitFar = LLW.hit(out.wood, 1e6, 1e6, { radius: 10 });
const b2 = out.town.buildings[out.town.housesAt.b2], a2 = out.town.buildings[out.town.housesAt.a2], w = a2.windows.find(w => w.id === "a2.1.2"), at = [w.x + w.w / 2, w.y + w.h / 2];
out.hitDoor = LLW.hit(out.town, b2.x, b2.y - 2);
out.hitWindow = LLW.hit(out.town, ...at); out.hitCoarse = LLW.hit(out.town, ...at, { fine: 1000 });
out.hitDark = LLW.hit(out.town, ...at, { visible: ["root", "a", "a2", "a2.1.0"] }); out.hitOnlyHouse = LLW.hit(out.town, ...at, { visible: ["root", "a", "a2"] });
// many files on many branches that start close to each other: the buildings only stand clear once the limbs have made room
out.crowd = LLW.layout({ id: "root", children: Array.from({ length: 12 }, (_, i) => ({ id: "k" + i, children: [...Array.from({ length: 5 }, (_, j) => file(`k${i}f${j}`, (i * j) % 30, 3)),
  { id: "m" + i, children: Array.from({ length: 4 }, (_, j) => file(`m${i}f${j}`, 0)) }] })) }, { leaves: "buildings" });
// the outlines of files: tiny, with one wide line among narrow ones, far too long and wide, and with more rooms on a floor than fit well
const shaped = (id, shape, floors, rooms) => { const f = file(id, floors, rooms); f.file.shape = shape; return f; };
out.shapes = LLW.layout({ id: "root", children: [shaped("one", [1, 3]), shaped("blank", [2, 0, 0], 1, 6), shaped("steps", [300, 90, 20, 60, 10], 6, 3), shaped("huge", [90000, 5, 9999, 40, 70], 60, 6), file("plain", 0), file("tall", 30, 2)] }, { leaves: "buildings" });
const st = out.shapes.buildings[out.shapes.housesAt.steps], foot = [st.x - st.w / 2, st.y - 1];
out.hitFoot = [LLW.hit(out.shapes, foot[0] + 5, foot[1]), LLW.hit(out.shapes, foot[0] + st.w - 1, foot[1], { radius: 0 }), LLW.hit(out.shapes, foot[0] + st.w - 1, st.steps[0].y + 1, { visible: ["steps"] })];
// limbs that carry many: one building on the trunk, which goes on; a wide fan on one limb; and folders in folders with files at each level
const deep = (d, side) => ({ id: "d" + d + side, children: [file(`d${d}${side}f`, d), file(`d${d}${side}g`, 2), ...(d ? [deep(d - 1, side + "l"), deep(d - 1, side + "r")] : [])] });
out.perches = LLW.layout({ id: "root", children: [file("lone", 4), { id: "fan", children: Array.from({ length: 30 }, (_, i) => file("fan" + i, i % 7)) }, deep(3, "")] }, { leaves: "buildings" });
out.stump = LLW.layout({ id: "root", children: [file("only", 2)] }, { leaves: "buildings" });
const some = (...ids) => LLW.render(out.town, { visible: ["root", "b", ...ids] }).match(/data-id="b" d="([^"]+)"/)[1];
out.reach = [some(), some("b1"), some("b1", "b5"), some("b5")].map(d => d.split("C").length);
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
    assert (d["angleBase"], d["angleLean"], d["towerMin"], d["towerMax"], d["floorsMax"]) == (31, 14, 40, 190, 24)
    assert d["minRefLeaves"] > 1


def test_a_hash_of_the_id_stands_in_for_chance(out):
    first, other, again = out["hashes"]
    assert first == again != other and 0 <= first < 1 and 0 <= other < 1


CITIES = ["town", "crowd", "shapes", "perches", "stump"]


def _edge_of_limb(limb, x):
    """The upper edges of the stretches of a limb at ``x``, from the points of their curves and the widths there."""
    for stand in limb["stands"]:
        points = [stand["p"][i:i + 2] for i in range(0, len(stand["p"]), 6)]
        for (a, b), (wa, wb) in zip(zip(points, points[1:]), zip(stand["w"], stand["w"][1:])):
            if min(a[0], b[0]) <= x <= max(a[0], b[0]) and a[0] != b[0]:
                t = (x - a[0]) / (b[0] - a[0])
                yield a[1] + t * (b[1] - a[1]) - (wa + t * (wb - wa)) / 2


@pytest.mark.parametrize("name", CITIES)
def test_every_building_stands_on_the_limb_of_its_branch(out, name):
    """On the limb itself, at either foot: not above it, and sunk by little enough that the door is in full view."""
    limbs = _limbs(out[name])
    for house in out[name]["buildings"]:
        for foot in (house["x"] - house["w"] / 2 + 0.1, house["x"] + house["w"] / 2 - 0.1):
            sunk = [house["y"] - edge for edge in _edge_of_limb(limbs[house["parent"]], foot)]
            assert any(0 <= by <= 4 for by in sunk)
    for limb in limbs.values():  # each building of a limb has a place on it, and nothing else does
        assert sorted(i for stand in limb["stands"] for i in stand["houses"]) == sorted(h["id"] for h in out[name]["buildings"] if h["parent"] == limb["id"])
        for stand in limb["stands"]:
            assert len(stand["w"]) == stand["lead"] + 2 * len(stand["houses"]) + 2 and len(stand["p"]) == 6 * len(stand["w"]) - 4


@pytest.mark.parametrize("name", CITIES)
def test_no_building_covers_another(out, name):
    """So each can be seen and pressed: neighbours on a limb keep a gap, and limbs that would overlap make room, whatever the tree."""
    city, gap = out[name], out["defaults"]["buildingGap"] * out[name]["unit"]
    assert city["rounds"] < out["defaults"]["apartMost"] and (name != "crowd" or city["rounds"] > 1)
    boxes = [(h["x"] - h["w"] / 2, h["y"] - h["h"], h["x"] + h["w"] / 2, h["y"]) for h in city["buildings"]]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
    for stand in (stand for limb in city["limbs"] for stand in limb["stands"]):
        houses = sorted((city["buildings"][city["housesAt"][i]] for i in stand["houses"]), key=lambda h: h["x"])
        assert all((right["x"] - right["w"] / 2) - (left["x"] + left["w"] / 2) >= gap - 0.02 for left, right in zip(houses, houses[1:]))


def test_a_limb_carries_many_buildings_and_the_trunk_carries_one_on_a_bough(out):
    limbs = _limbs(out["perches"])
    fan, = limbs["fan"]["stands"]
    assert len(fan["houses"]) == 30 and not fan["lead"] and fan["p"][:2] == limbs["fan"]["p"][6:]  # the limb goes on as the stretch they stand on
    bough, = limbs["root"]["stands"]
    assert bough["houses"] == ["lone"] and bough["lead"]
    trunk = limbs["root"]["p"]
    assert min(trunk[1], trunk[7]) < bough["p"][1] < max(trunk[1], trunk[7])  # out of the side of the trunk, which goes on
    only, = _limbs(out["stump"])["root"]["stands"]
    assert only["houses"] == ["only"] and not only["lead"]


def test_a_limb_reaches_as_far_as_what_stands_on_it(out):
    bare, first, last, alone = out["reach"]
    assert bare < first < last == alone  # so a bare limb does not tell how much is still to come


def test_there_are_no_roads_and_no_platforms(out):
    page = MODULE.with_name("tree_builder.html").read_text()
    for text in (MODULE.read_text(), page, out["svgTown"]):
        assert not re.search(r"llw-(road|plank)|--road", text)
    assert "dash" not in MODULE.read_text() and "rows" not in out["town"]


def test_nothing_below_a_file_is_drawn_among_buildings(out):
    town = out["town"]
    assert "inside" not in town["at"] and "below" not in town["at"] and "below" in town["housesAt"]
    assert set(town["at"]) == {"root", "a", "a-sub", "b", "c", "c-bare", "bare"}
    assert {limb["id"] for limb in town["limbs"] if limb["bud"]} == {"c-bare", "bare"}  # a bare twig where no file hangs


def test_among_buds_every_node_is_a_limb_and_every_leaf_ends_in_a_bud(out):
    wood = out["wood"]
    assert wood["buildings"] == [] and not any(limb["stands"] for limb in wood["limbs"]) and len(wood["limbs"]) == 17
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
            if limbs[parent].get("early"):  # the way on is back past the buildings, so the first leaves the limb before those
                continue
            for stand in limbs[parent]["stands"]:
                up = up if stand["lead"] else stand["p"][-8:]  # from where the buildings on the limb end
            assert first["p"][:2] == up[6:] and first["heading"] == limbs[parent]["heading"]
            # leaves along the parent's heading: the first stretch runs on from the parent's last
            ax, ay, bx, by = up[6] - up[4], up[7] - up[5], first["p"][2] - first["p"][0], first["p"][3] - first["p"][1]
            # unless the first had to make room, and aims at where the buildings on it stand
            assert first["moved"] or abs(ax * by - ay * bx) <= 0.02 * (abs(ax) + abs(ay)) * (abs(bx) + abs(by)) and ax * bx + ay * by > 0
            for side in kids[1:]:
                turn = abs(side["heading"] - limbs[parent]["heading"])
                assert 31 - 4.01 <= turn <= 31 + 14 + 4.01 or abs(side["heading"]) == out["defaults"]["maxHeading"]


def test_only_limbs_that_carry_buildings_make_room(out):
    assert not any(limb["moved"] for limb in out["wood"]["limbs"])
    for name in ("town", "crowd"):
        assert all(limb["stands"] for limb in out[name]["limbs"] if limb["moved"])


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


def test_a_building_grows_with_the_log_of_the_floors_and_then_by_the_floor(out):
    heights, d = out["heights"], out["defaults"]
    assert heights[0] == d["towerMin"] and heights == sorted(set(heights)) and heights[3] < d["towerMax"] < heights[4] == d["lobby"] + 24 * d["rowMin"]
    assert heights[6] == d["lobby"] + 99 * d["rowMin"]  # none of the floors is left out or shares a row


def test_a_building_has_a_window_for_each_id_inside(out):
    houses = {h["id"]: h for h in out["town"]["buildings"]}
    assert [w["id"] for w in houses["a2"]["windows"]] == [f"a2.{i}.{j}" for i in range(3) for j in range(4)]
    assert houses["b3"]["windows"] == [] and houses["below"]["w"] < houses["b3"]["w"]
    assert out["town"]["windowsAt"]["a2.1.0"] == out["town"]["housesAt"]["a2"]
    for house in houses.values():
        left, right, top = house["x"] - house["w"] / 2, house["x"] + house["w"] / 2, house["y"] - house["body"]
        xs, ys = house["outline"][::2], house["outline"][1::2]
        assert max(ys) == house["y"] and min(ys) == pytest.approx(house["y"] - house["h"], abs=0.02) and max(xs) - min(xs) <= house["w"] + 4.1
        assert all(left < w["x"] and w["x"] + w["w"] < right and top <= w["y"] and w["y"] + w["h"] < house["door"]["y"] for w in house["windows"])


def _edge(house, y):
    """How far right of its left wall the outline of a building reaches just at ``y``, by the walls of the outline."""
    points = list(zip(house["outline"][::2], house["outline"][1::2]))
    return max(a[0] for a, b in zip(points, points[1:]) if a[0] == b[0] and min(a[1], b[1]) <= y <= max(a[1], b[1])) - (house["x"] - house["w"] / 2)


def test_a_building_has_the_outline_of_its_file(out):
    """The left wall is straight and the right side follows the lines, so a building is not symmetric. Windows stay inside."""
    houses, d = {h["id"]: h for h in out["shapes"]["buildings"]}, out["defaults"]
    steps = [s["w"] for s in houses["steps"]["steps"]]
    assert len(steps) == 4 and steps[0] > steps[2] > steps[1] > steps[3] >= d["slim"]
    assert houses["huge"]["steps"][1]["w"] == d["buildingWidth"] and houses["huge"]["body"] <= d["lobby"] + 60 * d["rowMin"]
    assert houses["one"]["body"] < houses["steps"]["body"] < houses["huge"]["body"]
    for house in houses.values():
        left, xs, ys = house["x"] - house["w"] / 2, house["outline"][::2], house["outline"][1::2]
        assert min(xs) == pytest.approx(left, abs=0.02) and max(xs) == pytest.approx(left + house["w"], abs=0.02)
        middle = {(round(2 * house["x"] - x, 1), round(y, 1)) for x, y in zip(xs, ys)}
        assert middle != {(round(x, 1), round(y, 1)) for x, y in zip(xs, ys)}  # its mirror image is another shape
        for w in house["windows"]:
            assert left < w["x"] and w["w"] > 1 and all(w["x"] + w["w"] < left + _edge(house, y) for y in (w["y"], w["y"] + w["h"]))
    assert out["hitFoot"] == ["steps", None, "steps"]  # beside a narrow foot nothing of the building is pressed


def test_every_door_is_at_the_bottom_left_and_a_person_fits_through(out):
    d = out["defaults"]
    assert d["doorHeight"] > d["person"] and d["lobby"] > d["doorHeight"]
    for name in ("town", "crowd", "shapes"):
        for house in out[name]["buildings"]:
            door, left = house["door"], house["x"] - house["w"] / 2
            assert (door["w"], door["h"]) == (d["doorWidth"], d["doorHeight"])
            assert door["x"] - left == pytest.approx(d["doorInset"], abs=0.02) and door["y"] + door["h"] == pytest.approx(house["y"], abs=0.02)
            assert house["body"] > door["h"] and door["x"] + door["w"] < left + min(s["w"] for s in house["steps"])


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
    assert re.findall(r'<g class="llw-building[^"]*" data-id="([^"]+)"', town) == ["a2"] and town.count("llw-door") == 1
    assert out["svgTown"].count('class="llw-building') == 12
    assert re.findall(r'<path class="(llw-win [^"]*)" data-id="([^"]+)"', town) == [("llw-win llw-lit f", "a2.1.0")]
    dark, = re.findall(r'<path class="llw-win" d="([^"]+)"', town)
    assert dark.count("M") == 11 and "a2.0.0" not in town  # what is not there yet is dark and has no name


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
    assert out["windowPath"] == ["a2.1.0", "a2", "a", "root"]
    svg = out["svgHi"]
    assert set(re.findall(r'class="llw-limb[^"]* llw-hi[^"]*" data-id="([^"]+)"', svg)) == {"h1b", "h1", "heavy", "root"}
    assert re.search(r'<path class="llw-limb f llw-hi llw-new" data-id="h1b" d="[^"]+" style="transform-origin:[-\d.]+px [-\d.]+px">', svg)
    assert re.search(r'<circle class="llw-bud f llw-hi llw-new" data-id="h1b"', svg)
    assert svg.index('data-id="h1b"') > svg.index('data-id="tip"')  # the highlighted path is drawn over the rest
    assert 'class="llw-building llw-hi" data-id="a2"' in out["svgTownPart"]


def test_a_point_finds_the_nearest_piece_in_sight(out):
    assert out["hitTip"] == "h1b" and out["hitHidden"] == "h1" and out["hitFar"] is None and out["hitDoor"] == "b2"
    assert out["hitWindow"] == "a2.1.2" and out["hitCoarse"] == "a2"  # low floors are too small to tell apart
    assert out["hitDark"] == "a2.1.0" and out["hitOnlyHouse"] == "a2"
