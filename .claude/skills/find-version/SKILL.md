---
name: find-version
description: Find the git commit of a vrfdir +git version, like
  0.1.0+git.1667ecd1. Use it whenever such a version has to be mapped
  to a commit, as the suffix is not a git commit id.
argument-hint: VERSION or HASH
---

# Find the commit of a version

<!--
SPDX-FileCopyrightText: 2026 Kalle Valo
SPDX-License-Identifier: GPL-3.0-or-later
-->

Find the commit of `$ARGUMENTS`. The hash is the 8 hex digits after
`+git.` (or the argument itself when it is only the hash). If none was
given, ask for the version.

A `+git` version has a suffix, like `0.1.0+git.1667ecd1`
(`version_string()`). It is not a git commit id but the first 8 hex
digits of the SHA-256 of the `vrfdir` script, so `git show` cannot
resolve it. Hash the script at every commit instead, with the hash in
place of `1667ecd1`:

    for c in $(git rev-list --all); do
        h=$({ git show $c:src/vrfdir || git show $c:vrfdir; } 2>/dev/null |
            sha256sum | cut -c1-8)
        [ "$h" = 1667ecd1 ] && git log --oneline -1 $c
    done

Several commits can match, as a commit which does not touch `vrfdir`
has the same hash as its parent. The oldest match is the commit which
made that script. Before the move to `src/` the script was `vrfdir`
at the top level, hence the second `git show`. A commit which has no
`vrfdir` at all hashes nothing, ignore it. If nothing matches, the
build had local changes or is from a commit which is not in this
repository (fetch first).
