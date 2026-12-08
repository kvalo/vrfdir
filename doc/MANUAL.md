# vrfdir user manual

<!--
SPDX-FileCopyrightText: 2026 Kalle Valo
SPDX-License-Identifier: GPL-3.0-or-later
-->

This manual describes how to use vrfdir and its graphical user
interface vrfdir-gui. `vrfdir --help` and `vrfdir COMMAND --help` are
the reference of every command, this manual tells how the commands
are used together.

The manual assumes that both vrfdir and vrfdir-gui are installed as
the installation in [README.md](../README.md#installation) describes,
also PySide6 for vrfdir-gui, and writes them as the commands `vrfdir`
and `vrfdir-gui`. Where you start them in another way, use that in
their place, for example `py C:\vrfdir\vrfdir.py` for `vrfdir` and a
double-click on `vrfdir-gui.pyw` for `vrfdir-gui` on Windows.

## Contents

- [What vrfdir does](#what-vrfdir-does)
- [Concepts](#concepts)
- [Getting started](#getting-started)
- [Everyday tasks](#everyday-tasks)
- [Commands](#commands)
- [Exit codes](#exit-codes)
- [Graphical user interface](#graphical-user-interface)
- [Special situations](#special-situations)
- [Reporting a bug](#reporting-a-bug)

## What vrfdir does

vrfdir is a directory checksum verifier. It stores the SHA-256
checksum, the size and the modification time of every file you add
to it, and later tells you if any of those files were changed,
deleted or silently corrupted. It is meant for data which should not
change: photo archives, backups, music collections and the like.

vrfdir only detects the damage, it does not repair anything. You need
a backup to restore a corrupted file from. A good routine is to check
both the data and its backup with vrfdir, then you know which copy is
good.

SHA-256 is used to catch accidental corruption: a failing disk, a bad
cable, a bug in a filesystem or in a copy program. The checksums are
stored next to the files, so they do not protect against somebody who
modifies both on purpose.

## Concepts

### The repository

The repository is the top directory of the data. `vrfdir init`
creates the directory `.vrfdir` there, and vrfdir keeps everything it
knows in it:

| File                      | What it has                              |
|---------------------------|------------------------------------------|
| `.vrfdir/manifest.json`   | the checksum, the size, the modification time and the time of the add of every added file |
| `.vrfdir/manifest.json.bak` | the previous version of `manifest.json`, one save old |
| `.vrfdir/state.json`      | when `check` last checked each file, the files it found corrupt, and the times of the last checks |
| `.vrfdir/lock`            | the lock which only one changing command at a time can hold |

vrfdir never changes your data. It writes only in `.vrfdir`, no
command creates, changes, renames or removes any other file, also not
when it fails.

`manifest.json` has a checksum of its own content, which every
command verifies when it reads the repository. A damaged
`manifest.json` is reported as such, and not as corrupted files. Do
not edit it by hand, vrfdir refuses the changed file.
[FORMAT.md](FORMAT.md) describes its format, so that it can be read
without vrfdir too.

### Where to run the commands

Run `vrfdir init` in the top directory of the data. The other commands
can be run there or in any directory below it: like git, vrfdir looks
for `.vrfdir` in the current directory and then in its parent
directories.

The paths which you give on the command line are relative to the
current directory. The names which vrfdir prints are always relative
to the top directory and always use `/` as the separator, also on
Windows:

    $ cd /data/photos/2025
    $ vrfdir status
    ? 2025/new.jpg

### Which files are added

Only regular files are added. Symbolic links, also the ones to files,
and the other special files (named pipes, sockets, devices) are
ignored inside an added directory and never followed, and `vrfdir add`
refuses one which is given on the command line. A junction of Windows
is a link too.

The `.vrfdir` directories are never added. A subdirectory which has a
`.vrfdir` of its own is another repository: its `.vrfdir` is skipped
and its other files are added as normal files of the repository
above it.

### Modification times

vrfdir stores the modification time of every file and compares it in
`status`, `add`, `check` and `refresh`. A file whose size is the same
but whose time is new (`M`) was most likely edited or touched, while
corruption does not change the time. Two times which are at most 2
seconds apart are the same, as some filesystems (FAT) store them with
less precision. All the times which vrfdir stores and shows are in
UTC.

The time is only a hint. A copy without the times (`cp`, or `rsync`
without `-t`) gives every file a new one, see
[Copies without the times](#copies-without-the-times).

### File names

A file name can be any sequence of bytes, also bytes which are not
valid in the encoding of your locale, and vrfdir works with all of
them. The names are printed as they are, one per line, at the end of
the line.

A name with a newline or a carriage return would look like several
lines, so it is escaped like `sha256sum` does: the line starts with a
backslash, and the name has `\n`, `\r` and `\\` for the newline, the
carriage return and the backslash. The error messages show the
escaped name without the backslash in front.

## Getting started

Create the repository in the top directory of the data and add all
the files:

    $ cd /data/photos
    $ vrfdir init
    $ vrfdir add .
    Adding files: 100% (12483/12483 files, 86.4 GiB of 86.4 GiB, 152.3 MiB/s, 9m41s)

The progress meter is shown only when the output goes to a terminal,
so it is never in a log or in a pipe.

`vrfdir status` is the quick check of the metadata: it compares only
the names, the sizes and the modification times, which the filesystem
keeps, and takes seconds also for a large repository. **It does not
read the files, so it cannot find corruption**: a damaged file keeps
its name, its size and its time. `status` prints nothing when nothing
has changed:

    $ vrfdir status

The full check, `vrfdir check`, reads the content of every file and
compares its checksum with the stored one. Only it finds corrupted
files, and it takes as long as reading all the data:

    $ vrfdir check
    Checking: 100% (12483/12483 files, 86.4 GiB of 86.4 GiB, 168.9 MiB/s, 8m43s)

When a file is corrupted, `check` prints it with `C` and exits with 2:

    $ vrfdir check
    C 2025/a.jpg
    1 file(s) corrupt

vrfdir remembers it: `status` shows it with `C` too, and exits with
2, until a check finds the checksum right again. Restore such a file
from a backup. `vrfdir check` then tells that its checksum matches
again.

## Everyday tasks

### Adding new files

`vrfdir add .` again adds the files which have appeared since the last
time. The files which are already added are skipped and not read
again. A path limits the add to a file or to the files below a
directory:

    $ vrfdir add 2026/summer

`status` shows the files which are not added yet, unknown to the
repository, with `?`:

    $ vrfdir status
    ? 2025/new.jpg

To add more paths than fit on a command line, `--files-from` (`-T`)
reads them from a file. Every path in it ends with a NUL byte, as
`find -print0` writes them, so a path can have any character:

    $ find . -name '*.jpg' -print0 > ../list
    $ vrfdir add --files-from ../list

`add` first compares the added files with the directory like `status`
does. If an added file is deleted or changed, it prints them and adds
nothing, so that a change is never missed:

    $ vrfdir add .
    M 2025/b.jpg
    D notes.txt
    2 file(s) deleted or changed, nothing added. Run 'vrfdir refresh' to update the repository

See [Deleted and edited files](#deleted-and-edited-files) for what to
do then.

If `add` is interrupted with Ctrl-C, the checksums calculated so far
are saved, and the next `vrfdir add .` goes on from there.

### Quick and full checks

`vrfdir status` is the quick check of the metadata. It never reads
the content of the files, so it cannot find a file which is corrupted
but has the same name, size and modification time: use `check` to
find those. `status` shows every file whose metadata differs from the
repository after a letter, like the ones of git, and the files which
the last check found corrupt:

| Letter | Meaning                                                   |
|--------|-----------------------------------------------------------|
| `M`    | modified: the size or the modification time has changed. A file with only a new time was most likely edited or touched, or copied without the times |
| `D`    | deleted: the file is deleted                              |
| `T`    | type change: the name is not a regular file anymore       |
| `?`    | unknown: the file is not in the repository                |
| `C`    | corrupt: the last `check` found that the checksum does not match |

`check` and `upgrade` print a file whose checksum does not match with
`C`, corrupt, and `scan` a name which is not valid with `E`. `status`
shows such a file with `C` until a check finds the checksum right
again or `refresh` reads the file again or removes it. A file is
corrupt only while its size and its modification time are the ones in
the repository. When either has changed since the check, for example
after the file was restored from a backup with a new time, `status`
shows it with `M`, `D` or `T` instead, as the check read the content
of before:

    $ vrfdir status
    C 2025/a.jpg
    M 2025/new.jpg

`vrfdir check` is the full check, it reads every added file and takes
as long as reading all the data. It first compares the names and the
sizes like `status`, and if a file is deleted (`D`), has a new size
(`M`) or is not a regular file anymore (`T`), it prints them and does
not check the checksums at all. Run `refresh` first in that case. A
new modification time alone does not stop the check. The files which
are not added are ignored.

A file whose checksum does not match is printed with `C`. That is
corruption also when the file has a new modification time, but a file
with a new time was most likely edited, and a line after the summary
tells how many of them there are:

    $ vrfdir check
    C 2025/a.jpg
    C 2025/new.jpg
    2 file(s) corrupt
    1 of them have a new modification time and were most likely edited. Run 'vrfdir refresh' if they were

`check --quiet` (`-q`) prints only the errors, the warnings and the
files which differ, without the progress meter and the summary of
what was done. `add`, `refresh` and `upgrade` have the same option.

### Deleted and edited files

When you delete a file or change it on purpose, `status` shows it as
deleted (`D`) or modified (`M`), with a new size or a new modification
time. `refresh` writes those changes to the repository: a deleted
file is removed from it, and a changed one is read again and gets a
new checksum. `--dry-run` (`-n`) shows first what it would do, without
reading or changing anything:

    $ vrfdir refresh --dry-run .
    M 2025/b.jpg
    D notes.txt
    1 file(s) would be removed, 1 file(s) would be updated
    $ vrfdir refresh .
    M 2025/b.jpg
    D notes.txt
    1 file(s) removed, 1 file(s) updated

A path limits it to the added files below it, for example `vrfdir
refresh 2025`, and a deleted file or directory can be named as well.
`--files-from` works like in `add`. `refresh` does not add new files,
use `add` for them.

`refresh` never reads a file whose size and modification time are the
same as before. Corruption does not change the time, so a file which
`check` reports as corrupt (`C`) with the same time keeps its
checksum, and `check` and `status` keep reporting it until it is
restored. A file which `refresh` reads again or removes is not
reported as corrupt anymore: restoring a file from a backup with a
new time and refreshing it, or a check after restoring it with its
old time, both remove the `C`. There
is no command yet to accept a change on purpose which keeps both the
size and the modification time, or to remove an added file which
still exists.

### Copies without the times

A copy without the times (`cp` without `-p`, or `rsync` without `-t`)
gives every file a new modification time, and `status` shows all of
them with `M`. A plain `refresh` would then also accept a file which
the copy damaged. After such a copy use `--times-only` (`-t`):

    $ vrfdir refresh --times-only .
    M 2025/a.jpg
    M 2025/b.jpg
    2 file(s) got a new modification time

It stores only the new times, without reading the files, as fast as
`status`. The checksums stay, so new content is never accepted, and
`check` still reports a file which the copy damaged as corrupt
(`C`), and `status` keeps showing a file which a check found corrupt
before. A file which was edited before the copy then looks like
corruption too. The files with a new size, `T` or `D` are not
changed. `--dry-run` lists only the files which have a new time and
the same size, which tells them apart from the ones with a new size.

### Checking a large repository in parts

A repository which takes too long to read in one go can be checked in
parts. `--time-limit` (`-l`) stops the check after the given time: a
number of seconds, or numbers with the units `d`, `h`, `m` and `s`,
like `90`, `90s`, `10m`, `2h` or `1h30m`:

    $ vrfdir check --time-limit 10m
    time limit reached: 4071 file(s) not checked

With the limit the files are checked in the order of their last check,
the oldest first, and a file which was never checked counts as checked
when it was added. So every run goes on where the last one stopped and
all the files get their turn. Reaching the limit is not an error, the
exit code is the one of the files which were checked.

For example, to check one hour every night at 3:00 from cron, with the
output mailed only when something is wrong:

    0 3 * * * cd /data/photos && vrfdir check --quiet --time-limit 1h

`vrfdir info` shows how far the checks have got: `Last full` and
`Last partial` tell when the last check without and with the limit
ended and how long it took, and `Oldest check` tells when the file
which was checked longest ago was checked. All the files were checked
at that time or later.

The times of the checks and the files which they found corrupt are
kept in `.vrfdir/state.json`. A check with a time limit changes only
the files it read, the others keep what the earlier checks found. The
file is not precious: if it is missing or damaged a warning tells it,
the files count as not checked since they were added, and `status`
shows no file as corrupt until the next check.

### Verifying without vrfdir

`export` prints the checksums in the format of `sha256sum`, so that
the files can be verified without vrfdir, for example on a system
which has no Python:

    $ vrfdir export > ../photos.sha256
    $ vrfdir export | sha256sum -c
    2025/a.jpg: OK
    2025/b.jpg: OK

`export` refuses to print anything while a file still has an MD5
checksum from an older vrfdir, see
[Repositories of an older vrfdir](#repositories-of-an-older-vrfdir).

`list` prints everything which is stored of every file: the checksum
with its algorithm, the size in bytes, the modification time and the
name. Neither command reads the files.

    $ vrfdir list
    sha256:11a77c3d96c06974b53d7f40a577e6813739eb5c811b2a86f59038ea90add772  5            2026-01-01T00:00:00Z 2025/a.jpg

### Information about the repository

`vrfdir info` shows the format, the checksum of `manifest.json`, when
the repository was created and last changed, the number and the total
size of the files, the checksum algorithms, the duplicate files and
the times of the checks:

    $ vrfdir info
    Format:       version 4
    Manifest:     sha256:520b1848befb1d8d44331c71a228b381e89624e77cdad02c84a5768dd4ddcfa0
    Created:      2026-01-01 00:00:00 UTC by vrfdir 0.3.0 (format version 4)
    Modified:     2026-01-01 00:00:00 UTC by vrfdir 0.3.0
    Files:        3
    Total size:   17 B
    Checksums:    3 sha256, 0 md5
    Duplicates:   0 (0 B)
    Last full:    2026-01-01 00:00:00 UTC, took 0s
    Last partial: never
    Oldest check: 2026-01-01 00:00:00 UTC

`Duplicates` is the number of files which have the same content as
another added file, and the space which those copies take.
`--machine-readable` (`-m`) prints the exact values as `key=value`
lines for a script, and `--full` (`-f`) adds the versions of vrfdir,
Python and the system for a bug report.

### Finding problematic file names

`vrfdir scan` goes through all the files and directories below the
current directory and prints the ones whose name is not valid in the
encoding of the file names (the encoding of the locale, UTF-8 on
Windows), after the letter `E`. The terminal shows the bytes which are
not valid as it can, here as `?`. The last line tells how many files
it went through:

    $ vrfdir scan
    E caf?.txt
    4 files

vrfdir works with such names, but many other programs do not. `scan`
does not need a repository and changes nothing.

## Commands

Every command has `--help` (`-h`), which describes it, its output and
its exit codes in full. The options before the command are for every
command:

| Option              | Meaning                                      |
|---------------------|----------------------------------------------|
| `-h`, `--help`      | show the help and exit                       |
| `-V`, `--version`   | print the version, the license and the environment (Python, system) and exit, works without a repository |
| `-j`, `--json`      | write the output as JSON Lines for a program, see [Output for other programs](#output-for-other-programs) |
| `-d`, `--debug`     | print debug messages to stderr               |

### init

    vrfdir init

Creates an empty repository in the current directory. An existing
repository is never overwritten, and `init` fails in a directory which
is inside another repository.

### add

    vrfdir add [-q] [-T LIST] [FILE...]

Calculates the checksums of the files and stores them, with the size
and the modification time. A directory adds all the files below it.
Already added files are skipped. Nothing is added while an added file
is deleted or changed.

- `-q`, `--quiet`: only the errors, the warnings and the files which
  differ
- `-T LIST`, `--files-from LIST`: also add the paths in LIST, each
  ending with a NUL byte

### refresh

    vrfdir refresh [-q] [-n] [-t] [-T LIST] [FILE...]

Updates the repository for the added files which were deleted or
changed on purpose (`M`, `D` and `T` of `status`). `vrfdir
refresh .` refreshes everything.

- `-q`, `--quiet`: only the errors, the warnings and the files which
  differ
- `-n`, `--dry-run`: only print what would be changed
- `-t`, `--times-only`: only store the new modification time of the
  files with `M` and the same size, never read them or accept new
  content
- `-T LIST`, `--files-from LIST`: also refresh the paths in LIST

### status

    vrfdir status

Shows how the names, the sizes and the modification times of the
files differ from the repository, and the files which a check found
corrupt (`C`). Does not read the content of the files and does not
find corruption itself, use `check` for that. Prints nothing when
there are no differences.

### check

    vrfdir check [-q] [-l TIME]

Reads every added file and compares its checksum.

- `-q`, `--quiet`: only the errors, the warnings and the files which
  differ
- `-l TIME`, `--time-limit TIME`: stop after TIME, the files checked
  longest ago first

### list

    vrfdir list

Prints the checksum, the size, the modification time and the name of
every added file, sorted by the name. A time which was not stored is
`-`.

### export

    vrfdir export

Prints the SHA-256 checksums in the format of `sha256sum`.

### upgrade

    vrfdir upgrade [-q]

Upgrades a repository of an older vrfdir to the latest format and
replaces the MD5 checksums with SHA-256 checksums.

### info

    vrfdir info [-m] [-f]

Shows information about the repository, no file names.

- `-m`, `--machine-readable`: exact values as `key=value` lines
- `-f`, `--full`: also the environment, for bug reports

### scan

    vrfdir scan

Prints the names below the current directory which are not valid in
the encoding of the file names. Needs no repository.

## Exit codes

The exit codes mean the same in every command, so that a script can
tell the results apart:

| Code | Meaning                                                     |
|------|-------------------------------------------------------------|
| 0    | success, nothing to report                                  |
| 1    | differences: the directory differs from the repository (`status`, `add`, `check`, `upgrade`, `refresh --dry-run`) |
| 2    | corruption: the checksum of a file does not match (`check`, `upgrade`), or did not in the last check (`status`) |
| 3    | error: vrfdir could not do what was asked, for example a file cannot be read or there is no repository |
| 64   | wrong command line                                          |
| 130  | interrupted with Ctrl-C                                     |

A file or a directory which cannot be read is never skipped quietly:
it is an error (3), and the command still does the rest of its work.
When several apply, `check` and `status` give corruption (2) before
an error (3).

For example, in a script:

    cd /data/photos
    vrfdir check --quiet
    case $? in
        0) ;;
        2) echo "corrupted files in /data/photos" ;;
        *) echo "vrfdir check failed" ;;
    esac

## Graphical user interface

`vrfdir-gui` is a window for the same commands. It runs the `vrfdir`
which is in the same directory (`vrfdir.py` on Windows), so keep the
two files together. It never reads the data or
the repository itself, every result comes from vrfdir.

### Starting

    $ vrfdir-gui [DIRECTORY]

With a directory it opens the repository there or in its parent
directories, otherwise use File > Open (Ctrl+O). File > Open Recent
lists the last four repositories. When the directory has no
repository, vrfdir-gui asks whether to create one there (File > Init
does the same).

### The window

- The **Repository** box at the top shows the information of `vrfdir
  info`: the directory, the number and the size of the files, the
  duplicates, when the repository was created and modified, and the
  times of the last checks.
- The **tabs** list the files: **All files**, **Changed** (`M`, `D`
  and `T` of `status`), **New** (unknown, `?`) and **Corrupt** (`C`,
  the files which a check found corrupted), with the number of files
  in their titles. View > All Files, Changed, New and Corrupt
  (Ctrl+1 to Ctrl+4) switch between them.
- The columns are the status letter, the name, the size, the
  modification time, when the file was last checked and the checksum.
  A click on a title sorts by the column, View > Sort By does the
  same. The letter `C` marks a file which a check found corrupted,
  also after vrfdir-gui was closed, until a check finds it right
  again or it is refreshed. A tooltip on the letter tells what it
  means.
- **Filter the names** above the tabs shows only the files whose name
  has the text, Edit > Find (Ctrl+F) moves the cursor there.
- Edit > Copy Name (Ctrl+C) and Copy Checksum copy the selected files.
- The **messages** below the tabs show the command which was run, its
  summary, its errors and its warnings, and the status bar its result.

The files are read again after every command. Reload (F5) reads them
again after a change made outside of vrfdir-gui.

### Adding new files

Open the **New** tab, select the files to add, or press **Select
All**, and press **Add** (also in the menu of the right mouse
button). If added files have changed, nothing is added, as with
`vrfdir add`, and vrfdir-gui offers to show the changed files.

### Refreshing changed files

Open the **Changed** tab, select the files and press **Refresh**. The
dialog lists what will happen to them: the changed files are read
again and get new checksums, and the deleted ones are removed from
the repository. Refresh only the changes which you made yourself, a
file which has changed without a reason may be damaged and should be
restored from a backup.

When some of the files have only a new modification time (`M` with
the same size), the dialog has the choice **The files were only
copied, not edited**, which is `refresh --times-only`: the checksums
stay and only the new times are stored.

### Checking

**Check** (in the toolbar and in the Repository menu) asks for a
**Full check**, which reads every file, or a **Partial check**, which
stops after the given hours and minutes and checks the files checked
longest ago first, like `check --time-limit`. The dialog tells how
long the last full check took.

The files which a check finds corrupted are in the **Corrupt** tab,
also after vrfdir-gui was closed. Restore them from a backup. A file
which gets its old modification time back stays in the tab until
Check finds its checksum right, one with a new time moves to Changed,
where Refresh takes it as it is now.

Repository > Upgrade upgrades a repository of an older vrfdir.

### Progress and cancelling

A command which takes longer than half a second shows a progress
dialog with the file which is read and the speed. **Cancel** stops it
like Ctrl-C: what was done so far is saved. Closing the window while a
command runs asks first.

### Settings

vrfdir-gui remembers only the list of the recent repositories, in
`~/.config/vrfdir/vrfdir-gui.ini` (on macOS in
`~/Library/Preferences/vrfdir/vrfdir-gui.ini`, on Windows in
`%APPDATA%\vrfdir\vrfdir-gui.ini`).

## Special situations

### Read-only filesystems

`status`, `check`, `list`, `export`, `scan` and `info` work on a
read-only filesystem, for example a backup disk mounted read-only, a
snapshot or an image of an archive. They write nothing, except that
`check` tries to save the times of its checks and the files it found
corrupt in `.vrfdir/state.json` and only warns when it cannot.
`init`, `add`, `refresh` and `upgrade` need a filesystem which can be
written, and fail with an error on a read-only one.

### Windows

How vrfdir and vrfdir-gui are installed and started on Windows is in
[README.md](../README.md#windows). The rest of this manual applies as
it is, with these differences:

- The names are always printed and stored with `/` as the separator,
  `dir/file.jpg`. On the command line both `/` and `\` work.
- The output is UTF-8, also when it is redirected to a file. Its
  lines and the messages end with a plain newline.
- A path longer than 260 characters works only if long paths are
  enabled in Windows. Otherwise `add` and `check` report the file as
  an error.
- vrfdir calculates SHA-256 with the cryptography of Windows, which
  uses the SHA instructions of the processor. The checksums are the
  same as on the other systems. Python's own SHA-256 is several times
  slower on an ARM computer.

### Moving a repository between systems

`.vrfdir/manifest.json` is the same on every system, so the data can
be added on one and checked on another, for example on a disk which is
moved between Linux and Windows.

Windows cannot have all the file names which Linux can: a name with
`\`, `:` or bytes which are not valid UTF-8, a name which ends with a
dot or a space, or a device name like `NUL`. On Windows `status` shows
those files as deleted (`D`), `check` warns how many cannot be checked
there and `info` shows them as `Foreign`. `refresh` does not remove
them: their checksums are kept and work again on the system where the
files were added.

### Repositories of an older vrfdir

Older versions stored the MD5 checksum. Such a repository still works,
`check` compares the MD5 checksums as before, and the files which you
add now get SHA-256 checksums. `list` shows the algorithm in front of
every checksum (`md5:` or `sha256:`) and `-` for a modification time
which was not stored. To replace the MD5 checksums run:

    $ vrfdir upgrade

The checksums cannot be converted, so `upgrade` reads every file which
has an MD5 checksum. A file which does not match its MD5 checksum is
printed as `C` and keeps it, so that an already corrupted file does
not get a SHA-256 checksum of its damaged content. `upgrade` also
stores the current modification time of the files which have none.

vrfdir 0.2.0 and older report a `manifest.json` written by a newer
vrfdir (format version 4) as damaged. It is not: use the newer vrfdir,
and do not restore the backup, which has the content before the last
save.

### A damaged manifest.json

If the checksum of `manifest.json` does not match its content, every
command stops with an error (exit code 3): the damage is in
`manifest.json`, not in the files, and its checksums cannot be
trusted. Restore `manifest.json` from a backup of the data.

Every save keeps the previous version as `.vrfdir/manifest.json.bak`.
Renaming it to `manifest.json` goes back one save: the files which
were added, refreshed or upgraded in the last save are then missing
from the repository again.

### Two commands at the same time

Only one command at a time can change the repository: while `init`,
`add`, `refresh` or `upgrade` runs, another one of them fails with an
error. The other commands only read the repository and can be run at
any time. The lock is released when the command ends, also when it
crashes or is killed, so it never has to be removed by hand.

### Interrupting a command

Ctrl-C stops a command with exit code 130. `add`, `refresh` and
`upgrade` save what they have done so far, and `check` saves the times
of the files it checked. A save which has started is finished first,
so Ctrl-C never leaves a half-written `manifest.json`.

### Output for other programs

With `--json` before the command, `vrfdir --json status`, the output
is JSON Lines for a program which runs vrfdir: the files, the summary
lines with their numbers, the errors, the warnings, the progress and,
as the last line, the exit code. The line `cancel` on stdin stops the
command like Ctrl-C. vrfdir-gui uses this, and
[FORMAT.md](FORMAT.md) describes it.

## Reporting a bug

Please report bugs on the [Issues page][issues] of the project in
GitHub and attach the output of `vrfdir info --full`. Its last lines
have the version of vrfdir, Python and the system (the Linux
distribution, the filesystem), and nothing about you or your files. If
the repository is broken and `info` cannot read it, `vrfdir --version`
prints the same without a repository.

[issues]: https://github.com/kvalo/vrfdir/issues
