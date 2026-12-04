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

"""Browser tests for the web viewer's front end (viewer_web/static/app.js).

Optional: skipped unless Playwright and its Chromium are installed:

    pip install playwright
    playwright install chromium
"""

import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from conftest import run_catalogue

playwright_api = pytest.importorskip('playwright.sync_api')
expect = playwright_api.expect

REPO = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    """Serve a catalogue of src/{deep/sub/item000..249.txt, other/readme.md}."""
    src = tmp_path / 'src'
    (src / 'deep' / 'sub').mkdir(parents=True)
    (src / 'other').mkdir()
    for i in range(250):
        (src / 'deep' / 'sub' / f'item{i:03}.txt').write_text(str(i))
    (src / 'other' / 'readme.md').write_text('x')
    db = tmp_path / 'ui.db'
    run_catalogue(db, src)

    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, 'viewer_web.py', str(db), '--no-browser', '--port', str(port)],
        cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f'http://127.0.0.1:{port}/'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base)
                break
            except OSError:
                time.sleep(0.1)
        yield base
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture
def page():
    with playwright_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:   # Playwright installed but no browser
            pytest.skip(f'Chromium not available: {exc}')
        pg = browser.new_page()
        errors: list[str] = []
        pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.on('console', lambda m: m.type == 'error' and errors.append(m.text))
        yield pg
        browser.close()
        assert not errors, f'JavaScript errors: {errors}'


def _entries(pg):
    return pg.locator('#flist .entry')


def _open_folder_and_search(pg, base, q='item'):
    pg.goto(base)
    pg.locator('#flist .entry-name', has_text='src').click()
    expect(pg.locator('#flist .entry-name', has_text='other')).to_be_visible()
    folder_url = pg.url
    pg.locator('#search-input').fill(q)
    expect(pg.locator('#breadcrumb')).to_contain_text('Search')
    pg.wait_for_function("document.querySelectorAll('#flist .entry').length > 0")
    return folder_url


def test_back_from_revealed_result_returns_to_search(server, page):
    pg = page
    search = pg.locator('#search-input')
    folder_url = _open_folder_and_search(pg, server)
    assert 'q=item' in pg.url

    # Refining the query must not add history entries.
    search.fill('item1')
    pg.wait_for_timeout(600)
    search.fill('item')
    pg.wait_for_timeout(600)
    pg.wait_for_function("document.querySelectorAll('#flist .entry').length >= 100")

    # Load a second page and click a result on it.
    for _ in range(20):
        if _entries(pg).count() >= 200:
            break
        pg.locator('#sentinel').scroll_into_view_if_needed()
        pg.wait_for_timeout(200)
    _entries(pg).nth(150).click()
    expect(pg.locator('#flist .entry.revealed .entry-name')).to_have_text('item150.txt')
    assert search.input_value() == ''

    # Back: the search, reloaded down to the clicked result, which is highlighted.
    pg.go_back()
    expect(pg.locator('#breadcrumb')).to_contain_text('Search')
    expect(pg.locator('#flist .entry.revealed .entry-name')).to_have_text('item150.txt')
    assert search.input_value() == 'item'
    assert 'q=item' in pg.url

    # Back again: the folder the search started from.
    pg.go_back()
    expect(pg.locator('#flist .entry-name', has_text='other')).to_be_visible()
    assert pg.url == folder_url
    assert search.input_value() == ''

    # Forward: the search, then the revealed result, highlighted again even
    # though it is on the folder's second page.
    pg.go_forward()
    expect(pg.locator('#breadcrumb')).to_contain_text('Search')
    assert search.input_value() == 'item'
    pg.go_forward()
    expect(pg.locator('#flist .entry.revealed .entry-name')).to_have_text('item150.txt')

    # Reloading the result's folder keeps the highlight.
    pg.reload()
    expect(pg.locator('#flist .entry.revealed .entry-name')).to_have_text('item150.txt')

    # Into another folder and Back: highlighted again.
    pg.locator('.bc-link', has_text='src').click()
    expect(pg.locator('#flist .entry-name', has_text='other')).to_be_visible()
    pg.go_back()
    expect(pg.locator('#flist .entry.revealed .entry-name')).to_have_text('item150.txt')


def test_reload_keeps_search_and_clear_leaves_no_duplicate(server, page):
    pg = page
    folder_url = _open_folder_and_search(pg, server)
    pg.reload()
    expect(pg.locator('#breadcrumb')).to_contain_text('Search')
    pg.wait_for_function("document.querySelectorAll('#flist .entry').length >= 100")
    assert pg.locator('#search-input').input_value() == 'item'

    pg.get_by_role('button', name='Clear', exact=True).click()
    expect(pg.locator('#flist .entry-name', has_text='other')).to_be_visible()
    assert pg.url == folder_url
    pg.go_back()   # straight to home: clearing didn't leave a duplicate folder entry
    expect(pg.locator('#flist .entry-name', has_text='src')).to_be_visible()
    assert 'dir=' not in pg.url


def test_escape_clears_search(server, page):
    pg = page
    folder_url = _open_folder_and_search(pg, server, 'readme')
    pg.locator('#search-input').press('Escape')
    expect(pg.locator('#flist .entry-name', has_text='other')).to_be_visible()
    assert pg.url == folder_url


def test_fast_typing_shows_only_latest_query(server, page):
    pg = page
    _open_folder_and_search(pg, server)
    search = pg.locator('#search-input')
    search.fill('item')
    pg.wait_for_timeout(350)
    search.fill('readme')
    pg.wait_for_timeout(1200)
    assert pg.locator('#flist .entry-name').all_inner_texts() == ['readme.md']
