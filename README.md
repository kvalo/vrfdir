# vrfdir

<!--
SPDX-FileCopyrightText: 2026 Kalle Valo
SPDX-License-Identifier: GPL-3.0-or-later
-->

vrfdir is a directory checksum verifier. It stores the SHA-256
checksum and the size of every file you add to it, and later tells you
if any of those files were changed, deleted or silently corrupted. It
is meant for data which should not change: photo archives, backups and
the like.

vrfdir only detects the damage, it does not repair anything. You need
a backup to restore a corrupted file from.

## Requirements

- Python 3.11 or later
- Linux, one of the BSDs, macOS or Windows

vrfdir is developed on Linux, and its tests are run on Ubuntu,
Debian, FreeBSD, OpenBSD, NetBSD, macOS and Windows (x86 and ARM).

That is all for the command line tool `vrfdir`, which is one file
using only the Python standard library. The graphical user interface
`vrfdir-gui` also needs PySide6 (Qt 6), see the installation below.

## Installation

Download the archive of the latest release from the
[Releases page](https://github.com/kvalo/vrfdir/releases):

- `vrfdir-X.Y.Z.tar.gz` for Linux, the BSDs and macOS
- `vrfdir-X.Y.Z-windows.zip` for Windows

Both have `vrfdir`, `vrfdir-gui`, this README, the
[manual](doc/MANUAL.md), the changelog and the license. The README,
the manual and the changelog are there also as HTML, `README.html`
opens in a web browser. Keep `vrfdir` and `vrfdir-gui` in the same
directory: the window runs the `vrfdir` next to it.

### Linux, the BSDs and macOS

Python 3.11 or later comes with most systems, `python3 --version`
tells its version. Extract the archive and copy the two scripts to a
directory in your `PATH`, for example `~/.local/bin`:

    $ tar xzf vrfdir-X.Y.Z.tar.gz
    $ cp vrfdir-X.Y.Z/vrfdir vrfdir-X.Y.Z/vrfdir-gui ~/.local/bin/
    $ vrfdir --version

For the GUI install PySide6: `python3-pyside6.qtwidgets` on Debian
and Ubuntu, elsewhere `python3 -m pip install --user PySide6`. Then
start it:

    $ vrfdir-gui

To update, copy the scripts of a new release over the old ones. To
remove vrfdir, delete them.

### Windows

1. Install Python with the Python install manager, from the
   Microsoft Store or from
   [python.org](https://www.python.org/downloads/windows/), both are
   the same. It gives the `py` command which is used below and takes
   the Python of the computer, x64 or ARM64. If `py --version` tells
   that no Python is installed yet, `py install default` installs the
   latest. The older Python apps of the Microsoft Store, one for each
   version like "Python 3.13", have no `py` command, use the install
   manager instead.
2. Extract the zip ("Extract All" in Explorer), for example to
   `C:\vrfdir`. It has `vrfdir.py` and `vrfdir-gui.pyw`.
3. Run vrfdir in the Command Prompt with `py`:

       C:\data\photos> py C:\vrfdir\vrfdir.py status

   The examples and the manual write this command as `vrfdir`.
4. For the GUI, install PySide6 once in the Command Prompt:

       C:\> py -m pip install --user PySide6

   Then open the window with a double-click on `vrfdir-gui.pyw`, or
   make a shortcut to it on the desktop or in the Start menu.

To update, extract the zip of a new release over the old files. To
remove vrfdir, delete the directory.

The other differences on Windows are in the
[manual](doc/MANUAL.md#windows).

### The development version

Clone this repository and run the scripts in `src/`, for example
`src/vrfdir status`, or `py src\vrfdir status` on Windows.

### As a Python package

If you prefer the tools of Python, the wheel of a release
(`vrfdir-X.Y.Z-py3-none-any.whl` on the Releases page) installs
with [pipx](https://pipx.pypa.io/), which puts the commands `vrfdir`
and `vrfdir-gui` in your `PATH`, `vrfdir.exe` and `vrfdir-gui.exe`
on Windows. Give it the URL of the wheel, or `.` in a clone:

    $ pipx install URL
    $ pipx install "vrfdir[gui] @ URL"

The second one also installs PySide6. With the
`python3-pyside6.qtwidgets` of Debian and Ubuntu, use
`pipx install --system-site-packages URL` instead.

## Usage

vrfdir works in the top directory of the data, where `vrfdir init`
creates the repository, `.vrfdir`. Create it and add all the files:

    $ cd /data/photos
    $ vrfdir init
    $ vrfdir add .

Later, check that the files have not changed. `status` is the quick
check which compares only the names, the sizes and the modification
times, `check` reads every file and compares the checksum:

    $ vrfdir status
    $ vrfdir check
    C photos/a.jpg
    1 file(s) corrupt

When you delete or edit files on purpose, `refresh` updates the
repository, and `add .` again adds the new files:

    $ vrfdir refresh .
    $ vrfdir add .

The [user manual](doc/MANUAL.md) describes how to use vrfdir and
vrfdir-gui in detail, and `vrfdir --help` and `vrfdir COMMAND --help`
describe every command, its output and its exit codes.

### Reporting a bug

Please report bugs on the [Issues page][issues] of the project in
GitHub and attach the output of `vrfdir info --full`. Its last lines
have the version of vrfdir, Python and the system (the Linux
distribution, the filesystem), and nothing about you or your
files. If the repository is broken and `info` cannot read
it, `vrfdir --version` prints the same without a repository.

[issues]: https://github.com/kvalo/vrfdir/issues

## Development

### Requirements

Everything in [Requirements](#requirements) above, and in addition:

| Tool                  | Needed for                                 |
|-----------------------|--------------------------------------------|
| `cmdspecs`            | `tools/specs`, a fork of cmdtest, has to be on `PATH` |
| `bash`                | some of the tests, dash cannot create the file names they use |
| `md5sum`, `sha256sum` and the other coreutils | the tests, they compare vrfdir's checksums with those commands |
| Git for Windows       | the tests on Windows, run `tools/specs` and `tools/unit-tests` in its Git Bash, which has `sh` and the coreutils |
| `py` and PowerShell   | the tests on Windows, `py` comes with the Python install manager and the older installer of python.org, not with the older Python apps of the Microsoft Store |
| a UTF-8 locale        | running the tests                          |
| `flake8`              | `tools/lint`                                   |
| `shellcheck`          | `tools/lint`                                   |
| `mdl` (markdownlint)  | `tools/lint`                                   |
| `yamllint`            | `tools/lint`, optional, checks the GitHub workflow |
| `reuse`               | `tools/lint`, optional, checks the license headers |
| `python3-pytest`      | `tools/unit-tests`, the unit tests                   |
| `python3-coverage`    | `tools/coverage`                               |
| `python3-build`, `python3-hatchling` | `tests/package --no-isolation`, the test of the Python package |
| `pandoc`              | `tools/dist`, the HTML of the release archives, and its unit tests, which are skipped without it |
| `python3-pyside6.qtwidgets` | `vrfdir-gui` and its tests in `tools/unit-tests`, which are skipped without it |

`cmdspecs` is not part of this repository. `./tests/benchmark`
needs nothing extra, the test data is created with the
`tests/genbackupdata` script in this repository.

### Commands

    ./check                       # lint, unit tests and all tests
    tools/specs                   # run all tests
    tools/specs -t status         # run one test, status.script of every directory
    tools/specs -k                # keep the temporary data of a failed test
    tools/specs --portable        # only tests/specs, for every system
    tools/unit-tests              # run the unit tests
    tools/coverage                # run all tests, show the lines not run
    tools/coverage --data-file F  # same, and keep the data in F (adds to it)
    tools/lint                    # flake8, shellcheck, mdl, yamllint and reuse
    tests/benchmark               # simple_benchmark, see --help

The tests are black-box: each `tests/specs/<name>.script` is run and
its output and exit code are compared with the expected files next to
it. The tests in `tests/specs/` run on every system, the ones in
`tests/specs-unix/`, `tests/specs-bytenames/`, `tests/specs-linux/`,
`tests/specs-macos/`, `tests/specs-caseless/` and
`tests/specs-windows/` only on the systems `tools/specs` picks for them.
The unit tests in `tests/unit/` call the functions of `vrfdir` with
pytest. See `./tests/benchmark --help` for the options of the
benchmark.

Known problems and plans are in [TODO.md](doc/TODO.md).

## License

vrfdir is free software: you can redistribute it and/or modify it
under the terms of the GNU General Public License as published by the
Free Software Foundation, either version 3 of the License, or (at your
option) any later version. See
[LICENSES/GPL-3.0-or-later.txt](LICENSES/GPL-3.0-or-later.txt).

The project follows the [REUSE](https://reuse.software/)
specification: every file has [SPDX](https://spdx.dev/) copyright and
license tags in a header comment, or in `REUSE.toml` when it cannot
have one. `reuse lint` checks it.
