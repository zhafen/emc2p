// The registry data viewer: logic and markup only, no style.
//
// One drill-down over a registry's entities (the selected path stacked at
// the top, the current entity's children listed below it as cards), every
// component row of each entity, and a component filter that keeps only the
// entities holding every selected type. how_tree.html builds its views on
// these pieces (the World registry tab of the topics page is one), and
// mount() puts the same viewer into any element of another page, such as
// story-simulator's world viewer, whose own CSS styles the class names used
// here: step, depth, body, name, q, meta, loc, desc, more, kwrap, kid,
// count, fnote, filterbar, flabel, chip, fclear, fstat, comp, crow, f, fk,
// fv, label, empty, searchbox, search, results, res, crumb, hist, stat.
//
// A tree is {root, nodes: {id: {name, children, components: {type: [row]},
// description, location, ...}}, child_noun, filters}. A timed tree
// (treeFromRows) holds each node's rows as {type: [[time or null, fields]]}
// instead, and mount() shows them as of a world time: every row recorded by
// then, a current-value type (one of tree.collapse) cut to its latest row,
// as the save's collapsed world/ export does; or, with "all history", every
// row recorded by then.
//
// Components
// ----------
// - how: How is a registry's data browsed entity by entity, the same in every page that shows it?
// - how_parent: emc2p_drilldown_trees
const DataViewer = (() => {
  const EPS = 1e-6;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const color = d => `var(--d${d % 7})`;
  const plural = (k, w) => `${k} ${w}${k === 1 ? '' : 's'}`;
  // Docstrings hard-wrap lines; reflow each paragraph, keeping paragraph breaks.
  const reflow = s => (s || '').trim().split(/\n\s*\n/).map(p => p.replace(/\s+/g, ' ')).join('\n\n');
  // Summary: the first sentence (or first paragraph, if shorter).
  const firstPara = s => { const p = reflow(s).split('\n\n')[0], m = p.match(/^[\s\S]*?[.!?](?=\s|$)/); return (m ? m[0] : p).trim(); };
  const val = v => typeof v === 'object' ? JSON.stringify(v) : String(v);

  // Each node lives in one place: under the parent on its shortest route from the root (first in
  // breadth-first order). Its other parents list it as a link (LINKS) that jumps to that home instead.
  function index(N, ROOT) {
    const parent = {}, size = {}, seenB = new Set([ROOT]), queue = [ROOT];
    while (queue.length) { const id = queue.shift(); for (const c of N[id].children) if (!seenB.has(c)) { seenB.add(c); parent[c] = id; queue.push(c); } }
    Object.entries(N).forEach(([id, n]) => n.children.forEach(c => { if (!(c in parent) && c !== ROOT) parent[c] = id; }));
    const KIDS = {}, LINKS = {};
    Object.entries(N).forEach(([id, n]) => { KIDS[id] = n.children.filter(c => parent[c] === id); LINKS[id] = n.children.filter(c => parent[c] !== id); });
    const pathTo = id => { const p = [id]; while (parent[p[0]]) p.unshift(parent[p[0]]); return p; };
    const sizeOf = id => size[id] ??= 1 + KIDS[id].reduce((t, c) => t + sizeOf(c), 0);
    return { parent, KIDS, LINKS, pathTo, sizeOf };
  }

  // Component filter. A node's types are its component types, plus "description" when it has one
  // (shown above the components rather than among them).
  const typesOf = n => [...Object.keys(n.components || {}), ...(n.description ? ['description'] : [])];
  // Per type, how many nodes hold it; the nodes holding every selected type (MATCH); those and their ancestors (SHOWN).
  function filterState(N, ROOT, FILT, pathTo) {
    const ids = Object.keys(N).filter(id => id !== ROOT), counts = {};
    ids.forEach(id => new Set(typesOf(N[id])).forEach(t => { counts[t] = (counts[t] || 0) + 1; }));
    const MATCH = FILT.size ? new Set(ids.filter(id => { const ts = new Set(typesOf(N[id])); return [...FILT].every(t => ts.has(t)); })) : null;
    const SHOWN = MATCH && new Set([...MATCH].flatMap(pathTo));
    return { ids, counts, MATCH, SHOWN };
  }
  const filterBarHtml = ({ ids, counts, MATCH, SHOWN }, FILT, ROOT) => '<span class="flabel">Has component:</span>' +
    Object.keys(counts).sort().map(t => `<button class="chip" data-filter="${esc(t)}" aria-pressed="${FILT.has(t)}" title="${plural(counts[t], 'node')} with ${esc(t)}">${esc(t)}<b>${counts[t]}</b></button>`).join('') +
    (FILT.size ? '<button class="fclear" data-fclear>Clear</button>' : '') +
    `<span class="fstat" aria-live="polite">${FILT.size ? `Showing ${MATCH.size} of ${ids.length} with ${[...FILT].map(esc).join(' AND ')}${SHOWN.size - (SHOWN.has(ROOT) ? 1 : 0) > MATCH.size ? ' (plus the nodes above them)' : ''}`
      : `${ids.length} nodes · select components to show only nodes with all of them (AND)`}</span>`;
  // A click on the filter bar: a chip toggles its type, Clear drops them all. True if the selection changed.
  function filterClick(e, FILT) {
    const c = e.target.closest('[data-filter]'), x = e.target.closest('[data-fclear]');
    if (!c && !x) return false;
    if (x) FILT.clear(); else FILT.has(c.dataset.filter) ? FILT.delete(c.dataset.filter) : FILT.add(c.dataset.filter);
    return true;
  }

  // Component rows: one block of fields per row, one collapsible group per type.
  const fieldsHtml = r => Object.entries(r).map(([k, v]) => `<div class="f"><span class="fk">${esc(k)}</span><span class="fv">${esc(val(v))}</span></div>`).join('');
  const rowsHtml = rows => rows.map(r => `<div class="crow">${fieldsHtml(r)}</div>`).join('');
  const compHtml = (t, rows, open = false, body = rowsHtml(rows), attrs = '') =>
    `<details class="comp"${open ? ' open' : ''}${attrs}><summary>${esc(t)}${rows.length > 1 ? ` · ${rows.length}` : ''}</summary>${body}</details>`;
  // A node's description: its first sentence, or all of it once "Show more" is pressed.
  const descHtml = (id, n, expanded) => n.description
    ? `<p class="desc">${esc(expanded ? reflow(n.description) : firstPara(n.description))}</p>` +
      (firstPara(n.description) !== reflow(n.description) ? `<button class="more" data-more="${id}">${expanded ? 'Show less' : 'Show more'}</button>` : '')
    : '';

  // One row of the selected path; `detail` (the current node's facts) shows only on the current row.
  const stepHtml = ({ depth: d, current: isCur, cls = '', name, q, detail = '', after = '' }) =>
    `<li><div class="step${isCur ? ' current' : ''}${cls}" style="--c:${color(d)}" ${isCur ? 'aria-current="true"' : `role="button" tabindex="0" data-go="${d}"`}>
      <span class="depth">${d}</span>
      <span class="body">
        <span class="name">${name}</span>
        ${q ? `<span class="q">${esc(q)}</span>` : ''}
        ${isCur ? detail : ''}
      </span>${after}</div></li>`;
  // One child card; `miss` marks a node kept only because matches of the filter lie below it.
  const kidHtml = ({ id, depth: d, wrapCls = '', cls = '', name, q, meta = '', miss = false, children = 0, below = 0, after = '' }) =>
    `<div class="kwrap${wrapCls}"><button class="kid${cls}${miss ? ' fmiss' : ''}" style="--c:${color(d)}" data-id="${id}">
      <span><span class="name">${name}</span>
        ${q ? `<span class="q">${esc(q)}</span>` : ''}
        ${meta}${miss ? '<span class="fnote">doesn’t match · holds matches below</span>' : ''}</span>
      ${children ? `<span class="count" title="${below} nodes below">${children} ›</span>` : ''}
    </button>${after}</div>`;

  // Search: every word must appear in a node's text; at most 30 hits.
  const searchText = (n, label) => (label + ' ' + n.name + ' ' + (n.question || '') + ' ' + (n.location || '') + ' ' + (n.description || '') + ' ' + JSON.stringify(n.components || {})).toLowerCase();
  const searchHits = (ALL, q, shown) => q ? ALL.filter(([id, t]) => shown(id) && q.split(/\s+/).every(w => t.includes(w))).slice(0, 30).map(([id]) => id) : [];
  const resultHtml = (id, name, crumb, hl) => `<button class="res${hl ? ' hl' : ''}" role="option" data-hit="${id}"><span>${esc(name)}</span>
    <span class="crumb">${esc(crumb)}</span></button>`;

  // Rows as of world time t: those recorded by then (or with no time); a type in `collapse` cut to its
  // latest row (ties: the later one written), unless `all`. Each row's time goes back in as its `time` field.
  function asOf(rows, t, collapse, all) {
    const out = {};
    for (const [type, list] of Object.entries(rows)) {
      let rs = list.filter(([x]) => x === null || x <= t + EPS);
      if (!all && collapse.has(type) && rs.length > 1) rs = [rs.reduce((b, r) => (r[0] ?? -Infinity) >= (b[0] ?? -Infinity) ? r : b)];
      if (rs.length) out[type] = rs.map(([x, f]) => x === null ? f : { ...f, time: x });
    }
    return out;
  }
  // A timed tree from flat rows [entity, type, time or null, fields]: one node per entity, under one root.
  // `born` ({entity: time}) hides an entity before then; otherwise it appears with its first timed row.
  function treeFromRows(rows, { name = 'registry', description = null, location = null, collapse = [], born = {}, child_noun = 'node' } = {}) {
    const ROOT = '__tree_root__', nodes = { [ROOT]: { name, description, location, children: [], rows: {}, born: null } };
    for (const [e, type, t, fields] of rows) {
      let n = nodes[e];
      if (!n) { n = nodes[e] = { name: e, children: [], rows: {}, born: born[e] ?? null, location: null }; nodes[ROOT].children.push(e); }
      (n.rows[type] ??= []).push([t, fields]);
      if (t !== null && !(e in born) && (n.born === null || t < n.born)) n.born = t;
    }
    return { root: ROOT, nodes, child_noun, filters: ['component'], collapse, timed: true };
  }
  // The nodes of a timed tree as of t: entities born by then, with their rows then, each description pulled out of its rows.
  function nodesAt(tree, t, all) {
    const collapse = new Set(tree.collapse || []), N = {};
    for (const [id, n] of Object.entries(tree.nodes)) {
      if (n.born !== null && n.born > t + EPS) continue;
      const components = asOf(n.rows, t, collapse, all), desc = components.description;
      delete components.description;
      const d = desc && desc[desc.length - 1];
      N[id] = { ...n, components, description: n.description ?? (d ? val(d.value ?? d) : null) };
    }
    for (const n of Object.values(N)) n.children = n.children.filter(c => c in N);
    return N;
  }

  // The viewer, inside `el`: filter, search, the path, the children. A timed tree follows setTime(t).
  // opts.timeLabel(t) names a world time; opts.label(id, node) names a node.
  function mount(el, tree, opts = {}) {
    const ROOT = tree.root, NOUN = tree.child_noun || 'node', timed = !!tree.timed;
    const label = opts.label || ((id, n) => n.name), timeLabel = opts.timeLabel || (t => 'time ' + t);
    const TIMES = timed ? [...new Set(Object.values(tree.nodes).flatMap(n => [n.born, ...Object.values(n.rows).flat().map(r => r[0])]).filter(x => x !== null))].sort((a, b) => a - b) : [];
    let T = Infinity, all = false, key = null, N = tree.nodes, ix, ALL, st, path = [ROOT], hits = [], hl = 0;
    const FILT = new Set(), expanded = new Set(), opened = new Set();
    el.innerHTML = `<div class="filterbar" role="group" aria-label="Filter by component"></div>
      <div class="searchbox"><input class="search" type="search" placeholder="Find any entity by name or field…" autocomplete="off" role="combobox" aria-expanded="false" aria-label="Find an entity"><div class="results" role="listbox"></div></div>
      ${timed ? '<button class="hist" type="button" aria-pressed="false">Show all history</button>' : ''}<p class="stat" aria-live="polite"></p>
      <ol class="path" aria-label="Selected path"></ol><div class="label kidslabel"></div><div class="kids"></div>`;
    const $ = s => el.querySelector(s), search = $('.search'), results = $('.results');
    const shown = id => !st.SHOWN || st.SHOWN.has(id);
    function rebuild() {
      if (timed) N = nodesAt(tree, T, all);
      ix = index(N, ROOT);
      ALL = Object.entries(N).map(([id, n]) => [id, searchText(n, label(id, n))]);
      st = filterState(N, ROOT, FILT, ix.pathTo);
      // Keep the selected path while it still exists; else the deepest of it that does.
      if (!path.every((id, i) => id in N && (!i || ix.parent[id] === path[i - 1]))) path = ix.pathTo(path.filter(id => id in N).pop() ?? ROOT);
    }
    const detail = id => {
      const n = N[id];
      return `${n.location ? `<span class="meta"><span class="loc">${esc(n.location)}</span></span>` : ''}${descHtml(id, n, expanded.has(id))}` +
        Object.entries(n.components || {}).map(([t, rows]) => compHtml(t, rows, opened.has(id + '\n' + t), rowsHtml(rows), ` data-comp="${esc(t)}"`)).join('');
    };
    function render() {
      const cur = path[path.length - 1];
      $('.filterbar').innerHTML = filterBarHtml(st, FILT, ROOT);
      const rows = Object.values(N).reduce((s, n) => s + Object.values(n.components || {}).reduce((a, r) => a + r.length, 0), 0), ents = Object.keys(N).length - 1;
      $('.stat').textContent = timed ? `${ents} entit${ents === 1 ? 'y' : 'ies'} · ${plural(rows, 'row')} · ${all ? 'every row recorded' : 'current rows'} as of ${timeLabel(T)}` : '';
      const h = $('.hist'); if (h) { h.setAttribute('aria-pressed', all); h.textContent = all ? 'Showing all history' : 'Show all history'; }
      $('.path').innerHTML = path.map((id, d) => stepHtml({ depth: d, current: d === path.length - 1, name: esc(label(id, N[id])), detail: detail(id) })).join('');
      const kids = ix.KIDS[cur].filter(shown), d = path.length;
      $('.kidslabel').textContent = kids.length ? `${kids.length} ${NOUN}${kids.length > 1 ? 's' : ''} · level ${d}` : '';
      $('.kids').innerHTML = kids.length ? kids.map(id => kidHtml({ id: esc(id), depth: d, name: esc(label(id, N[id])), miss: !!st.MATCH && !st.MATCH.has(id),
        children: N[id].children.length, below: ix.sizeOf(id) - 1 })).join('')
        : `<div class="empty">${!ix.KIDS[cur].length ? 'Nothing further below this node.' : 'Nothing below this node has every selected component.'}</div>`;
    }
    function go(p) { path = p; render(); const c = $('.step.current'); if (c && opts.scroll !== false) c.scrollIntoView({ block: 'nearest' }); }
    function showResults() {
      const q = search.value.trim().toLowerCase();
      hits = searchHits(ALL, q, shown); hl = 0;
      results.innerHTML = hits.map((id, i) => resultHtml(id, label(id, N[id]), ix.pathTo(id).slice(1, -1).map(p => label(p, N[p])).join(' › ') || 'top level', i === hl)).join('') ||
        (q ? '<div class="res" aria-disabled="true">No matches</div>' : '');
      results.classList.toggle('open', !!q); search.setAttribute('aria-expanded', !!q);
    }
    const pick = id => { search.value = ''; showResults(); go(ix.pathTo(id)); };
    search.addEventListener('input', showResults);
    search.addEventListener('keydown', e => {
      if (e.key === 'Escape') { search.value = ''; showResults(); }
      if (!hits.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); hl = (hl + (e.key === 'ArrowDown' ? 1 : hits.length - 1)) % hits.length;
        results.querySelectorAll('.res').forEach((r, i) => r.classList.toggle('hl', i === hl)); }
      if (e.key === 'Enter') { e.preventDefault(); pick(hits[hl]); }
    });
    el.addEventListener('click', e => {
      if (!e.target.closest('.searchbox')) { results.classList.remove('open'); search.setAttribute('aria-expanded', false); }
      const r = e.target.closest('[data-hit]'); if (r) return pick(r.dataset.hit);
      if (filterClick(e, FILT)) { st = filterState(N, ROOT, FILT, ix.pathTo); return render(); }
      if (e.target.closest('.hist')) return api.setAll(!all);
      const k = e.target.closest('[data-id]'); if (k) return go([...path, k.dataset.id]);
      const s = e.target.closest('[data-go]'); if (s) return go(path.slice(0, +s.dataset.go + 1));
      const m = e.target.closest('[data-more]'); if (m) { const id = m.dataset.more; expanded.has(id) ? expanded.delete(id) : expanded.add(id); render(); }
    });
    el.addEventListener('keydown', e => {
      const s = e.target.closest && e.target.closest('[data-go]');
      if (s && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); go(path.slice(0, +s.dataset.go + 1)); }
    });
    // An opened component group stays open as the time moves.
    el.addEventListener('toggle', e => { const d = e.target; if (!d.matches || !d.matches('details.comp')) return;
      const k = path[path.length - 1] + '\n' + d.dataset.comp; d.open ? opened.add(k) : opened.delete(k); }, true);
    const api = {
      // Show the data as of world time t; redrawn only when that changes which rows are shown. True if redrawn.
      setTime(t) {
        T = t; let lo = 0, hi = TIMES.length; while (lo < hi) { const m = (lo + hi) >> 1; if (TIMES[m] <= t + EPS) lo = m + 1; else hi = m; }
        const k = lo + '|' + all; if (k === key) return false; key = k; rebuild(); render(); return true;
      },
      // Every row recorded by the time (on), or only current rows (off).
      setAll(on) { all = !!on; key = null; return api.setTime(T); },
      get path() { return path; }, get nodes() { return N; },
      go: id => { if (N[id]) go(ix.pathTo(id)); },
    };
    rebuild(); render();
    return api;
  }

  return { esc, color, plural, reflow, firstPara, val, index, typesOf, filterState, filterBarHtml, filterClick, fieldsHtml, rowsHtml, compHtml,
    descHtml, stepHtml, kidHtml, searchText, searchHits, resultHtml, asOf, treeFromRows, nodesAt, mount };
})();
