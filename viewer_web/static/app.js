'use strict';
const LIMIT = 100;
const ARCHIVE_RE = /\.(zip|7z|rar|tar|gz|bz2|tgz|tbz2)$/i;

const state = {
  databases:   [],      // [{index, name, root_path, root_id}, ...]
  parentId:    null,    // null = virtual home  |  "dbidx:eid" = specific dir
  offset:      0,
  hasMore:     true,
  gen:         0,       // bumped by clearList(); a page fetched for an older list is dropped
  loadingGen:  null,    // gen of the page currently being fetched, if any
  loadingP:    null,    // promise for that fetch, so concurrent callers can wait on it
  isSearch:    false,
  searchQuery: '',
  sortCol:     'name',
  sortDir:     'asc',
  crumbs:      [],
  revealId:    null,
  filters:     { minSize: '', maxSize: '', ext: '', dateFrom: '', dateTo: '' },
};

// ── Init ────────────────────────────────────────────────────

async function init() {
  state.databases = await apiFetch('/api/databases');

  const title = state.databases.length === 1
    ? 'File Atlas — ' + (state.databases[0].root_path || state.databases[0].name)
    : `File Atlas — ${state.databases.length} catalogues`;
  document.getElementById('cat-title').textContent = title;
  document.title = title;

  // ?dir= is the folder being browsed; ?q= means a search is open
  // (with ?dir= as the folder to return to when it's cleared).
  const params = new URLSearchParams(location.search);
  const dirParam = params.get('dir') || null;
  const q = (params.get('q') || '').trim();
  if (q) {
    state.parentId = dirParam;
    document.getElementById('search-input').value = q;
    await doSearch(q, {history: 'none'});
  } else if (history.state && history.state.revealId) {
    await showInFolder(dirParam, history.state.revealId, 'none');
  } else {
    await navigateTo(dirParam, 'none');
  }
  // On a reload the entry keeps its earlier history.state; preserve its extra
  // fields (fromBrowse, lastId, loaded) while refreshing the rest.
  history.replaceState({...(history.state || {}), ...histState()}, '', pageUrl());
}

// ── Navigation ──────────────────────────────────────────────

// Each browse location and each search is its own history entry, so Back
// from a revealed search result returns to the search.
function histState() {
  const h = {parentId: state.parentId, sortCol: state.sortCol, sortDir: state.sortDir};
  if (state.isSearch) h.search = state.searchQuery;
  return h;
}

function pageUrl() {
  const p = new URLSearchParams();
  if (state.isSearch) p.set('q', state.searchQuery);
  if (state.parentId) p.set('dir', state.parentId);
  const s = p.toString();
  return s ? `?${s}` : '?';
}

// mode: 'push' adds a history entry, 'replace' rewrites the current one,
// 'none' leaves history alone (used when restoring from history).
async function navigateTo(parentId, mode = 'push') {
  state.parentId    = parentId;
  state.offset      = 0;
  state.hasMore     = true;
  state.isSearch    = false;
  state.searchQuery = '';
  state.revealId    = null;
  clearList();
  document.getElementById('search-input').value = '';
  await updateBreadcrumb(parentId);
  if (mode === 'push')         history.pushState(histState(), '', pageUrl());
  else if (mode === 'replace') history.replaceState(histState(), '', pageUrl());
  await loadMore();
}

window.addEventListener('popstate', e => {
  const h = e.state;
  if (!h) return;
  clearTimeout(_searchTimer);
  state.sortCol = h.sortCol || 'name';
  state.sortDir = h.sortDir || 'asc';
  updateSortUI();
  if (h.search) {
    // Back (or Forward) to a search: rerun it, reload as many results as
    // were showing, and highlight the result that was clicked.
    state.parentId = h.parentId ?? null;
    document.getElementById('search-input').value = h.search;
    doSearch(h.search, {history: 'none', revealId: h.lastId, loaded: h.loaded});
  } else if (h.revealId) {
    showInFolder(h.parentId ?? null, h.revealId, 'none');
  } else {
    navigateTo(h.parentId ?? null, 'none');
  }
});

async function goUp() {
  if (state.isSearch) { clearSearch(); return; }
  if (!state.crumbs || state.crumbs.length <= 1) {
    navigateTo(null);
    return;
  }
  navigateTo(state.crumbs[state.crumbs.length - 2].id);
}

// ── Filters ──────────────────────────────────────────────────

function filterParams() {
  const f = state.filters;
  const p = [];
  if (f.minSize)  p.push(`min_size=${enc(f.minSize)}`);
  if (f.maxSize)  p.push(`max_size=${enc(f.maxSize)}`);
  if (f.ext)      p.push(`ext=${enc(f.ext)}`);
  if (f.dateFrom) p.push(`date_from=${enc(f.dateFrom)}`);
  if (f.dateTo)   p.push(`date_to=${enc(f.dateTo)}`);
  return p.join('&');
}

function filtersActive() {
  const f = state.filters;
  return f.minSize || f.maxSize || f.ext || f.dateFrom || f.dateTo;
}

function updateFilterUI() {
  const active = filtersActive();
  document.getElementById('fb-active').style.display = active ? 'inline' : 'none';
}

function clearFilters() {
  ['f-min','f-max','f-ext','f-from','f-to'].forEach(id => {
    document.getElementById(id).value = '';
  });
  state.filters = { minSize:'', maxSize:'', ext:'', dateFrom:'', dateTo:'' };
  updateFilterUI();
  state.offset = 0; state.hasMore = true;
  clearList();
  if (state.isSearch) doSearch(state.searchQuery);
  else loadMore();
}

let _filterTimer = null;
function onFilterChange() {
  state.filters = {
    minSize:  document.getElementById('f-min').value.trim(),
    maxSize:  document.getElementById('f-max').value.trim(),
    ext:      document.getElementById('f-ext').value.trim(),
    dateFrom: document.getElementById('f-from').value.trim(),
    dateTo:   document.getElementById('f-to').value.trim(),
  };
  updateFilterUI();
  clearTimeout(_filterTimer);
  _filterTimer = setTimeout(() => {
    state.offset = 0; state.hasMore = true;
    clearList();
    if (state.isSearch) doSearch(state.searchQuery);
    else loadMore();
  }, 400);
}

['f-min','f-max','f-ext','f-from','f-to'].forEach(id => {
  document.getElementById(id).addEventListener('input', onFilterChange);
});

// ── Loading ─────────────────────────────────────────────────

function loadMore() {
  const gen = state.gen;
  if (state.loadingGen === gen) return state.loadingP;   // already fetching this list
  if (!state.hasMore) return Promise.resolve();
  state.loadingGen = gen;
  state.loadingP = fetchPage(gen);
  return state.loadingP;
}

async function fetchPage(gen) {
  show('loading', true);

  const sort = `sort=${state.sortCol}&dir=${state.sortDir}`;
  const fp = filterParams();
  const fq = fp ? `&${fp}` : '';
  let url;
  if (state.isSearch) {
    url = `/api/search?q=${enc(state.searchQuery)}&offset=${state.offset}&limit=${LIMIT}&${sort}${fq}`;
  } else {
    const pid = state.parentId ? enc(state.parentId) : '';
    url = `/api/entries?parent_id=${pid}&offset=${state.offset}&limit=${LIMIT}&${sort}${fq}`;
  }

  try {
    const data = await apiFetch(url);
    if (gen !== state.gen) return;   // the list was reset meanwhile; drop this stale page
    if (data.entries.length === 0 && state.offset === 0) {
      show('empty', true);
    } else {
      appendEntries(data.entries);
      state.offset += data.entries.length;
      state.hasMore = data.has_more;
    }
  } finally {
    if (state.loadingGen === gen) {
      state.loadingGen = null;
      state.loadingP = null;
      show('loading', false);
    }
  }
}

// ── Rendering ───────────────────────────────────────────────

function appendEntries(entries) {
  const flist = document.getElementById('flist');
  entries.forEach(e => {
    const li = document.createElement('li');
    li.className = 'entry';
    li.dataset.id = e.id;

    const icon = e.is_dir ? '📁' : ARCHIVE_RE.test(e.name) ? '📦' : '📄';

    // Sub-line: path in search mode, db name at virtual home, nothing while browsing
    let subHtml = '';
    if (state.isSearch && e.path) {
      const loc = parentPath(e.path, e.name);
      const dbPart = state.databases.length > 1 ? `[${esc(e.db_name || '')}] ` : '';
      subHtml = `<span class="entry-sub">${dbPart}${esc(loc)}</span>`;
    } else if (!state.parentId && e.db_name && state.databases.length > 1) {
      subHtml = `<span class="entry-sub">🗄 ${esc(e.db_name)}</span>`;
    }

    li.innerHTML =
      `<span class="entry-icon">${icon}</span>` +
      `<span class="entry-main">` +
        `<span class="entry-name${e.is_dir ? ' dir' : ''}">${esc(e.name)}</span>` +
        subHtml +
      `</span>` +
      `<span class="entry-size">${esc(e.size_fmt || '')}</span>`;

    if (state.isSearch) {
      li.addEventListener('click', () => revealEntry(e, li));
    } else {
      li.addEventListener('click', () => onBrowseClick(e, li));
    }

    if (state.revealId && e.id === state.revealId) {
      li.classList.add('revealed');
      state.revealId = null;
      setTimeout(() => li.scrollIntoView({block: 'center', behavior: 'smooth'}), 60);
    }
    flist.appendChild(li);
  });
}

function onBrowseClick(entry, el) {
  document.querySelectorAll('.entry.active').forEach(x => x.classList.remove('active'));
  el.classList.add('active');
  if (entry.is_dir || ARCHIVE_RE.test(entry.name)) {
    navigateTo(entry.id);
  } else {
    loadDetail(entry.id);
  }
}

// ── Reveal ───────────────────────────────────────────────────

async function revealEntry(entry) {
  // entry.id is composite "dbidx:eid"
  const [dbIdx, eid] = entry.id.split(':');
  const loc = await apiFetch(`/api/entry/${dbIdx}/${eid}/rank`);
  const parentId = loc.parent_id;  // composite or null

  // Remember which result was clicked and how many were showing, so Back
  // can restore the search where it was.
  if (history.state && history.state.search) {
    history.replaceState({...history.state, lastId: entry.id, loaded: state.offset},
                         '', location.href);
  }

  await showInFolder(parentId, entry.id, 'push');
}

// Open folder parentId and load pages until revealId is shown, highlighted and
// scrolled to. The history entry records revealId, so Back/Forward or a reload
// to it highlights the item again. Pages are loaded until the item turns up
// rather than by rank, because the rank is by name and the list may be sorted
// by size or date.
async function showInFolder(parentId, revealId, mode) {
  state.parentId    = parentId;
  state.offset      = 0;
  state.hasMore     = true;
  state.isSearch    = false;
  state.searchQuery = '';
  state.revealId    = revealId;
  clearList();
  const gen = state.gen;
  document.getElementById('search-input').value = '';
  await updateBreadcrumb(parentId);
  if (mode === 'push') history.pushState({...histState(), revealId}, '', pageUrl());
  while (state.revealId && state.hasMore && gen === state.gen) {
    await loadMore();
  }
  if (gen === state.gen) state.revealId = null;
}

// ── Sort ─────────────────────────────────────────────────────

document.getElementById('sort-hdr').addEventListener('click', e => {
  const btn = e.target.closest('.sh-btn');
  if (!btn) return;
  const col = btn.dataset.col;
  if (state.sortCol === col) {
    state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
  } else {
    state.sortCol = col;
    state.sortDir = col === 'size' ? 'desc' : 'asc';
  }
  updateSortUI();
  state.offset  = 0;
  state.hasMore = true;
  clearList();
  if (state.isSearch) doSearch(state.searchQuery);
  else loadMore();
});

function updateSortUI() {
  document.querySelectorAll('.sh-btn').forEach(b => {
    const active = b.dataset.col === state.sortCol;
    b.classList.toggle('active', active);
    const arr = b.querySelector('.sort-arr');
    if (arr) arr.textContent = active ? (state.sortDir === 'asc' ? '↑' : '↓') : '';
  });
}

// ── Detail panel ─────────────────────────────────────────────

async function loadDetail(cid) {
  const [dbIdx, eid] = cid.split(':');
  const d = await apiFetch(`/api/entry/${dbIdx}/${eid}`);
  const fields = [];
  if (state.databases.length > 1) fields.push(dpField('Catalogue', d.db_name || ''));
  fields.push(dpField('Name', d.name));
  fields.push(dpField('Path', d.path, true));
  if (d.size != null) fields.push(dpField('Size', `${d.size_fmt} (${d.size.toLocaleString()} bytes)`));
  if (d.mtime)  fields.push(dpField('Modified', d.mtime));
  if (d.sha256) fields.push(dpField('SHA-256',  d.sha256, true));
  document.getElementById('dp-body').innerHTML = fields.join('');
  document.getElementById('detail-panel').classList.add('open');
}

function dpField(label, value, mono = false) {
  return `<div class="dp-field"><div class="dp-label">${esc(label)}</div>` +
         `<div class="dp-value${mono ? ' mono' : ''}">${esc(value ?? '')}</div></div>`;
}

function closeDetail() {
  document.getElementById('detail-panel').classList.remove('open');
}

// ── Breadcrumb ───────────────────────────────────────────────

async function updateBreadcrumb(parentId) {
  const bc = document.getElementById('breadcrumb');
  bc.innerHTML = '';
  const home = el('span', '⌂', 'bc-home');
  home.title = 'All catalogues';
  home.onclick = () => navigateTo(null);
  bc.appendChild(home);

  if (!parentId) { state.crumbs = []; return; }

  const [dbIdx] = parentId.split(':');
  const dbInfo = state.databases[parseInt(dbIdx)];

  // Show db name as context when multiple dbs are open
  if (dbInfo && state.databases.length > 1) {
    bc.appendChild(el('span', '/', 'bc-sep'));
    bc.appendChild(el('span', '🗄 ' + dbInfo.name, 'bc-db'));
  }

  const crumbs = await apiFetch(`/api/breadcrumb/${parentId.replace(':', '/')}`);
  state.crumbs = crumbs;

  crumbs.forEach((crumb, i) => {
    bc.appendChild(el('span', '/', 'bc-sep'));
    const isArchive = ARCHIVE_RE.test(crumb.name);
    const cls = 'bc-link' + (isArchive ? ' bc-archive' : '');
    if (i < crumbs.length - 1) {
      const a = el('span', (isArchive ? '📦 ' : '') + crumb.name, cls);
      a.onclick = () => navigateTo(crumb.id);
      bc.appendChild(a);
    } else {
      bc.appendChild(el('span', (isArchive ? '📦 ' : '') + crumb.name,
                        'bc-cur' + (isArchive ? ' bc-archive' : '')));
    }
  });
}

// ── Search ───────────────────────────────────────────────────

let _searchTimer = null;
document.getElementById('search-input').addEventListener('input', e => {
  clearTimeout(_searchTimer);
  const q = e.target.value.trim();
  _searchTimer = setTimeout(() => {
    if (q) doSearch(q);
    else   clearSearch();
  }, 300);
});

// opts.history: 'auto' (default) pushes an entry when starting a search from
//   browsing and rewrites it while refining one; 'none' when restoring from history.
// opts.revealId / opts.loaded: reload up to `loaded` results and highlight revealId.
async function doSearch(q, opts = {}) {
  const wasSearch   = state.isSearch;
  state.isSearch    = true;
  state.searchQuery = q;
  state.offset      = 0;
  state.hasMore     = true;
  state.revealId    = opts.revealId || null;
  clearList();
  const bc = document.getElementById('breadcrumb');
  const filterNote = filtersActive() ? ' <span style="color:#b05000;font-size:.85em">(filters active)</span>' : '';
  bc.innerHTML = `<span class="bc-cur">Search: &ldquo;${esc(q)}&rdquo; &mdash; click to reveal${filterNote}</span>`;
  if ((opts.history || 'auto') === 'auto') {
    if (wasSearch) {
      // Refining: one entry per search, not per keystroke. Keep fromBrowse.
      const fromBrowse = !!(history.state && history.state.fromBrowse);
      history.replaceState({...histState(), fromBrowse}, '', pageUrl());
    } else {
      history.pushState({...histState(), fromBrowse: true}, '', pageUrl());
    }
  }
  const gen = state.gen;
  await loadMore();
  while (state.revealId && state.hasMore && gen === state.gen
         && state.offset < (opts.loaded || 0)) {
    await loadMore();
  }
  if (gen === state.gen) state.revealId = null;
}

function clearSearch() {
  clearTimeout(_searchTimer);
  document.getElementById('search-input').value = '';
  if (!state.isSearch) return;
  if (history.state && history.state.search && history.state.fromBrowse) {
    // The entry before this search is the folder it started from: step back
    // to it rather than adding a duplicate entry.
    history.back();
  } else {
    navigateTo(state.parentId, 'replace');
  }
}

// ── Help modal ───────────────────────────────────────────────

function toggleHelp() {
  const m = document.getElementById('help-modal');
  m.style.display = m.style.display === 'none' ? 'flex' : 'none';
}
function closeHelp() {
  document.getElementById('help-modal').style.display = 'none';
}

// ── Keyboard shortcuts ───────────────────────────────────────

document.addEventListener('keydown', e => {
  const inInput = document.activeElement.tagName === 'INPUT';
  if (e.key === 'Escape') {
    closeHelp();
    if (state.isSearch) clearSearch();
    closeDetail();
    document.getElementById('search-input').blur();
    return;
  }
  if (e.key === '?' && !inInput) { toggleHelp(); return; }
  if (inInput) return;
  if (e.key === '/') { e.preventDefault(); document.getElementById('search-input').focus(); return; }
  if (e.key === 'Backspace' || e.key === 'ArrowLeft') { e.preventDefault(); goUp(); }
});

// ── Infinite scroll ──────────────────────────────────────────

new IntersectionObserver(entries => {
  if (entries[0].isIntersecting) loadMore();
}, {rootMargin: '400px'}).observe(document.getElementById('sentinel'));

// ── Utilities ────────────────────────────────────────────────

function clearList() {
  state.gen++;   // any page still loading belongs to the old list and will be dropped
  document.getElementById('flist').innerHTML = '';
  show('empty', false); show('loading', false);
}
function show(id, v) { document.getElementById(id).style.display = v ? 'block' : 'none'; }
function el(tag, text, cls) {
  const e = document.createElement(tag);
  e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;')
         .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function enc(s) { return encodeURIComponent(s); }
function parentPath(fullPath, name) {
  const suffix = '/' + name;
  return fullPath.endsWith(suffix) ? (fullPath.slice(0, -suffix.length) || '/') : fullPath;
}
async function apiFetch(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${url}`);
  return r.json();
}

init().catch(err => console.error('File Atlas init error:', err));
