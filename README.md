# File-Atlas
## By Barrie Millar
### A file/directory cataloguing tool

## Introduction

File-Atlas is a program to catalogue a source directory recursively and store information on all files and directories within. It has the added ability to store the content of compress files and keep the hash values of every file. The created catalogues can then be viewed without access to the original source data. This is useful to access metadata on files and directories on storage devices that may not be locally available for access.

## Running The Application

File-Atlas requires Python 3.10 or later. Install the dependencies first:

```
pip install -r requirements.txt
```

`py7zr` and `rarfile` are optional — they add support for cataloguing the contents of `.7z` and `.rar` archives. If they aren't installed, those archive types are skipped with a warning. `flask` is required only for the web viewer.

There are three separate applications which are run directly from the project root:

`python catalogue.py output.db /path/to/scan` — builds a new SQLite catalogue of a directory. Add `--update` to incrementally refresh an existing catalogue instead of rebuilding it from scratch.

`python viewer_tk.py [catalogue.db ...]` — opens the Tkinter desktop viewer. One or more catalogue files can be passed on the command line, or opened later via File -> Open/Add.

`python viewer_web.py catalogue.db [db2.db ...] [--port 9000] [--no-browser]` — starts a local web server and opens the web viewer in your browser unless --no-browser is specified.

## Technical

### Program engineering

This program is built using Python 3 and is cross-platform with Windows and Linux at a minimum. SQLite3 is used as the catalogue storage format with Flask as the platform for the web application.

## Credits

- Github Copilot and Claude Code for rapid development
