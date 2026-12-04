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

"""Shared fixtures: build small source trees and catalogue them."""

import gzip
import sqlite3
import tarfile
import zipfile
from pathlib import Path

import pytest

from cataloguer.cli import main as catalogue_main


def run_catalogue(*args) -> None:
    """Run the cataloguer CLI in-process with the given arguments."""
    catalogue_main([str(a) for a in args])


def rows(db: Path, sql: str = "SELECT path FROM entries ORDER BY path", params=()):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def paths(db: Path) -> list[str]:
    return [r['path'] for r in rows(db)]


@pytest.fixture
def src(tmp_path) -> Path:
    """A small source tree:

    src/
      a/
        b/y.log
        x.txt
        z.zip          (d/in.txt)
        t.tar.gz       (inner/one.txt)
      notes.txt.gz     (gzip of notes.txt)
    """
    root = tmp_path / 'src'
    (root / 'a' / 'b').mkdir(parents=True)
    (root / 'a' / 'x.txt').write_text('hello')
    (root / 'a' / 'b' / 'y.log').write_text('log line')
    with zipfile.ZipFile(root / 'a' / 'z.zip', 'w') as zf:
        zf.writestr('d/in.txt', 'inside zip')
    inner = tmp_path / 'one.txt'
    inner.write_text('inside tar')
    with tarfile.open(root / 'a' / 't.tar.gz', 'w:gz') as tf:
        tf.add(inner, arcname='inner/one.txt')
    with open(root / 'notes.txt.gz', 'wb') as raw, \
            gzip.GzipFile(filename='notes.txt', mode='wb', fileobj=raw) as gz:
        gz.write(b'some notes')
    return root


@pytest.fixture
def catalogue(tmp_path, src) -> Path:
    """A fresh catalogue of `src`."""
    db = tmp_path / 'cat.db'
    run_catalogue(db, src)
    return db
