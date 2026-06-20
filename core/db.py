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

"""The catalogue database schema, shared between the writer and both readers."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES entries(id),
    name      TEXT    NOT NULL,
    path      TEXT    NOT NULL,
    is_dir    INTEGER NOT NULL DEFAULT 0,
    size      INTEGER,
    mtime     TEXT,
    sha256    TEXT
);
CREATE INDEX IF NOT EXISTS idx_parent ON entries(parent_id);
CREATE INDEX IF NOT EXISTS idx_name   ON entries(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_path   ON entries(path);
CREATE INDEX IF NOT EXISTS idx_sha256 ON entries(sha256);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""
