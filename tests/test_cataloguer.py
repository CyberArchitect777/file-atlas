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

import errno
import hashlib
import os
import zipfile

import pytest

from cataloguer import cli
from conftest import paths, rows, run_catalogue


# ------------------------------------------------------------------ fresh scan

def test_fresh_scan_structure(catalogue, src):
    s = str(src)
    assert paths(catalogue) == sorted([
        s,
        f'{s}/a',
        f'{s}/a/b',
        f'{s}/a/b/y.log',
        f'{s}/a/t.tar.gz',
        f'{s}/a/t.tar.gz!/inner',
        f'{s}/a/t.tar.gz!/inner/one.txt',
        f'{s}/a/x.txt',
        f'{s}/a/z.zip',
        f'{s}/a/z.zip!/d',
        f'{s}/a/z.zip!/d/in.txt',
        f'{s}/notes.txt.gz',
        f'{s}/notes.txt.gz!/notes.txt',
    ])


def test_single_root_and_parent_links(catalogue):
    r = rows(catalogue, "SELECT id, parent_id, path FROM entries")
    by_id = {x['id']: x for x in r}
    roots = [x for x in r if x['parent_id'] is None]
    assert len(roots) == 1
    for x in r:
        if x['parent_id'] is not None:
            parent = by_id[x['parent_id']]
            assert x['path'].startswith(parent['path'])


def test_hashes_and_sizes(catalogue, src):
    (row,) = rows(catalogue, "SELECT size, sha256 FROM entries WHERE path=?",
                  (str(src / 'a' / 'x.txt'),))
    assert row['size'] == 5
    assert row['sha256'] == hashlib.sha256(b'hello').hexdigest()
    # Directories and archive members carry no hash.
    assert rows(catalogue, "SELECT COUNT(*) n FROM entries"
                           " WHERE sha256 IS NOT NULL AND (is_dir=1 OR path LIKE '%!/%')")[0]['n'] == 0


def test_gzip_inner_name_and_size(catalogue, src):
    (row,) = rows(catalogue, "SELECT name, size FROM entries WHERE path=?",
                  (f'{src}/notes.txt.gz!/notes.txt',))
    assert row['name'] == 'notes.txt'
    assert row['size'] == len(b'some notes')


def test_meta_and_fts(catalogue, src):
    meta = {r['key']: r['value'] for r in rows(catalogue, "SELECT key, value FROM meta")}
    assert meta['root_path'] == str(src)
    assert meta['version'] == '1'
    assert meta['has_fts'] == '1'
    hits = rows(catalogue, "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'in*'")
    assert hits


# ------------------------------------------------------------------ existing output

def test_fresh_scan_refuses_existing_output(catalogue, src, capsys):
    before = paths(catalogue)
    with pytest.raises(SystemExit) as exc:
        run_catalogue(catalogue, src)
    assert exc.value.code == 1
    assert '--overwrite' in capsys.readouterr().err
    assert paths(catalogue) == before


def test_overwrite_replaces_catalogue(catalogue, src):
    (src / 'a' / 'x.txt').unlink()
    run_catalogue(catalogue, src, '--overwrite')
    r = rows(catalogue, "SELECT COUNT(*) n FROM entries WHERE parent_id IS NULL")
    assert r[0]['n'] == 1
    assert str(src / 'a' / 'x.txt') not in paths(catalogue)


def test_update_and_overwrite_are_exclusive(catalogue, src):
    with pytest.raises(SystemExit) as exc:
        run_catalogue(catalogue, src, '--update', '--overwrite')
    assert exc.value.code == 2


# ------------------------------------------------------------------ update

def test_update_add_change_remove(catalogue, src):
    (src / 'new.txt').write_text('new')
    (src / 'a' / 'b' / 'y.log').unlink()
    x = src / 'a' / 'x.txt'
    x.write_text('changed!')
    st = x.stat()
    os.utime(x, (st.st_atime, st.st_mtime + 10))

    run_catalogue(catalogue, '--update')

    p = paths(catalogue)
    assert str(src / 'new.txt') in p
    assert str(src / 'a' / 'b' / 'y.log') not in p
    (row,) = rows(catalogue, "SELECT size, sha256 FROM entries WHERE path=?", (str(x),))
    assert row['size'] == 8
    assert row['sha256'] == hashlib.sha256(b'changed!').hexdigest()
    meta = {r['key']: r['value'] for r in rows(catalogue, "SELECT key, value FROM meta")}
    assert 'updated_at' in meta


def test_update_detects_size_change_with_same_mtime(catalogue, src):
    x = src / 'a' / 'x.txt'
    st = x.stat()
    x.write_text('a longer body')
    os.utime(x, ns=(st.st_atime_ns, st.st_mtime_ns))

    run_catalogue(catalogue, '--update')

    (row,) = rows(catalogue, "SELECT size, sha256 FROM entries WHERE path=?", (str(x),))
    assert row['size'] == len('a longer body')
    assert row['sha256'] == hashlib.sha256(b'a longer body').hexdigest()


def test_update_reexpands_changed_archive(catalogue, src):
    z = src / 'a' / 'z.zip'
    with zipfile.ZipFile(z, 'w') as zf:
        zf.writestr('other.txt', 'replaced')
    st = z.stat()
    os.utime(z, (st.st_atime, st.st_mtime + 10))

    run_catalogue(catalogue, '--update')

    inside = [p for p in paths(catalogue) if p.startswith(f'{z}!/')]
    assert inside == [f'{z}!/other.txt']


def test_update_unchanged_is_stable(catalogue):
    before = rows(catalogue, "SELECT id, path, size, mtime, sha256 FROM entries ORDER BY id")
    run_catalogue(catalogue, '--update')
    after = rows(catalogue, "SELECT id, path, size, mtime, sha256 FROM entries ORDER BY id")
    assert [tuple(r) for r in after] == [tuple(r) for r in before]


def test_update_requires_existing_catalogue(tmp_path):
    with pytest.raises(SystemExit):
        run_catalogue(tmp_path / 'missing.db', '--update')


# ------------------------------------------------------------------ unavailable folders

@pytest.mark.skipif(os.name != 'posix' or os.geteuid() == 0,
                    reason='needs POSIX permissions and a non-root user')
def test_update_keeps_entries_under_unreadable_folder(catalogue, src, capsys):
    before = paths(catalogue)
    locked = src / 'a'
    locked.chmod(0)
    try:
        run_catalogue(catalogue, '--update')
    finally:
        locked.chmod(0o755)
    assert paths(catalogue) == before
    out = capsys.readouterr()
    assert 'keeping its entries' in out.err
    assert '1 unavailable path(s) skipped' in out.out


def _fail_scandir_for(monkeypatch, target, errno_=errno.EIO):
    """Make os.scandir in the cataloguer fail for one folder, like a cloud
    mount whose content isn't available (FUSE mounts raise EIO/ENOTCONN)."""
    real = cli.os.scandir

    def scandir(path='.'):
        if os.fspath(path) == str(target):
            raise OSError(errno_, os.strerror(errno_), str(target))
        return real(path)
    monkeypatch.setattr(cli.os, 'scandir', scandir)


@pytest.mark.parametrize('err', [errno.EIO, errno.ENOTCONN, errno.EACCES, errno.ENOENT])
def test_update_keeps_subtree_on_any_listing_error(catalogue, src, monkeypatch, err):
    before = rows(catalogue, "SELECT id, path, size, mtime, sha256 FROM entries ORDER BY id")
    _fail_scandir_for(monkeypatch, src / 'a', err)
    run_catalogue(catalogue, '--update')
    after = rows(catalogue, "SELECT id, path, size, mtime, sha256 FROM entries ORDER BY id")
    # Including archive contents under the folder, and with ids unchanged.
    assert [tuple(r) for r in after] == [tuple(r) for r in before]


def test_update_still_applies_changes_outside_unavailable_folder(catalogue, src, monkeypatch):
    (src / 'new.txt').write_text('new')
    (src / 'notes.txt.gz').unlink()
    _fail_scandir_for(monkeypatch, src / 'a' / 'b')
    run_catalogue(catalogue, '--update')
    p = paths(catalogue)
    assert str(src / 'new.txt') in p                    # added
    assert str(src / 'notes.txt.gz') not in p           # removed
    assert f'{src}/notes.txt.gz!/notes.txt' not in p    # its archive contents too
    assert str(src / 'a' / 'b' / 'y.log') in p          # kept: under the unavailable folder
    assert str(src / 'a' / 'x.txt') in p                # sibling folder still scanned


def test_keep_subtree_does_not_match_similar_names(tmp_path, monkeypatch):
    root = tmp_path / 'src'
    (root / 'a').mkdir(parents=True)
    (root / 'ab').mkdir()
    (root / 'a' / 'one.txt').write_text('1')
    (root / 'ab' / 'two.txt').write_text('2')
    db = tmp_path / 'cat.db'
    run_catalogue(db, root)
    (root / 'ab' / 'two.txt').unlink()
    _fail_scandir_for(monkeypatch, root / 'a')
    run_catalogue(db, '--update')
    p = paths(db)
    assert str(root / 'a' / 'one.txt') in p     # kept (unavailable)
    assert str(root / 'ab' / 'two.txt') not in p  # 'ab' isn't under 'a': really deleted


def test_update_when_root_unavailable_keeps_everything(catalogue, src, monkeypatch):
    before = paths(catalogue)
    _fail_scandir_for(monkeypatch, src)
    run_catalogue(catalogue, '--update')
    assert paths(catalogue) == before
