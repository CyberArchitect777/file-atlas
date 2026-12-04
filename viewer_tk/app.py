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

"""File Atlas — Tkinter desktop viewer.

Keyboard shortcuts:
    /          Focus search box
    Escape     Clear search / return to tree
    Backspace  Collapse node or go to parent
    Ctrl+O     Open catalogue (replaces all)
"""

import json
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from core.archive import is_archive as _is_archive
from core.format import fmt_size
from core.query import filter_clause, fts_query, has_fts, hash_glob, order_by

_RECENTS_MAX = 10

# ── iid helpers ─────────────────────────────────────────────────────────────
# Entry iid:  "dbidx:entryid"   e.g. "0:5"
# Dummy iid:  "_:dbidx:entryid" e.g. "_:0:5"

def _eiid(db_idx: int, eid: int) -> str:
    return f'{db_idx}:{eid}'

def _diid(db_idx: int, eid: int) -> str:
    return f'_:{db_idx}:{eid}'

def _parse(iid: str) -> tuple[int, int] | None:
    """Return (db_idx, entry_id) or None if iid is not an entry node."""
    if iid.startswith('_:') or iid.startswith('G:') or ':' not in iid:
        return None
    try:
        a, b = iid.split(':', 1)
        return int(a), int(b)
    except ValueError:
        return None


# ── Recent catalogues ────────────────────────────────────────────────────────

def _recents_path() -> Path:
    d = Path.home() / '.config' / 'file-atlas'
    d.mkdir(parents=True, exist_ok=True)
    return d / 'recents.json'

def _load_recents() -> list[str]:
    try:
        return json.loads(_recents_path().read_text())
    except Exception:
        return []

def _save_recent(path: str):
    recents = [p for p in _load_recents() if p != path]
    recents.insert(0, path)
    _recents_path().write_text(json.dumps(recents[:_RECENTS_MAX]))


class App(tk.Tk):
    def __init__(self, db_paths: list[str] | None = None):
        super().__init__()
        self.title('File Atlas')
        self.geometry('1200x740')
        self.minsize(640, 460)
        self.dbs: list[tuple[str, sqlite3.Connection]] = []
        self._sort_col = 'name'
        self._sort_dir = 'asc'
        self._in_search = False
        self._navigating = False
        self._search_after = None
        self._filter_after = None
        self._build_ui()
        self._bind_keys()
        for p in (db_paths or []):
            self._add_db(p, reload=False)
        if self.dbs:
            self._load_root()

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        menubar = tk.Menu(self)

        fm = tk.Menu(menubar, tearoff=False)
        fm.add_command(label='Open Catalogue…',
                       command=self._open_dialog, accelerator='Ctrl+O')
        fm.add_command(label='Add Catalogue…', command=self._add_dialog)
        fm.add_separator()
        self._recent_menu = tk.Menu(fm, tearoff=False)
        fm.add_cascade(label='Recent Catalogues', menu=self._recent_menu)
        fm.add_separator()
        fm.add_command(label='Quit', command=self.destroy)
        menubar.add_cascade(label='File', menu=fm)

        hm = tk.Menu(menubar, tearoff=False)
        hm.add_command(label='Keyboard Shortcuts…', command=self._show_help)
        menubar.add_cascade(label='Help', menu=hm)

        self.config(menu=menubar)
        self._refresh_recent_menu()

        # Search toolbar
        bar = ttk.Frame(self, padding=(6, 6, 6, 2))
        bar.pack(fill='x')
        ttk.Label(bar, text='Search:').pack(side='left')
        self._search_var = tk.StringVar()
        self._search_var.trace_add('write', self._on_search_type)
        self._search_entry = ttk.Entry(bar, textvariable=self._search_var, width=36)
        self._search_entry.pack(side='left', padx=6)
        ttk.Button(bar, text='Clear', command=self._clear_search).pack(side='left')
        ttk.Label(bar, text='name or SHA-256', foreground='gray').pack(side='left', padx=6)
        ttk.Button(bar, text='?', width=2,
                   command=self._show_help).pack(side='left', padx=(4, 0))
        self._match_lbl = ttk.Label(bar, text='', foreground='gray')
        self._match_lbl.pack(side='left', padx=10)

        # Filter bar
        fbar = ttk.Frame(self, padding=(6, 0, 6, 4))
        fbar.pack(fill='x')
        ttk.Label(fbar, text='Filters:', foreground='gray').pack(side='left')

        ttk.Label(fbar, text=' Min:', foreground='gray').pack(side='left')
        self._f_min = tk.StringVar()
        self._f_min.trace_add('write', self._on_filter_change)
        ttk.Entry(fbar, textvariable=self._f_min, width=9).pack(side='left', padx=(1, 4))

        ttk.Label(fbar, text='Max:', foreground='gray').pack(side='left')
        self._f_max = tk.StringVar()
        self._f_max.trace_add('write', self._on_filter_change)
        ttk.Entry(fbar, textvariable=self._f_max, width=9).pack(side='left', padx=(1, 4))

        ttk.Label(fbar, text='Ext:', foreground='gray').pack(side='left')
        self._f_ext = tk.StringVar()
        self._f_ext.trace_add('write', self._on_filter_change)
        ttk.Entry(fbar, textvariable=self._f_ext, width=14).pack(side='left', padx=(1, 4))

        ttk.Label(fbar, text='From:', foreground='gray').pack(side='left')
        self._f_from = tk.StringVar()
        self._f_from.trace_add('write', self._on_filter_change)
        ttk.Entry(fbar, textvariable=self._f_from, width=11).pack(side='left', padx=(1, 4))

        ttk.Label(fbar, text='To:', foreground='gray').pack(side='left')
        self._f_to = tk.StringVar()
        self._f_to.trace_add('write', self._on_filter_change)
        ttk.Entry(fbar, textvariable=self._f_to, width=11).pack(side='left', padx=(1, 4))

        ttk.Button(fbar, text='Clear filters',
                   command=self._clear_filters).pack(side='left', padx=(4, 0))
        self._filter_lbl = ttk.Label(fbar, text='', foreground='#b05000')
        self._filter_lbl.pack(side='left', padx=6)

        pane = ttk.PanedWindow(self, orient='horizontal')
        pane.pack(fill='both', expand=True, padx=6, pady=4)

        # Left: tree
        lf = ttk.Frame(pane)
        pane.add(lf, weight=3)
        self.tree = ttk.Treeview(lf, columns=('size', 'mtime'),
                                  show='tree headings', selectmode='browse')
        self.tree.heading('#0',    text='Name ↑',   anchor='w',
                          command=lambda: self._sort_by('name'))
        self.tree.heading('size',  text='Size',     anchor='e',
                          command=lambda: self._sort_by('size'))
        self.tree.heading('mtime', text='Modified', anchor='w',
                          command=lambda: self._sort_by('mtime'))
        self.tree.column('#0',    minwidth=180, stretch=True)
        self.tree.column('size',  width=90,  minwidth=70,  anchor='e', stretch=False)
        self.tree.column('mtime', width=165, minwidth=140, stretch=False)
        vsb = ttk.Scrollbar(lf, orient='vertical',   command=self.tree.yview)
        hsb = ttk.Scrollbar(lf, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        hsb.pack(side='bottom', fill='x')
        vsb.pack(side='right',  fill='y')
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<<TreeviewOpen>>',   self._on_expand)
        self.tree.bind('<<TreeviewSelect>>', self._on_select)

        # Right: details
        rf = ttk.LabelFrame(pane, text='Details', padding=6)
        pane.add(rf, weight=1)
        self._detail = tk.Text(
            rf, wrap='word', state='disabled', relief='flat',
            font=('Courier', 10), background=self.cget('background'), cursor='arrow',
        )
        self._detail.pack(fill='both', expand=True)

        self._status = ttk.Label(self, text='No catalogue open.',
                                  anchor='w', padding=(6, 2))
        self._status.pack(fill='x')

    def _bind_keys(self):
        self.bind('<Control-o>', lambda _: self._open_dialog())
        self.bind('<slash>',  self._focus_search)
        self.tree.bind('<slash>', self._focus_search)
        self.bind('<Escape>', self._on_escape)
        self.tree.bind('<BackSpace>', self._on_backspace)

    # ------------------------------------------------------------------ Help

    def _show_help(self):
        w = tk.Toplevel(self)
        w.title('File Atlas — Shortcuts & Tips')
        w.resizable(False, False)
        w.grab_set()

        f = ttk.Frame(w, padding=20)
        f.pack(fill='both', expand=True)

        sections = [
            ('Keyboard shortcuts', [
                ('/',           'Focus search box'),
                ('Escape',      'Clear search / return to tree'),
                ('Backspace',   'Collapse node or go up'),
                ('Ctrl+O',      'Open catalogue (replaces all)'),
            ]),
            ('Search', [
                ('Name',        'Partial match, e.g.  report'),
                ('SHA-256',     'Hash or its first 8+ chars, e.g.  a4c8e7f2'),
                ('Click result','Reveals item in the directory tree'),
            ]),
            ('Filters', [
                ('Min / Max',   'Size range, e.g.  1MB  or  500KB'),
                ('Ext',         'Extensions, e.g.  .py .js  or  py,js'),
                ('From / To',   'Date range, e.g.  2024-01-01'),
            ]),
            ('Multiple catalogues', [
                ('File > Add',  'Add a second (or more) catalogue'),
                ('Search',      'Queries all open catalogues at once'),
            ]),
        ]

        row = 0
        for title, items in sections:
            if row:
                ttk.Separator(f, orient='horizontal').grid(
                    row=row, column=0, columnspan=2, sticky='ew', pady=(10, 4))
                row += 1
            ttk.Label(f, text=title, font=('', 10, 'bold')).grid(
                row=row, column=0, columnspan=2, sticky='w', pady=(0, 4))
            row += 1
            for key, desc in items:
                ttk.Label(f, text=key, font=('Courier', 10),
                          foreground='#333').grid(
                    row=row, column=0, sticky='w', padx=(8, 16), pady=2)
                ttk.Label(f, text=desc).grid(
                    row=row, column=1, sticky='w', pady=2)
                row += 1

        ttk.Button(f, text='Close', command=w.destroy).grid(
            row=row, column=0, columnspan=2, pady=(16, 0))
        w.wait_window()

    # ------------------------------------------------------------------ Key handlers

    def _focus_search(self, _=None):
        self._search_entry.focus_set()
        self._search_entry.select_range(0, 'end')
        return 'break'

    def _on_escape(self, _=None):
        if self._in_search or self._search_var.get():
            self._clear_search()
        else:
            self.tree.focus_set()

    def _on_backspace(self, _=None):
        if self._in_search:
            self._clear_search()
            return 'break'
        iid = self.tree.focus()
        if not iid:
            return 'break'
        if self.tree.item(iid, 'open'):
            self.tree.item(iid, open=False)
        else:
            parent = self.tree.parent(iid)
            if parent and not parent.startswith('G:'):
                self.tree.selection_set(parent)
                self.tree.see(parent)
                self.tree.focus(parent)
        return 'break'

    # ------------------------------------------------------------------ Recent catalogues

    def _refresh_recent_menu(self):
        self._recent_menu.delete(0, 'end')
        recents = _load_recents()
        if not recents:
            self._recent_menu.add_command(label='(none)', state='disabled')
            return
        for p in recents:
            self._recent_menu.add_command(
                label=p, command=lambda p=p: self._open_recent(p)
            )

    def _open_recent(self, path: str):
        if not Path(path).exists():
            messagebox.showerror('File not found', f'Catalogue not found:\n{path}')
            return
        for _, conn in self.dbs:
            conn.close()
        self.dbs = []
        self._add_db(path, reload=True)

    # ------------------------------------------------------------------ DB management

    def _open_dialog(self):
        paths = filedialog.askopenfilenames(
            title='Open File Atlas catalogue(s)',
            filetypes=[('SQLite database', '*.db *.sqlite'), ('All files', '*')],
        )
        if paths:
            for _, conn in self.dbs:
                conn.close()
            self.dbs = []
            for p in paths:
                self._add_db(p, reload=False)
            self._load_root()

    def _add_dialog(self):
        paths = filedialog.askopenfilenames(
            title='Add catalogue(s)',
            filetypes=[('SQLite database', '*.db *.sqlite'), ('All files', '*')],
        )
        if paths:
            for p in paths:
                self._add_db(p, reload=False)
            self._load_root()

    def _add_db(self, path: str, reload: bool = True):
        if any(p == path for p, _ in self.dbs):
            messagebox.showinfo('File Atlas', f'Already open:\n{path}')
            return
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        self.dbs.append((path, conn))
        _save_recent(path)
        self._refresh_recent_menu()
        if reload:
            self._load_root()

    # ------------------------------------------------------------------ Filters

    def _filter_clauses(self) -> tuple[str, list]:
        """Return SQL WHERE fragment (starting with ' AND ') and param list."""
        return filter_clause(
            min_size=self._f_min.get(), max_size=self._f_max.get(),
            ext=self._f_ext.get(), date_from=self._f_from.get(), date_to=self._f_to.get(),
        )

    def _filters_active(self) -> bool:
        return any([
            self._f_min.get().strip(),
            self._f_max.get().strip(),
            self._f_ext.get().strip(),
            self._f_from.get().strip(),
            self._f_to.get().strip(),
        ])

    def _on_filter_change(self, *_):
        if self._filter_after:
            self.after_cancel(self._filter_after)
        self._filter_after = self.after(400, self._apply_filters)

    def _apply_filters(self):
        active = self._filters_active()
        self._filter_lbl.config(text='● filters active' if active else '')
        if self._in_search:
            self._do_search()
        else:
            self._load_root()

    def _clear_filters(self):
        for var in (self._f_min, self._f_max, self._f_ext, self._f_from, self._f_to):
            var.set('')
        self._filter_lbl.config(text='')

    # ------------------------------------------------------------------ Sort

    def _sort_by(self, col: str):
        if self._sort_col == col:
            self._sort_dir = 'desc' if self._sort_dir == 'asc' else 'asc'
        else:
            self._sort_col = col
            self._sort_dir = 'desc' if col == 'size' else 'asc'
        self._update_sort_headings()
        if self._in_search:
            self._do_search()
        else:
            self._load_root()

    def _update_sort_headings(self):
        arrows = {'name': '', 'size': '', 'mtime': ''}
        arrows[self._sort_col] = '↑' if self._sort_dir == 'asc' else '↓'
        self.tree.heading('#0',    text=f'Name {arrows["name"]}')
        self.tree.heading('size',  text=f'Size {arrows["size"]}')
        self.tree.heading('mtime', text=f'Modified {arrows["mtime"]}')

    # ------------------------------------------------------------------ Tree

    def _load_root(self):
        self.tree.delete(*self.tree.get_children())
        f_sql, f_params = self._filter_clauses()
        for db_idx, (db_path, db) in enumerate(self.dbs):
            group_iid = f'G:{db_idx}'
            db_name = Path(db_path).name
            self.tree.insert('', 'end', iid=group_iid,
                             text=f'🗄  {db_name}', open=True,
                             values=('', ''))
            rows = db.execute(
                f"SELECT id, name, is_dir, size, mtime FROM entries"
                f" WHERE parent_id IS NULL{f_sql}"
                f" ORDER BY {order_by(self._sort_col, self._sort_dir)}",
                f_params,
            ).fetchall()
            for r in rows:
                self._add_row(group_iid, r, db_idx)

        if len(self.dbs) == 1:
            meta = dict(self.dbs[0][1].execute("SELECT key, value FROM meta").fetchall())
            self._status.config(
                text=f"Root: {meta.get('root_path','?')}   Created: {meta.get('created_at','?')}"
            )
        else:
            self._status.config(text=f'{len(self.dbs)} catalogues open')

    def _add_row(self, parent_iid: str, row, db_idx: int) -> str:
        eid    = row['id']
        is_dir = bool(row['is_dir'])
        name   = row['name']
        iid    = _eiid(db_idx, eid)
        icon = '▸ ' if is_dir else ('📦 ' if _is_archive(name) else '   ')
        self.tree.insert(
            parent_iid, 'end', iid=iid,
            text=icon + name,
            values=(fmt_size(row['size']), row['mtime'] or ''),
        )
        if is_dir or _is_archive(name):
            db = self.dbs[db_idx][1]
            if db.execute("SELECT 1 FROM entries WHERE parent_id=? LIMIT 1",
                          (eid,)).fetchone():
                self.tree.insert(iid, 'end', iid=_diid(db_idx, eid), text='')
        return iid

    def _expand_node(self, iid: str):
        parsed = _parse(iid)
        if parsed is None:
            return
        db_idx, eid = parsed
        dummy = _diid(db_idx, eid)
        children = self.tree.get_children(iid)
        if len(children) == 1 and children[0] == dummy:
            self.tree.delete(dummy)
            db = self.dbs[db_idx][1]
            f_sql, f_params = self._filter_clauses()
            rows = db.execute(
                f"SELECT id, name, is_dir, size, mtime FROM entries"
                f" WHERE parent_id=?{f_sql}"
                f" ORDER BY {order_by(self._sort_col, self._sort_dir)}",
                (eid, *f_params),
            ).fetchall()
            for r in rows:
                self._add_row(iid, r, db_idx)
        self.tree.item(iid, open=True)

    def _on_expand(self, _event):
        iid = self.tree.focus()
        if iid:
            self._expand_node(iid)

    def _on_select(self, _event):
        sel = self.tree.selection()
        if not sel:
            return
        parsed = _parse(sel[0])
        if parsed is None:
            return
        db_idx, eid = parsed
        if self._in_search:
            self._navigate_to(db_idx, eid)
        else:
            row = self.dbs[db_idx][1].execute(
                "SELECT * FROM entries WHERE id=?", (eid,)
            ).fetchone()
            if row:
                self._show_detail(row, db_idx)

    # ------------------------------------------------------------------ Navigate to

    def _navigate_to(self, db_idx: int, entry_id: int):
        db = self.dbs[db_idx][1]
        chain: list[int] = []
        cur: int | None = entry_id
        while cur is not None:
            row = db.execute(
                "SELECT id, parent_id FROM entries WHERE id=?", (cur,)
            ).fetchone()
            if not row:
                break
            chain.append(row['id'])
            cur = row['parent_id']
        chain.reverse()

        self._navigating = True
        self._search_var.set('')
        self._navigating = False
        self._match_lbl.config(text='')
        self._in_search = False
        if self._search_after:
            self.after_cancel(self._search_after)
            self._search_after = None

        self._load_root()
        for nid in chain[:-1]:
            iid = _eiid(db_idx, nid)
            if self.tree.exists(iid):
                self._expand_node(iid)

        target = _eiid(db_idx, entry_id)
        if self.tree.exists(target):
            self.tree.selection_set(target)
            self.tree.see(target)
            self.tree.focus(target)
            row = db.execute("SELECT * FROM entries WHERE id=?", (entry_id,)).fetchone()
            if row:
                self._show_detail(row, db_idx)
                self._status.config(text=f'Revealed: {row["path"]}')

    # ------------------------------------------------------------------ Details

    def _show_detail(self, row, db_idx: int):
        db_name = Path(self.dbs[db_idx][0]).name if len(self.dbs) > 1 else None
        lines = []
        if db_name:
            lines.append(f"Catalogue: {db_name}")
        lines += [
            f"Name:     {row['name']}",
            f"Type:     {'Directory' if row['is_dir'] else 'File'}",
            f"Path:\n  {row['path']}",
        ]
        if row['size'] is not None:
            lines.append(f"Size:     {fmt_size(row['size'])}  ({row['size']:,} bytes)")
        if row['mtime']:
            lines.append(f"Modified: {row['mtime']}")
        if row['sha256']:
            lines.append(f"SHA-256:\n  {row['sha256']}")
        self._detail.config(state='normal')
        self._detail.delete('1.0', 'end')
        self._detail.insert('1.0', '\n'.join(lines))
        self._detail.config(state='disabled')

    # ------------------------------------------------------------------ Search

    def _on_search_type(self, *_):
        if self._navigating:
            return
        if self._search_after:
            self.after_cancel(self._search_after)
        self._search_after = self.after(350, self._do_search)

    def _clear_search(self):
        self._navigating = True
        self._search_var.set('')
        self._navigating = False
        self._match_lbl.config(text='')
        self._in_search = False
        if self.dbs:
            self._load_root()

    def _do_search(self):
        q = self._search_var.get().strip()
        if not q or not self.dbs:
            self._in_search = False
            self._load_root()
            return
        self._in_search = True

        fts_q = fts_query(q)
        pat = f'%{q}%'
        hglob = hash_glob(q)
        order = order_by(self._sort_col, self._sort_dir)
        f_sql, f_params = self._filter_clauses()
        cols = 'id, name, is_dir, size, mtime, path'

        all_rows: list[tuple[int, object]] = []
        for db_idx, (_, db) in enumerate(self.dbs):
            rows = None
            if has_fts(db):
                sql = (f"SELECT {cols} FROM entries"
                       f" WHERE id IN (SELECT rowid FROM entries_fts WHERE entries_fts MATCH ?){f_sql}")
                params = [fts_q, *f_params]
                if hglob:
                    sql += f" UNION SELECT {cols} FROM entries WHERE sha256 GLOB ?{f_sql}"
                    params += [hglob, *f_params]
                try:
                    rows = db.execute(f"{sql} ORDER BY {order} LIMIT 2000", params).fetchall()
                except sqlite3.Error:
                    rows = None

            if rows is None:
                if hglob:
                    where, params = f'(name LIKE ? OR sha256 GLOB ?){f_sql}', [pat, hglob, *f_params]
                else:
                    where, params = f'name LIKE ?{f_sql}', [pat, *f_params]
                rows = db.execute(
                    f"SELECT {cols} FROM entries WHERE {where}"
                    f" ORDER BY {order} LIMIT 2000",
                    params,
                ).fetchall()

            all_rows.extend((db_idx, r) for r in rows)

        sc = self._sort_col
        rev = self._sort_dir == 'desc'
        dirs  = [(i, r) for i, r in all_rows if r['is_dir']]
        files = [(i, r) for i, r in all_rows if not r['is_dir']]
        def sec(item):
            _, r = item
            if sc == 'name':  return (r['name'] or '').lower()
            if sc == 'size':  return r['size'] or 0
            return r['mtime'] or ''
        dirs.sort(key=sec, reverse=rev)
        files.sort(key=sec, reverse=rev)
        combined = (dirs + files)[:2000]

        self.tree.delete(*self.tree.get_children())
        for db_idx, row in combined:
            self._add_search_row(row, db_idx)

        n = len(combined)
        cap = ' (capped)' if n == 2000 else ''
        self._match_lbl.config(
            text=f'{n:,} result{"s" if n != 1 else ""}{cap} — click to reveal'
        )

    def _add_search_row(self, row, db_idx: int):
        eid    = row['id']
        is_dir = bool(row['is_dir'])
        name   = row['name']
        path   = row['path'] or ''
        parent_path = path[:-(len(name) + 1)] if path.endswith('/' + name) else path
        if len(self.dbs) > 1:
            db_name = Path(self.dbs[db_idx][0]).name
            parent_path = f'[{db_name}] {parent_path}'

        icon = '▸ ' if is_dir else ('📦 ' if _is_archive(name) else '   ')
        iid = _eiid(db_idx, eid)
        self.tree.insert(
            '', 'end', iid=iid,
            text=icon + name,
            values=(fmt_size(row['size']), parent_path),
        )
        if is_dir or _is_archive(name):
            db = self.dbs[db_idx][1]
            if db.execute("SELECT 1 FROM entries WHERE parent_id=? LIMIT 1",
                          (eid,)).fetchone():
                self.tree.insert(iid, 'end', iid=_diid(db_idx, eid), text='')
