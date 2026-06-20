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

"""Human-readable size formatting/parsing, shared by all three tools."""

from __future__ import annotations

_UNITS = ('KB', 'MB', 'GB', 'TB', 'PB')


def fmt_size(n: int | None) -> str:
    if n is None:
        return ''
    if n < 1024:
        return f'{n} B'
    for unit in _UNITS:
        n /= 1024
        if n < 1024:
            return f'{n:.1f} {unit}'
    return f'{n:.1f} PB'


def parse_size(s: str | None) -> int | None:
    """Parse a human size string like '100MB', '1.5GB', '500' to bytes."""
    if not s:
        return None
    s = str(s).strip().upper().replace(' ', '')
    if not s:
        return None
    for suffix, mult in [('PB', 1024**5), ('TB', 1024**4), ('GB', 1024**3),
                         ('MB', 1024**2), ('KB', 1024), ('B', 1)]:
        if s.endswith(suffix):
            try:
                return int(float(s[:-len(suffix)]) * mult)
            except ValueError:
                return None
    try:
        return int(s)
    except ValueError:
        return None
