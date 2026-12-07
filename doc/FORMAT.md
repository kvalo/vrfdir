# The format of manifest.json

<!--
SPDX-FileCopyrightText: 2026 Kalle Valo
SPDX-License-Identifier: GPL-3.0-or-later
-->

vrfdir stores the repository in `.vrfdir/manifest.json`. This file
describes the format version 4, which vrfdir writes, and the older
versions, which it still reads, so that the file can be read and
checked without vrfdir. `MANIFEST_VERSION` in `vrfdir` is the version
it writes. A format change needs a new version. It also describes
`.vrfdir/state.json` and the output of `--json`.

## Version 4

The file is a JSON object (RFC 8259) in UTF-8:

    manifest.json                   a JSON object
    |-- version    4                int, the format version
    |-- checksum   "sha256:<hex>"   of the content, see Checksum
    |-- created                     null when not known
    |   |-- time      "2026-01-01T00:00:00Z"
    |   |-- writer    "0.3.0"       vrfdir which ran init
    |   `-- version   4             the format which init wrote
    |-- modified                    the last save which changed it
    |   |-- time      "2026-01-02T12:30:00Z"
    |   `-- writer    "0.3.0"       vrfdir which saved it
    `-- files                       name -> entry
        `-- "<name>"
            |-- checksum  "sha256:<hex>" or "md5:<hex>"
            |-- size      1             bytes
            |-- mtime     1767225600000000000   optional
            `-- added     "2026-01-01T00:00:00Z"  optional

- `version` is the int 4.
- `checksum` is `sha256:` and 64 lowercase hexadecimal digits, the
  checksum of the content described below.
- `created` is the time when `vrfdir init` created the repository,
  the version of that vrfdir and the format version it wrote. It is
  null when it is not known: a repository converted from an older
  version.
- `modified` is the time of the last save which changed the content
  and the version of the vrfdir which made it. It is null only in a
  backup of a file of version 0.
- A time is UTC in the form `YYYY-MM-DDThh:mm:ssZ`. A writer is one or
  more printable ASCII characters without a space. The `version` of
  `created` is an int from 4 up to the version of the file.
- `files` has an entry for every added file. The key is the name of
  the file relative to the top directory of the repository, with `/`
  between the directories on every system. A name is a sequence of
  bytes: it is decoded as UTF-8, and a byte which is not valid UTF-8
  is the code point U+DC80 + the byte (U+DCC4 for the byte 0xC4,
  Python's `surrogateescape`). Such a code point is written as an
  escape, `\udcc4`, as it cannot be written as UTF-8. A name is never
  empty and has no NUL.
- `checksum` of an entry is the algorithm, a colon and the lowercase
  hexadecimal digits: `sha256:` and 64 digits, or `md5:` and 32
  digits for the files which an older vrfdir added. `size` is the
  size of the file in bytes, an int which is not negative.
- `mtime` is the modification time of the file when it was hashed, in
  nanoseconds since the epoch (an int, it can be negative). `added`
  is the time when add or refresh stored the entry. An entry from an
  older version has neither, until `vrfdir upgrade` stores the
  modification time which the file has then, without reading it.
- There are no other keys. A file with another key, or without one of
  the keys which are not optional, is damaged.

vrfdir writes the object with the files one per line, sorted by the
bytes of the name, so that a change of one file is a change of one
line. The order and the white space do not matter when the file is
read, the checksum is calculated from the values.

## Checksum

The checksum is SHA-256 of a sequence of bytes, written as `sha256:`
and the hexadecimal digits. The sequence starts with the ASCII text
`vrfdir manifest 4` and a newline. Then every value follows as a
field which ends with a NUL byte, in this order:

    created.time created.writer created.version
    modified.time modified.writer
    for each file, sorted by the bytes of its name:
        name checksum size mtime added

- A name is its bytes, see above: UTF-8, and the code point U+DC80 +
  byte is that byte.
- An int is in decimal ASCII digits, a negative one with `-` in
  front, without leading zeros.
- A time, a writer and a checksum are their ASCII characters.
- A value which is null or missing is an empty field, only the NUL:
  `created` null is three empty fields, a missing `mtime` one. A value
  which is there is never empty, so this cannot be mixed up.
- The foreign entries, the ones whose name cannot be a file on the
  system which reads the file, are included like the others.

## Example

A repository with two files, `a` which was added by vrfdir 0.3.0 and
`café` which has the MD5 checksum and no times of a file of an older
version. manifest.json is:

    {"version": 4, "checksum": "sha256:1748a17b51fc1abc14e40e941405a138b37b5cc1a681d2afde70984426b00abc", "created": {"time": "2026-01-01T00:00:00Z", "writer": "0.3.0", "version": 4}, "modified": {"time": "2026-01-02T12:30:00Z", "writer": "0.3.0"}, "files": {
    "a": {"checksum": "sha256:ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb", "size": 1, "mtime": 1767225600000000000, "added": "2026-01-01T00:00:00Z"},
    "café": {"checksum": "md5:0cc175b9c0f1b6a831c399e269772661", "size": 1}
    }}

Its checksum is the SHA-256 of these bytes, one C string literal per
line:

    "vrfdir manifest 4\n"
    "2026-01-01T00:00:00Z\0"
    "0.3.0\0"
    "4\0"
    "2026-01-02T12:30:00Z\0"
    "0.3.0\0"
    "a\0"
    "sha256:ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb\0"
    "1\0"
    "1767225600000000000\0"
    "2026-01-01T00:00:00Z\0"
    "caf\xc3\xa9\0"
    "md5:0cc175b9c0f1b6a831c399e269772661\0"
    "1\0"
    "\0"
    "\0"

`tests/unit/test_manifest_json.py` checks that this example is what
vrfdir writes and calculates.

## state.json

`.vrfdir/state.json` is what `vrfdir check` remembers between its runs:
the time of the last check of each file, so that `--time-limit` can
check the files checked longest ago first, the files whose checksum
was wrong, which `vrfdir status` shows, and when the last full and
the last partial check ended and how long they took. It is not
precious and is not covered by the checksum of `manifest.json`: a
program which reads it ignores a file which is missing or which it
cannot use, and then every file counts as last checked when it was
added (`added`) and none as corrupt. It is a JSON object (RFC 8259)
in UTF-8, written like `manifest.json` with the object on the first
line and one file per line, sorted by the bytes of the name:

    state.json                      a JSON object
    |-- version    1                int, the format version
    |-- checks                      optional
    |   |-- full                    optional, the last check
    |   |   |                       without --time-limit
    |   |   |-- time      "2026-01-01T00:00:00Z"
    |   |   `-- duration  63        int, seconds
    |   `-- partial                 optional, the last check with
    |                               --time-limit, same keys
    `-- files                       name -> object
        `-- "<name>"                a name as in manifest.json
            |-- checked  "2026-01-01T00:00:00Z"   optional
            `-- corrupt  "2026-01-01T00:00:00Z"   optional

- `version` is 1. A file of another version is not used.
- `checked` is the time when the checksum of the file was last
  calculated, in the form of `added` of `manifest.json`: UTC, ISO
  8601, `YYYY-MM-DDThh:mm:ssZ`, so two of them compare as text. A
  file has no `checked` when it has not been checked.
- `corrupt` is the time when a check (or `vrfdir upgrade`) first found
  that the checksum of the file does not match the one in
  `manifest.json`, in the form of `checked`. The file has it until a
  check finds the checksum right again, or `vrfdir refresh` reads the
  file again or removes it, or `vrfdir upgrade` replaces its MD5
  checksum. `refresh --times-only` keeps it. A file which is not
  corrupt has no `corrupt`. A program which changes the entry of a
  file in `manifest.json` removes its `corrupt`, otherwise the file is
  shown as corrupt until the next check. `status` shows a file as
  corrupt only while its size and its modification time are the ones
  in `manifest.json`, otherwise as changed, and keeps the `corrupt`.
- `checks` has the last check which ran to its end, of each kind:
  `full` when it checked every file (no `--time-limit`) and `partial`
  when it had a time limit, also when that was long enough for every
  file. `time` is when it ended, in the form of `checked`, and
  `duration` is how many whole seconds it took, 0 or more. A record
  which is not valid is ignored, and one of the other kind is kept. A
  check which was interrupted is not recorded. The result of the check
  is not stored.
- A file which is not in `manifest.json` has no meaning. check drops
  it when it writes the file.
- A key which the reader does not know, at the top or in the object
  of a file, is not an error. A program which writes the file keeps
  it, so that attributes can be added to the file objects without a
  new version.

check writes the file under the lock `.vrfdir/lock`, after it read
the file again and took the newer `checked` of each file and the
newer record of each kind in `checks`. It changes the `corrupt` of a
file only when its own `checked` of the file is not older than the
one in the file. refresh and upgrade remove and add `corrupt` under
the lock which they hold for the whole command.

## The output of --json

`vrfdir --json COMMAND` (or `-j`, before the command) writes the
output for a program which runs vrfdir, for example `vrfdir-gui`.
It is not stored anywhere, but it is a format for other programs
like the files above and changes only in a compatible way: new event
types, new keys and new `kind`s of a summary can appear, and a reader
ignores the ones it does not know.

stdout is JSON Lines: every line is one JSON object (RFC 8259) and
ends with a newline (`\n`, also on Windows), and nothing else is
written there. The line is ASCII: every character outside of it is
written as `\uXXXX` (two for one outside of the Basic Multilingual
Plane). The object has no whitespace outside of its strings and its
first key is `event`, which tells what the line is. The keys of every
event are below, a key which is `null` is still there.

A name is a file name relative to the top directory of the
repository, with `/` between the directories, as in `manifest.json`:
its bytes decoded as UTF-8, and a byte which is not part of valid
UTF-8 as the code point U+DC80 + the byte (U+DC80..U+DCFF), written
as `\udcXX`. Such a code point is a lone surrogate, which a strict
JSON parser may refuse; a program which handles such names has to
read the escapes itself or with a parser which keeps them. A newline
in a name is `\n` of JSON, there is no escaping with a backslash in
front of the line as in the text output.

The events, in the order a command writes them:

    file      code  "M"            one letter, see below
              change "size"        only with M, see below
              name  "dir/a"        a name
    summary   kind  "corrupt"      which line it is, see below
              counts {"corrupt": 2}   its numbers, ints
              text  "2 file(s) corrupt"   the line of the text output
    entry     name, checksum "sha256:<hex>" or "md5:<hex>",
              size (int, bytes), mtime "2026-01-01T00:00:00Z" or null,
              checked "2026-01-01T00:00:00Z" or null
    export    name, checksum "<hex>"   the SHA-256, without sha256:
    info      see below
    progress  see below
    message   level "error" or "warning"
              text  "cannot read a: Input/output error"
    version   version "0.3.0", env {...} as in info
    end       exit  0              the exit code, always the last line

`file` is a file which `status`, `check`, `add`, `refresh`, `upgrade`
or `scan` prints with a letter: `M` modified, `D` deleted, `T` type
change (not a regular file anymore), `?` unknown (not added), `C`
corrupt (the checksum does not match, in `status` the `corrupt` of
`state.json`), `E` a name which is not valid in the encoding of the
file names (scan, a directory ends with `/`). The `--help` of the
command tells when it prints them. Only `M` has `change`, which tells
what was modified: `"size"` a new size, or `"time"` a new
modification time with the same size.

`summary` is one of the lines which tell a result in numbers. `text`
is the English line which the command prints without `--json`, for a
program which only shows it. The kinds and their counts:

    not_added            changed       add, nothing was added
    refresh              removed, updated, failed
    refresh_dry_run      removed, updated
    times                touched       refresh --times-only
    times_dry_run        touched
    times_others         others        the rest with --times-only
    not_checked          (none)        check, a directory unreadable
    changed_not_checked  changed       check
    corrupt              corrupt       check
    edited               edited        check, C with a new time
    resized              resized       check
    failed               failed        check
    time_limit           left          check --time-limit
    converted            version       upgrade
    stamped              stamped       upgrade
    upgraded             upgraded      upgrade
    upgrade_corrupt      corrupt       upgrade
    upgrade_failed       failed        upgrade
    upgrade_skipped      skipped       upgrade
    scanned              files         scan

`checked` of an `entry` is the one of `state.json`, the time when the
checksum of the file was last calculated, also when it did not match.
It is null when the file has not been checked, also when
`state.json` is missing or cannot be used.

`info` has the values of `info --machine-readable` as numbers and
objects. `--machine-readable` changes nothing with `--json`:

    format         4                     int
    manifest       "sha256:<hex>" or null
    files, size, sha256, md5, foreign, duplicates, duplicates_size
                   int, duplicates_size in bytes
    created        {"time", "writer", "version"} or null
    modified       {"time", "writer"} or null
    full_check     {"time", "duration"} or null
    partial_check  {"time", "duration"} or null
    oldest_check   the time (as in manifest.json) when the file
                   which was checked longest ago was checked, or
                   null when not known
    env            null, or with --full an object of strings with the
                   keys of the env. lines of --machine-readable

`progress` is written by `add`, `refresh`, `check` and `upgrade`
while they read the files, at the start, at most once a second and
when they are done, not with `--quiet` and not when there are no
bytes to read (except with `--time-limit`):

    title       "Checking"     what the command does
    files       1              files done so far
    files_total 4              files to read (all of them, also
                               with --time-limit)
    size        5              bytes done so far
    size_total  20             bytes to read
    unread      0              bytes of the files which could not be
                               read, part of size
    elapsed     1.25           seconds since the first event, number
    left        3.75           seconds left, number: the time to read
                               the rest at the speed so far, with a
                               limit the time until it. null before
                               some data is read and in the last one
    limit       null           --time-limit in seconds or null
    speed       5              bytes per second so far, of the bytes
                               which could be read, int. null before
                               some data is read
    file        "a/b.txt"      the file which is read next, a name as
                               in manifest.json, null in the last one
    percent     25             int 0..100, with a limit the larger of
                               the part of the time and of the data
    done        false          true in the last one

`message` is an error or a warning, the text without the `Error:` or
`Warning:` of the text output, a name in it as in the text output.
`--debug` messages and the stacktrace of a bug in vrfdir are text on
stderr. When stdout cannot be written, the errors go to stderr as
text.

`end` is the last line, also after an error of the command line, and
before vrfdir ends itself with SIGINT after Ctrl-C (`exit` 130). A
program which gets no `end` saw vrfdir crash or be killed.

With `--json` vrfdir reads stdin, and the line `cancel` stops it like
Ctrl-C: what was done so far is saved as after Ctrl-C, and the exit
code is 130. That works on every system, also on Windows, where a
program without a console cannot send Ctrl-C to vrfdir alone. Other
lines and the end of stdin are ignored, a program which does not
cancel can leave stdin as it is or close it. vrfdir ignores the
cancel, like Ctrl-C, when it was started with SIGINT ignored.

`--json` after the command is an error of the command line, which is
text then. `--help` is always text.

## Older versions

vrfdir reads them and the next save converts the file to version 4.
`created` of a converted file is null, as the time is not known, and
its entries have no `mtime` and no `added`. `vrfdir upgrade` stores
the `mtime` of every file which exists with the same size. A key of
an entry which is not `checksum` (or `md5sum`) or `size` is dropped.

- Version 3: `[{"version": 3, "checksum": ..., "files": {...}}]`, the
  object in a list. An entry is `{"checksum": ..., "size": ...}`. The
  checksum is SHA-256 of `vrfdir manifest 3` and a newline, then for
  each file, sorted by the bytes of its name, the name, the checksum
  and the size as fields which end with a NUL, as above.
- Version 2: the same without the `checksum` of the content.
- Version 1: the same, but an entry has `md5sum` with the 32
  hexadecimal digits of the MD5 checksum, which may have a backslash
  in front (md5sum prints it for a name with a backslash or a
  newline), instead of `checksum`.
- Version 0: the same as version 1 in `.vrfdir/hashes.json`, which
  is read when there is no `manifest.json` and removed by the save
  which writes `manifest.json`.

vrfdir 0.2.0 and older read only the list, so they report a file of
version 4 as damaged. It is not: use a newer vrfdir, and do not
restore `manifest.json.bak`, which has the content before the last
save.
