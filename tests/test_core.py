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

import pytest

from core.archive import is_archive
from core.format import fmt_size, parse_size
from core.query import filter_clause, fts_query, hash_glob, order_by


@pytest.mark.parametrize('n, expected', [
    (None, ''), (0, '0 B'), (1023, '1023 B'), (1024, '1.0 KB'),
    (1536, '1.5 KB'), (5 * 1024**3, '5.0 GB'),
])
def test_fmt_size(n, expected):
    assert fmt_size(n) == expected


@pytest.mark.parametrize('s, expected', [
    ('', None), (None, None), ('500', 500), ('100KB', 102400),
    ('1.5 mb', int(1.5 * 1024**2)), ('2GB', 2 * 1024**3), ('nonsense', None),
])
def test_parse_size(s, expected):
    assert parse_size(s) == expected


@pytest.mark.parametrize('name, expected', [
    ('a.zip', True), ('A.TAR.GZ', True), ('x.tgz', True), ('x.7z', True),
    ('x.rar', True), ('x.bz2', True), ('x.txt', False), ('zip', False),
])
def test_is_archive(name, expected):
    assert is_archive(name) is expected


def test_order_by_whitelists_columns():
    assert order_by('size', 'desc') == 'is_dir DESC, size DESC NULLS FIRST'
    assert order_by('name', 'asc') == 'is_dir DESC, name COLLATE NOCASE ASC'
    # Unknown column or direction falls back safely instead of reaching SQL.
    assert order_by('id; DROP TABLE entries', 'sideways') == 'is_dir DESC, name COLLATE NOCASE ASC'


def test_filter_clause():
    sql, params = filter_clause(min_size='1KB', ext='.py, js', date_to='2024-01-31')
    assert sql.startswith(' AND ')
    assert params == [1024, '%.py', '%.js', '2024-01-31T23:59:59']
    assert filter_clause() == ('', [])


def test_fts_query_strips_operators():
    assert fts_query('my report') == '"my"* "report"*'
    assert fts_query('a"b OR (c)') == '"a"* "b"* "OR"* "c"*'
    assert fts_query('!!!') == '""'


@pytest.mark.parametrize('q, expected', [
    ('a4c8e7f2', 'a4c8e7f2*'),
    ('A4C8E7F2', 'a4c8e7f2*'),
    (' a4c8e7f2 ', 'a4c8e7f2*'),
    ('a' * 64, 'a' * 64 + '*'),
    ('a4c8e7f', None),        # too short
    ('a' * 65, None),         # too long
    ('report', None),         # not hex
    ('a4c8e7f2*', None),      # glob characters never get through
])
def test_hash_glob(q, expected):
    assert hash_glob(q) == expected
