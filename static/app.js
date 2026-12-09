// Book & Royalty Tracker — single-page UI (vanilla JS)
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = v => (v ?? '').toString().replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = (v, cur = 'USD') => v == null ? '—' : (Number(v) < 0 ? '-' : '') + (cur === 'USD' ? '$' : cur + ' ') + Math.abs(Number(v)).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const cls = v => v > 0 ? 'pos' : v < 0 ? 'neg' : '';
const stc = s => 'st st-' + (s || '').replace(/\s+/g, '');
const today = () => new Date().toISOString().slice(0, 10);
let META = null;

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = { 'Content-Type': 'application/json' }; delete o.json; }
  const r = await fetch(path, o);
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) { const m = data && data.detail ? data.detail : 'Request failed'; toast(m, true); throw new Error(m); }
  return data;
}
const GET = p => api(p);
const POST = (p, json) => api(p, { method: 'POST', json });
const PUT = (p, json) => api(p, { method: 'PUT', json });
const DEL = p => api(p, { method: 'DELETE' });

function toast(msg, err = false) {
  const t = $('#toast'); t.textContent = msg; t.className = err ? 'err' : ''; t.style.display = 'block';
  clearTimeout(t._h); t._h = setTimeout(() => t.style.display = 'none', err ? 6000 : 3000);
}
const formData = form => Object.fromEntries(new FormData(form).entries());
const lines = v => (v || '').split('\n');
const cpy = name => `<button type="button" class="sec" data-copy="${name}" title="Copy" style="padding:2px 8px">⧉</button>`;
const opts = (list, sel, blank = '') => (blank !== null ? `<option value="">${esc(blank)}</option>` : '') +
  list.map(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}" ${String(v) === String(sel ?? '') ? 'selected' : ''}>${esc(l)}</option>`; }).join('');
const penOpts = (sel, blank = '—') => opts(META.pen_names.map(p => [p.id, p.name]), sel, blank);
const seriesOpts = (sel, blank = 'Standalone') => opts(META.series.map(s => [s.id, `${s.title}${s.pen ? ' · ' + s.pen : ''}`]), sel, blank);
const tagPills = tags => (tags || []).map(t => `<span class="pill ${t.kind}">${esc(t.name)}</span>`).join('');

async function loadMeta() {
  META = await GET('/api/meta');
  const b = $('#unm-badge');
  b.textContent = META.unmatched; b.classList.toggle('hidden', !META.unmatched); b.classList.add('warn');
  const br = await GET('/api/bookreport');
  $('#brnav').classList.toggle('hidden', !br.connected);
  $('#brnavmsg').textContent = br.running ? 'Syncing…' : br.last_sync ? 'Last: ' + br.last_sync.slice(5, 16).replace('T', ' ') : '';
}
document.addEventListener('DOMContentLoaded', () => {
  $('#brnavbtn').onclick = async () => {
    const r = await POST('/api/bookreport/sync', {});
    $('#brnavmsg').textContent = r.status === 'busy' ? 'Already syncing…' : 'Syncing…';
    const t = setInterval(async () => {
      const s = await GET('/api/bookreport');
      $('#brnavmsg').textContent = s.running ? (s.message || 'Syncing…') : s.message;
      if (!s.running) { clearInterval(t); toast(s.message || 'Sync finished'); route(); }
    }, 2000);
  };
});

// ------------------------------------------------------------------ router
const routes = {
  '': dashboard, 'library': library, 'book': bookView, 'series': seriesView, 'pens': pensView,
  'import': importView, 'unmatched': unmatchedView, 'income': incomeView, 'expenses': expensesView,
  'profit': profitView, 'taxes': taxesView, 'isbns': isbnView, 'settings': settingsView,
};
async function route() {
  const [, name = '', arg] = location.hash.split('/');
  $$('#side a').forEach(a => a.classList.toggle('active', a.dataset.nav === (name || 'dash') || (name === 'book' && a.dataset.nav === 'library')));
  await loadMeta();
  const v = $('#view'); v.innerHTML = '<div class="muted">Loading…</div>';
  try { await (routes[name] || dashboard)(v, arg && decodeURIComponent(arg)); }
  catch (e) { v.innerHTML = `<div class="panel neg">${esc(e.message)}</div>`; console.error(e); }
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', route);
const go = h => { if (location.hash === h) route(); else location.hash = h; };
const reload = () => route();

// ------------------------------------------------------------------ dashboard
async function dashboard(v) {
  const d = await GET('/api/dashboard');
  const c = d.counts;
  const maxY = Math.max(1, ...d.received_by_year.map(r => r.usd || 0));
  v.innerHTML = `
    <h1>Dashboard</h1><div class="sub">Everything across all pen names.</div>
    <div class="cards">
      <div class="card"><div class="k">Books</div><div class="v">${c.books}</div><div class="muted">${c.published} published</div></div>
      <div class="card"><div class="k">Series</div><div class="v">${c.series}</div><div class="muted">${c.pens} pen names</div></div>
      <div class="card"><div class="k">In progress</div><div class="v"><a href="#/library" id="dashpre" style="color:inherit">${c.prepub}</a></div><div class="muted">${d.prepub_stages.map(x => x.n + ' ' + x.status.toLowerCase()).join(' · ') || 'none in progress'}</div></div>
      <div class="card"><div class="k">Editions</div><div class="v">${c.editions}</div></div>
      <div class="card"><div class="k">Received ${d.year}</div><div class="v pos">${money(d.received_this_year)}</div></div>
      <div class="card"><div class="k">Expenses ${d.year}</div><div class="v">${money(d.expenses_this_year)}</div></div>
      <div class="card"><div class="k">Net ${d.year}</div><div class="v ${cls(d.received_this_year - d.expenses_this_year)}">${money(d.received_this_year - d.expenses_this_year)}</div></div>
    </div>
    ${''}${d.unmatched ? `<div class="panel warn">⚠ ${d.unmatched} royalty rows aren't linked to a book yet. <a href="#/unmatched">Match them →</a></div>` : ''}
    ${d.renewals.length ? `<div class="panel"><b>Renewals in the next 30 days</b><br>${d.renewals.map(r => `${esc(r.name)} — ${money(r.amount, r.currency)} on ${r.next_renewal}`).join('<br>')}</div>` : ''}
    <div class="panel"><div class="flex-between"><b>Money received by year (payments & recorded totals, USD)</b><a href="#/income">Details →</a></div>
      ${d.received_by_year.length ? `<div class="bars">${d.received_by_year.map(r => `<div class="b" style="height:${Math.max(2, (r.usd || 0) / maxY * 100)}%" title="${r.year}: ${money(r.usd)}"><span>${Math.round(r.usd || 0).toLocaleString()}</span></div>`).join('')}</div>
      <div class="barlabels">${d.received_by_year.map(r => `<div>${r.year}</div>`).join('')}</div>` : '<div class="muted">No payments imported yet. <a href="#/import">Import a report →</a></div>'}
    </div>
    <div class="row" style="align-items:flex-start">
      <div class="panel grow"><b>Top earning books (all time, from per-title reports)</b>
        ${d.top_books.length ? `<table>${d.top_books.map(b => `<tr><td><a href="#/book/${b.id}">${esc(b.title)}</a> <span class="idchip">${b.id}</span></td><td class="num">${money(b.usd)}</td></tr>`).join('')}</table>` : '<div class="muted note">Appears once per-title reports are imported and matched.</div>'}
      </div>
      <div class="panel grow"><b>Books by status</b>
        <table>${d.by_status.map(s => `<tr><td><span class="${stc(s.status)}">${esc(s.status)}</span></td><td class="num">${s.n}</td></tr>`).join('') || '<tr><td class="muted">No books yet</td></tr>'}</table>
      </div>
    </div>`;
  $('#dashpre').onclick = () => sessionStorage.setItem('libf', JSON.stringify({ avail: 'inprogress' }));
}

// ------------------------------------------------------------------ library
let LIB = { view: localStorage.getItem('libview') || 'table', size: localStorage.getItem('libsize') || 'M', selecting: false, sel: [], shown: [] };
async function library(v) {
  const f = JSON.parse(sessionStorage.getItem('libf') || '{}');
  const tagsBy = k => META.tags.filter(t => t.kind === k).map(t => [t.id, `${t.name} (${t.n})`]);
  v.innerHTML = `
    <div class="flex-between"><div><h1>Library</h1><div class="sub" id="libcount"></div></div>
      <div class="row"><button class="${LIB.selecting ? '' : 'sec'}" id="selmode">${LIB.selecting ? '✓ Selecting' : '☑ Select'}</button><button class="sec" id="tidy" title="Split Amazon titles into title + subtitle and pick up book numbers like (Series Book 2)">✂ Tidy titles</button><button class="sec" id="filldet" title="Fill empty blurbs, subtitles, genres and release dates from Google Books / Open Library">📖 Fill details</button><button class="sec" id="getcovers" title="Downloads covers for books without one (Book Report, Amazon by ASIN, Open Library by ISBN)">🖼 Fetch missing covers</button><span class="seg ${LIB.view === 'grid' ? '' : 'hidden'}" title="Cover size">${['S', 'M', 'L'].map(z => `<button class="${LIB.size === z ? '' : 'sec'}" data-size="${z}">${z}</button>`).join('')}</span><button class="sec" id="vtoggle">${LIB.view === 'table' ? 'Cover grid' : 'Table'}</button><button id="newbook">+ New book</button></div></div>
    <form class="panel row" id="filters">
      <div class="field w2 grow"><label>Search title, ID, ASIN, ISBN</label><input name="q" value="${esc(f.q)}"></div>
      <div class="field"><label>Pen name</label><select name="pen">${penOpts(f.pen, 'All')}</select></div>
      <div class="field"><label>Series</label><select name="series">${seriesOpts(f.series, 'All')}</select></div>
      <div class="field sm"><label>Type</label><select name="standalone">${opts([['1', 'Standalone'], ['0', 'In a series']], f.standalone, 'All')}</select></div>
      <div class="field"><label>Genre</label><select name="genre">${opts(META.genres, f.genre, 'All')}</select></div>
      <div class="field"><label>Subgenre</label><select name="subgenre">${opts(META.subgenres, f.subgenre, 'All')}</select></div>
      <div class="field"><label>Trope / theme / keyword</label><select name="tag"><option value="">All</option>
        ${['trope', 'theme', 'keyword', 'heat'].map(k => tagsBy(k).length ? `<optgroup label="${k}">${opts(tagsBy(k), f.tag, null)}</optgroup>` : '').join('')}</select></div>
      <div class="field sm"><label>Availability</label><select name="avail">${opts(AVAIL, f.avail, 'All')}</select></div>
      <div class="field sm"><label>Writing stage</label><select name="status">${opts(META.book_statuses, f.status, 'All')}</select></div>
      <div class="field"><label>Format</label><select name="fmt">${opts(META.formats.map(x => [x, META.format_labels[x] || x]), f.fmt, 'All')}</select></div>
      <div class="field sm"><label>…that is</label><select name="fmt_state">${opts([['', 'Any status'], ['onsale', 'On sale'], ['preorder', 'Pre-order'], ['missing', 'Missing (no edition)']], f.fmt_state, null)}</select></div>
      <div class="field sm"><label>Sort by</label><select name="sort">${opts([['', 'Pen name & series'], ['title', 'Title A–Z'], ['released', 'Newest release'], ['earned', 'Earnings'], ['profit', 'Profit'], ['rating', 'Rating'], ['ratings_count', 'Number of ratings'], ['rank', 'Best rank'], ['sub_rank', 'Best category rank'], ['added', 'Recently added']], f.sort, null)}</select></div>
      <div class="field sm"><label>Language</label><select name="lang">${opts(META.languages, f.lang, 'All')}</select></div>
      <button type="button" class="sec" id="clearf">Clear</button>
    </form>
    <div class="panel flex-between ${LIB.selecting ? '' : 'hidden'}" id="selbar" style="position:sticky;top:0;z-index:5;border-color:var(--accent)">
      <div><b id="selcount">0 selected</b> <span class="muted">— click books to select them; the order you click sets book numbers</span></div>
      <div class="row"><button class="sec" id="selall">Select all shown</button><button class="sec" id="selnone">Clear</button><button id="seledit">Edit selected…</button></div></div>
    <div id="libres"></div>`;
  const run = async () => {
    const fd = formData($('#filters')); sessionStorage.setItem('libf', JSON.stringify(fd));
    const books = await GET('/api/books?' + new URLSearchParams(fd));
    const cnt = k => books.filter(b => b.availability === k).length;
    const pre = books.filter(b => b.availability === 'inprogress');
    const stages = META.book_statuses.map(st => [st, pre.filter(b => b.status === st).length]).filter(x => x[1]);
    $('#libcount').innerHTML = `${books.length} book${books.length === 1 ? '' : 's'}` + AVAIL.filter(([k]) => cnt(k)).map(([k, l]) =>
      ` · <a href="javascript:void 0" data-av="${k}" class="${AVAIL_CLS[k]} st" style="text-decoration:none">${cnt(k)} ${l.toLowerCase()}</a>` +
      (k === 'inprogress' && stages.length ? ` <span class="muted">(${stages.map(([st, n]) => `<a href="javascript:void 0" data-stage="${esc(st)}" style="color:inherit">${n} ${esc(st.toLowerCase())}</a>`).join(' · ')})</span>` : '')).join('') +
      (fd.avail || fd.status ? ' · <a href="javascript:void 0" data-av="">show all</a>' : '');
    $$('[data-av]').forEach(a => a.onclick = () => { const f = $('#filters'); f.avail.value = a.dataset.av; if (!a.dataset.av) f.status.value = ''; run(); });
    $$('[data-stage]').forEach(a => a.onclick = () => { const f = $('#filters'); f.avail.value = 'inprogress'; f.status.value = a.dataset.stage; run(); });
    LIB.shown = books;
    const r = $('#libres');
    if (!books.length) { r.innerHTML = `<div class="panel muted">No books match. Add one with “+ New book”, or bulk-load your catalog from <a href="#/import">Import</a>.</div>`; return; }
    if (LIB.view === 'grid') {
      r.innerHTML = `<div class="grid sz-${LIB.size}">${books.map(b => `<div class="tile av-${b.availability}" data-id="${b.id}">
        <div class="cv" style="${coverStyle(b)}">${b.cover_path || b.cover_url ? '' : esc(b.title)}${b.availability !== 'onsale' ? `<span class="avtag">${(AVAIL.find(x => x[0] === b.availability) || ['', ''])[1]}</span>` : ''}</div>
        <div class="meta"><b title="${esc(b.title)}">${esc(b.title)}</b>${b.ratings && b.ratings.rating != null ? `<div style="font-size:11px">${ratingCell(b.ratings)}</div>` : ''}<div style="margin:3px 0">${fmtBadges(b)}</div><span class="muted">${esc(b.pen || '')}</span>${b.series_title ? `<div class="muted" style="font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(b.series_title)}">${esc(b.series_title)}${b.series_position != null ? ' #' + b.series_position : ''}</div>` : ''}<br><span class="idchip">${b.id}</span></div></div>`).join('')}</div>`;
    } else {
      r.innerHTML = `<div class="panel" style="padding:0;overflow-x:auto"><table><thead><tr><th>ID</th><th>Title</th><th>Pen name</th><th>Series</th><th>Genre</th><th>Tags</th><th>Formats</th><th>Availability</th><th>Rating</th><th>Rank</th><th>Stage</th><th>Prod.</th><th class="num">Earned</th><th class="num">Cost</th><th class="num">Profit</th></tr></thead><tbody>
        ${books.map(b => `<tr class="tile-row" data-id="${b.id}" style="cursor:pointer">
          <td><span class="idchip">${b.id}</span></td><td><div style="display:flex;gap:10px;align-items:flex-start">${b.cover_path || b.cover_url ? `<div style="width:34px;height:51px;flex-shrink:0;border-radius:2px;background:#2d2d2d center/cover no-repeat;${coverStyle(b)}"></div>` : ''}<a href="#/book/${b.id}">${esc(b.title)}</a></div></td><td>${esc(b.pen || '')}</td>
          <td>${b.series_title ? esc(b.series_title) + (b.series_position != null ? ' <span class="muted">#' + b.series_position + '</span>' : ' <span class="warn" title="No book number yet">#—</span>') : '<span class="muted">Standalone</span>'}</td>
          <td>${esc(b.genre || '')}${b.subgenre ? '<br><span class="muted">' + esc(b.subgenre) + '</span>' : ''}</td>
          <td>${tagPills(b.tags)}</td><td>${fmtBadges(b)}</td><td>${availPill(b.availability)}</td><td style="white-space:nowrap">${ratingCell(b.ratings)}</td><td class="num">${rankCell(b.ratings)}</td>
          <td><span class="${stc(b.status)}">${esc(b.status)}</span></td><td class="muted">${b.steps_done}/${b.steps_total}</td>
          <td class="num">${money(b.earned)}</td><td class="num">${money(b.cost)}</td><td class="num ${cls(b.profit)}">${money(b.profit)}</td></tr>`).join('')}
      </tbody></table></div>`;
    }
    $$('[data-id]', r).forEach(el => el.addEventListener('click', e => {
      if (LIB.selecting) {
        e.preventDefault();
        const id = el.dataset.id, i = LIB.sel.indexOf(id);
        if (i >= 0) LIB.sel.splice(i, 1); else LIB.sel.push(id);
        paintSel(); return;
      }
      if (e.target.tagName !== 'A') go('#/book/' + el.dataset.id);
    }));
    paintSel();
  };
  const paintSel = () => {
    $$('[data-id]').forEach(el => {
      const n = LIB.sel.indexOf(el.dataset.id);
      el.classList.toggle('sel', n >= 0);
      let tag = el.querySelector('.selnum');
      if (n >= 0) { if (!tag) { tag = document.createElement('span'); tag.className = 'selnum'; (el.tagName === 'TR' ? el.firstElementChild : el).prepend(tag); } tag.textContent = n + 1; }
      else if (tag) tag.remove();
    });
    if ($('#selcount')) $('#selcount').textContent = `${LIB.sel.length} selected`;
  };
  $('#selmode').onclick = () => { LIB.selecting = !LIB.selecting; if (!LIB.selecting) LIB.sel = []; reload(); };
  $('#selall').onclick = () => { LIB.shown.forEach(b => { if (!LIB.sel.includes(b.id)) LIB.sel.push(b.id); }); paintSel(); };
  $('#selnone').onclick = () => { LIB.sel = []; paintSel(); };
  $('#seledit').onclick = () => { if (!LIB.sel.length) { toast('Select some books first', true); return; } bulkDialog(); };
  let t; $('#filters').addEventListener('input', () => { clearTimeout(t); t = setTimeout(run, 200); });
  $('#clearf').onclick = () => { sessionStorage.removeItem('libf'); reload(); };
  $$('[data-size]').forEach(bt => bt.onclick = () => { LIB.size = bt.dataset.size; localStorage.setItem('libsize', LIB.size);
    $$('[data-size]').forEach(x => x.className = x.dataset.size === LIB.size ? '' : 'sec'); const g = $('#libres .grid'); if (g) g.className = 'grid sz-' + LIB.size; });
  $('#vtoggle').onclick = () => { LIB.view = LIB.view === 'table' ? 'grid' : 'table'; localStorage.setItem('libview', LIB.view); reload(); };
  $('#newbook').onclick = () => newBookDialog();
  const scope = () => LIB.selecting && LIB.sel.length ? LIB.sel.slice() : null;
  $('#tidy').onclick = async () => {
    const ids = scope();
    const r = await POST('/api/books/split-titles', { dry_run: true, ids });
    if (!r.changes.length) { toast('Titles already look tidy — nothing to split'); return; }
    dialog(`<h2 style="margin-top:0">Tidy ${r.changes.length} title${r.changes.length === 1 ? '' : 's'}${ids ? ' (selected books)' : ''}</h2>
      <div class="note" style="margin-top:0">The full Amazon title is kept as an alias, so reports and rank pastes still match.</div>
      <div style="max-height:50vh;overflow-y:auto;margin-top:8px"><table>${r.changes.map(c => `<tr><td><span class="idchip">${c.id}</span></td><td>
        <div style="color:#fff">${esc(c.title)}${c.number != null ? ` <span class="pill">#${c.number}</span>` : ''}</div>
        ${c.subtitle ? `<div class="muted" style="font-size:12px">Subtitle: ${esc(c.subtitle)}</div>` : ''}
        <div class="muted" style="font-size:11px;text-decoration:line-through">${esc(c.old)}</div></td></tr>`).join('')}</table></div>`,
      async () => { const x = await POST('/api/books/split-titles', { ids }); toast(`Tidied ${x.changes.length} titles`); reload(); });
    $('dialog:last-of-type button[type=submit]').textContent = 'Apply';
  };
  $('#filldet').onclick = async () => {
    const r = await POST('/api/books/fill-details', { ids: scope() }); if (r.status === 'busy') { toast('Another job is running — try again in a moment', true); return; }
    const bt = $('#filldet'); bt.disabled = true;
    const t = setInterval(async () => { const j = await GET('/api/jobs'); if (document.body.contains(bt)) bt.textContent = '📖 ' + (j.message || 'Working…');
      if (!j.running) { clearInterval(t); toast(j.message); if (document.body.contains(bt)) reload(); } }, 1500);
  };
  $('#getcovers').onclick = async () => {
    const r = await POST('/api/covers/fetch'); if (r.status === 'busy') { toast('Another job is running — try again in a moment', true); return; }
    const bt = $('#getcovers'); bt.disabled = true;
    const t = setInterval(async () => { const j = await GET('/api/jobs'); if (document.body.contains(bt)) bt.textContent = '🖼 ' + (j.message || 'Working…');
      if (!j.running) { clearInterval(t); toast(j.message); if (document.body.contains(bt)) reload(); } }, 1500);
  };
  run();
}
const AVAIL = [['onsale', 'On sale'], ['preorder', 'Pre-order'], ['inprogress', 'In progress'], ['inactive', 'Inactive']];
const AVAIL_CLS = { onsale: 'st-Live', preorder: 'st-Ready', inprogress: 'st-NotStarted', inactive: 'st-Unpublished' };
const availPill = a => `<span class="st ${AVAIL_CLS[a] || ''}">${(AVAIL.find(x => x[0] === a) || ['', a])[1]}</span>`;
const FMT_SHORT = { 'eBook': 'eBook', 'Paperback': 'PB', 'Hardcover': 'HC', 'Large Print': 'LP', 'Virtual Voice': 'VV', 'Audiobook': 'Audio', 'Serial': 'Serial' };
const EDSTAT_CLS = s => s === 'Published' ? 'st-Live' : s === 'Pre-order' ? 'st-Ready' : s === 'Unpublished' ? 'st-Unpublished' : 'st-NotStarted';
const fmtBadges = b => (b.editions || []).slice().sort((x, y) => META.formats.indexOf(x.format) - META.formats.indexOf(y.format) || x.language.localeCompare(y.language))
  .map(e => `<span class="st ${EDSTAT_CLS(e.status)}" style="margin:0 3px 3px 0;display:inline-block" title="${esc((META.format_labels[e.format] || e.format) + (e.language !== 'EN' ? ' · ' + e.language : '') + ' — ' + (e.status || 'Not started'))}">${esc(FMT_SHORT[e.format] || e.format)}${e.language !== 'EN' ? ' ' + esc(e.language) : ''}</span>`).join('') || '<span class="muted">—</span>';
const stars = r => r == null ? '' : '★★★★★'.slice(0, Math.round(r)) + '☆☆☆☆☆'.slice(0, 5 - Math.round(r));
const ratingCell = x => !x || x.rating == null ? (x ? '<span class="muted">No ratings</span>' : '<span class="muted">—</span>') :
  `<span style="color:#e3a446">${x.rating.toFixed(1)} ${stars(x.rating)}</span> <span class="muted">(${x.count.toLocaleString()})</span>`;
const rankCell = x => !x || (!x.rank && !x.sub_rank) ? '<span class="muted">—</span>' :
  (x.rank ? `${x.prev_rank ? (x.rank < x.prev_rank ? '<span class="pos">▲</span> ' : x.rank > x.prev_rank ? '<span class="neg">▼</span> ' : '') : ''}#${x.rank.toLocaleString()}<br><span class="muted" style="font-size:11px">${esc(x.store || '')}${x.marketplace && x.marketplace !== 'Amazon.com' ? ' · ' + esc(x.marketplace) : ''}</span>` : '') +
  (x.sub_rank ? `<div style="font-size:11px;margin-top:2px;white-space:normal;max-width:180px;margin-left:auto"><span style="color:var(--yellow)">#${x.sub_rank.toLocaleString()}</span> <span class="muted">${esc(x.sub_category || '')}</span></div>` : '');
const coverStyle = b => b.cover_path ? `background-image:url('/covers/${encodeURIComponent(b.cover_path)}?v=${Date.now() % 1e6}')` : b.cover_url && /\.(jpe?g|png|webp|gif)(\?|$)/i.test(b.cover_url) ? `background-image:url('${esc(b.cover_url)}')` : '';

function dialog(html, onSubmit) {
  const d = document.createElement('dialog');
  d.innerHTML = `<form method="dialog">${html}<div class="row" style="justify-content:flex-end;margin-top:14px"><button type="button" class="sec" value="cancel">Cancel</button><button type="submit">Save</button></div></form>`;
  document.body.appendChild(d); d.showModal();
  $('button.sec', d).onclick = () => { d.close(); d.remove(); };
  $('form', d).onsubmit = async e => { e.preventDefault(); try { await onSubmit(formData(e.target), e.target); d.close(); d.remove(); } catch (err) { } };
  return d;
}

function bulkDialog() {
  const ids = LIB.sel.slice();
  const titles = ids.map(id => (LIB.shown.find(b => b.id === id) || { title: id }).title);
  const d = dialog(`<h2 style="margin-top:0">Edit ${ids.length} book${ids.length === 1 ? '' : 's'}</h2>
    <div class="note" style="margin-top:0">Only what you fill in changes. Everything left blank stays as it is.</div>
    <h3>Series</h3>
    <div class="row"><div class="field grow"><label>Series</label><select name="series_mode">
        <option value="">— leave unchanged —</option>
        <optgroup label="Existing series">${META.series.map(x => `<option value="${x.id}">${esc(x.title)}${x.pen ? ' · ' + esc(x.pen) : ''}</option>`).join('')}</optgroup>
        <option value="__new">+ New series…</option><option value="__standalone">Make standalone (no series)</option><option value="__renumber">Keep series, just renumber</option></select></div>
      <div class="field grow hidden" id="bnewser"><label>New series title</label><input name="new_series_title" placeholder="My Bully"></div></div>
    <div class="row" id="bnum" style="margin-top:8px"><div class="field sm"><label>Number from</label><input name="number_from" type="number" step="0.5" value="1"></div>
      <div class="field grow"><label>Order</label><select name="order">${opts([['click', 'The order I clicked them'], ['title', 'Title A–Z'], ['released', 'Oldest release first']], 'click', null)}</select></div></div>
    <div class="note" id="bprev"></div>
    <h3>Details</h3>
    <div class="row"><div class="field grow"><label>Pen name</label><select name="pen_name_id">${penOpts('', '— leave unchanged —')}</select></div>
      <div class="field"><label>Writing stage</label><select name="status">${opts(META.book_statuses, '', '— leave unchanged —')}</select></div></div>
    <div class="row" style="margin-top:8px"><div class="field grow"><label>Genre</label><input name="genre" list="dlg2" placeholder="leave unchanged"></div>
      <div class="field grow"><label>Subgenre</label><input name="subgenre" list="dls2" placeholder="leave unchanged"></div></div>
    <datalist id="dlg2">${META.genres.map(g => `<option value="${esc(g)}">`).join('')}</datalist><datalist id="dls2">${META.subgenres.map(g => `<option value="${esc(g)}">`).join('')}</datalist>
    <h3>Tags <span class="muted" style="font-weight:400">— comma-separated</span></h3>
    <div class="row"><div class="field grow"><label>Add tropes</label><input name="add_trope" placeholder="Bully romance, Omegaverse"></div>
      <div class="field grow"><label>Add themes</label><input name="add_theme"></div></div>
    <div class="row" style="margin-top:8px"><div class="field grow"><label>Add keywords</label><input name="add_keyword"></div>
      <div class="field"><label>Heat level</label><input name="add_heat" placeholder="e.g. Explicit"></div></div>
    <div class="row" style="margin-top:8px"><div class="field grow"><label>Remove tags (any kind)</label><input name="remove_tags" placeholder="names to take off these books"></div></div>
    <h3>Format status</h3>
    <div class="row"><div class="field"><label>Set every</label><select name="edition_format">${opts(META.formats.map(x => [x, META.format_labels[x] || x]), '', '— none —')}</select></div>
      <div class="field"><label>edition to</label><select name="edition_status">${opts(META.edition_statuses, '', '—')}</select></div></div>`,
    async (f) => {
      let order = ids.slice();
      if (f.order === 'title') order.sort((a, b) => titles[ids.indexOf(a)].localeCompare(titles[ids.indexOf(b)], undefined, { numeric: true }));
      if (f.order === 'released') { const rel = id => (LIB.shown.find(b => b.id === id) || {}).released || '9999'; order.sort((a, b) => rel(a).localeCompare(rel(b))); }
      const m = f.series_mode, set = { pen_name_id: f.pen_name_id, status: f.status, genre: f.genre, subgenre: f.subgenre };
      if (m === '__new') { if (!f.new_series_title.trim()) { toast('Type the new series title', true); throw new Error('x'); } set.new_series_title = f.new_series_title; }
      else if (m === '__standalone') set.standalone = true;
      else if (m === '__renumber') set.number_only = true;
      else if (m) set.series_id = m;
      const split = x => (x || '').split(',').map(t => t.trim()).filter(Boolean);
      const allTags = split(f.remove_tags);
      const body = { ids: order, set, number_from: m && m !== '__standalone' ? f.number_from : '',
        tags_add: { trope: split(f.add_trope), theme: split(f.add_theme), keyword: split(f.add_keyword), heat: split(f.add_heat) },
        tags_remove: { trope: allTags, theme: allTags, keyword: allTags, heat: allTags },
        edition_format: f.edition_format, edition_status: f.edition_status };
      const r = await POST('/api/books/bulk', body);
      toast(`Updated ${r.updated} books`); LIB.sel = []; reload();
    });
  const form = $('form', d);
  const prev = () => {
    const m = form.series_mode.value, numbered = m && m !== '__standalone';
    $('#bnewser').classList.toggle('hidden', m !== '__new'); $('#bnum').classList.toggle('hidden', !numbered);
    let order = ids.map((id, i) => titles[i]);
    if (form.order.value === 'title') order = order.slice().sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    if (form.order.value === 'released') { const rel = t => (LIB.shown.find(b => b.title === t) || {}).released || '9999'; order = order.slice().sort((a, b) => rel(a).localeCompare(rel(b))); }
    const n0 = parseFloat(form.number_from.value || '1');
    $('#bprev').innerHTML = numbered ? order.slice(0, 12).map((t, i) => `<b>#${n0 + i}</b> ${esc(t)}`).join('<br>') + (order.length > 12 ? '<br>…' : '') : '';
  };
  ['series_mode', 'order', 'number_from'].forEach(n => form[n].addEventListener('input', prev)); prev();
}

function newBookDialog(preset = {}) {
  dialog(`<h2 style="margin-top:0">New book</h2>
    <div class="row"><div class="field grow"><label>Title</label><input name="title" required value="${esc(preset.title)}"></div></div>
    <div class="row" style="margin-top:8px"><div class="field grow"><label>Pen name</label><select name="pen_name_id">${penOpts(preset.pen_name_id)}</select></div>
      <div class="field grow"><label>Series</label><select name="series_id">${seriesOpts(preset.series_id)}</select></div>
      <div class="field sm"><label>Book #</label><input name="series_position" type="number" step="0.5"></div></div>
    <div class="row" style="margin-top:8px"><div class="field grow"><label>Genre</label><input name="genre" list="dl-genres"></div>
      <div class="field grow"><label>Subgenre</label><input name="subgenre" list="dl-subgenres"></div>
      <div class="field"><label>Status</label><select name="status">${opts(META.book_statuses, 'Idea', null)}</select></div></div>
    <label style="margin-top:10px">Create editions</label>
    <div class="row">${META.formats.map(f => `<label style="display:flex;gap:4px;align-items:center;font-size:12px;color:var(--text)"><input type="checkbox" name="fmt_${f}" ${f === 'eBook' ? 'checked' : ''}>${f}</label>`).join('')}</div>
    <datalist id="dl-genres">${META.genres.map(g => `<option value="${esc(g)}">`).join('')}</datalist>
    <datalist id="dl-subgenres">${META.subgenres.map(g => `<option value="${esc(g)}">`).join('')}</datalist>`,
    async d => {
      const formats = META.formats.filter(f => d['fmt_' + f]);
      const r = await POST('/api/books', { ...d, formats }); toast(`Created ${r.id}`); go('#/book/' + r.id);
    });
}

// ------------------------------------------------------------------ book detail
let BOOKTAB = 'overview';
async function bookView(v, id) {
  const b = await GET('/api/books/' + id);
  const tab = t => `<button class="${BOOKTAB === t[0] ? 'on' : ''}" data-tab="${t[0]}">${t[1]}</button>`;
  const done = b.steps.filter(s => ['Done', 'Skipped'].includes(s.status)).length;
  v.innerHTML = `
    <div class="muted"><a href="#/library">Library</a> ${b.series_id ? `› <a href="#/series/${b.series_id}">${esc(b.series_title)}</a>` : ''}</div>
    <div class="bookhead">
      <div class="cv" style="${coverStyle(b)}">${b.cover_path || b.cover_url ? '' : 'No cover'}</div>
      <div class="grow">
        <h1>${esc(b.title)} <span class="idchip">${b.id}</span></h1>
        <div class="sub">${esc(b.pen || 'No pen name')} · ${b.series_id ? `${esc(b.series_title)} #${b.series_position ?? '?'}` : 'Standalone'} · <span class="${stc(b.status)}">${esc(b.status)}</span></div>
        ${b.tagline ? `<div style="color:var(--yellow);font-style:italic;margin:2px 0 6px">${esc(b.tagline)}</div>` : ''}
        <div>${tagPills(b.tags)}</div>
        <div class="cards" style="margin-top:12px;grid-template-columns:repeat(4,minmax(120px,1fr))">
          <div class="card"><div class="k">Earned</div><div class="v pos">${money(b.earned)}</div></div>
          <div class="card"><div class="k">Cost</div><div class="v">${money(b.cost_own + b.cost_series_share)}</div>${b.cost_series_share ? `<div class="muted">incl. ${money(b.cost_series_share)} series share</div>` : ''}</div>
          <div class="card"><div class="k">Profit</div><div class="v ${cls(b.profit)}">${money(b.profit)}</div></div>
          <div class="card"><div class="k">Production</div><div class="v">${done}/${b.steps.length}</div></div>
        </div>
      </div>
    </div>
    <div class="tabs">${[['overview', 'Details & tags'], ['editions', `Editions & store IDs (${b.editions.length})`], ['production', 'Production'], ['money', 'Earnings & costs'], ['aliases', `Aliases (${b.aliases.length})`]].map(tab).join('')}</div>
    <div id="tabbody"></div>`;
  $$('.tabs button').forEach(bt => bt.onclick = () => { BOOKTAB = bt.dataset.tab; bookView(v, id); });
  const body = $('#tabbody');
  ({ overview: bookOverview, editions: bookEditions, production: bookProduction, money: bookMoney, aliases: bookAliases })[BOOKTAB](body, b);
}

function bookOverview(el, b) {
  const tagStr = k => b.tags.filter(t => t.kind === k).map(t => t.name).join(', ');
  el.innerHTML = `
    <form class="panel" id="bf">
      <div class="row"><div class="field grow w2"><label>Title</label><input name="title" value="${esc(b.title)}" required></div>
        <div class="field grow w2"><label>Subtitle</label><input name="subtitle" value="${esc(b.subtitle)}"></div></div>
      <div class="row" style="margin-top:8px">
        <div class="field grow"><label>Pen name</label><select name="pen_name_id">${penOpts(b.pen_name_id)}</select></div>
        <div class="field grow"><label>Series</label><select name="series_id">${seriesOpts(b.series_id)}</select></div>
        <div class="field sm"><label>Book #</label><input name="series_position" type="number" step="0.5" value="${b.series_position ?? ''}"></div>
        <div class="field"><label>Status</label><select name="status">${opts(META.book_statuses, b.status, null)}</select></div></div>
      <div class="row" style="margin-top:8px">
        <div class="field grow"><label>Genre</label><input name="genre" value="${esc(b.genre)}" list="dlg"></div>
        <div class="field grow"><label>Subgenre</label><input name="subgenre" value="${esc(b.subgenre)}" list="dls"></div>
        <div class="field sm"><label>Word count</label><input name="word_count" type="number" value="${b.word_count ?? ''}"></div></div>
      <div class="row" style="margin-top:8px"><div class="field grow"><label>Tagline</label><input name="tagline" value="${esc(b.tagline)}"></div></div>
      <div class="row" style="margin-top:8px"><div class="field grow"><label>Blurb</label><textarea name="blurb" style="font-family:inherit;min-height:180px">${esc(b.blurb)}</textarea></div></div>
      <div class="row" style="margin-top:8px"><div class="field grow"><label>Notes</label><textarea name="notes" style="font-family:inherit;min-height:50px">${esc(b.notes)}</textarea></div></div>
      <datalist id="dlg">${META.genres.map(g => `<option value="${esc(g)}">`).join('')}</datalist><datalist id="dls">${META.subgenres.map(g => `<option value="${esc(g)}">`).join('')}</datalist>
      <div class="row" style="margin-top:10px"><button>Save details</button><button type="button" class="sec" id="bfill" title="Fill empty fields from Google Books / Open Library">📖 Look up blurb &amp; details</button><button type="button" class="sec" id="btidy">✂ Split title / subtitle</button></div>
    </form>
    <form class="panel" id="tf"><div class="flex-between"><div><b>Tropes, themes & keywords</b> <span class="muted">— comma-separated</span></div>
      <button type="button" class="sec" id="aisug" title="Reads the title, blurb and notes">✨ Suggest from blurb</button></div>
      <div class="note hidden" id="aisugmsg"></div>
      ${META.tag_kinds.map(k => `<div style="margin-top:8px"><label>${k === 'heat' ? 'Heat level' : k[0].toUpperCase() + k.slice(1) + 's'}</label><input name="${k}" value="${esc(tagStr(k))}" list="dl-${k}">
        <datalist id="dl-${k}">${META.tags.filter(t => t.kind === k).map(t => `<option value="${esc(t.name)}">`).join('')}</datalist></div>`).join('')}
      <div style="margin-top:10px"><button>Save tags</button></div></form>
    <form class="panel" id="pf"><div class="flex-between"><div><b>Publishing metadata</b> <span class="muted">— ready to paste into KDP, D2D and Google Play</span></div><button>Save publishing info</button></div>
      <div style="margin-top:10px"><label>Short description (D2D) <span class="muted pcount" data-for="short_description" data-min="50" data-max="400"></span></label>
        <div class="row"><textarea name="short_description" class="grow" style="font-family:inherit;min-height:60px">${esc(b.short_description)}</textarea>${cpy('short_description')}</div></div>
      <h4 style="margin:14px 0 4px">Amazon KDP</h4>
      <label>Keyword strings <span class="muted">— 7 boxes, 50 characters each</span></label>
      ${[0,1,2,3,4,5,6].map(i => `<div class="row" style="margin-top:4px"><span class="muted" style="width:16px">${i+1}</span><input name="kw${i}" class="grow" maxlength="50" value="${esc(lines(b.amazon_keywords)[i])}"><span class="muted pcount" data-for="kw${i}" data-max="50" style="width:48px"></span>${cpy('kw'+i)}</div>`).join('')}
      <div style="margin-top:8px"><label>Categories <span class="muted">— one per line (e.g. Kindle eBooks › Romance › Romantic Suspense)</span></label>
        <div class="row"><textarea name="amazon_categories" class="grow" style="min-height:60px">${esc(b.amazon_categories)}</textarea>${cpy('amazon_categories')}</div></div>
      ${[['d2d', 'Draft2Digital'], ['google', 'Google Play Partner Center']].map(([v, name]) => `
      <h4 style="margin:14px 0 4px">${name}</h4>
      <label>Categories / subcategories <span class="muted">— one per line (e.g. Fiction › Romance › Suspense)</span></label>
      <div class="row"><textarea name="${v}_categories" class="grow" style="min-height:50px">${esc(b[v + '_categories'])}</textarea>${cpy(v + '_categories')}</div>
      <label style="display:block;margin-top:8px">BISAC subjects <span class="muted">— up to 8 (code + name, e.g. FIC027110 Romance / Suspense)</span></label>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px 12px">${[0,1,2,3,4,5,6,7].map(i => `<div class="row"><span class="muted" style="width:16px">${i+1}</span><input name="${v}b${i}" class="grow" value="${esc(lines(b[v + '_bisac'])[i])}">${cpy(v + 'b' + i)}</div>`).join('')}</div>`).join('')}
    </form>
    <div class="panel"><b>Cover</b>
      <div class="row" style="margin-top:8px"><div class="field"><label>Upload image</label><input type="file" id="coverfile" accept="image/*"></div>
        <form id="cf" class="row grow"><div class="field grow w2"><label>…or link to where it lives (Dropbox, Drive, Canva)</label><input name="cover_url" value="${esc(b.cover_url)}"></div><button>Save link</button></form></div>
      ${b.cover_url ? `<div class="note"><a href="${esc(b.cover_url)}" target="_blank">Open cover link ↗</a></div>` : ''}</div>
    <div class="panel"><button class="danger" id="delbook">Delete this book</button> <span class="muted">Royalty rows linked to it go back to the Unmatched queue.</span></div>`;
  const pf = $('#pf');
  const pcount = () => pf.querySelectorAll('.pcount').forEach(c => {
    const f = pf.elements[c.dataset.for]; const n = f.value.trim().length; const min = +(c.dataset.min || 0), max = +c.dataset.max;
    const bad = (n && n < min) || n > max || (c.dataset.for === 'short_description' && /\n/.test(f.value.trim()));
    c.textContent = `${n} / ${max}`; c.style.color = bad ? 'var(--red)' : '';
  });
  pf.addEventListener('input', pcount); pcount();
  pf.querySelectorAll('[data-copy]').forEach(btn => btn.onclick = () => { navigator.clipboard.writeText(pf.elements[btn.dataset.copy].value.trim()); toast('Copied'); });
  pf.onsubmit = async e => {
    e.preventDefault(); const d = formData(pf);
    const list = (pre, n) => Array.from({ length: n }, (_, i) => (d[pre + i] || '').trim()).join('\n').replace(/\n+$/, '');
    await PUT('/api/books/' + b.id, {
      short_description: (d.short_description || '').trim(), amazon_keywords: list('kw', 7),
      amazon_categories: (d.amazon_categories || '').trim(), d2d_categories: (d.d2d_categories || '').trim(), d2d_bisac: list('d2db', 8),
      google_categories: (d.google_categories || '').trim(), google_bisac: list('googleb', 8) });
    toast('Publishing info saved'); reload();
  };
  $('#bf').onsubmit = async e => { e.preventDefault(); await PUT('/api/books/' + b.id, formData(e.target)); toast('Saved'); reload(); };
  $('#tf').onsubmit = async e => {
    e.preventDefault(); const d = formData(e.target); const p = {};
    META.tag_kinds.forEach(k => p[k] = (d[k] || '').split(',').map(s => s.trim()).filter(Boolean));
    await PUT(`/api/books/${b.id}/tags`, p); toast('Tags saved'); reload();
  };
  $('#bfill').onclick = async () => {
    const r = await POST('/api/books/fill-details', { ids: [b.id] }); if (r.status === 'busy') { toast('Another job is running', true); return; }
    $('#bfill').textContent = '📖 Looking up…';
    const t = setInterval(async () => { const j = await GET('/api/jobs'); if (!j.running) { clearInterval(t);
      toast(j.result && j.result.filled ? 'Filled in from Google Books / Open Library' : 'No public record found for this book — it may be KDP-only'); reload(); } }, 1200);
  };
  $('#btidy').onclick = async () => { const r = await POST('/api/books/split-titles', { ids: [b.id] }); toast(r.changes.length ? 'Title split' : 'Nothing to split'); reload(); };
  $('#aisug').onclick = async () => {
    const bt = $('#aisug'), msg = $('#aisugmsg'), bf = $('#bf'), tf = $('#tf');
    bt.disabled = true; bt.textContent = '✨ Thinking…'; msg.classList.add('hidden');
    try {
      const s = await POST('/api/ai/suggest-book/' + b.id, { blurb: bf.blurb.value, notes: bf.notes.value, title: bf.title.value, subtitle: bf.subtitle.value });
      const filled = [];
      if (s.genre && !bf.genre.value) { bf.genre.value = s.genre; filled.push('genre'); }
      if (s.subgenre && !bf.subgenre.value) { bf.subgenre.value = s.subgenre; filled.push('subgenre'); }
      META.tag_kinds.forEach(k => {
        if (!s[k] || !s[k].length) return;
        const cur = tf[k].value.split(',').map(x => x.trim()).filter(Boolean);
        const merged = k === 'heat' && cur.length ? cur : [...new Set([...cur, ...s[k]])];
        if (merged.length !== cur.length) filled.push(k === 'heat' ? 'heat level' : k + 's');
        tf[k].value = merged.join(', ');
        tf[k].style.outline = '1px solid var(--yellow)';
      });
      msg.innerHTML = filled.length ? `Filled in ${filled.join(', ')} (highlighted). <b>Review, then click Save</b> — nothing is saved yet.${s.genre && bf.genre.value !== s.genre ? ` AI suggested genre “${esc(s.genre)}”${s.subgenre ? ' / ' + esc(s.subgenre) : ''}.` : ''}` : 'No new suggestions — your tags already cover it.';
      msg.classList.remove('hidden');
    } catch (e) { msg.innerHTML = `<span class="neg">${esc(e.message)}</span>${/set up/.test(e.message) ? ' <a href="#/settings">Open Settings →</a>' : ''}`; msg.classList.remove('hidden'); }
    bt.disabled = false; bt.textContent = '✨ Suggest from blurb';
  };
  $('#cf').onsubmit = async e => { e.preventDefault(); await PUT('/api/books/' + b.id, formData(e.target)); toast('Saved'); reload(); };
  $('#coverfile').onchange = async e => { const fd = new FormData(); fd.append('file', e.target.files[0]); await api(`/api/books/${b.id}/cover`, { method: 'POST', body: fd }); toast('Cover uploaded'); reload(); };
  $('#delbook').onclick = async () => { if (confirm(`Delete ${b.id} “${b.title}” and its editions/listings? This can't be undone.`)) { await DEL('/api/books/' + b.id); go('#/library'); } };
}

function listingRow(l) {
  return `<tr data-lid="${l.id}">
    <td>${esc(l.vendor)}${l.marketplace ? '<br><span class="muted">' + esc(l.marketplace) + '</span>' : ''}</td>
    <td class="mono">${esc(l.asin || '')}</td><td class="mono">${esc(l.isbn || '')}</td><td class="mono">${esc(l.store_id || '')}</td>
    <td>${l.url ? `<a href="${esc(l.url)}" target="_blank">Open ↗</a>` : '<span class="muted">—</span>'}</td>
    <td><span class="${stc(l.status)}">${esc(l.status || '')}</span>${l.live_date ? '<br><span class="muted">' + l.live_date + '</span>' : ''}</td>
    <td><button class="link" data-edit-l="${l.id}">Edit</button> <button class="danger" data-del-l="${l.id}">✕</button></td></tr>`;
}

function listingForm(l = {}) {
  return `<div class="row"><div class="field grow w2"><label>Paste a store link (fills in the IDs)</label><input name="url" value="${esc(l.url)}" class="linkpaste"></div></div>
    <div class="row" style="margin-top:8px">
      <div class="field"><label>Vendor</label><select name="vendor">${opts(META.vendors, l.vendor || 'Amazon KDP', null)}</select></div>
      <div class="field"><label>Marketplace</label><input name="marketplace" value="${esc(l.marketplace)}" placeholder="Amazon.com"></div>
      <div class="field"><label>ASIN</label><input name="asin" value="${esc(l.asin)}" class="mono"></div>
      <div class="field"><label>ISBN</label><input name="isbn" value="${esc(l.isbn)}" class="mono"></div>
      <div class="field"><label>Store / vendor ID</label><input name="store_id" value="${esc(l.store_id)}" class="mono"></div>
      <div class="field sm"><label>Live date</label><input name="live_date" type="date" value="${esc(l.live_date)}"></div>
      <div class="field sm"><label>Status</label><select name="status">${opts(['Live', 'Pending', 'Unpublished', 'Blocked'], l.status || 'Live', null)}</select></div></div>`;
}
function wireLinkPaste(root) {
  $$('.linkpaste', root).forEach(inp => inp.addEventListener('change', async () => {
    if (!inp.value.startsWith('http')) return;
    const p = await POST('/api/parse-link', { url: inp.value }); const f = inp.form;
    ['vendor', 'asin', 'isbn', 'store_id', 'marketplace'].forEach(k => { if (p[k] && f[k]) f[k].value = p[k]; });
    toast(p.vendor ? `Found ${p.vendor}${p.asin ? ' · ASIN ' + p.asin : ''}${p.store_id ? ' · ID ' + p.store_id : ''}${p.isbn ? ' · ISBN ' + p.isbn : ''}` : 'Saved the link; no ID found in it');
  }));
}

function bookEditions(el, b) {
  el.innerHTML = `
    <form class="panel row" id="newed"><div class="field"><label>Add edition — format</label><select name="format">${opts(META.formats.map(x => [x, META.format_labels[x] || x]), 'eBook', null)}</select></div>
      <div class="field sm"><label>Language</label><select name="language">${opts(META.languages, 'EN', null)}</select></div><button>+ Add edition</button>
      <span class="note">Translations get their own edition, e.g. <span class="idchip">${b.id}-EB-DE</span></span></form>
    ${b.editions.map(e => `<div class="edition" data-eid="${e.id}">
      <div class="flex-between"><div><b style="color:#fff">${esc(META.format_labels[e.format] || e.format)}</b> ${e.language !== 'EN' ? `<span class="pill theme">${e.language}</span>` : ''} <span class="idchip">${e.id}</span>
        ${e.isbns.length ? `<span class="muted"> · ISBN register: ${e.isbns.map(esc).join(', ')}</span>` : ''}</div>
        <button class="danger" data-del-e="${e.id}">Delete edition</button></div>
      <form class="row edform" style="margin-top:8px">
        <div class="field sm"><label>Status</label><select name="status">${opts(META.edition_statuses, e.status, null)}</select></div>
        <div class="field sm"><label>Publish date</label><input type="date" name="publish_date" value="${esc(e.publish_date)}"></div>
        <div class="field sm"><label>Price</label><input name="price" type="number" step="0.01" value="${e.price ?? ''}"></div>
        <div class="field sm"><label>Currency</label><input name="currency" value="${esc(e.currency || 'USD')}"></div>
        <div class="field grow"><label>Title on this edition (if different, e.g. translated title)</label><input name="title_override" value="${esc(e.title_override)}"></div>
        <button class="sec">Save</button></form>
      <h3>Store listings & identifiers</h3>
      ${e.listings.length ? `<table><thead><tr><th>Vendor</th><th>ASIN</th><th>ISBN</th><th>Store ID</th><th>Link</th><th>Status</th><th></th></tr></thead><tbody>${e.listings.map(listingRow).join('')}</tbody></table>` : '<div class="muted">No listings yet.</div>'}
      <details style="margin-top:8px"><summary class="btn sec" style="display:inline-block">+ Add listing</summary>
        <form class="addl" style="margin-top:8px">${listingForm()}<div style="margin-top:8px"><button>Add listing</button></div></form></details>
    </div>`).join('') || '<div class="panel muted">No editions yet.</div>'}`;
  $('#newed').onsubmit = async e => { e.preventDefault(); const r = await POST(`/api/books/${b.id}/editions`, formData(e.target)); toast('Added ' + r.id); reload(); };
  wireLinkPaste(el);
  $$('.edition', el).forEach(box => {
    const eid = box.dataset.eid;
    $('.edform', box).onsubmit = async e => { e.preventDefault(); await PUT('/api/editions/' + eid, formData(e.target)); toast('Saved'); reload(); };
    $('.addl', box).onsubmit = async e => {
      e.preventDefault(); const r = await POST(`/api/editions/${eid}/listings`, formData(e.target));
      toast(r.warning ? '⚠ ' + r.warning : `Listing added${r.rematched ? ` · ${r.rematched} royalty rows matched` : ''}`, !!r.warning); reload();
    };
  });
  $$('[data-del-e]', el).forEach(bt => bt.onclick = async () => { if (confirm('Delete edition ' + bt.dataset.delE + ' and its listings?')) { await DEL('/api/editions/' + bt.dataset.delE); reload(); } });
  $$('[data-del-l]', el).forEach(bt => bt.onclick = async () => { if (confirm('Delete this listing?')) { await DEL('/api/listings/' + bt.dataset.delL); reload(); } });
  $$('[data-edit-l]', el).forEach(bt => bt.onclick = () => {
    const l = b.editions.flatMap(e => e.listings).find(x => x.id == bt.dataset.editL);
    const d = dialog(`<h2 style="margin-top:0">Edit listing</h2>${listingForm(l)}`, async data => { const r = await PUT('/api/listings/' + l.id, data); toast(r.warning ? '⚠ ' + r.warning : 'Saved', !!r.warning); reload(); });
    wireLinkPaste(d);
  });
}

function bookProduction(el, b) {
  el.innerHTML = `<div class="panel" style="padding:0"><table><thead><tr><th>Step</th><th>Status</th><th>Date</th><th>Done by</th><th>File (path in BookVault or link)</th><th>Notes</th><th></th></tr></thead><tbody>
    ${b.steps.map(s => `<tr data-sid="${s.id}">
      <td>${esc(s.step)}</td>
      <td><select name="status">${opts(META.step_statuses, s.status, null)}</select></td>
      <td><input type="date" name="done_date" value="${esc(s.done_date)}" style="width:130px"></td>
      <td><select name="done_by">${opts(['Me', 'AI', 'Contractor', 'Family'], s.done_by)}</select></td>
      <td><input name="file_ref" value="${esc(s.file_ref)}" placeholder="${b.id}_…"></td>
      <td><input name="notes" value="${esc(s.notes)}"></td>
      <td>${s.file_ref && s.file_ref.startsWith('http') ? `<a href="${esc(s.file_ref)}" target="_blank">↗</a>` : ''} <button class="danger" data-del-s="${s.id}">✕</button></td></tr>`).join('')}
    </tbody></table></div>
    <form class="row" id="addstep"><div class="field w2"><label>Add a step (e.g. “Sensitivity read”, “Translation: DE”)</label><input name="step" required></div><button class="sec">+ Add step</button></form>`;
  $$('tr[data-sid]', el).forEach(tr => $$('input,select', tr).forEach(inp => inp.addEventListener('change', async () => {
    const d = {}; $$('input,select', tr).forEach(i => d[i.name] = i.value);
    await PUT('/api/steps/' + tr.dataset.sid, d); toast('Saved');
    if (inp.name === 'status' && d.status === 'Done' && !d.done_date) reload();
  })));
  $$('[data-del-s]', el).forEach(bt => bt.onclick = async () => { await DEL('/api/steps/' + bt.dataset.delS); reload(); });
  $('#addstep').onsubmit = async e => { e.preventDefault(); await POST(`/api/books/${b.id}/steps`, formData(e.target)); reload(); };
}

function bookMoney(el, b) {
  el.innerHTML = `
    <div class="row" style="align-items:flex-start">
      <div class="panel grow"><b>Earnings by month (matched royalty rows, USD)</b>
        ${b.earnings.length ? `<table><thead><tr><th>Month</th><th>Vendor</th><th>Format</th><th class="num">Units</th><th class="num">KENP</th><th class="num">USD</th></tr></thead>
          <tbody>${b.earnings.map(r => `<tr><td>${esc(r.month)}</td><td>${esc(r.vendor)}</td><td>${esc(r.format)}</td><td class="num">${r.units ?? ''}</td><td class="num">${r.kenp ? Math.round(r.kenp).toLocaleString() : ''}</td><td class="num">${money(r.usd)}</td></tr>`).join('')}</tbody></table>`
          : '<div class="muted note">No earnings matched to this book yet.</div>'}
        <h3>Ratings &amp; ranks</h3>
        ${b.rating_history.length ? `<table><thead><tr><th>Date</th><th>Marketplace</th><th class="num">Rank</th><th>Rating</th></tr></thead><tbody>${b.rating_history.map(r => `<tr><td>${esc(r.captured_at)}</td><td>${esc(r.marketplace)}</td><td class="num">${r.rank ? '#' + r.rank.toLocaleString() + ' <span class="muted">' + esc(r.store || '') + '</span>' : '—'}${(JSON.parse(r.subcategories || '[]')).map(c => `<div style="font-size:11px"><span style="color:var(--yellow)">#${c.rank.toLocaleString()}</span> <span class="muted">${esc(c.category)}</span></div>`).join('')}</td><td>${ratingCell({ rating: r.rating, count: r.rating_count })}</td></tr>`).join('')}</tbody></table>`
          : '<div class="muted note">None yet — paste your Book Report rank list on the Import page.</div>'}</div>
      <div class="panel" style="min-width:380px"><b>Costs for this book</b>
        ${b.expenses.length ? `<table>${b.expenses.map(x => `<tr><td>${x.date}</td><td>${esc(x.description || x.vendor || '')}<br><span class="muted">${esc(x.category || '')}</span></td><td class="num">${money(x.amount_usd)}</td><td><button class="danger" title="Delete this cost" data-del-x="${x.id}">✕</button></td></tr>`).join('')}</table>` : '<div class="muted note">None yet.</div>'}
        ${b.cost_series_share ? `<div class="note">+ ${money(b.cost_series_share)} share of series costs</div>` : ''}
        <form id="addx" style="margin-top:10px">
          <div class="row"><div class="field sm"><label>Date</label><input type="date" name="date" value="${today()}" required></div>
            <div class="field sm"><label>Amount</label><input name="amount" type="number" step="0.01" required></div>
            <div class="field sm"><label>Currency</label><input name="currency" value="USD"></div></div>
          <div class="row" style="margin-top:6px"><div class="field grow"><label>What</label><input name="description" placeholder="Cover design, narration…"></div></div>
          <div class="row" style="margin-top:6px"><div class="field grow"><label>Category</label><select name="category">${opts(META.categories, 'Contract labor (editing, covers, narration)', null)}</select></div>
            <div class="field"><label>Vendor</label><input name="vendor"></div></div>
          <div style="margin-top:8px"><button>+ Add cost</button></div></form></div></div>`;
  $('#addx').onsubmit = async e => { e.preventDefault(); await POST('/api/expenses', { ...formData(e.target), level: 'book', book_id: b.id, pen_name_id: b.pen_name_id }); toast('Cost added'); reload(); };
  $$('[data-del-x]', el).forEach(bt => bt.onclick = async () => { if (!confirm('Delete this cost?')) return; await DEL('/api/expenses/' + bt.dataset.delX); toast('Cost deleted'); reload(); });
}

function bookAliases(el, b) {
  el.innerHTML = `<div class="panel"><div class="note" style="margin-top:0">Aliases are the other names and IDs this book shows up under in royalty reports. They're saved automatically when you match a row in the Unmatched queue.</div>
    ${b.aliases.length ? `<table><thead><tr><th>Alias</th><th>Type</th><th>Vendor</th><th>Edition</th><th></th></tr></thead><tbody>${b.aliases.map(a => `<tr><td>${esc(a.alias)}</td><td>${esc(a.alias_type)}</td><td>${esc(a.vendor || '')}</td><td>${a.edition_id ? `<span class="idchip">${a.edition_id}</span>` : ''}</td><td><button class="danger" data-del-a="${a.id}">✕</button></td></tr>`).join('')}</tbody></table>` : '<div class="muted">None yet.</div>'}
    <form class="row" id="adda" style="margin-top:10px"><div class="field w2 grow"><label>Add alias (another title or ID this book appears as)</label><input name="alias" required></div>
      <div class="field sm"><label>Type</label><select name="alias_type">${opts([['title', 'Title'], ['identifier', 'ID']], 'title', null)}</select></div>
      <div class="field"><label>Vendor</label><select name="vendor">${opts(META.vendors, '', 'Any')}</select></div><button>Add</button></form></div>`;
  $('#adda').onsubmit = async e => { e.preventDefault(); const r = await POST(`/api/books/${b.id}/aliases`, formData(e.target)); toast(`Alias added${r.rematched ? ` · ${r.rematched} rows matched` : ''}`); reload(); };
  $$('[data-del-a]', el).forEach(bt => bt.onclick = async () => { await DEL('/api/aliases/' + bt.dataset.delA); reload(); });
}

// ------------------------------------------------------------------ series & pen names
async function seriesView(v, id) {
  if (id) {
    const s = await GET('/api/series/' + id);
    const earned = s.books.reduce((a, b) => a + b.earned, 0), cost = s.books.reduce((a, b) => a + b.cost, 0);
    v.innerHTML = `<div class="muted"><a href="#/series">Series</a></div>
      <h1>${esc(s.title)} <span class="idchip">${s.id}</span></h1>${s.tagline ? `<div style="color:var(--yellow);font-style:italic;margin-bottom:4px">${esc(s.tagline)}</div>` : ''}<div class="sub">${esc(s.pen || '')} · ${s.books.length}${s.planned_count ? ' of ' + s.planned_count : ''} books · <span class="${stc(s.status)}">${esc(s.status)}</span></div>
      <div class="cards"><div class="card"><div class="k">Earned</div><div class="v pos">${money(earned)}</div></div><div class="card"><div class="k">Cost</div><div class="v">${money(cost)}</div></div><div class="card"><div class="k">Profit</div><div class="v ${cls(earned - cost)}">${money(earned - cost)}</div></div></div>
      <div class="panel" style="padding:0"><table><thead><tr><th>#</th><th>ID</th><th>Title</th><th>Status</th><th>Formats</th><th>Prod.</th><th class="num">Earned</th><th class="num">Cost</th><th class="num">Profit</th><th class="num">Read-through</th></tr></thead><tbody>
      ${s.books.map((b, i) => `<tr><td>${b.series_position ?? '?'}</td><td><span class="idchip">${b.id}</span></td><td><a href="#/book/${b.id}">${esc(b.title)}</a></td><td><span class="${stc(b.status)}">${esc(b.status)}</span></td><td>${esc(b.formats || '')}</td><td class="muted">${b.steps_done}/${b.steps_total}</td><td class="num">${money(b.earned)}</td><td class="num">${b.cost ? money(b.cost) : '<span class="muted">—</span>'}</td><td class="num ${cls(b.profit)}">${money(b.profit)}</td>
        <td class="num muted">${i > 0 && s.books[0].earned > 0 ? Math.round(b.earned / s.books[0].earned * 100) + '%' : ''}</td></tr>`).join('')}</tbody></table></div>
      <div class="note">Read-through compares each book's earnings with Book 1's — a rough guide until unit data is in.</div>
      <form class="panel" id="smk" style="margin-top:14px"><b>Series marketing copy</b>
        <div class="row" style="margin-top:8px"><div class="field grow"><label>Series tagline</label><input name="tagline" value="${esc(s.tagline)}"></div></div>
        <div class="row" style="margin-top:8px"><div class="field grow"><label>Series blurb</label><textarea name="blurb" style="font-family:inherit;min-height:150px">${esc(s.blurb)}</textarea></div></div>
        <div class="row" style="margin-top:8px"><div class="field grow"><label>Content warnings (full)</label><textarea name="content_warning" style="font-family:inherit;min-height:150px">${esc(s.content_warning)}</textarea></div></div>
        <div class="row" style="margin-top:8px"><div class="field grow"><label>Content warning (short, for product pages)</label><textarea name="content_warning_short" style="font-family:inherit;min-height:60px">${esc(s.content_warning_short)}</textarea></div></div>
        <div style="margin-top:8px"><button>Save copy</button> <button type="button" class="sec" id="copyblurb">Copy blurb</button> <button type="button" class="sec" id="copycw">Copy short warning</button></div></form>
      <form class="panel" id="sf" style="margin-top:14px"><b>Edit series</b><div class="row" style="margin-top:8px">
        <div class="field grow"><label>Title</label><input name="title" value="${esc(s.title)}"></div>
        <div class="field"><label>Pen name</label><select name="pen_name_id">${penOpts(s.pen_name_id)}</select></div>
        <div class="field sm"><label>Planned books</label><input name="planned_count" type="number" value="${s.planned_count ?? ''}"></div>
        <div class="field sm"><label>Status</label><select name="status">${opts(['Planned', 'Active', 'Complete', 'Paused'], s.status, null)}</select></div>
        <button>Save</button> <button type="button" class="sec" id="numrel">Number by release date</button> <button type="button" class="sec" id="addbk">+ Add book to series</button> <button type="button" class="danger" id="dels">Delete series</button></div></form>`;
    $('#sf').onsubmit = async e => { e.preventDefault(); const r = await PUT('/api/series/' + id, formData(e.target)); toast(`Saved${r.books_updated ? ` · pen name set on ${r.books_updated} books` : ''}`); reload(); };
    $('#smk').onsubmit = async e => { e.preventDefault(); await PUT('/api/series/' + id, formData(e.target)); toast('Saved'); };
    $('#copyblurb').onclick = () => { navigator.clipboard.writeText($('#smk').blurb.value); toast('Series blurb copied'); };
    $('#copycw').onclick = () => { navigator.clipboard.writeText($('#smk').content_warning_short.value); toast('Short warning copied'); };
    $('#addbk').onclick = () => newBookDialog({ series_id: id, pen_name_id: s.pen_name_id });
    $('#numrel').onclick = async () => {
      const order = s.books.slice().sort((a, b) => (a.released || '9999').localeCompare(b.released || '9999') || a.title.localeCompare(b.title, undefined, { numeric: true }));
      const missing = order.filter(b => !b.released).length;
      if (!confirm(`Number these ${order.length} books 1–${order.length} by release date?${missing ? `\n${missing} have no release date and will go last (by title).` : ''}\n\n` + order.map((b, i) => `#${i + 1}  ${b.title}`).join('\n'))) return;
      await POST('/api/books/bulk', { ids: order.map(b => b.id), set: { number_only: true }, number_from: 1 }); toast('Numbered'); reload();
    };
    $('#dels').onclick = async () => { if (confirm('Delete this series? Its books become standalones.')) { await DEL('/api/series/' + id); go('#/series'); } };
    return;
  }
  const list = await GET('/api/series');
  v.innerHTML = `<h1>Series</h1><div class="sub">Books nest under series; series nest under pen names.</div>
    <form class="panel row" id="ns"><div class="field grow"><label>New series title</label><input name="title" required></div>
      <div class="field"><label>Pen name</label><select name="pen_name_id">${penOpts('')}</select></div>
      <div class="field sm"><label>Planned books</label><input name="planned_count" type="number"></div><button>+ Add series</button></form>
    <div class="panel" style="padding:0"><table><thead><tr><th>ID</th><th>Series</th><th>Pen name</th><th>Books</th><th>Status</th></tr></thead><tbody>
    ${list.map(s => `<tr><td><span class="idchip">${s.id}</span></td><td><a href="#/series/${s.id}">${esc(s.title)}</a></td><td>${esc(s.pen || '')}</td><td>${s.published}/${s.books}${s.planned_count ? ' of ' + s.planned_count : ''} published</td><td><span class="${stc(s.status)}">${esc(s.status)}</span></td></tr>`).join('') || '<tr><td colspan=5 class="muted">No series yet.</td></tr>'}</tbody></table></div>`;
  $('#ns').onsubmit = async e => { e.preventDefault(); const r = await POST('/api/series', { ...formData(e.target), status: 'Planned' }); toast('Created ' + r.id); reload(); };
}

async function pensView(v) {
  const list = await GET('/api/pen-names');
  v.innerHTML = `<h1>Pen names</h1><div class="sub">Each pen name gets a short code used in its ID and BookVault folder (e.g. <span class="idchip">PN-JD</span>).</div>
    <form class="panel row" id="np"><div class="field grow"><label>Pen name</label><input name="name" required></div><div class="field sm"><label>Code (optional)</label><input name="code" placeholder="PW"></div>
      <div class="field grow"><label>Genres</label><input name="genres"></div><button>+ Add pen name</button></form>
    <div class="panel" style="padding:0"><table><thead><tr><th>ID</th><th>Name</th><th>Genres</th><th>Series</th><th>Books</th><th>Notes</th><th></th></tr></thead><tbody>
    ${list.map(p => `<tr data-pid="${p.id}"><td><span class="idchip">${p.id}</span></td><td><input name="name" value="${esc(p.name)}"></td><td><input name="genres" value="${esc(p.genres)}"></td>
      <td>${p.series_count}</td><td><a href="#/library" data-pen="${p.id}">${p.books}</a></td><td><input name="notes" value="${esc(p.notes)}"></td><td><button class="danger" data-del-p="${p.id}">✕</button></td></tr>`).join('') || '<tr><td colspan=7 class="muted">No pen names yet.</td></tr>'}</tbody></table></div>`;
  $('#np').onsubmit = async e => { e.preventDefault(); const r = await POST('/api/pen-names', formData(e.target)); toast('Created ' + r.id); reload(); };
  $$('tr[data-pid] input').forEach(i => i.onchange = async () => { const tr = i.closest('tr'); const d = {}; $$('input', tr).forEach(x => d[x.name] = x.value); await PUT('/api/pen-names/' + tr.dataset.pid, d); toast('Saved'); });
  $$('[data-pen]').forEach(a => a.onclick = () => sessionStorage.setItem('libf', JSON.stringify({ pen: a.dataset.pen })));
  $$('[data-del-p]').forEach(bt => bt.onclick = async () => { if (confirm('Delete this pen name?')) { await DEL('/api/pen-names/' + bt.dataset.delP); reload(); } });
}

// ------------------------------------------------------------------ import
async function importView(v) {
  const hist = await GET('/api/imports');
  v.innerHTML = `<h1>Import</h1><div class="sub">Royalty reports, pasted income, and your book catalog.</div>
    <div class="panel"><b>1 · Upload a royalty or payment report</b> <span class="muted">— .xlsx, .xls, .csv</span>
      <div class="drop" id="drop" style="margin-top:10px">Drop a report here, or click to choose<br><span class="note">KDP Payments reports import automatically. Per-title reports (KDP royalties, D2D, Google, Eglobal, Dreame…) ask you to confirm the columns once per vendor.</span></div>
      <input type="file" id="rfile" class="hidden" accept=".xlsx,.xlsm,.csv,.tsv,.txt"><div id="mapping"></div></div>
    <div class="panel"><b>2 · Paste income from a web page</b> <span class="muted">— for vendors with no download (NovelSnack, etc.)</span>
      <div class="note">On the vendor's income page, select the table (or the whole page with ⌘A), copy (⌘C), and paste below.</div>
      <form id="pastef"><div class="row" style="margin-top:8px">
        <div class="field"><label>Vendor</label><select name="vendor">${opts(META.vendors, 'NovelSnack', null)}</select></div>
        <div class="field w2"><label>What you're pasting</label><select name="mode">${opts([['totals', 'Monthly totals list (e.g. 2026-10  $52.46)'], ['titles', 'One month’s per-book details']], 'totals', null)}</select></div>
        <div class="field sm" id="permonth"><label>Month</label><input type="month" name="period"></div>
        <div class="field sm"><label>Currency</label><input name="currency" value="USD"></div></div>
        <textarea name="text" style="margin-top:8px;min-height:120px" placeholder="Paste here…"></textarea>
        <div id="pprev" class="note"></div>
        <div style="margin-top:8px"><button>Import pasted income</button></div></form>
      <div class="note">Monthly totals count toward income and taxes. Per-book details tie earnings to each book. If you enter both for the same vendor, the totals are used for taxes so nothing is counted twice.</div></div>
    <div class="panel"><b>3 · Bulk-load your catalog</b> <span class="muted">— books, series, pen names, ASINs/ISBNs from one CSV or spreadsheet</span>
      <div class="row" style="margin-top:8px"><a class="btn sec" href="/api/catalog/template">Download template</a><input type="file" id="catfile" accept=".csv,.xlsx" style="max-width:320px">
        <label style="display:flex;gap:6px;align-items:center;color:var(--text)"><input type="checkbox" id="catover"> Update books already in the tracker with this file's values</label></div>
      <div class="note">One row per edition. Rows with the same title + pen name become one book with several editions. Tropes/themes separated by semicolons.</div></div>
    <div class="panel"><b>4 · Ratings &amp; ranks</b> <span class="muted">— paste Book Report's list of ranks and ratings</span>
      <div class="note">In Book Report, open <b>Ranks and Ratings</b> (tick <i>Main</i>, <i>Top Subcategory</i> and <i>Show the star rating</i> in its Rank Settings, and set <i>Books to show</i> as high as it goes), click <b>Update</b>, then press ⌘A, ⌘C and paste below. Each paste is saved as a dated snapshot, so you build a history over time.</div>
      <form id="ratf"><textarea name="text" style="margin-top:8px;min-height:110px" placeholder="Paste here…"></textarea>
        <div class="row" style="margin-top:8px"><div class="field sm"><label>Snapshot date</label><input type="date" name="date" value="${today()}"></div><button>Save ratings &amp; ranks</button></div>
        <div id="ratprev" class="note"></div></form></div>
    <h2>Import history</h2>
    <div class="panel" style="padding:0"><table><thead><tr><th>Date</th><th>File</th><th>Vendor</th><th>Kind</th><th class="num">Rows</th><th></th></tr></thead><tbody>
    ${hist.map(h => `<tr><td>${h.imported_at.slice(0, 16)}</td><td>${esc(h.filename)}</td><td>${esc(h.vendor || '')}</td><td>${esc(h.kind)}</td><td class="num">${h.rows}${h.set_aside ? `<br><span class="muted" title="Book Report already covers these platform-months, so these rows are kept but not counted">${h.set_aside} set aside</span>` : ''}</td><td><button class="danger" data-undo="${h.id}">Undo</button></td></tr>`).join('') || '<tr><td colspan=6 class="muted">Nothing imported yet.</td></tr>'}</tbody></table></div>`;

  const drop = $('#drop'), rf = $('#rfile');
  drop.onclick = () => rf.click();
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); uploadReport(e.dataTransfer.files[0]); };
  rf.onchange = () => uploadReport(rf.files[0]);

  const pf = $('#pastef');
  const togglePM = () => $('#permonth').classList.toggle('hidden', pf.mode.value !== 'titles');
  togglePM(); pf.mode.onchange = () => { togglePM(); preview(); };
  let pt; const preview = async () => {
    if (!pf.text.value.trim()) { $('#pprev').textContent = ''; return; }
    const r = await POST('/api/import/paste/preview', { mode: pf.mode.value, text: pf.text.value });
    $('#pprev').innerHTML = r.rows.length ? `Found ${r.rows.length} rows: ` + r.rows.slice(0, 8).map(x => `<b>${esc(x.period || x.title)}</b> ${money(x.amount)}`).join(' · ') + (r.rows.length > 8 ? ' …' : '')
      : '<span class="warn">No amounts recognised yet.</span>';
  };
  pf.text.oninput = () => { clearTimeout(pt); pt = setTimeout(preview, 300); };
  pf.onsubmit = async e => {
    e.preventDefault(); const d = formData(pf);
    if (d.mode === 'titles' && !d.period) { toast('Pick the month these per-book amounts are for.', true); return; }
    const r = await POST('/api/import/paste', d);
    if (r.status === 'duplicate') { toast(r.message, true); return; }
    toast(`Imported ${r.rows} rows${r.set_aside ? ` · ${r.set_aside} set aside (Book Report covers that month)` : ''}${r.unmatched ? ` · ${r.unmatched} need matching` : ''}`);
    if (r.unmatched) go('#/unmatched'); else reload();
  };

  const rf2 = $('#ratf'); let rt2;
  rf2.text.oninput = () => { clearTimeout(rt2); rt2 = setTimeout(async () => {
    if (!rf2.text.value.trim()) { $('#ratprev').textContent = ''; return; }
    const r = await POST('/api/ratings/preview', { text: rf2.text.value });
    $('#ratprev').innerHTML = r.rows.length ? `Found ${r.rows.length} books (${r.rows.filter(x => x.book_id).length} matched): ` + r.rows.slice(0, 6).map(x => `<b>${esc(x.title.slice(0, 40))}${x.title.length > 40 ? '…' : ''}</b> ${x.rank ? '#' + x.rank.toLocaleString() : ''} ${x.rating != null ? x.rating + '★ (' + x.count + ')' : 'no ratings'}${x.book_id ? '' : ' <span class="warn">(new)</span>'}`).join(' · ') + (r.rows.length > 6 ? ' …' : '')
      : '<span class="warn">No ranks or ratings recognised yet.</span>';
  }, 300); };
  rf2.onsubmit = async e => {
    e.preventDefault(); const r = await POST('/api/ratings/paste', formData(rf2));
    toast(`Saved ${r.rows} ratings & ranks for ${r.date}${r.unmatched ? ` · ${r.unmatched} titles to link on the Unmatched page` : ''}`);
    if (r.unmatched) go('#/unmatched'); else reload();
  };
  $('#catfile').onchange = async e => {
    const fd = new FormData(); fd.append('file', e.target.files[0]); fd.append('overwrite', $('#catover').checked ? '1' : '');
    const r = await api('/api/catalog/import', { method: 'POST', body: fd }); e.target.value = '';
    toast(`Catalog: ${r.books} new books${r.updated ? `, ${r.updated} updated` : ''}, ${r.editions} editions, ${r.listings} listings${r.covers ? `, ${r.covers} covers` : ''}${r.rematched ? `, ${r.rematched} royalty rows matched` : ''}${r.missing_files.length ? ` · couldn't find ${r.missing_files.length} cover file(s) — check the BookVault path in Settings` : ''}`, r.missing_files.length > 0); reload();
  };
  $$('[data-undo]').forEach(bt => bt.onclick = async () => { if (confirm('Remove everything this import added?')) { await DEL('/api/imports/' + bt.dataset.undo); toast('Import removed'); reload(); } });
}

async function uploadReport(file) {
  if (!file) return;
  const fd = new FormData(); fd.append('file', file);
  const r = await api('/api/import/upload', { method: 'POST', body: fd });
  if (r.status === 'duplicate') { toast(r.message, true); return; }
  if (r.status === 'imported') {
    const s = r.summary;
    toast(`KDP Payments: ${s.payments} payments, ${s.first_period} → ${s.last_period}, ${money(s.usd)}${s.estimated ? ` (${s.estimated} awaiting bank FX — estimated)` : ''}`);
    setTimeout(() => go('#/income'), 600); return;
  }
  const m = $('#mapping'); const saved = r.saved_mapping || {};
  const sheetHtml = r.sheets.map((sh, i) => `<label style="display:flex;gap:6px;align-items:center;color:var(--text)"><input type="checkbox" name="sheet_${i}" value="${esc(sh.name)}" ${i === 0 || /ebook|paperback|hardcover|kenp|audio|royalt/i.test(sh.name) ? 'checked' : ''}> ${esc(sh.name)} <span class="muted">(${sh.rows} rows)</span></label>`).join('');
  const sh0 = r.sheets[0];
  m.innerHTML = `<form id="mapf" style="margin-top:12px"><div class="note">Confirm which column is which for <b>${esc(r.filename)}</b>. Saved per vendor for next time.</div>
    <div class="row" style="margin-top:8px"><div class="field"><label>Vendor</label><select name="vendor">${opts(META.vendors, r.vendor, 'Choose…')}</select></div></div>
    ${r.sheets.length > 1 ? `<div style="margin-top:8px"><label>Sheets to import</label>${sheetHtml}<label style="display:flex;gap:6px;align-items:center;color:var(--text);margin-top:4px"><input type="checkbox" name="format_from_sheet"> Use the sheet name as the format (eBook, Paperback…)</label></div>` : ''}
    <div class="row" style="margin-top:8px">${r.fields.map(f => `<div class="field"><label>${f}${['royalty'].includes(f) ? ' *' : ''}</label><select name="map_${f}">${opts(sh0.headers.filter(Boolean), saved[f] || sh0.guess[f] || '', '—')}</select></div>`).join('')}</div>
    <div style="overflow-x:auto;margin-top:10px"><table><thead><tr>${sh0.headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${sh0.preview.map(row => `<tr>${row.map(c => `<td class="muted">${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <div style="margin-top:10px"><button>Import rows</button></div></form>`;
  $('#mapf').onsubmit = async e => {
    e.preventDefault(); const d = formData(e.target);
    const mapping = {}; r.fields.forEach(f => mapping[f] = d['map_' + f] || '');
    const sheets = r.sheets.length > 1 ? r.sheets.filter((s, i) => d['sheet_' + i]).map(s => s.name) : [sh0.name];
    const res = await POST('/api/import/titles', { token: r.token, vendor: d.vendor, mapping, sheets, format_from_sheet: !!d.format_from_sheet });
    toast(`Imported ${res.rows} rows · ${res.matched} matched · ${res.unmatched} to review${res.set_aside ? ` · ${res.set_aside} rows set aside (Book Report already covers those months, so they aren't counted twice)` : ''}${res.missing_fx.length ? ` · missing exchange rate for ${res.missing_fx.join(', ')} (add in Settings)` : ''}`, res.missing_fx.length > 0);
    go(res.unmatched ? '#/unmatched' : '#/import');
  };
}

// ------------------------------------------------------------------ unmatched queue
async function unmatchedView(v) {
  const groups = await GET('/api/unmatched');
  const ratUn = await GET('/api/ratings/unmatched');
  const brTitles = new Set(groups.filter(g => g.from_br).map(g => g.raw_title)).size;
  v.innerHTML = `<h1>Unmatched royalties</h1><div class="sub">${groups.length} titles/IDs from reports that aren't linked to a book yet. Link each one once — the app remembers it for every future report.</div>
    ${brTitles ? `<div class="panel flex-between"><div><b>${brTitles} titles came from Book Report</b><div class="note" style="margin:0">Book Report knows each one's pen name and series, so the app can create the books, pen names, series, editions and ASIN listings for all of them in one go. Titles that already exist in your library are linked instead of duplicated.</div></div>
      <button id="brbulk">Create &amp; link all from Book Report</button></div>` : ''}
    ${groups.map((g, i) => `<div class="panel" data-i="${i}"><div class="flex-between"><div>
        <b style="color:#fff">${esc(g.raw_title || '(no title)')}</b> ${g.raw_identifier ? `<span class="idchip">${esc(g.raw_identifier)}</span>` : ''}
        <div class="muted">${g.author ? esc(g.author) + ' · ' : ''}${g.series ? esc(g.series) + (g.series_number ? ' #' + g.series_number : '') + ' · ' : ''}${esc(g.vendor)} · ${esc(g.formats || '')} · ${g.n} rows · ${esc(g.first)}${g.last !== g.first ? ' → ' + esc(g.last) : ''} · <b class="pos">${money(g.usd)}</b></div></div>
        <button class="danger" data-ign="${i}">Ignore</button></div>
      <div class="row" style="margin-top:8px">
        ${g.suggestions.map(s => `<button class="sec" data-pick="${s.book_id}">${esc(s.title)} <span class="muted">${esc(s.pen || '')} · ${Math.round(s.score * 100)}%</span></button>`).join('')}
        <div class="field w2"><label>…or pick any book</label><select class="anybook"><option value="">Choose a book…</option></select></div>
        <button class="sec" data-new="${i}">+ Create new book from this</button></div></div>`).join('') || '<div class="panel muted">All caught up — every royalty row is linked to a book. 🎉</div>'}
    ${ratUn.length ? `<h2>Ratings &amp; ranks to link (${ratUn.length})</h2><div class="sub">Titles from your pasted rank list that didn't match a book. Link once; future pastes match automatically.</div>
      ${ratUn.map((r, i) => `<div class="panel" data-ri="${i}"><b style="color:#fff">${esc(r.raw_title)}</b> <span class="muted">${r.rating != null ? r.rating + '★ (' + r.count + ')' : ''} · ${esc(r.last)}</span>
        <div class="row" style="margin-top:8px">${r.suggestions.map(sg => `<button class="sec" data-rpick="${sg.book_id}">${esc(sg.title)} <span class="muted">${Math.round(sg.score * 100)}%</span></button>`).join('')}
        <div class="field w2"><label>…or pick any book</label><select class="ranybook"><option value="">Choose a book…</option></select></div></div></div>`).join('')}` : ''}`;
  if (ratUn.length) {
    const bl = await GET('/api/books');
    const bo2 = bl.map(b => `<option value="${b.id}">${esc(b.title)} · ${esc(b.pen || '')} (${b.id})</option>`).join('');
    $$('.ranybook').forEach(x => x.insertAdjacentHTML('beforeend', bo2));
    $$('.panel[data-ri]').forEach(p => {
      const r = ratUn[p.dataset.ri];
      const link = async bid => { await POST('/api/ratings/assign', { raw_title: r.raw_title, book_id: bid }); toast('Linked'); reload(); };
      $$('[data-rpick]', p).forEach(bt => bt.onclick = () => link(bt.dataset.rpick));
      $('.ranybook', p).onchange = e => e.target.value && link(e.target.value);
    });
  }
  if (!groups.length) return;
  if ($('#brbulk')) $('#brbulk').onclick = async () => {
    if (!confirm(`Create or link ${brTitles} Book Report titles now? You can edit or delete any of them afterwards.`)) return;
    const r = await POST('/api/bookreport/create-books', {});
    toast(`${r.created} books created · ${r.linked} titles linked${r.also_matched ? ` · ${r.also_matched} more rows matched` : ''}`); reload();
  };
  const books = await GET('/api/books');
  const bo = books.map(b => `<option value="${b.id}">${esc(b.title)} · ${esc(b.pen || '')} (${b.id})</option>`).join('');
  $$('.anybook').forEach(s => s.insertAdjacentHTML('beforeend', bo));
  const assign = async (g, extra) => {
    const r = await POST('/api/unmatched/assign', { vendor: g.vendor, raw_title: g.raw_title, raw_identifier: g.raw_identifier, format: (g.formats || '').split(',')[0], ...extra });
    toast(`Linked to ${r.book_id}${r.also_matched ? ` · ${r.also_matched} more rows matched automatically` : ''}`); reload();
  };
  $$('.panel[data-i]').forEach(p => {
    const g = groups[p.dataset.i];
    $$('[data-pick]', p).forEach(bt => bt.onclick = () => assign(g, { book_id: bt.dataset.pick }));
    $('.anybook', p).onchange = e => e.target.value && assign(g, { book_id: e.target.value });
    $('[data-new]', p).onclick = () => dialog(`<h2 style="margin-top:0">New book from report row</h2>
      <div class="field"><label>Title</label><input name="title" value="${esc((g.raw_title || '').replace(/\s*\([^)]*\)\s*$/, ''))}" required></div>
      <div class="row" style="margin-top:8px"><div class="field grow"><label>Pen name</label><select name="pen_name_id">${penOpts('')}</select></div>
      <div class="field grow"><label>Series</label><select name="series_id">${seriesOpts('')}</select></div></div>`,
      d => assign(g, { create: d }));
    $('[data-ign]', p).onclick = async () => { await POST('/api/unmatched/ignore', g); reload(); };
  });
}

// ------------------------------------------------------------------ income
async function incomeView(v) {
  const d = await GET('/api/reports/income');
  const vf = sessionStorage.getItem('incvendor') || '';
  const pick = r => !vf || r.vendor === vf;
  const ys = d.by_year_source.filter(pick);
  const years = [...new Set(ys.map(r => r.year))].sort();
  const vendors = vf ? [vf] : d.vendors;
  const VC = ['var(--accent2)', '#c586c0', '#4ec9b0', '#dcdcaa', '#ce9178', '#9cdcfe'];
  const vcol = vn => VC[d.vendors.indexOf(vn) % VC.length];
  // chart: last 24 months, stacked by platform
  const months = [...new Set(d.by_month.filter(pick).map(r => r.month))].sort().slice(-24);
  const mv = (m, vn) => d.by_month.find(r => r.month === m && r.vendor === vn)?.usd || 0;
  const mtot = m => vendors.reduce((a, vn) => a + mv(m, vn), 0);
  const maxM = Math.max(1, ...months.map(mtot));
  const cell = (vn, y, s) => ys.find(r => r.vendor === vn && r.year === y && r.source === s)?.usd;
  const vtot = (vn, y) => ys.filter(r => r.vendor === vn && r.year === y).reduce((a, r) => a + (r.usd || 0), 0);
  const tot = y => ys.filter(r => r.year === y).reduce((a, r) => a + (r.usd || 0), 0);
  const pays = d.payments.filter(pick);
  v.innerHTML = `<div class="flex-between"><div><h1>Income received</h1><div class="sub">From payment reports (KDP Payments) and pasted monthly totals (NovelSnack, etc.). Grouped by payment date, in USD.</div></div>
      <div class="field"><label>Platform</label><select id="incv">${opts(d.vendors, vf, 'All platforms')}</select></div></div>
    <div class="panel"><div class="flex-between"><b>Last 24 months${vf ? ' · ' + esc(vf) : ''}</b>
        <div>${vendors.map(vn => `<span style="display:inline-flex;align-items:center;gap:5px;margin-left:12px;font-size:12px"><span style="width:10px;height:10px;border-radius:2px;background:${vcol(vn)}"></span>${esc(vn)}</span>`).join('')}</div></div>
      ${months.length ? `<div class="bars">${months.map(m => `<div style="flex:1;min-width:14px;height:${Math.max(1, mtot(m) / maxM * 100)}%;display:flex;flex-direction:column-reverse" title="${m}: ${money(mtot(m))}${vendors.length > 1 ? ' — ' + vendors.filter(vn => mv(m, vn)).map(vn => vn + ' ' + money(mv(m, vn))).join(', ') : ''}">
          ${vendors.map(vn => mv(m, vn) ? `<div style="height:${mv(m, vn) / mtot(m) * 100}%;background:${vcol(vn)};${vn === vendors[vendors.length - 1] ? 'border-radius:2px 2px 0 0' : ''}"></div>` : '').join('')}</div>`).join('')}</div>
      <div class="barlabels">${months.map(m => `<div>${m.slice(2).replace('-', '/')}</div>`).join('')}</div>` : '<div class="muted">No payments yet.</div>'}</div>
    <div class="panel" style="overflow-x:auto"><b>By platform, income type and year (USD)</b>
      <table style="margin-top:6px"><thead><tr><th>Platform / income type</th>${years.map(y => `<th class="num">${y}</th>`).join('')}</tr></thead><tbody>
      ${vendors.map(vn => {
        const srcs = [...new Set(ys.filter(r => r.vendor === vn).map(r => r.source))];
        return `<tr><td style="color:#fff"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${vcol(vn)};margin-right:6px"></span><b>${esc(vn)}</b></td>${years.map(y => `<td class="num"><b>${vtot(vn, y) ? money(vtot(vn, y)) : ''}</b></td>`).join('')}</tr>` +
          srcs.map(s => `<tr><td style="padding-left:28px" class="muted">${esc(s)}</td>${years.map(y => `<td class="num muted">${cell(vn, y, s) != null ? money(cell(vn, y, s)) : ''}</td>`).join('')}</tr>`).join('');
      }).join('')}
      ${vendors.length > 1 ? `<tr><td><b>All platforms</b></td>${years.map(y => `<td class="num"><b>${money(tot(y))}</b></td>`).join('')}</tr>` : ''}</tbody></table></div>
    <h2>Payments</h2>
    <div class="panel" style="padding:0"><table><thead><tr><th>Paid</th><th>Platform</th><th>Marketplace</th><th>Sales period</th><th class="num">Net (local)</th><th class="num">FX</th><th class="num">USD</th></tr></thead><tbody>
    ${pays.map(p => `<tr><td>${esc(p.payment_date)}</td><td>${esc(p.vendor)}</td><td>${p.marketplace !== p.vendor ? esc(p.marketplace) : ''}</td><td class="muted">${esc(p.period_start)} → ${esc(p.period_end)}</td>
      <td class="num">${money(p.net, p.currency)}</td><td class="num muted">${p.fx_rate ? p.fx_rate.toFixed(4) : ''}${p.fx_estimated ? ' <span class="warn" title="Bank FX pending — estimated from the latest known rate">est.</span>' : ''}</td><td class="num">${money(p.usd)}</td></tr>`).join('') || '<tr><td colspan=7 class="muted">None yet.</td></tr>'}</tbody></table></div>`;
  $('#incv').onchange = e => { sessionStorage.setItem('incvendor', e.target.value); reload(); };
}

// ------------------------------------------------------------------ expenses
async function expensesView(v) {
  const yr = sessionStorage.getItem('xyear') || String(new Date().getFullYear());
  const [list, subs, years] = await Promise.all([GET('/api/expenses?year=' + (yr === 'all' ? '' : yr)), GET('/api/subscriptions'), GET('/api/reports/years')]);
  const books = await GET('/api/books');
  const total = list.reduce((a, x) => a + (x.amount_usd || 0), 0);
  const ys = [...new Set([String(new Date().getFullYear()), ...years])].sort().reverse();
  v.innerHTML = `<div class="flex-between"><div><h1>Expenses</h1><div class="sub">Book costs, series costs, and business overhead (subscriptions, software, AI tools, memberships…).</div></div>
      <div class="field sm"><label>Year</label><select id="xy">${opts([...ys, ['all', 'All years']], yr, null)}</select></div></div>
    <form class="panel" id="xf"><b>Add expense</b>
      <div class="row" style="margin-top:8px">
        <div class="field sm"><label>Date</label><input type="date" name="date" value="${today()}" required></div>
        <div class="field sm"><label>Amount</label><input name="amount" type="number" step="0.01" required></div>
        <div class="field sm"><label>Currency</label><input name="currency" value="USD"></div>
        <div class="field"><label>Vendor</label><input name="vendor"></div>
        <div class="field grow"><label>Description</label><input name="description"></div></div>
      <div class="row" style="margin-top:8px">
        <div class="field grow"><label>Tax category <button type="button" class="link" id="xsug" title="Suggest from vendor + description">✨ suggest</button></label><select name="category">${opts(META.categories, 'Software & subscriptions', null)}</select></div>
        <div class="field"><label>Applies to</label><select name="level">${opts([['business', 'Whole business'], ['book', 'One book'], ['series', 'A series']], 'business', null)}</select></div>
        <div class="field grow lv lv-book hidden"><label>Book</label><select name="book_id">${opts(books.map(b => [b.id, `${b.title} (${b.id})`]), '', '—')}</select></div>
        <div class="field grow lv lv-series hidden"><label>Series</label><select name="series_id">${seriesOpts('', '—')}</select></div>
        <div class="field"><label>Pen name (optional)</label><select name="pen_name_id">${penOpts('')}</select></div>
        <div class="field"><label>Receipt</label><input type="file" name="receipt"></div>
        <button>Add</button></div></form>
    <div class="flex-between"><h2>${yr === 'all' ? 'All years' : yr} · ${money(total)}</h2></div>
    <div class="panel" style="padding:0"><table><thead><tr><th>Date</th><th>Vendor / description</th><th>Category</th><th>Applies to</th><th class="num">Amount</th><th class="num">USD</th><th>Receipt</th><th></th></tr></thead><tbody>
    ${list.map(x => `<tr><td>${x.date}</td><td>${esc(x.vendor || '')}<br><span class="muted">${esc(x.description || '')}</span></td><td>${esc(x.category || '')}</td>
      <td>${x.level === 'book' ? `<a href="#/book/${x.book_id}">${esc(x.book_title || x.book_id)}</a>` : x.level === 'series' ? `<a href="#/series/${x.series_id}">${esc(x.series_title || x.series_id)}</a>` : '<span class="muted">Business</span>'}${x.subscription_id ? ' <span class="pill">subscription</span>' : ''}</td>
      <td class="num">${money(x.amount, x.currency)}</td><td class="num">${money(x.amount_usd)}</td>
      <td>${x.receipt_path ? `<a href="/receipts/${encodeURIComponent(x.receipt_path)}" target="_blank">View</a>` : `<label class="btn sec" style="padding:2px 8px;font-size:11px;color:#fff">Attach<input type="file" class="hidden" data-rcpt="${x.id}"></label>`}</td>
      <td><button class="danger" data-delx="${x.id}">✕</button></td></tr>`).join('') || '<tr><td colspan=8 class="muted">No expenses for this period.</td></tr>'}</tbody></table></div>
    <h2>Subscriptions</h2><div class="sub">Each renewal date that passes is logged as an expense automatically.</div>
    <form class="panel" id="sf"><div class="row">
      <div class="field grow"><label>Name</label><input name="name" required placeholder="e.g. Claude Max, Canva, Vellum, Publisher Rocket"></div>
      <div class="field sm"><label>Amount</label><input name="amount" type="number" step="0.01" required></div>
      <div class="field sm"><label>Currency</label><input name="currency" value="USD"></div>
      <div class="field sm"><label>Billing</label><select name="cycle">${opts(['monthly', 'quarterly', 'yearly'], 'monthly', null)}</select></div>
      <div class="field sm"><label>Next renewal</label><input type="date" name="next_renewal" value="${today()}"></div>
      <div class="field"><label>Category</label><select name="category">${opts(META.categories, 'Software & subscriptions', null)}</select></div>
      <div class="field"><label>Pen name</label><select name="pen_name_id">${penOpts('', 'All')}</select></div>
      <button>+ Add subscription</button></div></form>
    <div class="panel" style="padding:0"><table><thead><tr><th>Name</th><th class="num">Amount</th><th>Billing</th><th>Next renewal</th><th>Category</th><th class="num">This year</th><th>Active</th><th></th></tr></thead><tbody>
    ${subs.map(s => `<tr data-sub="${s.id}"><td>${esc(s.name)}</td><td class="num">${money(s.amount, s.currency)}</td><td>${s.cycle}</td><td><input type="date" name="next_renewal" value="${esc(s.next_renewal)}" style="width:140px"></td><td>${esc(s.category || '')}</td>
      <td class="num">${money(s.this_year)}</td><td><input type="checkbox" name="active" ${s.active ? 'checked' : ''}></td><td><button class="danger" data-dels="${s.id}">✕</button></td></tr>`).join('') || '<tr><td colspan=8 class="muted">No subscriptions yet.</td></tr>'}</tbody></table></div>`;
  $('#xy').onchange = e => { sessionStorage.setItem('xyear', e.target.value); reload(); };
  const xf = $('#xf');
  xf.level.onchange = () => $$('.lv', xf).forEach(el => el.classList.toggle('hidden', !el.classList.contains('lv-' + xf.level.value)));
  $('#xsug').onclick = async () => {
    if (!xf.vendor.value && !xf.description.value) { toast('Type a vendor or description first', true); return; }
    $('#xsug').textContent = '✨ …';
    try {
      const r = await POST('/api/ai/suggest-category', { vendor: xf.vendor.value, description: xf.description.value, amount: xf.amount.value });
      xf.category.value = r.category; xf.level.value = r.level; xf.level.onchange();
      toast(`${r.category}${r.reason ? ' — ' + r.reason : ''}`);
    } catch (e) { }
    $('#xsug').textContent = '✨ suggest';
  };
  xf.onsubmit = async e => {
    e.preventDefault(); const d = formData(xf); const file = xf.receipt.files[0]; delete d.receipt;
    if (d.level !== 'book') d.book_id = ''; if (d.level !== 'series') d.series_id = '';
    const r = await POST('/api/expenses', d);
    if (file) { const fd = new FormData(); fd.append('file', file); await api(`/api/expenses/${r.id}/receipt`, { method: 'POST', body: fd }); }
    toast('Expense added'); reload();
  };
  $$('[data-rcpt]').forEach(i => i.onchange = async () => { const fd = new FormData(); fd.append('file', i.files[0]); await api(`/api/expenses/${i.dataset.rcpt}/receipt`, { method: 'POST', body: fd }); toast('Receipt attached'); reload(); });
  $$('[data-delx]').forEach(bt => bt.onclick = async () => { if (confirm('Delete this expense?')) { await DEL('/api/expenses/' + bt.dataset.delx); reload(); } });
  $('#sf').onsubmit = async e => { e.preventDefault(); await POST('/api/subscriptions', formData(e.target)); const r = await POST('/api/subscriptions/post-charges'); toast(`Subscription added${r.posted ? ` · ${r.posted} charges logged` : ''}`); reload(); };
  $$('tr[data-sub] input').forEach(i => i.onchange = async () => { const tr = i.closest('tr'); await PUT('/api/subscriptions/' + tr.dataset.sub, { next_renewal: $('[name=next_renewal]', tr).value, active: $('[name=active]', tr).checked ? 1 : 0 }); toast('Saved'); });
  $$('[data-dels]').forEach(bt => bt.onclick = async () => { if (confirm('Delete this subscription? Charges already logged stay in expenses.')) { await DEL('/api/subscriptions/' + bt.dataset.dels); reload(); } });
}

// ------------------------------------------------------------------ profit / taxes
async function profitView(v) {
  const books = await GET('/api/reports/books');
  v.innerHTML = `<h1>Profit by book</h1><div class="sub">Earnings from matched per-title royalty rows minus book costs and each book's share of series costs. Business overhead isn't allocated here.</div>
    <div class="panel" style="padding:0"><table><thead><tr><th>ID</th><th>Title</th><th>Pen name</th><th>Series</th><th class="num">Earned</th><th class="num">Cost</th><th class="num">Profit</th><th class="num">ROI</th></tr></thead><tbody>
    ${books.map(b => `<tr><td><span class="idchip">${b.id}</span></td><td><a href="#/book/${b.id}">${esc(b.title)}</a></td><td>${esc(b.pen || '')}</td><td>${esc(b.series_title || '')}</td>
      <td class="num">${money(b.earned)}</td><td class="num">${money(b.cost)}</td><td class="num ${cls(b.profit)}">${money(b.profit)}</td><td class="num muted">${b.cost > 0 ? Math.round(b.profit / b.cost * 100) + '%' : ''}</td></tr>`).join('') || '<tr><td colspan=8 class="muted">No books yet.</td></tr>'}</tbody></table></div>`;
}

async function taxesView(v) {
  const years = await GET('/api/reports/years');
  const yr = sessionStorage.getItem('tyear') || years[0] || String(new Date().getFullYear());
  const t = await GET('/api/reports/tax?year=' + yr);
  v.innerHTML = `<div class="flex-between"><div><h1>Tax summary</h1><div class="sub">Records organized for your accountant — not tax advice.</div></div>
      <div class="row"><div class="field sm"><label>Tax year</label><select id="ty">${opts(years.length ? years : [yr], yr, null)}</select></div><a class="btn" href="/api/reports/tax.csv?year=${yr}">Export CSV for accountant</a></div></div>
    <div class="cards"><div class="card"><div class="k">Income</div><div class="v pos">${money(t.income_total)}</div></div><div class="card"><div class="k">Expenses</div><div class="v">${money(t.expense_total)}</div></div>
      <div class="card"><div class="k">Net</div><div class="v ${cls(t.net)}">${money(t.net)}</div></div><div class="card"><div class="k">Tax withheld (USD)</div><div class="v">${money(t.kdp_withheld_usd)}</div></div></div>
    ${t.estimated_payments ? `<div class="panel warn">⚠ ${t.estimated_payments} payment(s) are still waiting on the bank's exchange rate, so their USD amount is estimated. Re-import the KDP Payments report after they settle.</div>` : ''}
    <div class="row" style="align-items:flex-start">
      <div class="panel grow"><b>Income received (by payment date)</b><table style="margin-top:6px"><thead><tr><th>Vendor</th><th>Marketplace</th><th class="num">Local</th><th class="num">USD</th></tr></thead><tbody>
        ${t.kdp_received.map(r => `<tr><td>${esc(r.vendor)}</td><td>${esc(r.marketplace)}</td><td class="num">${money(r.net_local, r.currency)}</td><td class="num">${money(r.usd)}${r.estimated ? ' <span class="warn">est.</span>' : ''}</td></tr>`).join('')}
        ${t.other_income.map(r => `<tr><td>${esc(r.vendor)}</td><td class="muted">per-title reports</td><td></td><td class="num">${money(r.usd)}</td></tr>`).join('')}
        <tr><td colspan=3><b>Total</b></td><td class="num"><b>${money(t.income_total)}</b></td></tr></tbody></table>
        <h3>By income type</h3><table>${t.kdp_by_source.map(r => `<tr><td>${esc(r.vendor)}</td><td>${esc(r.source)}</td><td class="num">${money(r.usd)}</td></tr>`).join('')}</table></div>
      <div class="panel grow"><b>Expenses by category</b><table style="margin-top:6px">${t.expenses.map(r => `<tr><td>${esc(r.category)}</td><td class="muted">${r.n}</td><td class="num">${money(r.usd)}</td></tr>`).join('') || '<tr><td class="muted">No expenses logged for this year.</td></tr>'}
        <tr><td colspan=2><b>Total</b></td><td class="num"><b>${money(t.expense_total)}</b></td></tr></table></div></div>`;
  $('#ty').onchange = e => { sessionStorage.setItem('tyear', e.target.value); reload(); };
}

// ------------------------------------------------------------------ ISBNs & settings
async function isbnView(v) {
  const list = await GET('/api/isbns');
  const eds = (await GET('/api/editions')).map(e => [e.id, `${e.title} — ${e.format}${e.language !== 'EN' ? ' ' + e.language : ''} (${e.id})`]);
  const free = list.filter(i => !i.edition_id).length;
  v.innerHTML = `<h1>ISBN register</h1><div class="sub">${list.length} ISBNs · ${list.length - free} assigned · <b class="${free ? 'pos' : 'warn'}">${free} free</b></div>
    <form class="panel" id="if"><b>Add ISBNs you own</b><div class="row" style="margin-top:8px">
      <div class="field grow"><label>Block name</label><input name="block_name" placeholder="Bowker block of 10 — 2026"></div>
      <div class="field sm"><label>Purchased</label><input type="date" name="purchased_date"></div></div>
      <textarea name="isbns" style="margin-top:8px" placeholder="Paste ISBNs — one per line or comma-separated"></textarea><div style="margin-top:8px"><button>Add ISBNs</button></div></form>
    <div class="panel" style="padding:0"><table><thead><tr><th>ISBN</th><th>Block</th><th>Assigned to edition</th><th></th></tr></thead><tbody>
    ${list.map(i => `<tr><td class="mono">${esc(i.isbn)}</td><td>${esc(i.block_name || '')}</td><td><select data-isbn="${esc(i.isbn)}">${opts(eds, i.edition_id, '— free —')}</select></td><td><button class="danger" data-deli="${esc(i.isbn)}">✕</button></td></tr>`).join('') || '<tr><td colspan=4 class="muted">No ISBNs registered.</td></tr>'}</tbody></table></div>`;
  $('#if').onsubmit = async e => { e.preventDefault(); const r = await POST('/api/isbns', formData(e.target)); toast(`Added ${r.added}`); reload(); };
  $$('[data-isbn]').forEach(s => s.onchange = async () => { await PUT('/api/isbns/' + encodeURIComponent(s.dataset.isbn), { edition_id: s.value }); toast('Saved'); });
  $$('[data-deli]').forEach(bt => bt.onclick = async () => { if (confirm('Remove this ISBN from the register?')) { await DEL('/api/isbns/' + encodeURIComponent(bt.dataset.deli)); reload(); } });
}

async function bookReportPanel(el) {
  const b = await GET('/api/bookreport');
  const yrs = Array.from({ length: new Date().getFullYear() - 2013 }, (_, i) => String(2014 + i));
  el.innerHTML = `<div class="panel" id="brp"><div class="flex-between"><b>Book Report connection</b>
      <span class="${b.connected ? 'st st-Live' : 'st st-NotStarted'}">${b.connected ? 'Connected ' + esc(b.key_hint) : 'Not connected'}</span></div>
    <div class="note">Pulls per-book earnings, units, KENP and borrows for every platform Book Report tracks (KDP and wide), by distributor, ASIN/ID, format, marketplace and month.
      Create a key on <a href="https://app.getbookreport.com" target="_blank">Book Report</a> → Settings tab → API (the read-only “View all data” permission is enough).</div>
    <form id="brk" class="row" style="margin-top:10px"><div class="field grow w2"><label>${b.connected ? 'Replace API key' : 'API key'}</label><input name="key" type="password" autocomplete="off" placeholder="Paste your Book Report API key"></div>
      <button>${b.connected ? 'Save new key' : 'Connect'}</button>${b.connected ? '<button type="button" class="danger" id="brdis">Disconnect</button>' : ''}</form>
    ${b.connected ? `
    <div class="row" style="margin-top:12px">
      <div class="field"><label>Auto-sync while the app is open</label><select id="brint">${opts([['0', 'Off'], ['15', 'Every 15 min'], ['60', 'Every hour'], ['360', 'Every 6 hours'], ['1440', 'Daily']], String(b.interval), null)}</select></div>
      <button class="sec" id="brnow">Sync now (last 3 months)</button>
      <div class="field sm"><label>Full history from</label><select id="bryear">${opts(yrs, '2014', null)}</select></div><button class="sec" id="brfull">Sync full history</button></div>
    <div class="row" style="margin-top:10px"><button id="brcat">📚 Import books &amp; covers from Book Report</button>
      <span class="note" style="margin:0">Creates your pen names, series, books, editions and ASINs from Book Report's catalog and downloads each cover. Existing books are filled in, never overwritten.</span></div>
    <div class="note" id="brmsg">${b.running ? '⏳ ' + esc(b.message) : b.last_sync ? `Last sync ${esc(b.last_sync.replace('T', ' '))} · ${b.rows.toLocaleString()} rows from Book Report${b.unmatched ? ` · <a href="#/unmatched">${b.unmatched} titles need linking →</a>` : ''}` : 'Not synced yet — start with “Sync full history”.'}
      ${b.last_error ? `<br><span class="neg">${esc(b.last_error)}</span>` : ''}</div>` : ''}</div>`;
  $('#brk').onsubmit = async e => { e.preventDefault(); await PUT('/api/bookreport', formData(e.target)); toast('Connected to Book Report'); bookReportPanel(el); };
  if (!b.connected) return;
  $('#brdis').onclick = async () => { if (confirm('Disconnect Book Report? Data already synced stays.')) { await PUT('/api/bookreport', { disconnect: true }); bookReportPanel(el); } };
  $('#brint').onchange = async e => { await PUT('/api/bookreport', { interval: e.target.value }); toast('Saved'); };
  const start = async since_year => {
    const r = await POST('/api/bookreport/sync', since_year ? { since_year } : {});
    if (r.status === 'busy') { toast('A sync is already running'); }
    pollBR(el);
  };
  $('#brcat').onclick = async () => { const r = await POST('/api/bookreport/catalog', {}); if (r.status === 'busy') toast('Another job is running — try again in a moment', true); pollBR(el); };
  $('#brnow').onclick = () => start(null);
  $('#brfull').onclick = () => start($('#bryear').value);
  if (b.running) pollBR(el);
}
function pollBR(el) {
  const msg = $('#brmsg'); if (msg) msg.textContent = '⏳ Syncing with Book Report…';
  const t = setInterval(async () => {
    const b = await GET('/api/bookreport');
    if (msg && document.body.contains(msg)) msg.textContent = '⏳ ' + (b.message || 'Syncing…');
    if (!b.running) { clearInterval(t); toast(b.message || 'Sync finished', /error|reject|couldn|doesn/i.test(b.message)); if (document.body.contains(el)) bookReportPanel(el); loadMeta(); }
  }, 2000);
}

async function aiPanel(el) {
  const a = await GET('/api/ai');
  const provName = p => p === 'local' ? 'Local (' + (a.preset_names[a.local.preset] || 'server') + ')' : (a.providers[p]?.name || p);
  el.innerHTML = `<div class="panel"><div class="flex-between"><b>AI models</b>
      <span class="${a.provider && a.model ? 'st st-Live' : 'st st-NotStarted'}">${a.provider && a.model ? esc(provName(a.provider)) + ' · ' + esc(a.model) : 'Not set up'}</span></div>
    <div class="note">Same providers and keys as Manuscript Editor. Used for ✨ tag/keyword suggestions on books and ✨ expense categories.
      Free options: a small local model, Google Gemini's free tier, NVIDIA's free developer tier, Groq's free tier, or OpenRouter models marked free.</div>
    <div class="row" style="margin-top:10px"><button class="sec" id="aiimp">Copy keys &amp; local server from Manuscript Editor</button></div>

    <h3>Model</h3>
    <div class="row"><div class="field w2 grow"><label>Model used for AI features</label><select id="aimodel"><option value="">${a.model ? esc(provName(a.provider) + ' · ' + a.model) : 'Click “Load models”…'}</option></select></div>
      <button class="sec" id="aiload">Load models</button><label style="display:flex;gap:5px;align-items:center;color:var(--text)"><input type="checkbox" id="aifree"> Free only</label>
      <button class="sec" id="aitest">Test</button></div>
    <div class="note" id="aimsg">Tip: tagging and categorizing are small jobs, so a 3–8B local model or a fast free cloud model is plenty, and it won't strain your Mac.</div>

    <h3>Local server</h3>
    <div class="row"><div class="field"><label>Server</label><select id="aipre">${opts(Object.keys(a.local_presets).map(k => [k, a.preset_names[k]]), a.local.preset, null)}</select></div>
      <div class="field grow"><label>Address</label><input id="aiurl" value="${esc(a.local.base_url)}"></div><button class="sec" id="aiurlsave">Save</button></div>

    <h3>API keys</h3><div class="note" style="margin-top:0">Stored only in <code>${esc(a.keys_path)}</code> on this computer — never in the database or on GitHub.</div>
    <table style="margin-top:6px">${Object.entries(a.providers).map(([p, v]) => `<tr><td style="width:220px">${esc(v.name)}</td>
      <td>${a.keys[p].set ? `<span class="st st-Live">saved ${esc(a.keys[p].hint)}</span>` : '<span class="muted">—</span>'}</td>
      <td><input type="password" data-key="${p}" placeholder="${a.keys[p].set ? 'Replace key' : 'Paste key'}" autocomplete="off"></td>
      <td><a href="${esc(v.key_url)}" target="_blank">Get a key ↗</a></td>
      <td>${a.keys[p].set ? `<button class="danger" data-rmkey="${p}">Remove</button>` : ''}</td></tr>`).join('')}</table></div>`;
  let models = [];
  const fill = () => {
    const free = $('#aifree').checked;
    const list = models.filter(m => !free || m.cost === 'free');
    $('#aimodel').innerHTML = '<option value="">Choose a model…</option>' + ['local', ...Object.keys(a.providers)].map(p => {
      const ms = list.filter(m => m.provider === p); if (!ms.length) return '';
      return `<optgroup label="${esc(provName(p))}">${ms.map(m => `<option value="${esc(p + '|' + m.model)}" ${p === a.provider && m.model === a.model ? 'selected' : ''}>${esc(m.model)}${m.cost === 'free' ? '  · free' : m.cost === 'check' ? '  · check plan' : ''}</option>`).join('')}</optgroup>`;
    }).join('');
  };
  $('#aiload').onclick = async () => {
    $('#aimsg').textContent = 'Asking your local server and each provider with a key for their models…';
    const r = await GET('/api/ai/models'); models = r.models; fill();
    const errs = Object.entries(r.errors);
    $('#aimsg').innerHTML = `${models.length} models available (${models.filter(m => m.cost === 'free').length} free).` + (errs.length ? '<br>' + errs.map(([p, e]) => `<span class="warn">${esc(provName(p))}: ${esc(e)}</span>`).join('<br>') : '');
  };
  $('#aifree').onchange = fill;
  $('#aimodel').onchange = async e => { if (!e.target.value) return; const [provider, ...rest] = e.target.value.split('|'); await PUT('/api/ai', { provider, model: rest.join('|') }); toast('Model saved'); a.provider = provider; a.model = rest.join('|'); };
  $('#aitest').onclick = async () => { $('#aimsg').textContent = 'Testing…'; try { const r = await POST('/api/ai/test'); $('#aimsg').innerHTML = `<span class="pos">✓ Model replied:</span> ${esc(r.reply)}`; } catch (e) { $('#aimsg').innerHTML = `<span class="neg">${esc(e.message)}</span>`; } };
  $('#aipre').onchange = async e => { await PUT('/api/ai', { local_preset: e.target.value }); aiPanel(el); };
  $('#aiurlsave').onclick = async () => { await PUT('/api/ai', { local_base_url: $('#aiurl').value }); toast('Saved'); };
  $('#aiimp').onclick = async () => { const r = await POST('/api/ai/import-siblings'); toast(`Found ${r.found.join(' & ')}: ${r.keys.length ? 'copied keys for ' + r.keys.join(', ') : 'no new keys'}${r.local ? ' · local server copied' : ''}`); aiPanel(el); };
  $$('[data-key]', el).forEach(i => i.onchange = async () => { if (!i.value.trim()) return; await PUT('/api/ai/keys/' + i.dataset.key, { key: i.value }); toast('Key saved'); aiPanel(el); });
  $$('[data-rmkey]', el).forEach(b => b.onclick = async () => { if (confirm('Remove this key?')) { await PUT('/api/ai/keys/' + b.dataset.rmkey, { key: '' }); aiPanel(el); } });
}

async function settingsView(v) {
  const s = await GET('/api/settings');
  const curs = [...new Set([...Object.keys(s.fx_effective), 'EUR', 'GBP', 'CAD', 'AUD', 'INR', 'BRL', 'MXN', 'JPY'])].filter(c => c !== 'USD').sort();
  v.innerHTML = `<h1>Settings</h1>
    <div id="brwrap"></div>
    <div id="aiwrap"></div>
    <form class="panel" id="vf"><b>BookVault folder</b><div class="note">Path to your BookVault folder (e.g. <code>~/Documents/BookVault</code>). Daily database backups go to its <code>_Backups</code> folder.</div>
      <div class="row" style="margin-top:8px"><div class="field grow"><input name="vault_path" value="${esc(s.vault_path)}" placeholder="~/Documents/BookVault"></div><button>Save</button><button type="button" class="sec" id="bk">Back up now</button></div>
      <div class="note">Database: <code>${esc(s.db_path)}</code></div></form>
    <form class="panel" id="ff"><b>Exchange rates (1 unit = ? USD)</b><div class="note">Filled in automatically from your latest KDP payments. Override any rate here; used for per-title reports and foreign-currency expenses.</div>
      <div class="row" style="margin-top:8px">${curs.map(c => `<div class="field sm"><label>${c} ${s.fx_overrides[c] ? '(override)' : ''}</label><input name="${c}" type="number" step="0.0001" placeholder="${s.fx_effective[c] ?? ''}" value="${s.fx_overrides[c] ?? ''}"></div>`).join('')}</div>
      <div style="margin-top:8px"><button>Save rates</button></div></form>
    <form class="panel" id="cf"><b>Expense categories</b><div class="note">One per line. Match these to the lines your accountant uses.</div>
      <textarea name="cats" style="min-height:220px;margin-top:8px">${esc(s.expense_categories.join('\n'))}</textarea><div style="margin-top:8px"><button>Save categories</button></div></form>`;
  bookReportPanel($('#brwrap'));
  aiPanel($('#aiwrap'));
  $('#vf').onsubmit = async e => { e.preventDefault(); await PUT('/api/settings', formData(e.target)); toast('Saved'); };
  $('#bk').onclick = async () => { const r = await POST('/api/backup'); toast('Backed up to ' + r.path); };
  $('#ff').onsubmit = async e => { e.preventDefault(); await PUT('/api/settings', { fx_overrides: formData(e.target) }); toast('Rates saved'); reload(); };
  $('#cf').onsubmit = async e => { e.preventDefault(); await PUT('/api/settings', { expense_categories: formData(e.target).cats.split('\n') }); toast('Categories saved'); };
}

route();
