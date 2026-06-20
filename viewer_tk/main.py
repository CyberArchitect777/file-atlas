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

"""Entry point: python -m viewer_tk [catalogue.db ...]"""

import argparse

from viewer_tk.app import App


def main():
    p = argparse.ArgumentParser(description='File Atlas — Tkinter viewer')
    p.add_argument('db', nargs='*', help='Catalogue .db file(s) to open')
    App(p.parse_args().db or None).mainloop()


if __name__ == '__main__':
    main()
