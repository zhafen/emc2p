// The registry data viewer: logic and markup only, no style.
//
// One drill-down over a registry's entities (the selected path stacked at
// the top, the current entity's children listed below it as cards), every
// component row of each entity, and a component filter that keeps only the
// entities holding every selected type. how_tree.html builds its views on
// these pieces (the World registry tab of the topics page is one), and
// mount() puts the same viewer into any element of another page, such as
// a downstream project's, whose own CSS styles the class names used
// here: step, depth, body, name, q, meta, loc, desc, more, clamp, kwrap,
// kid, count, fnote, filterbar, flabel, chip, fclear, fstat, label, empty,
// searchbox, search, results, res, crumb, hist, stat, copy, copied, byhand;
// pic; and for components csec (also comp: one section per type), crows (its boxes), cbox (also
// crow: one box per component), clabel, hint, main, f, long, fk, fv, none.
//
// An entity is a container of uniform component boxes: every component has
// the same parts (a label, its main text, its other fields, a copy button),
// and what sets one apart is its style (tree.component_styles, resolved per
// row as `_style` by component_styles.py), never code here.
//
// A tree is {root, nodes: {id: {name, children, components: {type: [row]},
// description, location, ...}}, child_noun, rules}. A timed tree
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
  // A row's fields, without the values about the row itself (``_index``, ``_style``, ...).
  const fieldsOf = r => Object.entries(r).filter(([k]) => !k.startsWith('_'));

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

  // A view's rules (tree.rules, component_styles.py) with a `filter` are its filters: `only` keeps the nodes
  // holding a component that the rule matches (every selected rule, when several are), `hide` drops a node once
  // all of that type here and below matches. Type "*" stands for one rule per component type.
  const typesOf = n => Object.keys(n.components || {});
  const rowsOf = (n, type) => (n.components || {})[type] || [];
  // Same test as component_styles.py's _matches: an empty or absent field counts as null.
  const meets = (row, when) => Object.entries(when || {}).every(([f, want]) => [].concat(want).includes(row[f] === '' ? null : row[f] ?? null));
  // For the selected labels `ON`: every filter with the nodes it matches (`hits`), the matches of the selection
  // (MATCH), and what stays visible, those and their ancestors (SHOWN); both null when nothing narrows the view.
  // `narrow(keep)` gives the same for the selected rules that `keep` accepts. DROPPED are the nodes an `own` hide filter drops.
  function filterState(N, ROOT, rules, ON, pathTo, rows = (id, type) => rowsOf(N[id], type)) {
    const ids = Object.keys(N).filter(id => id !== ROOT), above = list => new Set([...list].flatMap(pathTo));
    const any = rules.some(r => r.type === '*'), named = rules.filter(r => r.filter && r.type !== '*');
    // A selected type stays listed while no node has it (a timed tree, before its first row).
    const types = any ? [...new Set([...ids.flatMap(id => typesOf(N[id])), ...[...ON].filter(k => !named.some(r => r.label === k))])].sort() : [];
    const filters = [...named, ...types.map(type => ({ type, label: type, filter: 'only' }))]
      .map(r => ({ ...r, hits: new Set(ids.filter(id => rows(id, r.type).some(row => meets(row, r.when)))), some: ids.some(id => rows(id, r.type).length) }));
    const narrow = (keep = () => true) => {
      const on = filters.filter(r => ON.has(r.label) && keep(r)), only = on.filter(r => r.filter === 'only'), gone = new Set(), DROPPED = new Set();
      on.filter(r => r.filter === 'hide').forEach(r => {
        const left = above(ids.filter(id => !r.hits.has(id) && (r.own || rows(id, r.type).length)));
        (r.own ? r.hits : above(r.hits)).forEach(id => { if (!left.has(id)) { gone.add(id); if (r.own) DROPPED.add(id); } });
      });
      const MATCH = only.length ? new Set(ids.filter(id => !gone.has(id) && only.every(r => r.hits.has(id)))) : null;
      return { MATCH, DROPPED, SHOWN: MATCH ? above(MATCH) : gone.size ? new Set(ids.filter(id => !gone.has(id))) : null };
    };
    return { ids, any, filters, narrow, ...narrow() };
  }
  // A filter nothing matches is left out, unless it is selected or there could be something to hide.
  const filterBarHtml = ({ ids, any, filters, MATCH, SHOWN }, ON, ROOT) => (any ? '<span class="flabel">Has component:</span>' : '') +
    filters.filter(r => r.hits.size || ON.has(r.label) || (r.filter === 'hide' && r.some))
      .map(r => `<button class="chip" data-filter="${esc(r.label)}" aria-pressed="${ON.has(r.label)}"${r.tone ? ` data-tone="${r.tone}"` : ''} title="${plural(r.hits.size, 'node')}">${esc(r.label)}<b>${r.hits.size}</b></button>`).join('') +
    (ON.size ? '<button class="fclear" data-fclear>Clear</button>' : '') +
    (MATCH ? `<span class="fstat" aria-live="polite">Showing ${MATCH.size} of ${ids.length} with ${filters.filter(r => r.filter === 'only' && ON.has(r.label)).map(r => esc(r.label)).join(' AND ')}${!filters.some(r => r.flat && ON.has(r.label)) && SHOWN.size - (SHOWN.has(ROOT) ? 1 : 0) > MATCH.size ? ' (plus the nodes above them)' : ''}</span>`
      : any ? `<span class="fstat" aria-live="polite">${ids.length} nodes · select components to show only nodes with all of them (AND)</span>` : '');
  // A click on the filter bar: a chip toggles its filter, Clear drops them all. True if the selection changed.
  function filterClick(e, ON) {
    const c = e.target.closest('[data-filter]'), x = e.target.closest('[data-fclear]');
    if (!c && !x) return false;
    if (x) ON.clear(); else ON.has(c.dataset.filter) ? ON.delete(c.dataset.filter) : ON.add(c.dataset.filter);
    return true;
  }

  // Join lines that were wrapped by hand, keeping paragraphs, lists and short lines.
  const unwrap = s => String(s).trim().replace(/(\S[^\n]{55,})\n(?=[^\s*\u2022-])(?!\d+[.)] )/g, '$1 ');
  // TeX as MathML, through Temml when the page holds it (inlined only when its data has math), else the TeX as code.
  const texHtml = (tex, display) => {
    const T = typeof temml !== 'undefined' ? temml : null;
    if (T) try { return `<span class="${display ? 'mathd' : 'mathi'}">${T.renderToString(tex, { displayMode: display, throwOnError: true })}</span>`; }
    catch (e) { /* shown as its TeX below */ }
    return `<code class="tex">${esc(display ? `$$${tex}$$` : `$${tex}$`)}</code>`;
  };
  // Light Markdown with math, as safe HTML: paragraphs (blank lines), "- " lists, **bold**, *italic*, `code`,
  // $$display$$ and $inline$ math. Only text this function escaped (and Temml's MathML) reaches the page.
  // A `$` is math only when paired in one paragraph, the opening one followed and the closing one preceded by
  // a non-space and not followed by a digit, so "$5 or $10" and "$HOME" stay text; `\$` is a plain dollar.
  // `inline` gives one run of text (line breaks as <br>), without paragraphs or lists.
  const MATH_D = /\$\$((?:(?!\n[ \t]*\n)[^$])+?)\$\$/g;
  const MATH_I = /(?<![\\$])\$(?![\s${]|[A-Z_][A-Z0-9_]+\b)((?:[^$\n]|\n(?![ \t]*\n))*?[^\s$\\])\$(?![\d$])/g;
  const richText = (str, inline = false) => {
    const keep = [], hold = (h, block) => { keep.push(h); return block ? `\u0001${keep.length - 1}\u0001` : `\u0000${keep.length - 1}\u0000`; };
    let t = String(str ?? '').replace(/[\u0000\u0001]/g, '')
      .replace(/`([^`\n]+)`/g, (_, c) => hold(`<code>${esc(c)}</code>`))
      .replace(MATH_D, (_, m) => hold(texHtml(m.trim(), true), true))
      .replace(MATH_I, (_, m) => hold(texHtml(m, false)))
      .replace(/\\\$/g, () => hold('$'));
    const span = s => s.replace(/\*\*(?=\S)([\s\S]+?)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[\s(])\*(?=[^\s*])([^*]*?[^\s*])\*(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');
    // Lines of one paragraph: a break between text lines, none beside display math (already its own line).
    const lines = ls => ls.map(span).reduce((a, l, i) => i && !/^\u0001\d+\u0001$/.test(l) && !/^\u0001\d+\u0001$/.test(ls[i - 1]) ? `${a}<br>${l}` : a + l, '');
    const item = /^\s*(?:[-*\u2022]|\d+[.)])\s+/;
    const block = p => {
      const out = []; let run = [], list = null;
      const flush = () => { if (run.length) out.push(`<p>${lines(run)}</p>`); run = []; };
      const end = () => { if (list) out.push(`<${list.tag}>${list.items.map(x => `<li>${lines(x)}</li>`).join('')}</${list.tag}>`); list = null; };
      for (const l of p.split('\n')) {
        const m = l.match(item);
        if (m) { flush(); const tag = /\d/.test(m[0]) ? 'ol' : 'ul'; if (!list || list.tag !== tag) { end(); list = { tag, items: [] }; } list.items.push([l.slice(m[0].length)]); }
        else if (list && /^\s+\S/.test(l)) list.items[list.items.length - 1].push(l.trim());
        else { end(); run.push(l); }
      }
      flush(); end(); return out.join('');
    };
    t = esc(t.trim());
    const html = inline ? lines(t.split('\n')) : t.split(/\n[ \t]*\n/).map(block).join('');
    return html.replace(/[\u0000\u0001](\d+)[\u0000\u0001]/g, (_, i) => keep[+i]);
  };
  // Whether `str` holds math richText would typeset.
  const hasMath = str => { const s = String(str ?? ''); MATH_D.lastIndex = MATH_I.lastIndex = 0;
    const r = MATH_D.test(s) || MATH_I.test(s.replace(MATH_D, '')); MATH_D.lastIndex = MATH_I.lastIndex = 0; return r; };
  // A long text is cut to its first lines until "Show more"; `key` (in the set `expanded`) remembers the ones opened.
  // A `rich` one is shown as richText (Markdown and math) instead of plain lines.
  const longText = (cls, key, text, expanded, rich = false) => {
    const t = unwrap(text), cut = t.length > 900, on = expanded.has(key);
    return `<div class="${cls}${rich ? ' rich' : ''}${cut && !on ? ' clamp' : ''}">${rich ? richText(t) : esc(t)}</div>` + (cut ? `<button type="button" class="more" data-more="${esc(key)}" aria-expanded="${on}">Show ${on ? 'less' : 'more'}</button>` : '');
  };
  // "Show more"/"Show less" pressed: toggled in place, so opened sections stay open.
  function toggleMore(m, expanded) {
    const key = m.dataset.more, on = !expanded.delete(key); if (on) expanded.add(key);
    m.previousElementSibling.classList.toggle('clamp', !on); m.textContent = `Show ${on ? 'less' : 'more'}`; m.setAttribute('aria-expanded', on);
  }
  // A node's description when no component holds it (e.g. a made-up root).
  const descHtml = (id, n, expanded) => n.description && !(n.components || {}).description ? longText('desc', `${id}-desc`, n.description, expanded) : '';

  // "Copy": an entity's path (`path`; none in older tree data or on made-up roots), or with `index` one
  // component's: the path, "#" and its component_index. A component without an index has no button.
  const copyBtn = (path, name, index, type) => !path || (type && index === undefined) ? '' : `<button type="button" class="copy" data-copy="${esc(path + (type ? '#' + index : ''))}" ` +
    `aria-label="Copy ${type ? `component path of ${esc(type)} ${index} on` : 'entity path of'} ${esc(name)}" title="${esc(path + (type ? '#' + index : ''))}">` +
    '<svg class="bmi" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 9h11v12H9zM5 15H4V3h11v2"/></svg><svg class="bmi tick" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12.5l5.5 5.5L20 7"/></svg></button>';
  // The older way to copy, for pages (e.g. in a sandboxed frame) refused the clipboard API.
  function copyBySelection(text) {
    const t = document.createElement('textarea'), was = document.activeElement;
    t.value = text; t.readOnly = true; t.style.cssText = 'position:fixed;top:0;left:0;opacity:0;font-size:16px';
    document.body.append(t); t.focus({ preventScroll: true }); t.select();
    let ok = false; try { ok = document.activeElement === t && document.execCommand('copy'); } catch (e) { /* refused too */ }
    t.remove(); if (was) was.focus({ preventScroll: true });
    return ok;
  }
  // Copy button `b`'s path; `said` (an aria-live element) announces it. When the browser refuses
  // both ways, the path is shown, selected, under what it is for.
  async function copyPath(b, said) {
    const text = b.dataset.copy;
    document.querySelectorAll('.byhand').forEach(x => x.remove()); said.textContent = '';
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) { ok = copyBySelection(text); }
    if (!b.isConnected) return ok && (said.textContent = 'Copied');  // the reader has moved on
    if (ok) {
      said.textContent = 'Copied'; b.classList.add('copied');
      clearTimeout(b.timer); b.timer = setTimeout(() => b.classList.remove('copied'), 1600);
      return;
    }
    const box = document.createElement('label'), t = document.createElement('textarea');
    box.className = 'byhand'; box.textContent = 'This browser refused to copy. Copy the path from here:';
    t.readOnly = true; t.rows = 1; t.value = text; box.append(t);
    b.closest('.cbox, .kwrap, .step').after(box);
    t.style.height = `${t.scrollHeight + 2}px`; t.focus(); t.select();
    t.addEventListener('keydown', e => { if (e.key === 'Escape') { box.remove(); b.focus(); } });
  }

  // One component box: its label, its main text (`value`, else its first text field), its other fields, a copy button.
  // `node` is {id, path, name} of its entity; `style` the row's resolved style (none: a plain box).
  // A row with `_src` (an image's data URI, source_links.add_images) shows that picture, always through <img>, in a
  // button (data-pic) that a page may use to enlarge it, with its caption instead of its path and alt text.
  const boxHtml = (node, type, row, i, style, expanded) => {
    const src = /^data:image\//.test(row._src || '') ? row._src : null, alt = row.alt || row.caption || row.value;
    const key = `${style.anchor || type}-${node.id}-${i}`, said = style.said || [], names = style.labels || {};
    const fields = fieldsOf(row).filter(([k, v]) => val(v).trim() && !said.includes(k) && !(src && (k === 'value' || k === 'alt')));
    const main = fields.find(([k]) => k === 'value') || fields.find(([, v]) => typeof v === 'string');
    const name = k => names[k] ?? (k === 'value' || (src && k === 'caption') ? '' : k);
    const rich = k => (style.rich || []).includes(k) && typeof row[k] === 'string';  // Markdown and math (richText)
    const webUrl = k => k === 'url' && /^https?:\/\/\S+$/i.test(row[k]);  // a citation's url, say: opens its page
    const field = ([k, v]) => { const long = val(v).length > 70 && !webUrl(k);
      return `<div class="f${long ? ' long' : ''}">${name(k) ? `<span class="fk">${esc(name(k))}</span>` : ''}${long ? longText('fv', `${key}-${k}`, val(v), expanded, rich(k))
        : webUrl(k) ? `<a class="fv" href="${esc(row[k])}" target="_blank" rel="noopener">${esc(row[k])}</a>`
        : `<span class="fv">${rich(k) ? richText(val(v).trim(), true) : esc(val(v).trim())}</span>`}</div>`; };
    return `<div class="cbox crow${row._retracted ? ' retracted' : ''}" id="${esc(key)}"${style.tone ? ` data-tone="${style.tone}"` : ''}>${copyBtn(node.path, node.name, row._index, type)}` +
      (row._retracted ? '<div class="clabel"><b>retracted</b></div>' : '') +
      (style.label || style.hint ? `<div class="clabel">${style.label ? `<b>${esc(style.label)}</b>` : ''}${style.hint ? `<span class="hint">${esc(style.hint)}</span>` : ''}</div>` : '') +
      (src ? `<button type="button" class="pic" data-pic aria-label="Enlarge picture: ${esc(alt)}" title="Enlarge"><img src="${esc(src)}" alt="${esc(alt)}"></button>` : '') +
      (main ? name(main[0]) ? field(main) : longText('main', `${key}-main`, val(main[1]), expanded, rich(main[0])) : '') +
      fields.filter(f => f !== main).map(field).join('') + (!fields.length && !style.label && !src ? '<div class="none">no fields</div>' : '') + '</div>';
  };
  // An entity's components: one section per type, one box per component, both in their styles' order.
  // A section starts open when it holds something in the attention tone, else as its style says, else
  // when short; `isOpen(type, thatDefault)` may override it.
  const compsHtml = (node, components, styles, expanded, isOpen = (t, d) => d) => {
    const styleOf = row => (styles || {})[row._style] || {}, at = s => s.order || 0;
    return Object.entries(components || {}).filter(([, rows]) => rows.length)
      .map(([type, rows]) => [type, rows.map((row, i) => [row, i, styleOf(row)]).sort((a, b) => at(a[2]) - at(b[2]))])
      .sort((a, b) => at(a[1][0][2]) - at(b[1][0][2]))
      .map(([type, rows]) => {
        const set = rows.map(r => r[2].open).find(o => o !== undefined);
        const open = isOpen(type, rows.some(r => r[2].tone === 'attention') || (set ?? rows.length <= 8));
        return `<details class="csec comp" data-comp="${esc(type)}"${open ? ' open' : ''}><summary>${esc(type)}${rows.length > 1 ? ` · ${rows.length}` : ''}</summary>` +
          `<div class="crows">${rows.map(r => boxHtml(node, type, ...r, expanded)).join('')}</div></details>`;
      }).join('');
  };

  // One row of the selected path. Only on the current row: `pre` (e.g. its buttons) before the name,
  // `detail` (its facts) below it, and `inside` (its components) across the whole row.
  const stepHtml = ({ depth: d, current: isCur, cls = '', attrs = '', name, q, pre = '', detail = '', after = '', inside = '' }) =>
    `<li><div class="step${isCur ? ' current' : ''}${cls}"${attrs} style="--c:${color(d)}" ${isCur ? 'aria-current="true"' : `role="button" tabindex="0" data-go="${d}"`}>
      <span class="depth">${d}</span>
      <span class="body">${isCur ? pre : ''}
        <span class="name">${name}</span>
        ${q ? `<span class="q">${esc(q)}</span>` : ''}
        ${isCur ? detail : ''}
      </span>${after}${isCur && inside ? `<div class="inside">${inside}</div>` : ''}</div></li>`;
  // One child card; `miss` marks a node kept only because matches of the filter lie below it.
  const kidHtml = ({ id, depth: d, wrapCls = '', cls = '', attrs = '', name, q, meta = '', miss = false, children = 0, below = 0, after = '' }) =>
    `<div class="kwrap${wrapCls}"><button class="kid${cls}${miss ? ' fmiss' : ''}"${attrs} style="--c:${color(d)}" data-id="${id}">
      <span><span class="name">${name}</span>
        ${q ? `<span class="q">${esc(q)}</span>` : ''}
        ${meta}${miss ? '<span class="fnote">doesn’t match · holds matches below</span>' : ''}</span>
      ${children ? `<span class="count" title="${below} nodes below">${children} ›</span>` : ''}
    </button>${after}</div>`;

  // Search: every word must appear in a node's text; at most 30 hits.
  const searchText = (n, label) => (label + ' ' + n.name + ' ' + (n.question || '') + ' ' + (n.location || '') + ' ' + (n.components && n.components.description ? '' : (n.description || '')) + ' ' +
    Object.entries(n.components || {}).flatMap(([t, rows]) => [t, ...rows.flatMap(fieldsOf).map(([k, v]) => (k === 'value' ? '' : k + ' ') + val(v))]).join(' ')).toLowerCase();
  const searchHits = (ALL, q, shown) => q ? ALL.filter(([id, t]) => shown(id) && q.split(/\s+/).every(w => t.includes(w))).slice(0, 30).map(([id]) => id) : [];
  const resultHtml = (id, name, crumb, hl) => `<button class="res${hl ? ' hl' : ''}" role="option" data-hit="${id}"><span>${esc(name)}</span>
    <span class="crumb">${esc(crumb)}</span></button>`;

  // Rows as of world time t: those recorded by then (or with no time); a type in `collapse` cut to its
  // latest row (ties: the later one written), unless `all`. Each row's time goes back in as its `time` field.
  // Retracted rows show only with `all`, marked `_retracted` (boxHtml labels them, class `retracted`).
  function asOf(rows, t, collapse, all) {
    const out = {};
    for (const [type, list] of Object.entries(rows)) {
      let rs = list.filter(([x, , gone]) => (x === null || x <= t + EPS) && (all || !gone));
      if (!all && collapse.has(type) && rs.length > 1) rs = [rs.reduce((b, r) => (r[0] ?? -Infinity) >= (b[0] ?? -Infinity) ? r : b)];
      if (rs.length) out[type] = rs.map(([x, f, gone]) => ({ ...f, ...(x === null ? {} : { time: x }), ...(gone ? { _retracted: true } : {}) }));
    }
    return out;
  }
  // A timed tree from flat rows [entity, type, time or null, fields, anything, retracted?]: one node per entity, under one root.
  // `born` ({entity: time}) hides an entity before then; otherwise it appears with its first timed row.
  function treeFromRows(rows, { name = 'registry', description = null, location = null, collapse = [], born = {}, child_noun = 'node' } = {}) {
    const ROOT = '__tree_root__', nodes = { [ROOT]: { name, description, location, children: [], rows: {}, born: null } };
    for (const [e, type, t, fields, , gone] of rows) {
      let n = nodes[e];
      if (!n) { n = nodes[e] = { name: e, children: [], rows: {}, born: born[e] ?? null, location: null }; nodes[ROOT].children.push(e); }
      (n.rows[type] ??= []).push([t, fields, gone]);
      if (t !== null && !(e in born) && (n.born === null || t < n.born)) n.born = t;
    }
    return { root: ROOT, nodes, child_noun, collapse, timed: true };
  }
  // The nodes of a timed tree as of t: entities born by then, with their rows then (a description among them, and also its text).
  function nodesAt(tree, t, all) {
    const collapse = new Set(tree.collapse || []), N = {};
    for (const [id, n] of Object.entries(tree.nodes)) {
      if (n.born !== null && n.born > t + EPS) continue;
      const components = asOf(n.rows, t, collapse, all), desc = components.description;
      const d = desc && desc.filter(r => !r._retracted).pop();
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
    const RULES = [{ type: '*', filter: 'only' }], FILT = new Set(), expanded = new Set(), opened = {};
    el.innerHTML = `<div class="filterbar" role="group" aria-label="Filter by component"></div>
      <div class="searchbox"><input class="search" type="search" placeholder="Find any entity by name or field…" autocomplete="off" role="combobox" aria-expanded="false" aria-label="Find an entity"><div class="results" role="listbox"></div></div>
      ${timed ? '<button class="hist" type="button" aria-pressed="false">Show all history</button>' : ''}<p class="stat" aria-live="polite"></p>
      <ol class="path" aria-label="Selected path"></ol><div class="label kidslabel"></div><div class="kids"></div>
      <div role="status" aria-live="polite" style="position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)"></div>`;
    const $ = s => el.querySelector(s), search = $('.search'), results = $('.results');
    const shown = id => !st.SHOWN || st.SHOWN.has(id);
    function rebuild() {
      if (timed) N = nodesAt(tree, T, all);
      ix = index(N, ROOT);
      ALL = Object.entries(N).map(([id, n]) => [id, searchText(n, label(id, n))]);
      st = filterState(N, ROOT, RULES, FILT, ix.pathTo);
      // Keep the selected path while it still exists; else the deepest of it that does.
      if (!path.every((id, i) => id in N && (!i || ix.parent[id] === path[i - 1]))) path = ix.pathTo(path.filter(id => id in N).pop() ?? ROOT);
    }
    // The current entity's facts and its component boxes (kept in the row's body, so a page's two-column row styles hold).
    const detail = id => {
      const n = N[id];
      return `${n.location || n.path ? `<span class="meta">${n.location ? `<span class="loc">${esc(n.location)}</span>` : ''}${copyBtn(n.path, label(id, n))}</span>` : ''}${descHtml(id, n, expanded)}` +
        compsHtml({ id, path: n.path, name: label(id, n) }, n.components, tree.component_styles, expanded, (t, d) => opened[id + '\n' + t] ?? d);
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
      if (filterClick(e, FILT)) { st = filterState(N, ROOT, RULES, FILT, ix.pathTo); return render(); }
      if (e.target.closest('.hist')) return api.setAll(!all);
      const k = e.target.closest('[data-id]'); if (k) return go([...path, k.dataset.id]);
      const s = e.target.closest('[data-go]'); if (s) return go(path.slice(0, +s.dataset.go + 1));
      const c = e.target.closest('[data-copy]'); if (c) return copyPath(c, el.querySelector('[role="status"]'));
      const m = e.target.closest('[data-more]'); if (m) toggleMore(m, expanded);
    });
    el.addEventListener('keydown', e => {
      const s = e.target.closest && e.target.closest('[data-go]');
      if (s && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); go(path.slice(0, +s.dataset.go + 1)); }
    });
    // An opened component group stays open as the time moves.
    el.addEventListener('toggle', e => { const d = e.target; if (!d.matches || !d.matches('details.csec')) return;
      opened[path[path.length - 1] + '\n' + d.dataset.comp] = d.open; }, true);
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

  return { esc, color, plural, reflow, firstPara, val, richText, hasMath, fieldsOf, index, rowsOf, meets, filterState, filterBarHtml, filterClick,
    unwrap, longText, toggleMore, descHtml, copyBtn, copyPath, boxHtml, compsHtml, stepHtml, kidHtml, searchText, searchHits, resultHtml,
    asOf, treeFromRows, nodesAt, mount };
})();
