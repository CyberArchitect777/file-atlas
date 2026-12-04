# SPDX-License-Identifier: GPL-3.0-or-later
#
# Copyright (C) 2026 Barrie Millar
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""File Atlas — web viewer Flask app.

Entry IDs in the API are composite strings "dbidx:entryid" so every
endpoint knows which database to query.  parent_id='' means the virtual
home that lists roots from all databases.
"""

import sqlite3
import threading
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from core.format import fmt_size as _fmt_size
from core.query import filter_clause, fts_query, has_fts, hash_glob, order_by

app = Flask(__name__)
_db_list: list[str] = []   # ordered list of db file paths
_local = threading.local()


def configure(db_paths: list[str]):
    global _db_list
    _db_list = db_paths


# ------------------------------------------------------------------ helpers

def _db(idx: int) -> sqlite3.Connection:
    """Per-thread connection to catalogue idx; 404 if there is no such catalogue."""
    if not 0 <= idx < len(_db_list):
        abort(404, 'unknown catalogue')
    path = _db_list[idx]
    conns = getattr(_local, 'conns', None)
    if conns is None:
        conns = _local.conns = {}
    # Keyed by path, so a later configure() with a different list never
    # reuses a connection to the wrong file.
    if path not in conns:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conns[path] = conn
    return conns[path]


def _parse_cid(cid: str) -> tuple[int, int]:
    """Parse composite id '0:5' -> (0, 5); 400 if malformed."""
    try:
        a, b = cid.split(':', 1)
        return int(a), int(b)
    except ValueError:
        abort(400, f'malformed id: {cid!r}')


def _int_arg(name: str, default: int, lo: int, hi: int | None = None) -> int:
    """Integer query arg clamped to [lo, hi]; 400 if it isn't an integer."""
    raw = request.args.get(name, '').strip()
    if not raw:
        return default
    try:
        v = int(raw)
    except ValueError:
        abort(400, f'{name} must be an integer')
    v = max(lo, v)
    return min(hi, v) if hi is not None else v


def _make_cid(db_idx: int, eid: int) -> str:
    return f'{db_idx}:{eid}'


def _filter_sql() -> tuple[str, list]:
    """Build WHERE fragment from request filter args. Returns (' AND ...', [params])."""
    return filter_clause(
        min_size=request.args.get('min_size', ''),
        max_size=request.args.get('max_size', ''),
        ext=request.args.get('ext', ''),
        date_from=request.args.get('date_from', ''),
        date_to=request.args.get('date_to', ''),
    )


def _row(r, db_idx: int, search: bool = False) -> dict:
    d: dict = {
        'id':       _make_cid(db_idx, r['id']),
        'name':     r['name'],
        'is_dir':   bool(r['is_dir']),
        'size':     r['size'],
        'size_fmt': _fmt_size(r['size']),
        'mtime':    r['mtime'],
    }
    if search:
        pid = r['parent_id']
        d['parent_id'] = _make_cid(db_idx, pid) if pid is not None else None
        d['path']      = r['path']
        d['db_name']   = Path(_db_list[db_idx]).name
    return d


# ------------------------------------------------------------------ API

@app.errorhandler(HTTPException)
def _http_error(e: HTTPException):
    """JSON errors for the API; Flask's default HTML pages elsewhere."""
    if request.path.startswith('/api/'):
        return jsonify({'error': e.description}), e.code
    return e


@app.route('/api/databases')
def api_databases():
    result = []
    for db_idx, path in enumerate(_db_list):
        db = _db(db_idx)
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        root = db.execute(
            "SELECT id FROM entries WHERE parent_id IS NULL LIMIT 1"
        ).fetchone()
        result.append({
            'index':      db_idx,
            'name':       Path(path).name,
            'root_path':  meta.get('root_path'),
            'created_at': meta.get('created_at'),
            'root_id':    _make_cid(db_idx, root['id']) if root else None,
        })
    return jsonify(result)


@app.route('/api/entries')
def api_entries():
    pid    = request.args.get('parent_id', '').strip()
    offset = _int_arg('offset', 0, 0)
    limit  = _int_arg('limit', 100, 1, 200)
    sort   = request.args.get('sort', 'name')
    dirn   = request.args.get('dir',  'asc')
    order  = order_by(sort, dirn)
    f_sql, f_params = _filter_sql()

    if not pid:
        all_entries = []
        for db_idx in range(len(_db_list)):
            rows = _db(db_idx).execute(
                f"SELECT id, name, is_dir, size, mtime FROM entries"
                f" WHERE parent_id IS NULL{f_sql} ORDER BY {order}",
                f_params,
            ).fetchall()
            for r in rows:
                e = _row(r, db_idx)
                e['db_name'] = Path(_db_list[db_idx]).name
                all_entries.append(e)
        chunk = all_entries[offset: offset + limit]
        return jsonify({'entries': chunk, 'has_more': len(all_entries) > offset + limit})

    db_idx, eid = _parse_cid(pid)
    rows = _db(db_idx).execute(
        f"SELECT id, name, is_dir, size, mtime FROM entries"
        f" WHERE parent_id=?{f_sql} ORDER BY {order} LIMIT ? OFFSET ?",
        (eid, *f_params, limit + 1, offset),
    ).fetchall()
    has_more = len(rows) > limit
    return jsonify({'entries': [_row(r, db_idx) for r in rows[:limit]],
                    'has_more': has_more})


@app.route('/api/entry/<int:db_idx>/<int:eid>')
def api_entry(db_idx: int, eid: int):
    row = _db(db_idx).execute("SELECT * FROM entries WHERE id=?", (eid,)).fetchone()
    if not row:
        return jsonify({'error': 'not found'}), 404
    pid = row['parent_id']
    return jsonify({
        'id':        _make_cid(db_idx, row['id']),
        'name':      row['name'],
        'path':      row['path'],
        'is_dir':    bool(row['is_dir']),
        'parent_id': _make_cid(db_idx, pid) if pid is not None else None,
        'size':      row['size'],
        'size_fmt':  _fmt_size(row['size']),
        'mtime':     row['mtime'],
        'sha256':    row['sha256'],
        'db_name':   Path(_db_list[db_idx]).name,
    })


@app.route('/api/entry/<int:db_idx>/<int:eid>/rank')
def api_entry_rank(db_idx: int, eid: int):
    db = _db(db_idx)
    row = db.execute(
        "SELECT parent_id, name, is_dir FROM entries WHERE id=?", (eid,)
    ).fetchone()
    if not row:
        return jsonify({'error': 'not found'}), 404
    pid = row['parent_id']
    if pid is None:
        rank = 0
    else:
        rank = db.execute(
            "SELECT COUNT(*) FROM entries WHERE parent_id=?"
            " AND (is_dir > ? OR (is_dir = ? AND name < ? COLLATE NOCASE))",
            (pid, row['is_dir'], row['is_dir'], row['name']),
        ).fetchone()[0]
    return jsonify({
        'parent_id': _make_cid(db_idx, pid) if pid is not None else None,
        'rank': rank,
    })


@app.route('/api/search')
def api_search():
    q      = request.args.get('q', '').strip()
    offset = _int_arg('offset', 0, 0)
    limit  = _int_arg('limit', 100, 1, 200)
    sort   = request.args.get('sort', 'name')
    dirn   = request.args.get('dir',  'asc')
    order  = order_by(sort, dirn)
    f_sql, f_params = _filter_sql()
    if not q and not f_params:
        return jsonify({'entries': [], 'has_more': False})

    # Every catalogue must contribute its own top (offset + limit + 1) rows:
    # that is enough to fill this page of the merged list and to tell
    # whether another page exists.
    cap = offset + limit + 1
    hglob = hash_glob(q) if q else None
    cols = 'id, name, is_dir, size, mtime, path, parent_id'
    all_entries: list[dict] = []

    for db_idx in range(len(_db_list)):
        db = _db(db_idx)
        rows = None
        if q and has_fts(db):
            sql = (f"SELECT {cols} FROM entries"
                   f" WHERE id IN (SELECT rowid FROM entries_fts WHERE entries_fts MATCH ?){f_sql}")
            params = [fts_query(q), *f_params]
            if hglob:
                sql += f" UNION SELECT {cols} FROM entries WHERE sha256 GLOB ?{f_sql}"
                params += [hglob, *f_params]
            try:
                rows = db.execute(f"{sql} ORDER BY {order} LIMIT ?",
                                  (*params, cap)).fetchall()
            except sqlite3.Error:
                rows = None
        if rows is None:
            if q and hglob:
                where, params = f'(name LIKE ? OR sha256 GLOB ?){f_sql}', [f'%{q}%', hglob, *f_params]
            elif q:
                where, params = f'name LIKE ?{f_sql}', [f'%{q}%', *f_params]
            else:
                where, params = f'1=1{f_sql}', list(f_params)
            rows = db.execute(
                f"SELECT {cols} FROM entries WHERE {where} ORDER BY {order} LIMIT ?",
                (*params, cap),
            ).fetchall()
        all_entries.extend(_row(r, db_idx, search=True) for r in rows)

    # Merge-sort the combined results (dirs first, then by chosen col)
    sc, rev = sort, dirn == 'desc'
    def _sec(e):
        if sc == 'name':  return (e['name'] or '').lower()
        if sc == 'size':  return e['size'] or 0
        return e['mtime'] or ''
    dirs  = [e for e in all_entries if e['is_dir']]
    files = [e for e in all_entries if not e['is_dir']]
    dirs.sort(key=_sec, reverse=rev)
    files.sort(key=_sec, reverse=rev)
    combined = dirs + files

    chunk    = combined[offset: offset + limit]
    has_more = len(combined) > offset + limit
    return jsonify({'entries': chunk, 'has_more': has_more})


@app.route('/api/breadcrumb/<int:db_idx>/<int:eid>')
def api_breadcrumb(db_idx: int, eid: int):
    db = _db(db_idx)
    crumbs = []
    cur = eid
    while cur is not None:
        row = db.execute(
            "SELECT id, name, parent_id FROM entries WHERE id=?", (cur,)
        ).fetchone()
        if not row:
            break
        crumbs.append({'id': _make_cid(db_idx, row['id']), 'name': row['name']})
        cur = row['parent_id']
    crumbs.reverse()
    return jsonify(crumbs)


@app.route('/')
def index():
    return render_template('index.html')
