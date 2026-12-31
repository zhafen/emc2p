/* LLW tree: a deterministic maple-like drawing of a hierarchy. The same input always gives the same
   picture: nothing here is random, a hash of each node's id stands in for a random number.

   LLW.layout(tree, opts) -> layout     pure: nothing of the page, the clock or chance is read
   LLW.render(layout, opts) -> string   an SVG element as text
   LLW.hit(layout, x, y, opts) -> id    the drawn piece nearest a point, for taps on thin twigs
   LLW.pathTo(layout, id) -> [id, ...]  a node and every limb between that node and the root

   tree: {id, children: [...], file: {lines, shape: [widths]}}; a node with several parents is passed
   in already resolved to one place. Two ways to end a branch, chosen with opts.leaves:
     "buds"       every node is a limb, and a node without children ends in a bud;
     "buildings"  a node with ``file`` is a building in a row at the tip of the parent limb, and
                  nothing below such a node is drawn; a node without any building below is a bare twig.
                  A file is drawn as the outline of the text, or, with ``floors`` ([windows, ...], a
                  number for each floor from the top), as a tower with a row of windows for each floor.
   LLW.tower(id, x, y, file) -> building   one such tower, standing at a point
   LLW.windows(building, lit) -> string    the windows as two SVG paths, with and without light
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
  trunkLengthBuildings: 76,   // the same for "buildings", where the unit is set by the size of a building
  trunkRatio: 0.11,      // width of the trunk of a tree at or over the reference load, per unit of trunk length
  shareFloor: 0.55,      // a limb with a vanishing share of the parent's leaves is this much of a level long
  lengthJitter: 0.10,    // side limbs only, by hash
  skew: 7,               // degrees a limb's far end swings off course, by hash
  droop: 16,             // degrees the tip of a level-one limb sags when the limb is level; less further up
  maxHeading: 88,        // degrees from straight up no limb aims past
  buildingGap: 0.25,     // between neighbours in a row, in building widths
  buildingWidth: 40,
  heightMin: 54, heightMax: 144, linesMin: 10, linesMax: 3000,   // height grows with log(lines)
  bands: 32,
  bandFloor: 0.34,       // narrowest band, as a share of the building's width
  towerMin: 40, towerMax: 190, floorsMax: 40,   // the body of a tower grows with log(floors)
  towerNarrow: 0.62,     // width of the tower of a tiny file, as a share of buildingWidth; a file of linesMax is as wide as that
  lobby: 11, rowMin: 7.5,   // the storey with the door; the least height of a row of windows: more floors than fit share rows
  twigLoad: 10,          // "buildings": what a twig without a building weighs, where a building weighs as much as its height
  twigWeight: 0.2,       // "buildings": what such a twig counts for among leaves, so bare twigs stay short
  stretchStep: 1.2, stretchMost: 60  // "buildings": a limb whose row meets another row grows by this factor, in at most this many rounds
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

function buildingHeight(lines, o) {
  o = o || DEFAULTS;
  if (!(lines > 0)) return o.heightMin;
  return o.heightMin + (o.heightMax - o.heightMin) * clamp(Math.log(lines / o.linesMin) / Math.log(o.linesMax / o.linesMin), 0, 1);
}
// A tower: a plain body with a lobby, a row of windows for each floor and a roof chosen by hash, standing with the middle of the base at x, y.
// ``rows`` holds for each row the first floor, the floor after the last, the top, the height and the number of windows.
function tower(id, x, y, file, o) {
  o = o || DEFAULTS;
  var n = file.floors.length, share = clamp(Math.log(Math.max(1, file.lines || 0) / o.linesMin) / Math.log(o.linesMax / o.linesMin), 0, 1);
  var w = o.buildingWidth * (o.towerNarrow + (1 - o.towerNarrow) * share), a = w / 2, body = n < 2 ? o.towerMin * (n ? 0.85 : 0.6) : o.towerMin + (o.towerMax - o.towerMin) * clamp(Math.log(n) / Math.log(o.floorsMax), 0, 1);
  var t = y - body, kind = n < 2 ? 0 : 1 + Math.floor(hash(id, "roof") * 5), i, j;
  var roof = [[[a + 2, 0], [0, -13], [-a - 2, 0]],                                                                    // a cottage
    [[a + 1.5, 0], [a + 1.5, -4], [-a - 1.5, -4], [-a - 1.5, 0]],                                                     // a parapet
    [[a * 0.62, 0], [a * 0.62, -8], [-a * 0.62, -8], [-a * 0.62, 0]],                                                 // set back
    [[a * 0.5, 0], [1.4, -8], [0.8, -19], [-0.8, -19], [-1.4, -8], [-a * 0.5, 0]],                                    // a spire
    [[a, -11]],                                                                                                       // a slope
    [[-a * 0.05, 0], [-a * 0.05, -8], [-a * 0.35, -13], [-a * 0.65, -8], [-a * 0.65, 0]]][kind];                      // a water tank
  var pts = [x + a, y, x + a, t], top = 0;
  for (i = 0; i < roof.length; i++) { pts.push(x + roof[i][0], t + roof[i][1]); top = Math.min(top, roof[i][1]); }
  pts.push(x - a, t, x - a, y);
  var rows = [], count = Math.min(n, Math.max(1, Math.floor((body - o.lobby) / o.rowMin))), high = (body - o.lobby) / (count || 1);
  for (i = 0; i < count; i++) { var from = Math.floor(i * n / count), to = Math.floor((i + 1) * n / count), most = 1;
    for (j = from; j < to; j++) most = Math.max(most, Math.min(6, file.floors[j]));
    rows.push([from, to, r2(t + i * high), r2(high), most]); }
  return { id: id, x: r2(x), y: r2(y), w: r2(w), h: r2(body - top), body: r2(body), rot: 0, lines: file.lines || 0, rows: rows, outline: pts.map(r2),
    door: { x: r2(x - 3.5), y: r2(y - 8), w: 7, h: 8 } };
}
function windows(b, lit) {   // lit(floor) says whether that floor has light; a row that several floors share has light once all of them do
  var on = "", off = "", i, j;
  for (i = 0; i < b.rows.length; i++) { var r = b.rows[i], light = true, gap = 2, side = 4, k = r[4], w = (b.w - 2 * side - (k - 1) * gap) / k, h = Math.min(r[3] * 0.56, 9), y = r[2] + (r[3] - h) / 2, d = "";
    for (j = r[0]; j < r[1]; j++) if (!lit || !lit(j)) light = false;
    for (j = 0; j < k; j++) d += "M" + r2(b.x - b.w / 2 + side + j * (w + gap)) + " " + r2(y) + "h" + r2(w) + "v" + r2(h) + "h" + r2(-w) + "z";
    if (light) on += d; else off += d; }
  return (off ? '<path class="llw-win" d="' + off + '"/>' : "") + (on ? '<path class="llw-win llw-lit" d="' + on + '"/>' : "");
}
// Any list of widths becomes ``count`` bands between 0 and 1, the widest band 1. Without widths: a plain hut with a pitched top.
function toBands(shape, count) {
  var out = [], i, most = 0, n = shape ? shape.length : 0;
  for (i = 0; i < n; i++) if (shape[i] > most) most = shape[i];
  for (i = 0; i < count; i++) {
    if (!n || !most) out.push(Math.round(100 * Math.min(0.8, 0.3 + 0.5 * i / (count * 0.3))) / 100);
    else out.push(Math.round(100 * Math.max(0, shape[Math.min(n - 1, Math.floor(i * n / count))]) / most) / 100);
  }
  return out;
}

function layout(tree, opts) {
  var o = {}, k;
  for (k in DEFAULTS) o[k] = DEFAULTS[k];
  for (k in opts || {}) if (opts[k] !== undefined) o[k] = opts[k];
  var houses = o.leaves === "buildings", bw = o.buildingWidth, gap = o.buildingGap * bw;

  function make(t, parent, depth) {
    var n = { id: String(t.id), parent: parent, depth: depth, kids: [], files: [], w: 0, load: 0 }, ch = t.children || [], i, c;
    for (i = 0; i < ch.length; i++) {
      c = ch[i];
      if (houses && c.file) { var fl = c.file.floors, h = fl ? tower(String(c.id), 0, 0, c.file, o).h : buildingHeight(c.file.lines, o);
        n.files.push(fl ? { id: String(c.id), h: h, file: c.file } : { id: String(c.id), lines: c.file.lines || 0, h: h, bands: toBands(c.file.shape, o.bands) }); n.w++; n.load += h; }
      else { var kid = make(c, n, depth + 1); n.kids.push(kid); n.w += kid.w; n.load += kid.load; }
    }
    if (!n.w) { n.w = houses ? o.twigWeight : 1; n.leaf = true; n.load = houses ? o.twigLoad : 1; }
    // heaviest first; equals stay in the order given, so no id decides a rank
    var order = n.kids.map(function (x, j) { return [x, j]; }).sort(function (a, b) { return b[0].w - a[0].w || a[1] - b[1]; });
    n.kids = order.map(function (x) { return x[0]; });
    return n;
  }
  var top = make(tree, null, 0);
  var total = Math.max(top.load, o.minRefLoad != null ? o.minRefLoad : o.minRefLeaves * (houses ? (o.heightMin + o.heightMax) / 2 : 1));
  var dir = function (a) { return [Math.sin(a), -Math.cos(a)]; };   // 0 is straight up, positive leans right; y grows downward
  var limbs, rows, L0, trunkW, stretch = {};

  function place(n, x0, y0, start, target, len, rank) {
    if (stretch[n.id]) len *= stretch[n.id];
    var skew = (hash(n.id, "skew") - 0.5) * 2 * o.skew * RAD, c = target + skew;
    var a = dir(start), b = dir(c), vx = 0.28 * a[0] + 0.72 * b[0], vy = 0.28 * a[1] + 0.72 * b[1], vl = Math.sqrt(vx * vx + vy * vy) || 1;
    var x3 = x0 + len * vx / vl, y3 = y0 + len * vy / vl;
    var end = c + o.droop * RAD * Math.sin(c) * Math.pow(o.levelRatio, Math.max(0, n.depth - 1)) * (n.depth ? 1 : 0), e = dir(end);
    var p = [x0, y0, x0 + a[0] * len * 0.36, y0 + a[1] * len * 0.36, x3 - e[0] * len * 0.3, y3 - e[1] * len * 0.3, x3, y3];
    var width = trunkW * Math.pow(n.load / total, o.pipeExponent);
    var limb = { id: n.id, parent: n.parent ? n.parent.id : null, depth: n.depth, rank: rank, p: p, width: width, w0: n.depth ? width : width * 1.3,
      w1: n.kids.length ? 0 : width * 0.5, length: len, base: L0 * Math.pow(o.levelRatio, n.depth), heading: target, weight: n.w, load: n.load,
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
      var length = m * bw + (m - 1) * gap + (hole ? hole - gap : 0), x = x3 - length / 2, row = { id: n.id, depth: n.depth, y: y3, x0: x, x1: x + length, thick: Math.max(2, Math.min(7, width * 0.6)), items: [] };
      for (i = 0; i < m; i++) { if (hole && i === half) x += hole - gap;
        if (n.files[i].file) { var tw = tower(n.files[i].id, x + bw / 2, y3, n.files[i].file, o); tw.parent = n.id; row.items.push(tw); }
        else row.items.push({ id: n.files[i].id, parent: n.id, x: x + bw / 2, y: y3, w: bw, h: n.files[i].h, rot: 0, lines: n.files[i].lines, bands: n.files[i].bands }); x += bw + gap; }
      rows.push(row);
    }
    return limb;
  }
  function meeting() {   // the rows whose buildings overlap those of another row: of each such pair the row further out, or both at one level
    var out = {}, any = false, i, j, a, b, ha, hb;
    for (i = 0; i < rows.length; i++) for (j = i + 1; j < rows.length; j++) { a = rows[i]; b = rows[j];
      if (a.x1 + gap <= b.x0 || b.x1 + gap <= a.x0) continue;
      ha = Math.max.apply(null, a.items.map(function (x) { return x.h; })); hb = Math.max.apply(null, b.items.map(function (x) { return x.h; }));
      if (a.y - ha - gap < b.y + b.thick && b.y - hb - gap < a.y + a.thick) { any = true; if (a.depth >= b.depth) out[a.id] = 1; if (b.depth >= a.depth) out[b.id] = 1; } }
    return any ? out : null;
  }
  for (var tries = 0; ; tries++) {
    limbs = []; rows = []; L0 = (houses ? o.trunkLengthBuildings : o.trunkLength) * Math.sqrt(top.w); trunkW = o.trunkRatio * L0;
    place(top, 0, 0, 0, 0, L0, 0);
    var hits = houses && tries < o.stretchMost ? meeting() : null;
    if (!hits) break;
    for (k in hits) stretch[k] = (stretch[k] || 1) * o.stretchStep;
  }

  var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, at = {}, buildings = [], housesAt = {}, i, j;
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
      housesAt[it.id] = buildings.length; buildings.push(it);
      if (it.rows) continue;
      var pts = [], n = it.bands.length, bh = it.h / n, b;
      it.x = r2(it.x); it.y = r2(it.y); it.h = r2(it.h);
      // the outline: one step per band, the first band at the top, each as wide as the lines of that slice are long, about the middle
      for (b = 0; b < n; b++) { var hw = it.w / 2 * Math.max(o.bandFloor, it.bands[b]); pts.push(r2(it.x + hw), r2(it.y - it.h + b * bh), r2(it.x + hw), r2(it.y - it.h + (b + 1) * bh)); }
      for (b = n - 1; b >= 0; b--) { hw = it.w / 2 * Math.max(o.bandFloor, it.bands[b]); pts.push(r2(it.x - hw), r2(it.y - it.h + (b + 1) * bh), r2(it.x - hw), r2(it.y - it.h + b * bh)); }
      it.outline = pts;
      var dw = it.w * Math.max(o.bandFloor, it.bands[n - 1]) * 0.42, dh = Math.min(it.h * 0.2, bw * 0.42);
      it.door = { x: r2(it.x - dw / 2), y: r2(it.y - dh), w: r2(dw), h: r2(dh) }; } }
  var pad = Math.max(x1 - x0, y1 - y0) * 0.03 + 2;
  return { leaves: o.leaves, limbs: limbs, rows: outRows, buildings: buildings, at: at, housesAt: housesAt, unit: bw, gap: r2(gap), trunk: r2(L0), rounds: tries,
    box: { x: r2(x0 - pad), y: r2(y0 - pad), w: r2(x1 - x0 + 2 * pad), h: r2(y1 - y0 + pad * 1.4) } };
}

function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
function pathTo(L, id) {
  var out = [], i = L.at[id];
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
         ghost     which buildings out of sight show as an empty outline (same forms as visible); none by default
         lit       function (id, floor) -> whether that floor of a tower has light; none by default
         palette   {paper, wood, bud, building, line, door, highlight}: any CSS colours, set as custom properties on the element;
                   with ``paper`` a background is drawn
         style     true to put LLW.CSS inside the element, for a page without rules for these classes
         title     text for the whole drawing (aria-label); cls: extra classes of the svg element
         fragment  true for what goes inside the element only: pieces to add to a drawing that stands */
function render(L, opts) {
  opts = opts || {};
  var see = tester(opts.visible), ghost = opts.ghost == null ? function () { return false; } : tester(opts.ghost), d = shapes(L), f = d.f;
  var hi = {}, i, id, pal = opts.palette || {}, vars = "", names = ["paper", "wood", "bud", "building", "line", "door", "highlight"];
  if (opts.highlight != null) pathTo(L, String(opts.highlight)).forEach(function (x) { hi[x] = 1; });
  for (i = 0; i < names.length; i++) if (pal[names[i]]) vars += "--llw-" + names[i] + ":" + String(pal[names[i]]).replace(/[;"<>{}]/g, "") + ";";
  var cls = function (base, x) { var extra = opts.classOf ? opts.classOf(x) : ""; return base + (extra ? " " + esc(extra) : "") + (hi[x] ? " llw-hi" : "") + (x === opts.fresh ? " llw-new" : ""); };
  var title = function (x) { var t = opts.label ? opts.label(x) : ""; return t ? "<title>" + esc(t) + "</title>" : ""; };
  var from = function (x, y) { return opts.fresh == null ? "" : ' style="transform-origin:' + f(x) + "px " + f(y) + 'px"'; };
  var wood = "", buds = "", last = "", planks = "", houses = "", b = L.box, span = {};
  for (i = 0; i < L.buildings.length; i++) { var h = L.buildings[i], shown = see(h.id);
    if (!shown && !ghost(h.id)) continue;
    if (shown) { var sp = span[h.parent] || (span[h.parent] = [h.x, h.x]); sp[0] = Math.min(sp[0], h.x - h.w / 2); sp[1] = Math.max(sp[1], h.x + h.w / 2); }
    houses += '<g class="' + (shown ? cls("llw-building", h.id) : "llw-building llw-ghost") + '" data-id="' + esc(h.id) + '"' + (h.id === opts.fresh ? from(h.x, h.y) : "") + ">" + (shown ? title(h.id) : "") +
      '<path class="llw-wall" d="' + d.houses[i] + '"/>' + (shown && h.rows ? windows(h, opts.lit && opts.lit.bind(null, h.id)) : "") + (shown ? '<rect class="llw-door" x="' + f(h.door.x) + '" y="' + f(h.door.y) + '" width="' + f(h.door.w) + '" height="' + f(h.door.h) + '"/>' : "") + "</g>"; }
  for (i = 0; i < L.rows.length; i++) { var row = L.rows[i], s = span[row.id]; if (!s || !see(row.id)) continue;   // the deck reaches only as far as what stands, so an empty row tells nothing
    var mid = L.limbs[L.at[row.id]].p[6], xa = Math.min(s[0], mid) - 2, xb = Math.max(s[1], mid) + 2;
    planks += '<rect class="llw-plank' + (hi[row.id] ? " llw-hi" : "") + '" x="' + f(xa) + '" y="' + f(row.y) + '" width="' + f(xb - xa) + '" height="' + f(row.thick) + '" rx="' + f(row.thick / 2) + '"/>'; }
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i]; id = l.id; if (!see(id)) continue;
    var one = '<path class="' + cls("llw-limb", id) + '" data-id="' + esc(id) + '" d="' + d.limbs[i] + '"' + (id === opts.fresh ? from(l.p[0], l.p[1]) : "") + ">" + title(id) + "</path>";
    if (hi[id]) last += one; else wood += one;
    if (l.bud) buds += '<circle class="' + cls("llw-bud", id) + '" data-id="' + esc(id) + '" cx="' + f(l.p[6]) + '" cy="' + f(l.p[7]) + '" r="' + f(l.bud) + '"' + (id === opts.fresh ? from(l.p[0], l.p[1]) : "") + "/>"; }
  var inner = '<g class="llw-wood">' + wood + last + "</g>" + planks + "<g>" + buds + "</g>" + houses;
  if (opts.fragment) return inner;
  return '<svg xmlns="http://www.w3.org/2000/svg" class="llw' + (opts.cls ? " " + esc(opts.cls) : "") + '" viewBox="' + f(b.x) + " " + f(b.y) + " " + f(b.w) + " " + f(b.h) + '"' +
    (vars ? ' style="' + vars + '"' : "") + (opts.title ? ' role="img" aria-label="' + esc(opts.title) + '"' : "") + ">" + (opts.style ? "<style>" + CSS + "</style>" : "") +
    (pal.paper ? '<rect class="llw-paper" x="' + f(b.x) + '" y="' + f(b.y) + '" width="' + f(b.w) + '" height="' + f(b.h) + '"/>' : "") +
    inner + "</svg>";
}

// The drawn piece nearest a point of the drawing (in the units of the viewBox), within ``radius``; a building under the point wins.
function hit(L, x, y, opts) {
  opts = opts || {};
  var see = tester(opts.visible), best = null, most = opts.radius == null ? Infinity : opts.radius * opts.radius, i, t;
  for (i = 0; i < L.buildings.length; i++) { var h = L.buildings[i];
    if (see(h.id) && Math.abs(x - h.x) <= h.w / 2 && y <= h.y && y >= h.y - h.h) return h.id; }
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i], p = l.p; if (!see(l.id)) continue;
    for (t = 0.2; t <= 1.001; t += 0.2) { var u = 1 - t, px = u * u * u * p[0] + 3 * u * u * t * p[2] + 3 * u * t * t * p[4] + t * t * t * p[6] - x,
        py = u * u * u * p[1] + 3 * u * u * t * p[3] + 3 * u * t * t * p[5] + t * t * t * p[7] - y, dd = Math.max(0, Math.sqrt(px * px + py * py) - l.width / 2);
      dd *= dd; if (dd < most) { most = dd; best = l.id; } } }
  return best;
}

var CSS = ".llw-limb{fill:var(--llw-wood,#5a4a3c);stroke:var(--llw-wood,#5a4a3c);stroke-width:.7px;stroke-linejoin:round;vector-effect:non-scaling-stroke}" +
  ".llw-bud{fill:var(--llw-bud,var(--llw-wood,#5a4a3c))}.llw-plank{fill:var(--llw-wood,#5a4a3c)}" +
  ".llw-wall{fill:var(--llw-building,#e6dcc8);stroke:var(--llw-line,#5a4a3c);stroke-width:1px;stroke-linejoin:round;vector-effect:non-scaling-stroke}" +
  ".llw-door{fill:var(--llw-door,#9a4a32)}.llw-win{fill:var(--llw-line,#5a4a3c)}.llw-lit{fill:var(--llw-light,#e8c170)}.llw-ghost .llw-wall{fill:none;stroke-dasharray:3 3}" +
  ".llw-limb.llw-hi,.llw-plank.llw-hi{fill:var(--llw-highlight,#b5651d);stroke:var(--llw-highlight,#b5651d)}.llw-bud.llw-hi{fill:var(--llw-highlight,#b5651d)}" +
  ".llw-building.llw-hi .llw-wall{stroke:var(--llw-highlight,#b5651d);stroke-width:2.5px}.llw-paper{fill:var(--llw-paper,none)}";

var LLW = { DEFAULTS: DEFAULTS, CSS: CSS, hash: hash, buildingHeight: buildingHeight, toBands: toBands, layout: layout, render: render, hit: hit, pathTo: pathTo, tower: tower, windows: windows };
if (typeof module !== "undefined" && module.exports) module.exports = LLW;
else root.LLW = LLW;
})(typeof globalThis !== "undefined" ? globalThis : this);
