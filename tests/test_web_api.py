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

import hashlib

import pytest

from conftest import rows, run_catalogue
from viewer_web.app import app, configure


@pytest.fixture
def client_for():
    """Return a function that configures the app for some catalogues and gives a test client."""
    def make(*dbs):
        configure([str(d) for d in dbs])
        app.config['TESTING'] = True
        return app.test_client()
    return make


@pytest.fixture
def client(client_for, catalogue):
    return client_for(catalogue)


@pytest.fixture
def big(tmp_path):
    """A catalogue with 250 files all matching 'item'."""
    root = tmp_path / 'big'
    root.mkdir()
    for i in range(250):
        (root / f'item{i:03}.txt').write_text(str(i))
    db = tmp_path / 'big.db'
    run_catalogue(db, root)
    return db


def all_pages(client, url, limit=100):
    """Follow has_more through every page; return all entries."""
    out, offset = [], 0
    while True:
        data = client.get(f'{url}&offset={offset}&limit={limit}').get_json()
        out += data['entries']
        offset += len(data['entries'])
        if not data['has_more']:
            return out
        assert data['entries'], 'has_more with an empty page'


# ------------------------------------------------------------------ browsing

def test_databases(client, catalogue, src):
    (d,) = client.get('/api/databases').get_json()
    assert d['name'] == catalogue.name
    assert d['root_path'] == str(src)
    assert d['root_id'].startswith('0:')


def test_entries_home_children_and_detail(client):
    (root,) = client.get('/api/entries?parent_id=').get_json()['entries']
    kids = client.get(f"/api/entries?parent_id={root['id']}").get_json()['entries']
    assert [k['name'] for k in kids] == ['a', 'notes.txt.gz']   # dirs first
    db_idx, eid = kids[0]['id'].split(':')
    d = client.get(f'/api/entry/{db_idx}/{eid}').get_json()
    assert d['is_dir'] is True and d['parent_id'] == root['id']


def test_breadcrumb_and_rank(client, catalogue, src):
    (r,) = rows(catalogue, "SELECT id FROM entries WHERE path=?", (str(src / 'a' / 'x.txt'),))
    crumbs = client.get(f"/api/breadcrumb/0/{r['id']}").get_json()
    assert [c['name'] for c in crumbs] == [src.name, 'a', 'x.txt']
    rank = client.get(f"/api/entry/0/{r['id']}/rank").get_json()
    assert rank['rank'] == 2   # after directory b and t.tar.gz


def test_entries_paging(client_for, big):
    c = client_for(big)
    (root,) = c.get('/api/entries?parent_id=').get_json()['entries']
    got = all_pages(c, f"/api/entries?parent_id={root['id']}", limit=100)
    assert len(got) == 250


# ------------------------------------------------------------------ search

def test_search_pages_past_first_page(client_for, big):
    got = all_pages(client_for(big), '/api/search?q=item')
    names = [e['name'] for e in got]
    assert len(names) == 250
    assert names == sorted(names)
    assert len(set(names)) == 250


def test_search_pages_across_catalogues(client_for, big, catalogue):
    c = client_for(big, catalogue)
    got = all_pages(c, '/api/search?q=item', limit=37)
    assert len(got) == 250
    got = all_pages(c, '/api/search?q=txt', limit=7)
    # 250 item files + x.txt, notes.txt.gz, its inner notes.txt, one.txt, in.txt
    assert len(got) == 255


def test_search_by_hash_prefix(client, src):
    full = hashlib.sha256(b'hello').hexdigest()
    for q in (full, full[:8], full[:8].upper()):
        hits = client.get(f'/api/search?q={q}').get_json()['entries']
        assert [h['path'] for h in hits] == [str(src / 'a' / 'x.txt')], q


def test_search_short_hex_is_name_only(client):
    # 'abc' looks like hex but is too short to be treated as a hash.
    assert client.get('/api/search?q=abc').get_json()['entries'] == []


def test_search_like_fallback_without_fts(client_for, catalogue, src):
    import sqlite3
    conn = sqlite3.connect(catalogue)
    conn.execute("DELETE FROM meta WHERE key='has_fts'")
    conn.commit()
    conn.close()
    c = client_for(catalogue)
    hits = c.get('/api/search?q=x.tx').get_json()['entries']
    assert [h['name'] for h in hits] == ['x.txt']
    full = hashlib.sha256(b'hello').hexdigest()
    hits = c.get(f'/api/search?q={full[:10]}').get_json()['entries']
    assert [h['name'] for h in hits] == ['x.txt']


def test_search_filter_only(client):
    hits = client.get('/api/search?q=&ext=log').get_json()['entries']
    assert [h['name'] for h in hits if not h['is_dir']] == ['y.log']


def test_empty_search(client):
    assert client.get('/api/search?q=').get_json() == {'entries': [], 'has_more': False}


# ------------------------------------------------------------------ errors

@pytest.mark.parametrize('url', [
    '/api/entries?parent_id=&offset=abc',
    '/api/entries?parent_id=&limit=1.5',
    '/api/search?q=a&offset=x',
    '/api/entries?parent_id=zzz',
    '/api/entries?parent_id=0:x',
])
def test_bad_request_is_400(client, url):
    r = client.get(url)
    assert r.status_code == 400
    assert 'error' in r.get_json()


@pytest.mark.parametrize('url', [
    '/api/entry/0/999999',
    '/api/entry/5/1',
    '/api/entry/5/1/rank',
    '/api/breadcrumb/5/1',
    '/api/entries?parent_id=5:1',
])
def test_unknown_is_404(client, url):
    r = client.get(url)
    assert r.status_code == 404
    assert 'error' in r.get_json()


def test_out_of_range_numbers_are_clamped(client):
    r = client.get('/api/entries?parent_id=&offset=-5&limit=100000')
    assert r.status_code == 200
