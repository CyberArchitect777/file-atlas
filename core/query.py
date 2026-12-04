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

"""SQL sort/filter/full-text-search helpers shared by the Tk and web viewers."""

from __future__ import annotations

import re
import sqlite3

from .format import parse_size

_SORT_COLS = {
    'name':  ('name COLLATE NOCASE', False),
    'size':  ('size', True),
    'mtime': ('mtime', True),
}


def order_by(col: str, direction: str) -> str:
    expr, nullable = _SORT_COLS.get(col, _SORT_COLS['name'])
    d = 'DESC' if direction == 'desc' else 'ASC'
    if nullable:
        nulls = 'NULLS LAST' if d == 'ASC' else 'NULLS FIRST'
        return f'is_dir DESC, {expr} {d} {nulls}'
    return f'is_dir DESC, {expr} {d}'


def filter_clause(min_size: str = '', max_size: str = '', ext: str = '',
                   date_from: str = '', date_to: str = '') -> tuple[str, list]:
    """Build a SQL WHERE fragment (starting with ' AND ') and its param list."""
    clauses: list[str] = []
    params: list = []

    min_s = parse_size(min_size)
    max_s = parse_size(max_size)
    if min_s is not None:
        clauses.append('(is_dir=1 OR size >= ?)')
        params.append(min_s)
    if max_s is not None:
        clauses.append('(is_dir=1 OR size <= ?)')
        params.append(max_s)

    exts = [e.strip().lower().lstrip('.') for e in ext.replace(',', ' ').split() if e.strip()]
    if exts:
        parts = ' OR '.join('name LIKE ?' for _ in exts)
        clauses.append(f'(is_dir=1 OR ({parts}))')
        params.extend(f'%.{e}' for e in exts)

    date_from = date_from.strip()
    date_to = date_to.strip()
    if date_from:
        clauses.append('(mtime IS NULL OR mtime >= ?)')
        params.append(date_from)
    if date_to:
        clauses.append('(mtime IS NULL OR mtime <= ?)')
        params.append(date_to + 'T23:59:59')

    sql = (' AND ' + ' AND '.join(clauses)) if clauses else ''
    return sql, params


def fts_query(q: str) -> str:
    clean = re.sub(r'[^\w\s\-]', ' ', q, flags=re.UNICODE)
    words = clean.split()
    return ' '.join(f'"{w}"*' for w in words) if words else '""'


_HEX_RE = re.compile(r'[0-9a-fA-F]{8,64}')


def hash_glob(q: str) -> str | None:
    """GLOB pattern matching SHA-256 values that start with q, or None.

    Only queries that look like a hash (8–64 hex characters) are matched
    against the sha256 column. A prefix GLOB is case-sensitive, so it can use
    idx_sha256; stored digests are lower-case hex.
    """
    q = q.strip()
    if not _HEX_RE.fullmatch(q):
        return None
    return q.lower() + '*'


def has_fts(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM meta WHERE key='has_fts'").fetchone()
    return bool(row and row['value'] == '1')
