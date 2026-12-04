# File-Atlas
## By Barrie Millar
### A file/directory cataloguing tool

## Introduction

File-Atlas is a program to catalogue a source directory recursively and store information on all files and directories within. It has the added ability to store the contents of compressed files and keep the hash values of every file. The created catalogues can then be viewed without access to the original source data. This is useful to access metadata on files and directories on storage devices that may not be locally available.

A catalogue is a single self-contained SQLite `.db` file. Once built it is completely portable — copy it anywhere and browse it with either viewer.

## Running The Application

File-Atlas requires Python 3.10 or later. Install the dependencies first:

```
pip install -r requirements.txt
```

`flask` is required for the web viewer. `py7zr` and `rarfile` are optional — they add support for cataloguing the contents of `.7z` and `.rar` archives, and if they aren't installed those archive types are skipped with a warning. `rarfile` additionally needs the `unrar` or `bsdtar` system binary for some RAR versions, though basic listing of most RAR archives works without it.

There are three separate applications which are run directly from the project root.

### 1. Building a catalogue

```
python catalogue.py output.db /path/to/scan
```

This walks the source recursively, recording name, path, size, modification time and a SHA-256 hash for every file, then builds a full-text search index over the names.

If `output.db` already exists the cataloguer stops rather than mixing two scans in one file. Use `--update` to refresh it, or `--overwrite` to delete it and build a new one:

```
python catalogue.py output.db /path/to/scan --overwrite
```

```
python catalogue.py output.db --update
```

`--update` refreshes an existing catalogue incrementally instead of rebuilding it from scratch: only files whose modification time or size has changed are re-hashed, new files are added, and files that have disappeared are removed. The scan root is remembered inside the catalogue, so the path can be omitted; pass one to override it.

Directories that cannot be read — typically cloud-backed folders whose contents are not present locally, or a mount that has dropped out — are reported and skipped rather than aborting the scan. During `--update`, anything already catalogued inside such a folder is kept exactly as it was, rather than being treated as deleted; it is refreshed the next time the folder can be read. Pressing Ctrl+C at any point commits what has been catalogued so far.

### 2. Web viewer (primary)

```
python viewer_web.py catalogue.db [db2.db ...]
```

Starts a local Flask server on `http://127.0.0.1:8080` and opens it in your browser. This is the most used of the two viewers and the one to reach for by default.

- `--port 9000` — listen on a different port (default `8080`).
- `--host 0.0.0.0` — bind to another interface. The default `127.0.0.1` accepts connections from the local machine only; the server has no authentication of any kind, so only widen this on a network you trust.
- `--no-browser` — start the server without opening a browser window.

### 3. Tkinter desktop viewer

```
python viewer_tk.py [catalogue.db ...]
```

A native desktop viewer with no dependencies beyond the standard library, useful where a browser or Flask isn't available. Catalogues can be passed on the command line or opened later via File → Open/Add, and recently opened catalogues are remembered. 

Keyboard shortcuts: `/` focuses the search box, `Escape` clears the search, `Backspace` collapses a node or moves to the parent, and `Ctrl+O` opens a catalogue.

## Viewer Features

Both viewers read the same catalogue format and share the same query engine, so the following work identically in each:

- **Multiple catalogues at once.** Any number of `.db` files can be loaded together. Their roots appear side by side and searches run across all of them, which makes it practical to keep one catalogue per drive and still search the whole collection in one go.
- **Search by name or by SHA-256.** Paste a hash (or at least its first 8 characters) into the search box to locate every copy of that exact file across every loaded catalogue — a quick way to find duplicates or confirm a backup really holds what you think it does. Name searches use the SQLite FTS5 index where available and fall back to a plain substring match otherwise.
- **Filters.** Minimum and maximum file size (`100KB`, `5MB`, `1GB`), a list of extensions, and a modified-date range.
- **Sorting** by name, size or modification time, with directories kept first.
- **Archive contents are browsable inline.** Files inside a catalogued archive appear as an ordinary subtree beneath it.
- **Full detail for any entry**, including its original full path and SHA-256.

## Development

Install the development requirements, then run the test suite from the project root:

```
pip install -r requirements-dev.txt
python -m pytest
```

## Technical

### Program engineering

This program is built using Python 3 and is cross-platform with Windows and Linux at a minimum. SQLite3 is used as the catalogue storage format with Flask as the platform for the web application.

The code is organised as a shared core with three front ends:

- `core/` — the catalogue schema, archive-extension detection, size/date formatting, and the shared SQL sort/filter/search helpers.
- `cataloguer/` — the scanner and incremental updater, launched by `catalogue.py`.
- `viewer_web/` — the Flask application, its JSON API and front end, launched by `viewer_web.py`.
- `viewer_tk/` — the Tkinter application, launched by `viewer_tk.py`.
- `tests/` — the pytest suite.

### Archive support

`.zip`, `.tar`, `.tar.gz` / `.tgz`, `.tar.bz2` / `.tbz2`, `.gz` and `.bz2` are catalogued using the standard library alone. `.7z` requires `py7zr` and `.rar` requires `rarfile`. Archives are indexed by reading their central directory or header metadata, so the contents are recorded without extracting anything.

## Licence

File-Atlas is free software, licensed under the GNU General Public License version 3 or later. See the `LICENSE` file for the full text.

## Credits

- Github Copilot and Claude Code for rapid development
