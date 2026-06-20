#!/usr/bin/env python3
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

Usage:
    python viewer_tk.py [catalogue.db ...]

Keyboard shortcuts:
    /          Focus search box
    Escape     Clear search / return to tree
    Backspace  Collapse node or go to parent
    Ctrl+O     Open catalogue (replaces all)
"""

from viewer_tk.main import main

if __name__ == '__main__':
    main()
