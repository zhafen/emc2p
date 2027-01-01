/* LLW tree: a deterministic maple-like drawing of a hierarchy. The same input always gives the same
   picture: nothing here is random, a hash of each node's id stands in for a random number.

   LLW.layout(tree, opts) -> layout     pure: nothing of the page, the clock or chance is read
   LLW.render(layout, opts) -> string   an SVG element as text
   LLW.hit(layout, x, y, opts) -> id    the drawn piece nearest a point, for taps on thin twigs
   LLW.pathTo(layout, id) -> [id, ...]  a node and every limb between that node and the root

   tree: {id, children: [...], file: {floors: [[id, ...], ...], small}}; a node with several parents is
   passed in already resolved to one place. Two ways to end a branch, chosen with opts.leaves:
     "buds"       every node is a limb, and a node without children ends in a bud;
     "buildings"  a node with ``file`` is a building that stands on the parent limb, along its length, and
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
  towerMin: 40, towerMax: 190, linesMax: 1500, shapeMax: 90,   // the body of a building grows with the root of the lines, up to linesMax; a step of shapeMax characters is buildingWidth wide
  floorsMax: 24, towerNarrow: 0.62, towerSmall: 0.5,    // without a shape: the body grows with log(floors); width of a building with few windows, and of a ``small`` one, as a share of buildingWidth
  windowsMax: 100,       // a building with this many windows is as wide as any
  person: 9, doorWidth: 6.5, doorHeight: 12, doorInset: 3,   // the height of a person, which every door is above; all doors are the same, as far from the left wall
  lobby: 16, slim: 15, rowMin: 7.5,   // the storey with the door, and the least width of a step, which the door fits in; the least height of a floor; beyond that each floor adds as much
  twigLoad: 10, houseLoad: 100,   // "buildings": what a twig without a building weighs, where a building weighs as much as its height; the load of a usual building
  twigWeight: 0.2,       // "buildings": what such a twig counts for among leaves, so bare twigs stay short
  tilt: 2.5,             // "buildings": degrees a limb rises under a building; between two it climbs, by how steep the limb is, at most this share of the way there:
  climb: 0.8, steep: 35, // a limb that aims less than ``steep`` degrees from straight up and carries others goes on as it is, and the buildings stand on a bough to either side
  limbMin: 4,            // the least width of a limb that carries a building
  apartSideways: 3, sidewaysFor: 10,   // in the first rounds a stretch goes sideways although that is up to so many times as far as up: a wider crown, not a taller one
  apartMost: 2000        // "buildings": stretches with buildings that would overlap are moved apart by as much as they do, in at most this many rounds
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
      if (houses && c.file) { var b = tower(String(c.id), 0, 0, c.file, o); n.files.push({ id: b.id, w: b.w, h: b.h, file: c.file }); n.w++; n.load += b.h; }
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
  var limbs, stretches, L0, trunkW, tips = {};

  function thick(load) { var w = trunkW * Math.pow(load / total, o.pipeExponent); return houses && load > o.twigLoad ? Math.max(w, o.limbMin) : w; }
  function curve(p, t) { var u = 1 - t, a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t; return [a * p[0] + b * p[2] + c * p[4] + d * p[6], a * p[1] + b * p[3] + c * p[5] + d * p[7]]; }
  function along(p, t) { var u = 1 - t, a = 3 * u * u, b = 6 * u * t, c = 3 * t * t; return [a * (p[2] - p[0]) + b * (p[4] - p[2]) + c * (p[6] - p[4]), a * (p[3] - p[1]) + b * (p[5] - p[3]) + c * (p[7] - p[5])]; }

  // The stretch of a limb that the buildings stand on, from x, y toward the side s: nearly level under each, and climbing in between by how much
  // the limb aims up. ``p`` goes on from point to point, and ``w`` is the width at each. A building stands on the upper edge, sunk a little where that falls.
  function stretch(n, key, files, x, y, s, aim, wa, wb) {
    var m = files.length, tan = Math.tan(o.tilt * RAD), st = { key: key, limb: n.id, s: s, x: x, y: y, p: [x, y], w: [wa], lead: 0, items: [] }, j = 0;
    var go = function (len, rise, bend) { var xe = x + s * len, ye = y - rise;
      st.p.push(x + s * len * bend, y - len * bend * tan, xe - s * len * bend, ye + len * bend * tan, xe, ye); x = xe; y = ye; st.w.push(wa + (wb - wa) * ++j / (2 * m + 1)); };
    go(6, 6 * tan, 1 / 3);
    for (var i = 0; i < m; i++) { var f = files[i], ya = y, xa = x;
      go(f.w, f.w * tan, 1 / 3);
      var tw = tower(f.id, xa + s * f.w / 2, Math.max(ya - st.w[j - 1] / 2, y - st.w[j] / 2) + 1, f.file, o); tw.parent = n.id; st.items.push(tw);
      var g = gap * (1.1 + 0.6 * hash(f.id, "gap")); go(g, g * o.climb * Math.min(1, 9 / st.w[j]) * (Math.cos(aim) * (1 - 0.4 * i / m) * (0.6 + 0.4 * hash(f.id, "climb")) - 0.15), 0.45); }
    st.x0 = Math.min(st.x, x); st.x1 = Math.max(st.x, x); st.y1 = st.y + wa / 2 + 2; st.y0 = st.y;
    st.items.forEach(function (b) { st.y0 = Math.min(st.y0, b.y - b.h); st.y1 = Math.max(st.y1, b.y + wa); });
    stretches.push(st); return st;
  }
  // Where a stretch starts and to which side it goes: as the limb aims, or, where it had to make room, from the end nearer to what it grows from.
  function seat(key, x0, x, y, s) { var to = tips[key]; if (!to) return [x, y, s];
    var mid = (to.x0 + to.x1) / 2; if (Math.abs(mid - x0) > (to.x1 - to.x0) / 4) s = mid > x0 ? 1 : -1;
    return [s > 0 ? to.x0 : to.x1, to.y, s]; }

  // The middle of all the stretches on a limb and beyond, once they have made room; null where there is none.
  function middle(n) { var x = 0, y = 0, c = 0;
    (function add(m) { [m.id, m.id + "|0", m.id + "|1"].forEach(function (k) { var t = tips[k]; if (t) { x += (t.x0 + t.x1) / 2; y += t.y; c++; } }); m.kids.forEach(add); })(n);
    return c ? [x / c, y / c] : null; }

  function place(n, x0, y0, start, target, len, rank) {
    var skew = (hash(n.id, "skew") - 0.5) * 2 * o.skew * RAD, c = target + skew, sides = n.kids.length - 1;
    var bears = n.files.length > 0, itself = bears && (!n.kids.length || n.depth > 0 && Math.abs(target) >= o.steep * RAD);   // the limb itself bends level to carry the buildings
    var goal = !itself && n.depth && middle(n);   // a limb leans to where what it carries has gone
    if (goal) c = clamp((c + Math.atan2(goal[0] - x0, y0 - goal[1])) / 2, -o.maxHeading * RAD, o.maxHeading * RAD);
    var a = dir(start), b = dir(c), vx = 0.28 * a[0] + 0.72 * b[0], vy = 0.28 * a[1] + 0.72 * b[1], vl = Math.sqrt(vx * vx + vy * vy) || 1;
    var s = Math.abs(c) > 0.05 ? (c > 0 ? 1 : -1) : hash(n.id, "side") < 0.5 ? 1 : -1, bend = 0.36;
    var end = c + o.droop * RAD * Math.sin(c) * Math.pow(o.levelRatio, Math.max(0, n.depth - 1)) * (n.depth ? 1 : 0);
    if (itself) len *= 0.6;   // the stretch makes up the length
    var x3 = x0 + len * vx / vl, y3 = y0 + len * vy / vl;
    if (itself) { var to = seat(n.id, x0, x3, y3, s); x3 = to[0]; y3 = to[1]; s = to[2]; end = s * (90 - o.tilt) * RAD;
      if (tips[n.id]) { len = Math.sqrt((x3 - x0) * (x3 - x0) + (y3 - y0) * (y3 - y0)); var to3 = Math.atan2(x3 - x0, y0 - y3);
        if (rank || Math.abs(to3 - start) > 75 * RAD) a = dir((start + 2 * to3) / 3); } }   // the one that carries straight on does so unless that were a loop
    var e = dir(end), e1 = itself ? 0.4 : 0.3, p = [x0, y0, x0 + a[0] * len * bend, y0 + a[1] * len * bend, x3 - e[0] * len * e1, y3 - e[1] * len * e1, x3, y3];
    var width = thick(n.load), limb = { id: n.id, parent: n.parent ? n.parent.id : null, depth: n.depth, rank: rank, p: p, width: width, w0: n.depth ? width : width * 1.3,
      w1: n.kids.length ? thick(n.kids[0].load) : width * 0.5, length: len, base: L0 * Math.pow(o.levelRatio, n.depth), heading: target, moved: itself && !!tips[n.id], weight: n.w, load: n.load,
      bud: n.leaf ? Math.max(width * 0.8, trunkW * 0.016) : 0, stands: [] };
    limbs.push(limb);
    if (itself) { var own = tips[n.id], next = own && n.kids.length && middle(n.kids[0]);
      var early = limb.early = !!next && (next[0] - (s > 0 ? own.x1 : own.x0)) * s < 0;   // the limb that carries on has to go back: it leaves before the buildings, not in a hairpin after them
      if (early) limb.w1 = width * 0.5;
      var far = n.files.reduce(function (sum, f) { return sum + f.w + gap; }, 0), mid = limb.w0 + (limb.w1 - limb.w0) * len / (len + far), on = stretch(n, n.id, n.files, x3, y3, s, target, mid, limb.w1);
      limb.w1 = mid; limb.stands.push(on); x3 = on.p[on.p.length - 2]; y3 = on.p[on.p.length - 1];
      if (early) { q = curve(p, 0.8); d = along(p, 0.8); x3 = q[0]; y3 = q[1]; end = Math.atan2(d[0], -d[1]); } }
    else if (bears) [0, 1].forEach(function (k) {   // a bough to either side, the one a little above the other, each with every second building
      var files = n.files.filter(function (f, i) { return i % 2 === k; }); if (!files.length) return;
      var q = curve(p, k ? 0.5 : 0.72), d = along(p, k ? 0.5 : 0.72), dl = Math.sqrt(d[0] * d[0] + d[1] * d[1]) || 1, load = files.reduce(function (sum, f) { return sum + f.h; }, 0);
      var wa = Math.min(width * 0.7, thick(load)), away = width / 2 + 14 + wa, side = k ? -s : s, to = seat(n.id + "|" + k, q[0], q[0] + side * away, q[1] - away * 0.7, side);
      var on = stretch(n, n.id + "|" + k, files, to[0], to[1], to[2], Math.PI / 4, wa, wa * 0.5), l = Math.sqrt((to[0] - q[0]) * (to[0] - q[0]) + (to[1] - q[1]) * (to[1] - q[1]));
      var ux = 0.5 * d[0] / dl + 0.5 * to[2], uy = 0.5 * d[1] / dl - 0.2;
      on.lead = 1; on.p = [q[0], q[1], q[0] + ux * l * 0.45, q[1] + uy * l * 0.45, to[0] - to[2] * l * 0.4, to[1] + l * 0.4 * Math.tan(o.tilt * RAD)].concat(on.p); on.w.unshift(wa * 1.25);
      limb.stands.push(on); });
    var span = Math.min(0.75, 0.25 + 0.1 * sides), q, d, i, kid, klen, base = L0 * Math.pow(o.levelRatio, n.depth + 1);
    for (i = 0; i < n.kids.length; i++) {
      kid = n.kids[i]; klen = base * (o.shareFloor + (1 - o.shareFloor) * kid.w / n.w);
      if (!i) { place(kid, x3, y3, end, target, klen, 0); continue; }   // the heaviest carries straight on from the tip
      var phase = i * o.goldenAngle * RAD, side = Math.cos(phase) >= 0 ? 1 : -1;
      var turn = (o.angleBase + o.angleLean * Math.abs(Math.sin(phase)) + (hash(kid.id, "angle") - 0.5) * 2 * o.angleJitter) * RAD;
      if (Math.abs(target + side * turn) > o.maxHeading * RAD) side = -side;   // a limb that would aim below level grows on the upper side
      var t = 1 - span * (sides - i + 0.5) / sides; q = curve(p, t); d = along(p, t);   // the heavier a side limb, the lower on the parent
      klen *= 1 + (hash(kid.id, "length") - 0.5) * 2 * o.lengthJitter;
      place(kid, q[0], q[1], Math.atan2(d[0], -d[1]), clamp(target + side * turn, -o.maxHeading * RAD, o.maxHeading * RAD), klen, i);
    }
    return limb;
  }
  // Where the stretches have to be for none to overlap another: each pair that does is moved apart, sideways by half each while that is not far
  // more than the way up, or else the upper one up; those that still meet after a while go the shorter way, which settles them.
  function apart() {
    var boxes = stretches.map(function (r) { return { key: r.key, x: r.x0, w: r.x1 - r.x0, y: r.y1, h: r.y1 - r.y0, at: r.y, dx: 0, dy: 0 }; });
    for (var n = 0, any = true; any && n < o.apartMost; n++) { any = false;
      for (var i = 0; i < boxes.length; i++) for (var j = i + 1; j < boxes.length; j++) { var a = boxes[i], b = boxes[j];
        var left = a.x + a.dx + a.w / 2 <= b.x + b.dx + b.w / 2 ? a : b, right = left === a ? b : a, up = a.y + a.dy <= b.y + b.dy ? a : b, low = up === a ? b : a;
        var ox = left.x + left.dx + left.w + gap - right.x - right.dx, oy = up.y + up.dy + gap / 2 - (low.y + low.dy - low.h);
        if (ox <= 0.01 || oy <= 0.01) continue;
        any = true; if (ox < oy * (n < o.sidewaysFor ? o.apartSideways : 1)) { left.dx -= ox / 2; right.dx += ox / 2; } else up.dy -= oy; } }
    boxes.forEach(function (b) { tips[b.key] = { x0: b.x + b.dx, x1: b.x + b.dx + b.w, y: b.at + b.dy }; });
    return n;
  }
  var draw = function () { limbs = []; stretches = []; L0 = (houses ? o.trunkLengthBuildings : o.trunkLength) * Math.sqrt(top.w); trunkW = o.trunkRatio * L0; place(top, 0, 0, 0, 0, L0, 0); }, tries = 0;
  draw();
  if (stretches.length > 1) { tries = apart(); draw(); }

  var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, at = {}, buildings = [], housesAt = {}, windowsAt = {}, i, j;
  var grow = function (x, y, r) { if (x - r < x0) x0 = x - r; if (x + r > x1) x1 = x + r; if (y - r < y0) y0 = y - r; if (y + r > y1) y1 = y + r; };
  for (i = 0; i < limbs.length; i++) { var l = limbs[i], q = l.p; at[l.id] = i;
    for (j = 0; j < 8; j += 2) grow(q[j], q[j + 1], l.w0 / 2 + l.bud);
    for (j = 0; j < 8; j++) q[j] = r2(q[j]);
    l.width = r2(l.width); l.w0 = r2(l.w0); l.w1 = r2(l.w1); l.length = r2(l.length); l.base = r2(l.base); l.bud = r2(l.bud); l.heading = r2(l.heading / RAD); l.load = r2(l.load);
    l.stands = l.stands.map(function (s) { for (j = 0; j < s.p.length; j += 2) grow(s.p[j], s.p[j + 1], s.w[0] / 2);
      s.items.forEach(function (it) { grow(it.x - it.w / 2, it.y - it.h, 0); grow(it.x + it.w / 2, it.y, 0); buildings.push(it); });
      return { p: s.p.map(r2), w: s.w.map(r2), lead: s.lead, houses: s.items.map(function (it) { return it.id; }) }; }); }
  buildings.sort(function (a, b) { return a.y - b.y || (a.id < b.id ? -1 : 1); });   // drawn from the back to the front
  for (i = 0; i < buildings.length; i++) { housesAt[buildings[i].id] = i; for (k = 0; k < buildings[i].windows.length; k++) windowsAt[buildings[i].windows[k].id] = i; }
  var pad = Math.max(x1 - x0, y1 - y0) * 0.03 + 2;
  return { leaves: o.leaves, limbs: limbs, buildings: buildings, at: at, housesAt: housesAt, windowsAt: windowsAt, unit: bw, gap: r2(gap), trunk: r2(L0), rounds: tries,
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
// What of a limb is drawn: the curves, each as points and the widths at them. A stretch reaches only as far as the last building that stands, and a
// little on, so one that is still bare tells nothing; to the end where the limb that carries on from there stands.
function parts(L, i, see) {
  var l = L.limbs[i], out = [{ p: l.p, w: [l.w0, l.w1] }];
  l.stands.forEach(function (s) { var n = 0, whole = !s.lead && !l.early && L.limbs[i + 1] && L.limbs[i + 1].parent === l.id && see(L.limbs[i + 1].id);
    s.houses.forEach(function (id, k) { if (see(id)) n = s.lead + 2 * k + 2; });
    if (whole) n = s.w.length - 1; if (!n && s.lead) return;
    var p = s.p.slice(0, 2 + 6 * n), w = s.w.slice(0, n + 1);
    if (!s.lead) { p = l.p.concat(p.slice(2)); w.unshift(l.w0); }
    var m = p.length;
    if (!whole) { var x = p[m - 2], y = p[m - 1], dx = p[m - 2] - p[m - 4], dy = p[m - 1] - p[m - 3], dl = Math.sqrt(dx * dx + dy * dy) || 1, t = function (k) { p.push(x + dx / dl * k, y + dy / dl * k); }; t(3); t(6); t(9); w.push(w[w.length - 1] * 0.3); }
    if (s.lead) out.push({ p: p, w: w }); else out[0] = { p: p, w: w }; });
  return out;
}
// The shapes never change once laid out, so each is worked out once and kept with the layout, out of sight of JSON.
function shapes(L) {
  if (L._d) return L._d;
  var dp = L.box.w > 1500 ? 1 : 10, f = function (v) { return String(Math.round(v * dp) / dp); }, limbs = {}, houses = [], i;
  var ribbon = function (part) {   // a curve with its widths as an outline: up the one side and back down the other
    var p = part.p, w = part.w, one = "", two = "";
    for (var j = 0; j < w.length - 1; j++) { var q = p.slice(6 * j, 6 * j + 8), a = w[j] / 2, d = w[j + 1] / 2, b = a + (d - a) / 3, c = a + (d - a) * 2 / 3;
      var ax = q[2] - q[0], ay = q[3] - q[1], al = Math.sqrt(ax * ax + ay * ay) || 1, bx = q[6] - q[4], by = q[7] - q[5], bl = Math.sqrt(bx * bx + by * by) || 1;
      var nx = -ay / al, ny = ax / al, mx = -by / bl, my = bx / bl;
      one += (j ? "" : "M" + f(q[0] + nx * a) + " " + f(q[1] + ny * a)) + "C" + f(q[2] + nx * b) + " " + f(q[3] + ny * b) + " " + f(q[4] + mx * c) + " " + f(q[5] + my * c) + " " + f(q[6] + mx * d) + " " + f(q[7] + my * d);
      two = (j < w.length - 2 ? "" : "L" + f(q[6] - mx * d) + " " + f(q[7] - my * d)) + "C" + f(q[4] - mx * c) + " " + f(q[5] - my * c) + " " + f(q[2] - nx * b) + " " + f(q[3] - ny * b) + " " + f(q[0] - nx * a) + " " + f(q[1] - ny * a) + two; }
    return one + two + "Z"; };
  var limb = function (i, see) { var all = parts(L, i, see), key = i + ":" + all.map(function (x) { return x.w.length; }).join(); return limbs[key] || (limbs[key] = all.map(ribbon).join("")); };
  for (i = 0; i < L.buildings.length; i++) { var o = L.buildings[i].outline, s = "M" + f(o[0]) + " " + f(o[1]);
    for (var j = 2; j < o.length; j += 2) s += "L" + f(o[j]) + " " + f(o[j + 1]);
    houses.push(s + "Z"); }
  Object.defineProperty(L, "_d", { value: { limb: limb, houses: houses, f: f }, enumerable: false });
  return L._d;
}

/* opts: visible   which ids to draw (a Set, an array, a function or nothing for all); positions never depend on this
         highlight an id: that node and every limb down to the root get the class llw-hi and are drawn last
         label     function (id) -> text for the <title> of a limb or building
         classOf   function (id) -> extra class names for that node's limb, bud or building
         fresh     an id drawn with the class llw-new, about the point where that piece grows from
                   and a window has light when the id is among them, and is dark and without a name when not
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
  var wood = "", buds = "", last = "", houses = "", b = L.box;
  for (i = 0; i < L.buildings.length; i++) { var h = L.buildings[i]; if (!see(h.id)) continue;
    var dark = "", light = "";
    for (var j = 0; j < h.windows.length; j++) { var wi = h.windows[j], q = "M" + f(wi.x) + " " + f(wi.y) + "h" + f(wi.w) + "v" + f(wi.h) + "h" + f(-wi.w) + "z";
      if (see(wi.id)) light += '<path class="' + cls("llw-win llw-lit", wi.id) + '" data-id="' + esc(wi.id) + '" d="' + q + '">' + title(wi.id) + "</path>"; else dark += q; }
    houses += '<g class="' + cls("llw-building", h.id) + '" data-id="' + esc(h.id) + '"' + (h.id === opts.fresh ? from(h.x, h.y) : "") + ">" + title(h.id) + '<path class="llw-wall" d="' + d.houses[i] + '"/>' +
      (dark ? '<path class="llw-win" d="' + dark + '"/>' : "") + light + '<rect class="llw-door" x="' + f(h.door.x) + '" y="' + f(h.door.y) + '" width="' + f(h.door.w) + '" height="' + f(h.door.h) + '"/></g>'; }
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i]; id = l.id; if (!see(id)) continue;
    var one = '<path class="' + cls("llw-limb", id) + '" data-id="' + esc(id) + '" d="' + d.limb(i, see) + '"' + (id === opts.fresh ? from(l.p[0], l.p[1]) : "") + ">" + title(id) + "</path>";
    if (hi[id]) last += one; else wood += one;
    if (l.bud) buds += '<circle class="' + cls("llw-bud", id) + '" data-id="' + esc(id) + '" cx="' + f(l.p[6]) + '" cy="' + f(l.p[7]) + '" r="' + f(l.bud) + '"' + (id === opts.fresh ? from(l.p[0], l.p[1]) : "") + "/>"; }
  var inner = '<g class="llw-wood">' + wood + last + "</g><g>" + buds + "</g>" + houses;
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
  for (i = 0; i < L.limbs.length; i++) { var l = L.limbs[i]; if (!see(l.id)) continue;
    parts(L, i, see).forEach(function (part) { for (j = 0; j < part.w.length - 1; j++) { var p = part.p.slice(6 * j, 6 * j + 8);
      for (t = 0.2; t <= 1.001; t += 0.2) { var u = 1 - t, px = u * u * u * p[0] + 3 * u * u * t * p[2] + 3 * u * t * t * p[4] + t * t * t * p[6] - x,
          py = u * u * u * p[1] + 3 * u * u * t * p[3] + 3 * u * t * t * p[5] + t * t * t * p[7] - y, dd = Math.max(0, Math.sqrt(px * px + py * py) - l.width / 2);
        dd *= dd; if (dd < most) { most = dd; best = l.id; } } } }); }
  return best;
}

var CSS = ".llw-limb{fill:var(--llw-wood,#5a4a3c);stroke:var(--llw-wood,#5a4a3c);stroke-width:.7px;stroke-linejoin:round;vector-effect:non-scaling-stroke}" +
  ".llw-bud{fill:var(--llw-bud,var(--llw-wood,#5a4a3c))}" +
  ".llw-wall{fill:var(--llw-building,#e6dcc8);stroke:var(--llw-line,#5a4a3c);stroke-width:1px;stroke-linejoin:round;vector-effect:non-scaling-stroke}" +
  ".llw-door{fill:var(--llw-door,#9a4a32)}.llw-win{fill:var(--llw-line,#5a4a3c)}.llw-lit{fill:var(--llw-light,#e8c170)}" +
  ".llw-limb.llw-hi{fill:var(--llw-highlight,#b5651d);stroke:var(--llw-highlight,#b5651d)}.llw-bud.llw-hi{fill:var(--llw-highlight,#b5651d)}" +
  ".llw-building.llw-hi .llw-wall{stroke:var(--llw-highlight,#b5651d);stroke-width:2.5px}.llw-paper{fill:var(--llw-paper,none)}";

var LLW = { DEFAULTS: DEFAULTS, CSS: CSS, hash: hash, layout: layout, render: render, hit: hit, pathTo: pathTo, tower: tower };
if (typeof module !== "undefined" && module.exports) module.exports = LLW;
else root.LLW = LLW;
})(typeof globalThis !== "undefined" ? globalThis : this);
