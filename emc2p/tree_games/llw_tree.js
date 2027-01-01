/* LLW tree: a deterministic maple-like drawing of a hierarchy. The same input always gives the same
   picture: nothing here is random, a hash of each node's id stands in for a random number.

   LLW.layout(tree, opts) -> layout     pure: nothing of the page, the clock or chance is read
   LLW.render(layout, opts) -> string   an SVG element as text
   LLW.hit(layout, x, y, opts) -> id    the drawn piece nearest a point, for taps on thin twigs
   LLW.pathTo(layout, id) -> [id, ...]  a node and every limb between that node and the root

   tree: {id, children: [...], file: {floors: [[id, ...], ...], small}}; a node with several parents is
   passed in already resolved to one place. Two ways to end a branch, chosen with opts.leaves:
     "buds"       every node is a limb, and a node without children ends in a bud;
     "buildings"  a node with ``file`` is a building in a row at the tip of the parent limb, and
                  nothing below such a node is drawn; a node without any building below is a bare twig.
                  ``shape`` is the outline of the file: the number of lines, then the width of each step of
                  the building in characters, from the top down. The left wall is straight, with the door at
                  the bottom; the steps make the right side. Without ``shape`` the building is a plain one.
                  ``floors`` lists from the top what is inside: each floor is a row of windows, and each
                  window stands for one id. A building without floors is a low house; a ``small`` one is narrow.
   Colours are the caller's: render() writes classes only (LLW.CSS holds the rules, each colour a
   custom property with a neutral fallback), so a page draws the tree in the page's own palette. */
(function (root) {
"use strict";

var DEFAULTS = {
  leaves: "buds",
  levelRatio: 0.80,      // each level is this many times as long as the level below
  goldenAngle: 137.5,    // degrees the lean advances per rank among siblings, heaviest first
  angleBase: 31,         // degrees a side limb turns away from the parent limb ...
  angleLean: 14,         // ... plus up to this many, by where the golden angle puts the limb
  angleJitter: 4,        // degrees either way, by hash
  pipeExponent: 0.40,    // width = trunk width * (load / total load) ^ this
  minRefLeaves: 24,      // a tree with fewer leaves is measured against this many: no oversized trunk
  trunkLength: 100,      // the trunk of a one-leaf tree; the trunk of any tree is this * sqrt(leaves)
  trunkLengthBuildings: 20,   // the same for "buildings", where the unit is set by the size of a building
  trunkRatio: 0.11,      // width of the trunk of a tree at or over the reference load, per unit of trunk length
  shareFloor: 0.55,      // a limb with a vanishing share of the parent's leaves is this much of a level long
  lengthJitter: 0.10,    // side limbs only, by hash
  skew: 7,               // degrees a limb's far end swings off course, by hash
  droop: 16,             // degrees the tip of a level-one limb sags when the limb is level; less further up
  maxHeading: 88,        // degrees from straight up no limb aims past
  buildingGap: 0.25,     // between neighbours in a row, in building widths
  buildingWidth: 40,
  towerMin: 40, towerMax: 190, linesMax: 1500, shapeMax: 100,   // the body of a building grows with the root of the lines, up to linesMax; a step of shapeMax characters is buildingWidth wide
  floorsMax: 24, towerNarrow: 0.62, towerSmall: 0.5,    // without a shape: the body grows with log(floors); width of a building with few windows, and of a ``small`` one, as a share of buildingWidth
  windowsMax: 100,       // a building with this many windows is as wide as any
  person: 9, doorWidth: 6.5, doorHeight: 12, doorInset: 3,   // the height of a person, which every door is above; all doors are the same, as far from the left wall
  lobby: 16, slim: 15, rowMin: 7.5,   // the storey with the door, and the least width of a step, which the door fits in; the least height of a floor; beyond that each floor adds as much
  twigLoad: 10, houseLoad: 100,   // "buildings": what a twig without a building weighs, where a building weighs as much as its height; the load of a usual building
  twigWeight: 0.2,       // "buildings": what such a twig counts for among leaves, so bare twigs stay short
  apartSideways: 3, sidewaysFor: 10,   // in the first rounds a row goes sideways although that is up to so many times as far as up: a wider crown, not a taller one
  apartMost: 2000        // "buildings": rows that would overlap are moved apart by as much as they do, in at most this many rounds
};

function hash(id, salt) {   // FNV-1a over salt and id, then mixed, as a number in [0, 1)
  var s = salt + "\u0000" + id, h = 0x811c9dc5, i;
  for (i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
  h ^= h >>> 16; h = Math.imul(h, 0x85ebca6b); h ^= h >>> 13; h = Math.imul(h, 0xc2b2ae35); h ^= h >>> 16;
  return (h >>> 0) / 4294967296;
}
var RAD = Math.PI / 180;
function r2(v) { return Math.round(v * 100) / 100; }
function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }

// A building standing with the middle of the base at x, y: a straight left wall with the door at the bottom, a right side in steps that follow
// the lines of the file, a row of windows for each floor and a roof chosen by hash, higher on the left. Nothing reaches beyond the widest step.
function tower(id, x, y, file, o) {
  o = o || DEFAULTS;
  var floors = file.floors || [], n = floors.length, all = 0, shape = file.shape, i, j, body, wide;
  for (i = 0; i < n; i++) all += floors[i].length;
  if (shape) { body = o.towerMax * Math.sqrt(Math.min(1, shape[0] / o.linesMax));
    wide = shape.slice(1).map(function (c) { return o.slim + (o.buildingWidth - o.slim) * clamp(c / o.shapeMax, 0, 1); }); }
  else { body = !n ? o.towerMin * (0.55 + 0.25 * hash(id, "low")) : o.towerMin + (o.towerMax - o.towerMin) * clamp(Math.log(n) / Math.log(o.floorsMax), 0, 1);
    var full = o.buildingWidth * (file.small ? o.towerSmall : o.towerNarrow + (1 - o.towerNarrow) * clamp(Math.log(1 + all) / Math.log(1 + o.windowsMax), 0, 1));
    wide = [Math.max(o.slim, full * 0.7), full, full]; }
  body = Math.max(body, o.lobby * 1.25, o.lobby + n * o.rowMin);
  var w = Math.max.apply(null, wide), left = x - w / 2, t = y - body, high = (body - o.lobby) / (n || 1), m = wide.length, steps = [];
  for (i = 0; i < m; i++) { var at = body * i / m;   // with floors enough a step starts where a floor does
    steps.push({ y: t + (n >= m ? Math.min(n, Math.round(at / high)) * high : at), w: wide[i] }); }
  var widthAt = function (a, b) { var least = w; for (var s = 0; s < m; s++) if (steps[s].y < b && (s === m - 1 ? y : steps[s + 1].y) > a) least = Math.min(least, steps[s].w); return least; };
  var r = wide[0], roof = [[[0, -9]],                                   // a slope
    [[r, -3], [r * 0.45, -3], [r * 0.45, -10], [0, -10]],               // a parapet and a house for the stairs
    [[r * 0.3, -12], [0, -7]],                                          // a ridge off the middle
    [[r * 0.35, 0], [r * 0.35, -5], [4.6, -5], [4, -17], [3, -17], [2.4, -5], [0, -5]]][Math.floor(hash(id, "roof") * 4)];   // a mast
  var pts = [], top = 0, windows = [];
  for (i = m - 1; i >= 0; i--) pts.push(left + wide[i], i === m - 1 ? y : steps[i + 1].y, left + wide[i], steps[i].y);
  for (i = 0; i < roof.length; i++) { pts.push(left + roof[i][0], t + roof[i][1]); top = Math.min(top, roof[i][1]); }
  pts.push(left, y);
  for (i = 0; i < n; i++) { var k = floors[i].length, wh = Math.min(high * 0.56, 9), wy = t + i * high + (high - wh) / 2, room = widthAt(wy, wy + wh);
    var side = Math.min(4, room * 0.12), gap = Math.min(2, room * 0.25 / k), ww = (room - 2 * side - (k - 1) * gap) / k;
    for (j = 0; j < k; j++) windows.push({ id: String(floors[i][j]), x: r2(left + side + j * (ww + gap)), y: r2(wy), w: r2(ww), h: r2(wh), top: r2(t + i * high), high: r2(high) }); }
  return { id: id, x: r2(x), y: r2(y), w: r2(w), h: r2(body - top), body: r2(body), steps: steps.map(function (s) { return { y: r2(s.y), w: r2(s.w) }; }), windows: windows, outline: pts.map(r2),
    door: { x: r2(left + o.doorInset), y: r2(y - o.doorHeight), w: o.doorWidth, h: o.doorHeight } };
}
// How far to the right of its left wall a building reaches at the height y.
function reach(h, y) { var i = h.steps.length - 1; while (i && h.steps[i].y > y) i--; return h.steps[i].w; }

function layout(tree, opts) {
  var o = {}, k;
  for (k in DEFAULTS) o[k] = DEFAULTS[k];
  for (k in opts || {}) if (opts[k] !== undefined) o[k] = opts[k];
  var houses = o.leaves === "buildings", bw = o.buildingWidth, gap = o.buildingGap * bw;

  function make(t, parent, depth) {
    var n = { id: String(t.id), parent: parent, depth: depth, kids: [], files: [], w: 0, load: 0 }, ch = t.children || [], i, c;
    for (i = 0; i < ch.length; i++) {
      c = ch[i];
      if (houses && c.file) { var b = tower(String(c.id), 0, 0, c.file, o); n.files.push({ id: b.id, w: b.w, file: c.file }); n.w++; n.load += b.h; }
      else { var kid = make(c, n, depth + 1); n.kids.push(kid); n.w += kid.w; n.load += kid.load; }
    }
    if (!n.w) { n.w = houses ? o.twigWeight : 1; n.leaf = true; n.load = houses ? o.twigLoad : 1; }
    // heaviest first; equals stay in the order given, so no id decides a rank
    var order = n.kids.map(function (x, j) { return [x, j]; }).sort(function (a, b) { return b[0].w - a[0].w || a[1] - b[1]; });
    n.kids = order.map(function (x) { return x[0]; });
    return n;
  }
  var top = make(tree, null, 0);
  var total = Math.max(top.load, o.minRefLoad != null ? o.minRefLoad : o.minRefLeaves * (houses ? o.houseLoad : 1));
  var dir = function (a) { return [Math.sin(a), -Math.cos(a)]; };   // 0 is straight up, positive leans right; y grows downward
  var limbs, rows, L0, trunkW, tips = {};

  function place(n, x0, y0, start, target, len, rank) {
    var skew = (hash(n.id, "skew") - 0.5) * 2 * o.skew * RAD, c = target + skew;
    var a = dir(start), b = dir(c), vx = 0.28 * a[0] + 0.72 * b[0], vy = 0.28 * a[1] + 0.72 * b[1], vl = Math.sqrt(vx * vx + vy * vy) || 1;
    var x3 = x0 + len * vx / vl, y3 = y0 + len * vy / vl, to = tips[n.id];
    var bend = 0.36;
    if (to) { x3 = to[0]; y3 = to[1]; len = Math.sqrt((x3 - x0) * (x3 - x0) + (y3 - y0) * (y3 - y0));   // the row at this tip had to make room: the limb aims at where that is now, and comes up to it from below
      var aim = Math.atan2(x3 - x0, y0 - y3); a = dir((start + 2 * aim) / 3); c = 0.6 * clamp(aim, -Math.PI / 2, Math.PI / 2); bend = 0.3; }
    var end = c + o.droop * RAD * Math.sin(c) * Math.pow(o.levelRatio, Math.max(0, n.depth - 1)) * (n.depth ? 1 : 0), e = dir(end);
    var p = [x0, y0, x0 + a[0] * len * bend, y0 + a[1] * len * bend, x3 - e[0] * len * 0.3, y3 - e[1] * len * 0.3, x3, y3];
    var width = trunkW * Math.pow(n.load / total, o.pipeExponent);
    var limb = { id: n.id, parent: n.parent ? n.parent.id : null, depth: n.depth, rank: rank, p: p, width: width, w0: n.depth ? width : width * 1.3,
      w1: n.kids.length ? 0 : width * 0.5, length: len, base: L0 * Math.pow(o.levelRatio, n.depth), heading: target, moved: !!to, weight: n.w, load: n.load,
      bud: n.leaf ? Math.max(width * 0.8, trunkW * 0.016) : 0 };
    limbs.push(limb);
    var sides = n.kids.length - 1, span = Math.min(0.75, 0.25 + 0.1 * sides), i, kid, klen, base = L0 * Math.pow(o.levelRatio, n.depth + 1);
    for (i = 0; i < n.kids.length; i++) {
      kid = n.kids[i]; klen = base * (o.shareFloor + (1 - o.shareFloor) * kid.w / n.w);
      if (!i) { limb.w1 = place(kid, x3, y3, end, target, klen, 0).w0; continue; }   // the heaviest carries straight on from the tip
      var phase = i * o.goldenAngle * RAD, side = Math.cos(phase) >= 0 ? 1 : -1;
      var turn = (o.angleBase + o.angleLean * Math.abs(Math.sin(phase)) + (hash(kid.id, "angle") - 0.5) * 2 * o.angleJitter) * RAD;
      if (Math.abs(target + side * turn) > o.maxHeading * RAD) side = -side;   // a limb that would aim below level grows on the upper side
      var t = 1 - span * (sides - i + 0.5) / sides, u = 1 - t;   // the heavier a side limb, the lower on the parent
      var px = u * u * u * p[0] + 3 * u * u * t * p[2] + 3 * u * t * t * p[4] + t * t * t * p[6], py = u * u * u * p[1] + 3 * u * u * t * p[3] + 3 * u * t * t * p[5] + t * t * t * p[7];
      var dx = 3 * u * u * (p[2] - p[0]) + 6 * u * t * (p[4] - p[2]) + 3 * t * t * (p[6] - p[4]), dy = 3 * u * u * (p[3] - p[1]) + 6 * u * t * (p[5] - p[3]) + 3 * t * t * (p[7] - p[5]);
      klen *= 1 + (hash(kid.id, "length") - 0.5) * 2 * o.lengthJitter;
      place(kid, px, py, Math.atan2(dx, -dy), clamp(target + side * turn, -o.maxHeading * RAD, o.maxHeading * RAD), klen, i);
    }
    if (n.files.length) {   // the row at the tip, level, as long as the buildings and the gaps between need; the limb that carries on passes through a gap in the middle
      var m = n.files.length, hole = n.kids.length ? limb.w1 + 2 * gap : 0, half = hole ? Math.ceil(m / 2) : m;
      var length = n.files.reduce(function (sum, f) { return sum + f.w; }, 0) + (m - 1) * gap + (hole ? hole - gap : 0), x = x3 - length / 2, row = { id: n.id, depth: n.depth, y: y3, x0: x, x1: x + length, thick: Math.max(2, Math.min(7, width * 0.6)), items: [] };
      for (i = 0; i < m; i++) { if (hole && i === half) x += hole - gap;
        var tw = tower(n.files[i].id, x + n.files[i].w / 2, y3, n.files[i].file, o); tw.parent = n.id; row.items.push(tw); x += n.files[i].w + gap; }
      rows.push(row);
    }
    return limb;
  }
  // Where the tips have to be for no row to overlap another: each pair that does is moved apart, sideways by half each while that is not far
  // more than the way up, or else the upper one up;
  // rows that still meet after a while go the shorter way, which settles them. The rows are few and the way short, so the tree keeps its shape and the buildings their size.
  function apart() {
    var boxes = rows.map(function (r) { return { id: r.id, x: r.x0, w: r.x1 - r.x0, y: r.y, h: Math.max.apply(null, r.items.map(function (b) { return b.h; })), t: r.thick, dx: 0, dy: 0 }; });
    for (var n = 0, any = true; any && n < o.apartMost; n++) { any = false;
      for (var i = 0; i < boxes.length; i++) for (var j = i + 1; j < boxes.length; j++) { var a = boxes[i], b = boxes[j];
        var left = a.x + a.dx + a.w / 2 <= b.x + b.dx + b.w / 2 ? a : b, right = left === a ? b : a, up = a.y + a.dy <= b.y + b.dy ? a : b, low = up === a ? b : a;
        var ox = left.x + left.dx + left.w + gap - right.x - right.dx, oy = up.y + up.dy + up.t + gap - (low.y + low.dy - low.h);
        if (ox <= 0.01 || oy <= 0.01) continue;
        any = true; if (ox < oy * (n < o.sidewaysFor ? o.apartSideways : 1)) { left.dx -= ox / 2; right.dx += ox / 2; } else up.dy -= oy; } }
    boxes.forEach(function (b, i) { if (b.dx || b.dy) tips[b.id] = [limbs[at0[b.id]].p[6] + b.dx, b.y + b.dy]; });
    return n;
  }
  var at0 = {}, draw = function () { limbs = []; rows = []; L0 = (houses ? o.trunkLengthBuildings : o.trunkLength) * Math.sqrt(top.w); trunkW = o.trunkRatio * L0; place(top, 0, 0, 0, 0, L0, 0); }, tries = 0;
  draw();
  if (houses && rows.length > 1) { limbs.forEach(function (l, i) { at0[l.id] = i; }); tries = apart(); draw(); }

  var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, at = {}, buildings = [], housesAt = {}, windowsAt = {}, i, j;
  var grow = function (x, y, r) { if (x - r < x0) x0 = x - r; if (x + r > x1) x1 = x + r; if (y - r < y0) y0 = y - r; if (y + r > y1) y1 = y + r; };
  for (i = 0; i < limbs.length; i++) { var l = limbs[i], q = l.p; at[l.id] = i;
    for (j = 0; j < 8; j += 2) grow(q[j], q[j + 1], l.w0 / 2 + l.bud);
    for (j = 0; j < 8; j++) q[j] = r2(q[j]);
    l.width = r2(l.width); l.w0 = r2(l.w0); l.w1 = r2(l.w1); l.length = r2(l.length); l.base = r2(l.base); l.bud = r2(l.bud); l.heading = r2(l.heading / RAD); l.load = r2(l.load); }
  var outRows = [];
  for (i = 0; i < rows.length; i++) { var row = rows[i];
    outRows.push({ id: row.id, y: r2(row.y), x0: r2(row.x0), x1: r2(row.x1), thick: r2(row.thick) });
    for (j = 0; j < row.items.length; j++) { var it = row.items[j];
      grow(it.x - it.w / 2, it.y - it.h, 0); grow(it.x + it.w / 2, it.y + row.thick, 0);
      buildings.push(it); } }
  buildings.sort(function (a, b) { return a.y - b.y || (a.id < b.id ? -1 : 1); });   // drawn from the back to the front
  for (i = 0; i < buildings.length; i++) { housesAt[buildings[i].id] = i; for (k = 0; k < buildings[i].windows.length; k++) windowsAt[buildings[i].windows[k].id] = i; }
  var pad = Math.max(x1 - x0, y1 - y0) * 0.03 + 2;
  return { leaves: o.leaves, limbs: limbs, rows: outRows, buildings: buildings, at: at, housesAt: housesAt, windowsAt: windowsAt, unit: bw, gap: r2(gap), trunk: r2(L0), rounds: tries,
    box: { x: r2(x0 - pad), y: r2(y0 - pad), w: r2(x1 - x0 + 2 * pad), h: r2(y1 - y0 + pad * 1.4) } };
}

function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
function pathTo(L, id) {
  var out = [], i = L.at[id], b = L.windowsAt[id];
  if (b !== undefined) { out.push(id); id = L.buildings[b].id; i = undefined; }
  if (i === undefined && L.housesAt[id] !== undefined) { out.push(id); i = L.at[L.buildings[L.housesAt[id]].parent]; }
  while (i !== undefined) { out.push(L.limbs[i].id); i = L.limbs[i].parent === null ? undefined : L.at[L.limbs[i].parent]; }
  return out;
}
function tester(v) {
  if (v == null) return function () { return true; };
  if (typeof v === "function") return v;
  if (typeof v.has === "function") return function (id) { return v.has(id); };
  var set = {}; for (var i = 0; i < v.length; i++) set[v[i]] = 1;
  return function (id) { return set[id] === 1; };
}
// The shapes never change once laid out, so each is worked out once and kept with the layout, out of sight of JSON.
function shapes(L) {
  if (L._d) return L._d;
  var dp = L.box.w > 1500 ? 1 : 10, f = function (v) { return String(Math.round(v * dp) / dp); }, limbs = [], houses = [], i;
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i], p = l.p;
    var ax = p[2] - p[0], ay = p[3] - p[1], al = Math.sqrt(ax * ax + ay * ay) || 1, bx = p[6] - p[4], by = p[7] - p[5], bl = Math.sqrt(bx * bx + by * by) || 1;
    var nx = -ay / al, ny = ax / al, mx = -by / bl, my = bx / bl, a = l.w0 / 2, d = l.w1 / 2, b = a + (d - a) / 3, c = a + (d - a) * 2 / 3;
    limbs.push("M" + f(p[0] + nx * a) + " " + f(p[1] + ny * a) + "C" + f(p[2] + nx * b) + " " + f(p[3] + ny * b) + " " + f(p[4] + mx * c) + " " + f(p[5] + my * c) + " " + f(p[6] + mx * d) + " " + f(p[7] + my * d) +
      "L" + f(p[6] - mx * d) + " " + f(p[7] - my * d) + "C" + f(p[4] - mx * c) + " " + f(p[5] - my * c) + " " + f(p[2] - nx * b) + " " + f(p[3] - ny * b) + " " + f(p[0] - nx * a) + " " + f(p[1] - ny * a) + "Z"); }
  for (i = 0; i < L.buildings.length; i++) { var o = L.buildings[i].outline, s = "M" + f(o[0]) + " " + f(o[1]);
    for (var j = 2; j < o.length; j += 2) s += "L" + f(o[j]) + " " + f(o[j + 1]);
    houses.push(s + "Z"); }
  Object.defineProperty(L, "_d", { value: { limbs: limbs, houses: houses, f: f }, enumerable: false });
  return L._d;
}

/* opts: visible   which ids to draw (a Set, an array, a function or nothing for all); positions never depend on this
         highlight an id: that node and every limb down to the root get the class llw-hi and are drawn last
         label     function (id) -> text for the <title> of a limb or building
         classOf   function (id) -> extra class names for that node's limb, bud or building
         fresh     an id drawn with the class llw-new, about the point where that piece grows from
                   and a window has light when the id is among them, and is dark and without a name when not
         roads     true to draw a line along the middle of the big limbs
         palette   {paper, wood, bud, building, line, door, highlight}: any CSS colours, set as custom properties on the element;
                   with ``paper`` a background is drawn
         style     true to put LLW.CSS inside the element, for a page without rules for these classes
         title     text for the whole drawing (aria-label); cls: extra classes of the svg element
         fragment  true for what goes inside the element only: pieces to add to a drawing that stands */
function render(L, opts) {
  opts = opts || {};
  var see = tester(opts.visible), d = shapes(L), f = d.f;
  var hi = {}, i, id, pal = opts.palette || {}, vars = "", names = ["paper", "wood", "bud", "building", "line", "door", "highlight"];
  if (opts.highlight != null) pathTo(L, String(opts.highlight)).forEach(function (x) { hi[x] = 1; });
  for (i = 0; i < names.length; i++) if (pal[names[i]]) vars += "--llw-" + names[i] + ":" + String(pal[names[i]]).replace(/[;"<>{}]/g, "") + ";";
  var cls = function (base, x) { var extra = opts.classOf ? opts.classOf(x) : ""; return base + (extra ? " " + esc(extra) : "") + (hi[x] ? " llw-hi" : "") + (x === opts.fresh ? " llw-new" : ""); };
  var title = function (x) { var t = opts.label ? opts.label(x) : ""; return t ? "<title>" + esc(t) + "</title>" : ""; };
  var from = function (x, y) { return opts.fresh == null ? "" : ' style="transform-origin:' + f(x) + "px " + f(y) + 'px"'; };
  var wood = "", buds = "", last = "", planks = "", houses = "", lanes = "", b = L.box, span = {};
  for (i = 0; i < L.buildings.length; i++) { var h = L.buildings[i]; if (!see(h.id)) continue;
    var sp = span[h.parent] || (span[h.parent] = [h.x, h.x]), dark = "", light = ""; sp[0] = Math.min(sp[0], h.x - h.w / 2); sp[1] = Math.max(sp[1], h.x + h.w / 2);
    for (var j = 0; j < h.windows.length; j++) { var wi = h.windows[j], q = "M" + f(wi.x) + " " + f(wi.y) + "h" + f(wi.w) + "v" + f(wi.h) + "h" + f(-wi.w) + "z";
      if (see(wi.id)) light += '<path class="' + cls("llw-win llw-lit", wi.id) + '" data-id="' + esc(wi.id) + '" d="' + q + '">' + title(wi.id) + "</path>"; else dark += q; }
    houses += '<g class="' + cls("llw-building", h.id) + '" data-id="' + esc(h.id) + '"' + (h.id === opts.fresh ? from(h.x, h.y) : "") + ">" + title(h.id) + '<path class="llw-wall" d="' + d.houses[i] + '"/>' +
      (dark ? '<path class="llw-win" d="' + dark + '"/>' : "") + light + '<rect class="llw-door" x="' + f(h.door.x) + '" y="' + f(h.door.y) + '" width="' + f(h.door.w) + '" height="' + f(h.door.h) + '"/></g>'; }
  for (i = 0; i < L.rows.length; i++) { var row = L.rows[i], s = span[row.id]; if (!s || !see(row.id)) continue;   // the deck reaches only as far as what stands, so an empty row tells nothing
    var mid = L.limbs[L.at[row.id]].p[6], xa = Math.min(s[0], mid) - 2, xb = Math.max(s[1], mid) + 2;
    planks += '<rect class="' + cls("llw-plank", row.id) + '" x="' + f(xa) + '" y="' + f(row.y) + '" width="' + f(xb - xa) + '" height="' + f(row.thick) + '" rx="' + f(row.thick / 2) + '"/>'; }
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i]; id = l.id; if (!see(id)) continue;
    var one = '<path class="' + cls("llw-limb", id) + '" data-id="' + esc(id) + '" d="' + d.limbs[i] + '"' + (id === opts.fresh ? from(l.p[0], l.p[1]) : "") + ">" + title(id) + "</path>";
    if (hi[id]) last += one; else wood += one;
    if (opts.roads && l.width > L.trunk * 0.025) lanes += '<path class="' + cls("llw-road", id) + '" d="M' + f(l.p[0]) + " " + f(l.p[1]) + "C" + l.p.slice(2).map(f).join(" ") + '"/>';
    if (l.bud) buds += '<circle class="' + cls("llw-bud", id) + '" data-id="' + esc(id) + '" cx="' + f(l.p[6]) + '" cy="' + f(l.p[7]) + '" r="' + f(l.bud) + '"' + (id === opts.fresh ? from(l.p[0], l.p[1]) : "") + "/>"; }
  var inner = '<g class="llw-wood">' + wood + last + lanes + "</g>" + planks + "<g>" + buds + "</g>" + houses;
  if (opts.fragment) return inner;
  return '<svg xmlns="http://www.w3.org/2000/svg" class="llw' + (opts.cls ? " " + esc(opts.cls) : "") + '" viewBox="' + f(b.x) + " " + f(b.y) + " " + f(b.w) + " " + f(b.h) + '"' +
    (vars ? ' style="' + vars + '"' : "") + (opts.title ? ' role="img" aria-label="' + esc(opts.title) + '"' : "") + ">" + (opts.style ? "<style>" + CSS + "</style>" : "") +
    (pal.paper ? '<rect class="llw-paper" x="' + f(b.x) + '" y="' + f(b.y) + '" width="' + f(b.w) + '" height="' + f(b.h) + '"/>' : "") +
    inner + "</svg>";
}

// The drawn piece nearest a point of the drawing (in the units of the viewBox), within ``radius``; a building under the point wins, within its outline, and in
// that building the nearest window with light on the floor under the point, unless the floors are lower than ``fine``.
function hit(L, x, y, opts) {
  opts = opts || {};
  var see = tester(opts.visible), best = null, most = opts.radius == null ? Infinity : opts.radius * opts.radius, i, j, t;
  for (i = L.buildings.length - 1; i >= 0; i--) { var h = L.buildings[i], near = null, far = Infinity;
    if (x < h.x - h.w / 2 || x > h.x - h.w / 2 + reach(h, y) || y > h.y || y < h.y - h.h) continue;
    for (j = 0; j < h.windows.length; j++) { var w = h.windows[j], off = Math.abs(x - w.x - w.w / 2);
      if (y >= w.top && y < w.top + w.high && w.high >= (opts.fine || 0) && off < far && see(w.id)) { far = off; near = w.id; } }
    if (near !== null) return near;
    if (see(h.id)) return h.id; }
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i], p = l.p; if (!see(l.id)) continue;
    for (t = 0.2; t <= 1.001; t += 0.2) { var u = 1 - t, px = u * u * u * p[0] + 3 * u * u * t * p[2] + 3 * u * t * t * p[4] + t * t * t * p[6] - x,
        py = u * u * u * p[1] + 3 * u * u * t * p[3] + 3 * u * t * t * p[5] + t * t * t * p[7] - y, dd = Math.max(0, Math.sqrt(px * px + py * py) - l.width / 2);
      dd *= dd; if (dd < most) { most = dd; best = l.id; } } }
  return best;
}

var CSS = ".llw-limb{fill:var(--llw-wood,#5a4a3c);stroke:var(--llw-wood,#5a4a3c);stroke-width:.7px;stroke-linejoin:round;vector-effect:non-scaling-stroke}" +
  ".llw-bud{fill:var(--llw-bud,var(--llw-wood,#5a4a3c))}.llw-plank{fill:var(--llw-wood,#5a4a3c)}" +
  ".llw-wall{fill:var(--llw-building,#e6dcc8);stroke:var(--llw-line,#5a4a3c);stroke-width:1px;stroke-linejoin:round;vector-effect:non-scaling-stroke}" +
  ".llw-door{fill:var(--llw-door,#9a4a32)}.llw-win{fill:var(--llw-line,#5a4a3c)}.llw-lit{fill:var(--llw-light,#e8c170)}.llw-road{fill:none;stroke:var(--llw-light,#e8c170);stroke-width:1px;stroke-dasharray:4 5;vector-effect:non-scaling-stroke}" +
  ".llw-limb.llw-hi,.llw-plank.llw-hi{fill:var(--llw-highlight,#b5651d);stroke:var(--llw-highlight,#b5651d)}.llw-bud.llw-hi{fill:var(--llw-highlight,#b5651d)}" +
  ".llw-building.llw-hi .llw-wall{stroke:var(--llw-highlight,#b5651d);stroke-width:2.5px}.llw-paper{fill:var(--llw-paper,none)}";

var LLW = { DEFAULTS: DEFAULTS, CSS: CSS, hash: hash, layout: layout, render: render, hit: hit, pathTo: pathTo, tower: tower };
if (typeof module !== "undefined" && module.exports) module.exports = LLW;
else root.LLW = LLW;
})(typeof globalThis !== "undefined" ? globalThis : this);
