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

"""File Atlas — catalogue a directory into a SQLite database.

Usage:
    python catalogue.py output.db /path/to/scan
    python catalogue.py output.db /path/to/scan --overwrite
    python catalogue.py output.db --update [/path/to/scan]
"""

import argparse
import bisect
import hashlib
import os
import sqlite3
import sys
import tarfile
import zipfile
from datetime import datetime
from pathlib import Path

from core.archive import is_archive as _is_archive
from core.db import SCHEMA
from core.format import fmt_size as _fmt_size

try:
    import py7zr
    HAS_7Z = True
except ImportError:
    HAS_7Z = False

try:
    import rarfile
    HAS_RAR = True
except ImportError:
    HAS_RAR = False


def _fmt_mtime(ts) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts)).isoformat(timespec='seconds')
    except (OSError, OverflowError, ValueError):
        return None


def _safe_str(s: str) -> str:
    """Sanitize surrogate-escaped bytes that SQLite can't store as UTF-8.
    Filenames with invalid UTF-8 bytes (e.g. latin-1 names on Linux) come
    through Python as surrogate escapes; replace them with U+FFFD instead."""
    return s.encode('utf-8', 'surrogateescape').decode('utf-8', 'replace')


def _sha256(path: str) -> str | None:
    h = hashlib.sha256()
    try:
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _insert(conn, parent_id, name, path, is_dir,
            size=None, mtime=None, sha256=None) -> int:
    cur = conn.execute(
        "INSERT INTO entries (parent_id, name, path, is_dir, size, mtime, sha256)"
        " VALUES (?,?,?,?,?,?,?)",
        (parent_id, _safe_str(name), _safe_str(path), int(is_dir), size, mtime, sha256),
    )
    return cur.lastrowid


def _safe_parts(raw_path: str) -> tuple[str, ...]:
    return tuple(
        p for p in Path(raw_path.rstrip('/')).parts
        if p not in ('', '.', '..')
    )


def _build_tree(raw: list) -> list:
    known: dict[str, tuple] = {}
    for ipath, is_dir, size, mtime in raw:
        parts = _safe_parts(ipath)
        if not parts:
            continue
        key = '/'.join(parts)
        known[key] = (is_dir, size, mtime)
        for i in range(1, len(parts)):
            pkey = '/'.join(parts[:i])
            if pkey not in known:
                known[pkey] = (True, None, None)
    return sorted(
        ((p, *v) for p, v in known.items()),
        key=lambda x: (x[0].count('/'), x[0].lower()),
    )


def _insert_tree(conn, raw: list, archive_id: int, logical_prefix: str):
    tree = _build_tree(raw)
    dir_ids: dict[str, int] = {}
    for ipath, is_dir, size, mtime in tree:
        parts = ipath.split('/')
        name = parts[-1]
        parent_key = '/'.join(parts[:-1]) if len(parts) > 1 else None
        parent_id = dir_ids.get(parent_key, archive_id) if parent_key else archive_id
        logical = logical_prefix + '!/' + ipath
        eid = _insert(conn, parent_id, name, logical, is_dir, size, mtime)
        if is_dir:
            dir_ids[ipath] = eid


def _cat_zip(conn, filepath: str, archive_id: int, logical_prefix: str):
    try:
        with zipfile.ZipFile(filepath, 'r') as zf:
            raw = []
            for info in zf.infolist():
                parts = _safe_parts(info.filename)
                if not parts:
                    continue
                is_dir = info.filename.endswith('/')
                mtime = None
                if info.date_time and info.date_time[0] >= 1980:
                    try:
                        mtime = datetime(*info.date_time).isoformat(timespec='seconds')
                    except Exception:
                        pass
                raw.append(('/'.join(parts), is_dir, None if is_dir else info.file_size, mtime))
            _insert_tree(conn, raw, archive_id, logical_prefix)
    except Exception as exc:
        print(f'\n  [warn] zip {filepath}: {exc}', file=sys.stderr)


def _cat_tar(conn, filepath: str, archive_id: int, logical_prefix: str):
    try:
        n = filepath.lower()
        if n.endswith(('.tar.gz', '.tgz')):
            mode = 'r:gz'
        elif n.endswith(('.tar.bz2', '.tbz2')):
            mode = 'r:bz2'
        else:
            mode = 'r:*'
        with tarfile.open(filepath, mode) as tf:
            raw = []
            for m in tf.getmembers():
                parts = _safe_parts(m.name)
                if not parts:
                    continue
                is_dir = m.isdir()
                mtime = _fmt_mtime(m.mtime) if m.mtime else None
                raw.append(('/'.join(parts), is_dir, None if is_dir else m.size, mtime))
            _insert_tree(conn, raw, archive_id, logical_prefix)
    except Exception as exc:
        print(f'\n  [warn] tar {filepath}: {exc}', file=sys.stderr)


def _cat_7z(conn, filepath: str, archive_id: int, logical_prefix: str):
    if not HAS_7Z:
        print(f'\n  [skip] py7zr not installed — {filepath}', file=sys.stderr)
        return
    try:
        with py7zr.SevenZipFile(filepath, mode='r') as zf:
            raw = []
            for f in zf.list():
                parts = _safe_parts(f.filename)
                if not parts:
                    continue
                is_dir = getattr(f, 'is_directory', False)
                size = None if is_dir else getattr(f, 'uncompressed', None)
                mtime_dt = (getattr(f, 'lastwritetime', None)
                            or getattr(f, 'creationtime', None))
                mtime = mtime_dt.isoformat(timespec='seconds') if mtime_dt else None
                raw.append(('/'.join(parts), is_dir, size, mtime))
            _insert_tree(conn, raw, archive_id, logical_prefix)
    except Exception as exc:
        print(f'\n  [warn] 7z {filepath}: {exc}', file=sys.stderr)


def _cat_rar(conn, filepath: str, archive_id: int, logical_prefix: str):
    if not HAS_RAR:
        print(f'\n  [skip] rarfile not installed — {filepath}', file=sys.stderr)
        return
    try:
        with rarfile.RarFile(filepath) as rf:
            raw = []
            for info in rf.infolist():
                parts = _safe_parts(info.filename)
                if not parts:
                    continue
                is_dir = info.is_dir()
                mtime = info.mtime.isoformat(timespec='seconds') if info.mtime else None
                raw.append(('/'.join(parts), is_dir, None if is_dir else info.file_size, mtime))
            _insert_tree(conn, raw, archive_id, logical_prefix)
    except Exception as exc:
        print(f'\n  [warn] rar {filepath}: {exc}', file=sys.stderr)


def _catalogue_archive(conn, filepath: str, entry_id: int, logical_path: str):
    n = filepath.lower()
    if n.endswith(('.tar.gz', '.tgz', '.tar.bz2', '.tbz2', '.tar')):
        _cat_tar(conn, filepath, entry_id, logical_path)
    elif n.endswith('.zip'):
        _cat_zip(conn, filepath, entry_id, logical_path)
    elif n.endswith('.7z'):
        _cat_7z(conn, filepath, entry_id, logical_path)
    elif n.endswith('.rar'):
        _cat_rar(conn, filepath, entry_id, logical_path)
    elif n.endswith('.gz'):
        _cat_gz(conn, filepath, entry_id, logical_path)
    elif n.endswith('.bz2'):
        _cat_bz2(conn, filepath, entry_id, logical_path)


def _cat_gz(conn, filepath: str, archive_id: int, logical_prefix: str):
    """Single-file gzip: extract inner filename and size from header/trailer."""
    try:
        inner_name = Path(filepath).stem  # fallback: strip .gz
        mtime_ts = None
        size = None
        with open(filepath, 'rb') as f:
            hdr = f.read(10)
            if len(hdr) >= 10 and hdr[:2] == b'\x1f\x8b':
                flags = hdr[3]
                ts = int.from_bytes(hdr[4:8], 'little')
                if ts:
                    mtime_ts = ts
                pos = 10
                if flags & 4:   # FEXTRA field
                    f.seek(pos)
                    xlen = int.from_bytes(f.read(2), 'little')
                    pos += 2 + xlen
                if flags & 8:   # FNAME: null-terminated original filename
                    f.seek(pos)
                    name_bytes = b''
                    while True:
                        b = f.read(1)
                        if not b or b == b'\x00':
                            break
                        name_bytes += b
                    if name_bytes:
                        inner_name = _safe_str(name_bytes.decode('latin-1'))
            # ISIZE stored in last 4 bytes (uncompressed size mod 2^32)
            f.seek(-4, 2)
            size = int.from_bytes(f.read(4), 'little') or None
        logical = logical_prefix + '!/' + _safe_str(inner_name)
        _insert(conn, archive_id, _safe_str(inner_name), logical,
                is_dir=False, size=size, mtime=_fmt_mtime(mtime_ts))
    except Exception as exc:
        print(f'\n  [warn] gz {filepath}: {exc}', file=sys.stderr)


def _cat_bz2(conn, filepath: str, archive_id: int, logical_prefix: str):
    """Single-file bzip2: no metadata in format, use stem as inner filename."""
    try:
        inner_name = _safe_str(Path(filepath).stem)
        logical = logical_prefix + '!/' + inner_name
        _insert(conn, archive_id, inner_name, logical, is_dir=False, size=None, mtime=None)
    except Exception as exc:
        print(f'\n  [warn] bz2 {filepath}: {exc}', file=sys.stderr)


def _delete_virtual_children(conn, parent_id: int):
    """Recursively delete all descendant entries (archive virtual contents)."""
    children = conn.execute(
        "SELECT id FROM entries WHERE parent_id=?", (parent_id,)
    ).fetchall()
    for child in children:
        _delete_virtual_children(conn, child[0])
    conn.execute("DELETE FROM entries WHERE parent_id=?", (parent_id,))


# ------------------------------------------------------------------ prescan

def prescan(root: Path) -> tuple[int, int]:
    """Fast walk to count files and total bytes (no hashing)."""
    print('Pre-scanning…', flush=True)
    count = 0
    total = 0
    stack = [str(root)]
    while stack:
        dirpath = stack.pop()
        try:
            with os.scandir(dirpath) as it:
                for entry in it:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    else:
                        count += 1
                        try:
                            total += entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
        except OSError:
            pass
    print(f'  Found {count:,} files  ({_fmt_size(total)})\n')
    return count, total


# ------------------------------------------------------------------ update

def update_catalogue(conn, root: Path) -> tuple[int, int, int]:
    """Incrementally update an existing catalogue. Returns (added, updated, removed)."""
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, parent_id, name, path, is_dir, size, mtime FROM entries"
        " WHERE path NOT LIKE '%!/%'"
    ).fetchall()
    existing: dict[str, dict] = {r['path']: dict(r) for r in rows}

    root_row = conn.execute(
        "SELECT id FROM entries WHERE parent_id IS NULL LIMIT 1"
    ).fetchone()
    if not root_row:
        print('Error: no root entry found — run without --update first.', file=sys.stderr)
        sys.exit(1)
    root_id = root_row['id']

    seen_paths: set[str] = {str(root)}
    added = updated = 0
    processed = 0
    unavailable: list[str] = []
    sorted_paths = sorted(existing)

    def keep_subtree(lpath: str):
        """Mark lpath and every stored path beneath it as seen, so a folder that
        can't be read right now keeps its catalogue entries instead of having
        them deleted as if it were gone."""
        seen_paths.add(lpath)
        prefix = lpath + '/'
        i = bisect.bisect_left(sorted_paths, prefix)
        while i < len(sorted_paths) and sorted_paths[i].startswith(prefix):
            seen_paths.add(sorted_paths[i])
            i += 1

    # Update root mtime
    try:
        new_mtime = _fmt_mtime(root.stat().st_mtime)
        if existing.get(str(root), {}).get('mtime') != new_mtime:
            conn.execute("UPDATE entries SET mtime=? WHERE id=?", (new_mtime, root_id))
    except OSError:
        pass

    def walk_update(dirpath: str, parent_id: int, lprefix: str):
        nonlocal added, updated, processed
        try:
            with os.scandir(dirpath) as it:
                entries = sorted(
                    it,
                    key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()),
                )
        except OSError as exc:
            print(f'\n  [skip] not available (cloud-only?), keeping its entries:'
                  f' {dirpath} ({exc.strerror or exc})', file=sys.stderr)
            unavailable.append(lprefix)
            keep_subtree(lprefix)
            return

        for entry in entries:
            lpath = lprefix + '/' + entry.name
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError as exc:
                print(f'\n  [skip] cannot read, keeping its entry: {entry.path}'
                      f' ({exc.strerror or exc})', file=sys.stderr)
                unavailable.append(lpath)
                keep_subtree(lpath)
                continue

            is_dir = entry.is_dir(follow_symlinks=False)
            new_mtime = _fmt_mtime(st.st_mtime)
            seen_paths.add(lpath)
            processed += 1
            if processed % 500 == 0:
                print(f'\r  {processed:,} checked  +{added} added  {updated} updated   ',
                      end='', flush=True)

            if lpath in existing:
                ex = existing[lpath]
                eid = ex['id']
                if is_dir:
                    if ex['mtime'] != new_mtime:
                        conn.execute("UPDATE entries SET mtime=? WHERE id=?", (new_mtime, eid))
                        updated += 1
                    walk_update(entry.path, eid, lpath)
                else:
                    if ex['mtime'] != new_mtime or ex['size'] != st.st_size:
                        sha = _sha256(entry.path)
                        conn.execute(
                            "UPDATE entries SET mtime=?, size=?, sha256=? WHERE id=?",
                            (new_mtime, st.st_size, sha, eid),
                        )
                        if _is_archive(entry.name):
                            _delete_virtual_children(conn, eid)
                            _catalogue_archive(conn, entry.path, eid, lpath)
                        updated += 1
            else:
                if is_dir:
                    eid = _insert(conn, parent_id, entry.name, lpath,
                                  is_dir=True, mtime=new_mtime)
                    walk_update(entry.path, eid, lpath)
                else:
                    sha = _sha256(entry.path)
                    eid = _insert(conn, parent_id, entry.name, lpath,
                                  is_dir=False, size=st.st_size,
                                  mtime=new_mtime, sha256=sha)
                    if _is_archive(entry.name):
                        _catalogue_archive(conn, entry.path, eid, lpath)
                added += 1

    walk_update(str(root), root_id, str(root))
    print(f'\r  {processed:,} checked  +{added} added  {updated} updated   ')
    if unavailable:
        print(f'  {len(unavailable)} unavailable path(s) skipped; their existing'
              f' entries were kept unchanged.')

    # Delete entries no longer on filesystem
    to_delete = {p: v for p, v in existing.items() if p not in seen_paths}
    for ex in to_delete.values():
        if not ex['is_dir'] and _is_archive(ex['name']):
            _delete_virtual_children(conn, ex['id'])
    # Delete deepest paths first to avoid dangling references
    for path in sorted(to_delete, key=lambda p: p.count('/'), reverse=True):
        conn.execute("DELETE FROM entries WHERE id=?", (to_delete[path]['id'],))
    removed = len(to_delete)

    return added, updated, removed


# ------------------------------------------------------------------ catalogue

def catalogue(conn, root: Path, total_files: int, total_size: int) -> int:
    file_count = 0
    indexed_size = 0

    def _progress():
        tf = f'{total_files:,}' if total_files else '?'
        ts = _fmt_size(total_size) if total_size else '?'
        pct = f'{file_count/total_files*100:.0f}%' if total_files else ''
        print(
            f'\r  {file_count:,} / {tf} files  |  '
            f'{_fmt_size(indexed_size)} / {ts}  {pct}   ',
            end='', flush=True,
        )

    try:
        st = root.stat()
    except OSError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)

    if not root.is_dir():
        sha = _sha256(str(root))
        _insert(conn, None, root.name, str(root),
                is_dir=False, size=st.st_size,
                mtime=_fmt_mtime(st.st_mtime), sha256=sha)
        return 1

    root_id = _insert(conn, None, root.name, str(root),
                      is_dir=True, mtime=_fmt_mtime(st.st_mtime))

    def walk(dirpath: str, parent_id: int, lprefix: str):
        nonlocal file_count, indexed_size
        try:
            with os.scandir(dirpath) as it:
                entries = sorted(
                    it,
                    key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()),
                )
        except OSError:
            print(f'  [skip] not available (cloud-only?): {dirpath}', file=sys.stderr)
            return

        for entry in entries:
            lpath = lprefix + '/' + entry.name
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue

            if entry.is_dir(follow_symlinks=False):
                eid = _insert(conn, parent_id, entry.name, lpath,
                              is_dir=True, mtime=_fmt_mtime(st.st_mtime))
                walk(entry.path, eid, lpath)
            else:
                sha = _sha256(entry.path)
                eid = _insert(conn, parent_id, entry.name, lpath,
                              is_dir=False, size=st.st_size,
                              mtime=_fmt_mtime(st.st_mtime), sha256=sha)
                if _is_archive(entry.name):
                    _catalogue_archive(conn, entry.path, eid, lpath)
                file_count += 1
                indexed_size += st.st_size
                if file_count % 100 == 0:
                    _progress()

    walk(str(root), root_id, str(root))
    _progress()
    return file_count


# ------------------------------------------------------------------ main

def _rebuild_fts(conn):
    print('Building search index…', end='', flush=True)
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts"
            " USING fts5(name, content='entries', content_rowid='id')"
        )
        conn.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('has_fts','1')")
        conn.commit()
        print(' done.')
    except Exception as exc:
        print(f' skipped (FTS5 unavailable: {exc}).')


def _remove_db(path: Path):
    """Delete a catalogue file and any SQLite side files next to it."""
    for p in (path, *(path.with_name(path.name + s) for s in ('-journal', '-wal', '-shm'))):
        p.unlink(missing_ok=True)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description='File Atlas — catalogue a directory into a SQLite file.',
        usage='%(prog)s output.db path [--overwrite]\n'
              '       %(prog)s output.db --update [path]',
    )
    parser.add_argument('output', help='Output .db file path')
    parser.add_argument('path',   nargs='?', help='Directory (or file) to catalogue (omit with --update to reuse stored root)')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--update', action='store_true',
                      help='Update an existing catalogue incrementally instead of rebuilding')
    mode.add_argument('--overwrite', action='store_true',
                      help='Replace the output file if it already exists')
    args = parser.parse_args(argv)

    if not HAS_7Z:
        print('Note: py7zr not installed — .7z archives will be skipped.')
    if not HAS_RAR:
        print('Note: rarfile not installed — .rar archives will be skipped.')

    # ── Update mode ──────────────────────────────────────────────────────────
    if args.update:
        if not Path(args.output).exists():
            print(f'Error: {args.output} does not exist. Run without --update first.', file=sys.stderr)
            sys.exit(1)
        conn = sqlite3.connect(args.output)
        conn.row_factory = sqlite3.Row
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        stored_root = meta.get('root_path')
        if args.path:
            root = Path(args.path).resolve()
        elif stored_root:
            root = Path(stored_root)
        else:
            print('Error: no root_path in catalogue and no path argument given.', file=sys.stderr)
            sys.exit(1)
        if not root.exists():
            print(f'Error: {root} does not exist.', file=sys.stderr)
            sys.exit(1)
        print(f'Updating    : {args.output}')
        print(f'Root        : {root}\n')
        try:
            added, updated, removed = update_catalogue(conn, root)
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('updated_at', ?)",
                         (datetime.now().isoformat(timespec='seconds'),))
            conn.commit()
            print(f'Done — +{added} added, {updated} updated, {removed} removed.')
            _rebuild_fts(conn)
        except KeyboardInterrupt:
            conn.commit()
            print('\nInterrupted — partial update saved.')
        finally:
            conn.close()
        return

    # ── Fresh catalogue ──────────────────────────────────────────────────────
    if not args.path:
        parser.error('path is required when not using --update')

    root = Path(args.path).resolve()
    if not root.exists():
        print(f'Error: {root} does not exist.', file=sys.stderr)
        sys.exit(1)

    output = Path(args.output)
    if output.exists():
        if not args.overwrite:
            print(f'Error: {output} already exists. Use --update to refresh it,'
                  f' or --overwrite to replace it.', file=sys.stderr)
            sys.exit(1)
        _remove_db(output)

    print(f'Cataloguing : {root}')
    print(f'Output      : {args.output}\n')

    total_files, total_size = prescan(root)

    conn = sqlite3.connect(args.output)
    conn.executescript(SCHEMA)
    now = datetime.now().isoformat(timespec='seconds')
    conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [
        ('root_path', str(root)),
        ('created_at', now),
        ('version', '1'),
    ])
    conn.commit()

    print('Indexing…')
    try:
        n = catalogue(conn, root, total_files, total_size)
        conn.commit()
        print(f'\nDone — {n:,} files indexed.')
        _rebuild_fts(conn)
    except KeyboardInterrupt:
        conn.commit()
        print('\nInterrupted — partial catalogue saved.')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
