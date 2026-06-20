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

"""Entry point: python -m viewer_web catalogue.db [...] [--port 9000] [--no-browser]"""

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

try:
    from viewer_web.app import app, configure
except ImportError:
    print('Flask is required:  pip install flask', file=sys.stderr)
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description='File Atlas — web viewer',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument('db', nargs='+', help='Catalogue .db file(s)')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()

    missing = [p for p in args.db if not Path(p).exists()]
    if missing:
        for p in missing:
            print(f'Error: {p} not found.', file=sys.stderr)
        sys.exit(1)

    configure(args.db)
    url = f'http://{args.host}:{args.port}'
    print(f'File Atlas web viewer: {url}')
    if len(args.db) > 1:
        print(f'  {len(args.db)} catalogues: {", ".join(Path(p).name for p in args.db)}')
    print('Press Ctrl+C to stop.')

    if not args.no_browser:
        threading.Timer(0.8, webbrowser.open, args=(url,)).start()

    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == '__main__':
    main()
