# Changelog

<!--
SPDX-FileCopyrightText: 2026 Kalle Valo
SPDX-License-Identifier: GPL-3.0-or-later
-->

All notable changes to vrfdir are documented in this file.

The format is based on [Keep a Changelog][keepachangelog], and this
project adheres to [Semantic Versioning][semver].

## [Unreleased]

## [0.4.0] - 2026-12-08

### Added

- The progress meter shows the file which is read, shortened to fit
  the width of the terminal. The `progress` event of `--json` has the
  new keys `file` and `speed`.
- `vrfdir-gui` shows the file which is read in the progress dialog,
  shortened in the middle to fit it, and the speed in the progress
  bar.
- `vrfdir check` records when the last full check (without
  `--time-limit`) and the last partial one (with it) ended and how
  long they took, in `.vrfdir/state.json`. `vrfdir info` shows them
  as `Last full` and `Last partial`, and `info --machine-readable`
  as `full_check`, `full_check.duration`, `partial_check` and
  `partial_check.duration`.
- `vrfdir info` shows `Oldest check`, when the file which was checked
  longest ago was checked (the add counts), so that it tells how far
  partial checks with `--time-limit` have got. `info
  --machine-readable` has it as `oldest_check`.
- `vrfdir info` shows `Duplicates`, how many added files have the
  same checksum as another one (the copies beyond the first, empty
  files left out) and the space which they take. `info
  --machine-readable` and the `info` event of `--json` have them as
  `duplicates` and `duplicates_size`.
- `vrfdir-gui` shows the number of duplicate files and their size in
  the information of the repository.
- `-j`/`--json` writes the output of every command as JSON Lines for
  another program: the files (`list` also with the time of the last
  check of each file), the summary lines with their numbers, the
  errors and the warnings, the progress and the exit code. The line
  `cancel` on stdin stops it like Ctrl-C. FORMAT.md describes it.
- `-T`/`--files-from LIST` of `add` and `refresh` reads the paths
  from the file LIST, each ending with a NUL byte as `find -print0`
  writes them, also together with the FILE arguments.
- `vrfdir-gui`, a graphical user interface with PySide6 (Qt 6), which
  runs vrfdir with `--json`. It shows all the files of the repository
  with their differences in one table. File > Open Recent lists the
  last four repositories, kept in `vrfdir-gui.ini` in the settings
  directory of the user.
- `doc/MANUAL.md`, a user manual of vrfdir and vrfdir-gui. README.md
  has only a short example now.
- `vrfdir check` and `vrfdir upgrade` remember the files whose
  checksum does not match, in `corrupt` of `.vrfdir/state.json`, and
  `vrfdir status` shows them with `C` and exits with 2 until a check
  finds the checksum right again or `refresh` reads the file again or
  removes it. A corrupt file whose size or time has changed since then
  is shown as changed instead. `vrfdir-gui` takes them from `status`,
  so the marks of the corrupt files are kept when it is closed, and
  lists them in the new tab Corrupt (View > Corrupt, Ctrl+4).
- Archives of the release to download and extract:
  `vrfdir-X.Y.Z.tar.gz` for Linux, the BSDs and macOS, and
  `vrfdir-X.Y.Z-windows.zip` for Windows, where `vrfdir.py` runs with
  `py` and a double-click on `vrfdir-gui.pyw` opens the window. They
  have the README, the manual and the changelog also as HTML.
- A Python package: `pipx install .` or `pip install .` installs the
  `vrfdir` and `vrfdir-gui` commands, `vrfdir.exe` and
  `vrfdir-gui.exe` on Windows. `.[gui]` also installs PySide6.

### Changed

- On Windows vrfdir calculates SHA-256 with the cryptography of
  Windows (CNG), which uses the SHA instructions of the processor.
  On an ARM computer `add` and `check` read about six times faster
  than with the OpenSSL of Python, which does not use them there. The
  environment of `vrfdir --version` and `vrfdir info --full` has the
  new line `SHA-256`, what calculates it, `env.sha256` with
  `--machine-readable`.
- The letters of the files are the ones of git: `M` modified (a new
  size or a new modification time, before `S` and `T`), `D` deleted,
  `T` type change (not a regular file anymore, before `C`), `?`
  unknown and `C` corrupt (the checksum does not match, before `M`).
  The `file` event of `--json` has the new key `change`, `size` or
  `time`, with `M`. The summary of the corrupt files of `check` and
  `upgrade` says `corrupt` instead of `modified`, also its kind and
  its count in `--json` (`corrupt` and `upgrade_corrupt`).

### Fixed

- On Windows an error message with a file name was written in the
  code page of the system (like cp1252) when stderr was not the
  console, and a character which the code page does not have as
  `\uNNNN`. stderr is now UTF-8 like stdout.
- A wrong command line whose argument has bytes which are not valid
  in the encoding of the file names shows them as `\xNN`, like a file
  name in the other messages, and not as `\udcNN`. The error of
  `--time-limit` shows the argument as it is and not escaped, also
  when it has characters which are not ASCII.

## [0.3.0] - 2026-12-03

### Added

- `vrfdir --version` and `vrfdir info --full` also print the compiler
  of Python (`Python build`) and the operating system (`OS`: the
  distribution on Linux and FreeBSD, like
  `Debian GNU/Linux 13 (trixie)`, the version of macOS or of Windows,
  the kernel of OpenBSD and NetBSD). `info --full` also prints the type
  of the filesystem of the repository (`Filesystem`, only known on
  Linux), as `env.python_build`, `env.os` and `env.filesystem` with
  `--machine-readable`
- `vrfdir list` also prints the modification time of each file (UTC,
  `2026-01-01T00:00:00Z`, or `-` when the manifest has none), between
  the size and the name
- `vrfdir check --time-limit TIME` (`-l`) stops the check after TIME
  (`90`, `90s`, `10m`, `2h`, `1h30m`), so that a repository which
  takes long to read can be checked in parts, for example every day
  from cron. The files are checked in the order of their last check,
  the oldest first, so every run goes on where the last one stopped.
  The last line tells how many files were not checked, and the exit
  code is the one of the files which were checked. check keeps the
  time of the last check of each file in `.vrfdir/state.json`
  (FORMAT.md), which is not precious: a missing or damaged file is a
  warning, and a failure to save it, also on a read-only filesystem,
  is only a warning too. check takes the lock for the moment it saves
  the file. As it is not known how many files fit in the limit, the
  progress meter then shows no totals, only what is done, the speed
  and the time left of the limit. Its percent is the larger of the
  part of the time and the part of all the data which is used.
- `vrfdir init`, `add` and `upgrade` lock the repository with
  `.vrfdir/lock`. While one of them runs, another one fails with an
  error and nothing is lost: before, two `add` commands at the same
  time could drop the files the other one added. The commands which
  only read the repository do not wait for the lock, except `check`
  for the moment it saves its times, see below. A filesystem
  which cannot lock gives a warning and the command works without
  the lock.
- `status`, `check`, `list`, `export`, `scan` and `info` work on a
  read-only filesystem. `add`, `refresh` and `upgrade` fail there
  with the error `cannot change the repository: the filesystem of
  .vrfdir is read-only`.
- `vrfdir refresh FILE...` updates the repository for the added files
  which were deleted or changed on purpose: a deleted file, or a name
  which is not a regular file anymore, is removed, and a file whose
  size has changed gets a new checksum. A file with the same size is
  never read, so a change which `check` reports as corruption is
  never accepted, and new files are not added. Every change is
  printed, and the last line tells how many files were removed and
  updated. `--dry-run` (`-n`) prints what would be changed.
  `refresh` locks the repository like `add`.
- manifest.json stores when the repository was created and when it
  was last changed, with the version of vrfdir which did it, and for
  every file its modification time and when it was added. `vrfdir
  info` shows the times of the repository. FORMAT.md describes the
  format.
- `vrfdir status` shows a file with the same size and a new
  modification time as `T`, the file was most likely edited. Two
  times at most 2 seconds apart are the same (FAT has steps of 2
  seconds). `add` refuses to add while a file is `T`, like for the
  other changes, but `check` still checks: a copy without the times
  changes every one. `check` still reports a wrong checksum as
  corruption (`M`, exit code 2) and tells how many of those files
  have a new time and were most likely edited. `refresh` reads a `T`
  file again and accepts its new content, so an edit which keeps the
  size can be accepted now. A file with the same time is still never
  read, and corruption, which does not change the time, is never
  accepted.
- `vrfdir refresh --times-only` (`-t`) stores only the new
  modification time of the files with `T`, without reading them, for
  example after a copy without the times. The checksums stay, so a
  file which the copy damaged is still reported by `check`.

### Changed

- `--quiet` of `add`, `refresh`, `check` and `upgrade` now prints only
  errors, warnings and the files which differ, not only no progress
  meter: the lines which tell what was done (the summary of `refresh`,
  what `upgrade` converted) and the end of the time limit of `check`
  are left out. The exit code is the same.
- The format of `.vrfdir/manifest.json` is version 4. It is a JSON
  object, not a list with the object in it, the names are written in
  UTF-8 and not as `\u` escapes, and every file is on a line of its
  own, sorted by the name, so that diff and grep work on it. The
  checksum of the content covers the new fields, and a key which
  vrfdir does not know is an error. The older versions are still read
  and converted by the next save, `vrfdir upgrade` converts them. A
  converted repository has no time of creation, and its files have
  no modification time until `vrfdir upgrade` stores the one they
  have then, without reading them.
  vrfdir 0.2.0 and older report a repository of version 4 as damaged:
  it is not, use a newer vrfdir and do not restore
  `manifest.json.bak`, which has the content before the last save.

- The commands can be run in any directory below the top directory of
  the repository, they look for `.vrfdir` in the parent directories
  like git does. The paths on the command line are relative to the
  current directory, and the names printed are relative to the top
  directory, the same as in the top directory. `vrfdir init` refuses
  to create a repository inside another one. `vrfdir scan` still
  works in the current directory.
- `vrfdir --version` (`-V`) also prints the version of Python and the
  system, the same as `vrfdir info --full`, and `--full-version`
  (`-F`) is removed.
- `vrfdir --version` (`-V`) prints the copyright and the license after
  the version.
- vrfdir manages only regular files and never follows a symbolic
  link. Inside a directory a link to a file is now ignored like the
  other special files, before it was followed and added. `vrfdir add`
  refuses a link, also a junction of Windows, and a path below a link
  to a directory, before a link was silently ignored. A link added
  by an older version is shown by `status` as `C`, and
  `vrfdir refresh .` removes it. An added file which is replaced
  with a dangling link is `C` too, not `D`.
- When added files are deleted or changed, `vrfdir check` prints them
  with the letters of `status` (`S`, `D` and `C`) before it tells
  that the checksums were not checked. Before, it printed only how
  many there were, and `status` had to be run to see them.
- `vrfdir scan` reports also a directory with an invalid name, with
  `/` at the end, also when it has no files. A file is reported only
  when its own name is invalid, not every file in such a directory.
- `vrfdir add` first compares the added files like `status`, only the
  names and the sizes. While an added file is deleted, is not a
  regular file anymore or has a new size, it prints them, adds
  nothing and exits with 1: run `vrfdir refresh` first. Before, it
  added the new files and the changes were noticed only by `status`
  or `check`.

### Fixed

- A command which reads the repository while another vrfdir saves it
  no longer warns about a stale `.vrfdir/manifest.json.tmp`, the file
  of that save.
- A `.vrfdir` in a subdirectory, the repository of that directory, is
  ignored like the one of the repository itself. Before, `add` added
  its `manifest.json` and the outer repository reported it as changed
  whenever the inner one was used. The other files of the
  subdirectory are still normal files of both repositories. An old
  entry of such a file is shown by `status` as `C`, and
  `vrfdir refresh .` removes it.
- The backup `.vrfdir/manifest.json.bak` is replaced only after
  `manifest.json` is saved. Before, a `manifest.json` which could not
  be replaced, for example on Windows while another program had it
  open, left a backup which was already a copy of it, and the version
  before was lost. When only the backup cannot be saved, the error
  names the backup and tells that the repository is saved.
- After Ctrl-C vrfdir ends itself with SIGINT, after it has saved what
  it had done. Before, it exited with 130, which looks the same in
  `$?`, but bash then continued its script, for example a loop which
  runs vrfdir in several directories went on with the next one. On
  Windows vrfdir still exits with 130.

## [0.2.0] - 2026-11-24

### Added

- manifest.json has a checksum of its own content (format version
  3), verified every time it is read. A damaged manifest.json is an
  error about manifest.json, not a corrupted file. `vrfdir info`
  shows the checksum. A repository of an older format is converted
  by the next command which saves it, for example `vrfdir upgrade`.
- Every save keeps the previous manifest.json as
  `.vrfdir/manifest.json.bak`. An old `hashes.json` is kept there in
  the format of manifest.json.
- A saved manifest.json and its backup are read back, and the
  checksum of manifest.json verified, before they replace the old
  files. A file which does not read back as it was written is an
  error and the old file stays.
- The `.vrfdir` directory is flushed to the disk after a save, so
  that the new manifest.json is still there after a power cut. Not
  on Windows, which cannot do it.

- `-V` is the short form of `--version`.
- `vrfdir info --full` (`-f`) also prints the version of vrfdir,
  Python and the system, for bug reports. `vrfdir --full-version`
  prints the same without a repository.

### Changed

- `vrfdir list` and `vrfdir export` print the files sorted by the
  bytes of the name, not in the order they were added.

### Fixed

- On Windows the messages and the help ended the lines with CRLF,
  now with a plain newline like the rest of the output.

## [0.1.0] - 2026-11-22

### Added

- First release.

[keepachangelog]: https://keepachangelog.com/en/1.1.0/
[semver]: https://semver.org/spec/v2.0.0.html
[Unreleased]: https://github.com/kvalo/vrfdir/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/kvalo/vrfdir/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/kvalo/vrfdir/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/kvalo/vrfdir/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/kvalo/vrfdir/releases/tag/v0.1.0
