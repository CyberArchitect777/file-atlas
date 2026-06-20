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

"""Archive-extension detection, shared by the cataloguer and both viewers."""

from pathlib import Path

MULTI_EXTS = ('.tar.gz', '.tar.bz2')
SINGLE_EXTS = {'.zip', '.7z', '.rar', '.tar', '.tgz', '.tbz2', '.gz', '.bz2'}


def is_archive(name: str) -> bool:
    n = name.lower()
    if n.endswith(MULTI_EXTS):
        return True
    return Path(n).suffix in SINGLE_EXTS
