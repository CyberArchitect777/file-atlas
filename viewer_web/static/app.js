'use strict';
const LIMIT = 100;
const ARCHIVE_RE = /\.(zip|7z|rar|tar|gz|bz2|tgz|tbz2)$/i;

const state = {
  databases:   [],      // [{index, name, root_path, root_id}, ...]
  parentId:    null,    // null = virtual home  |  "dbidx:eid" = specific dir
  offset:      0,
  hasMore:     true,
  loading:     false,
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

  const params = new URLSearchParams(location.search);
  const dirParam = params.get('dir');
  const initialId = dirParam || null;
  await navigateTo(initialId, false);
  history.replaceState(histState(), '', dirParam ? `?dir=${enc(dirParam)}` : '?');
}

// ── Navigation ──────────────────────────────────────────────

function histState() {
  return {parentId: state.parentId, sortCol: state.sortCol, sortDir: state.sortDir};
}

async function navigateTo(parentId, push = true) {
  state.parentId    = parentId;
  state.offset      = 0;
  state.hasMore     = true;
  state.isSearch    = false;
  state.searchQuery = '';
  state.revealId    = null;
  clearList();
  await updateBreadcrumb(parentId);
  if (push) {
    const u = parentId ? `?dir=${enc(parentId)}` : '?';
    history.pushState(histState(), '', u);
  }
  await loadMore();
}

window.addEventListener('popstate', e => {
  if (e.state) {
    state.sortCol = e.state.sortCol || 'name';
    state.sortDir = e.state.sortDir || 'asc';
    updateSortUI();
    navigateTo(e.state.parentId, false);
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

async function loadMore() {
  if (state.loading || !state.hasMore) return;
  state.loading = true;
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
    if (data.entries.length === 0 && state.offset === 0) {
      show('empty', true);
    } else {
      appendEntries(data.entries);
      state.offset += data.entries.length;
      state.hasMore = data.has_more;
    }
  } finally {
    state.loading = false;
    show('loading', false);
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

  state.parentId    = parentId;
  state.offset      = 0;
  state.hasMore     = true;
  state.isSearch    = false;
  state.searchQuery = '';
  state.revealId    = entry.id;
  clearList();
  document.getElementById('search-input').value = '';
  await updateBreadcrumb(parentId);
  const u = parentId ? `?dir=${enc(parentId)}` : '?';
  history.pushState(histState(), '', u);

  const pagesNeeded = Math.floor(loc.rank / LIMIT) + 1;
  for (let p = 0; p < pagesNeeded && state.hasMore; p++) {
    await loadMore();
    if (state.revealId === null) break;
  }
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
    else   navigateTo(state.parentId);
  }, 300);
});

async function doSearch(q) {
  state.isSearch    = true;
  state.searchQuery = q;
  state.offset      = 0;
  state.hasMore     = true;
  state.revealId    = null;
  clearList();
  const bc = document.getElementById('breadcrumb');
  const filterNote = filtersActive() ? ' <span style="color:#b05000;font-size:.85em">(filters active)</span>' : '';
  bc.innerHTML = `<span class="bc-cur">Search: &ldquo;${esc(q)}&rdquo; &mdash; click to reveal${filterNote}</span>`;
  await loadMore();
}

function clearSearch() {
  document.getElementById('search-input').value = '';
  navigateTo(state.parentId);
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
