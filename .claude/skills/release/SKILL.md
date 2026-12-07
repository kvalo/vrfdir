---
name: release
description: Release a new version of vrfdir, from the release commit
  and the CI runs to the GitHub release and the post-release commit.
argument-hint: X.Y.Z
disable-model-invocation: true
---

# Release vrfdir

<!--
SPDX-FileCopyrightText: 2026 Kalle Valo
SPDX-License-Identifier: GPL-3.0-or-later
-->

Release version `$ARGUMENTS` (X.Y.Z below). If no version was given,
or it does not look like `0.1.0`, ask for it. Tags look like `v0.1.0`.

The version scheme is in the "Release process" section of CLAUDE.md,
and the rules of the branches and the pushes in CLAUDE.local.md.

The user pushes to `main` and tags. Claude prepares the commits,
creates the GitHub release with `gh` (after asking) and reminds the
user of the other steps.

1. Make the release commit, subject `vrfdir: release vX.Y.Z`:
   - Replace the `+git` version with `X.Y.Z` in `VERSION` in `vrfdir`
     and in `vrfdir-gui`.
   - In docs/CHANGELOG.md, rename `[Unreleased]` to
     `[X.Y.Z] - YYYY-MM-DD`.
     Do not leave an empty `[Unreleased]` heading in the release
     commit.
   - Fix the link references at the bottom: remove `[Unreleased]` and
     add
     `[X.Y.Z]: https://github.com/kvalo/vrfdir/compare/vPREV...vX.Y.Z`
     (the first release has
     `https://github.com/kvalo/vrfdir/releases/tag/vX.Y.Z`).
   - Run `tools/specs`, `tools/unit-tests` and `tools/lint`.
2. Claude asks, then pushes that exact commit to `staging` (see
   Branch workflow) and starts the CI runs. CI is the test on every
   system (see Constraints), so every run has to pass on all of them.
   If the commit changes afterwards, e.g. by amending, all the runs
   have to pass again and the tag must point at the new hash.
   - A push to `staging` runs `smoketest`. Wait for the run
     whose `headSha` is the release commit (not the newest run: it
     may still be the one of the commit before) with `gh run watch`.
   - Claude then asks and starts `full`, every system and the
     coverage, with `gh workflow run full.yml --ref staging`, checks
     with `gh run list --workflow full.yml --event workflow_dispatch
     --json headSha,databaseId` that its `headSha` is the release
     commit, and `gh run watch`es it. Both runs have to pass:
     `smoketest` tests without the measurement, `full` checks that
     every line is still tested. A missed line blocks the release
     until it has a test.
   - A job which gets no runner is cancelled by GitHub after about
     15 minutes, with no steps run (seen with the busy macOS
     runners). That is not a test result: start it again with
     `gh run rerun <id> --failed` and watch it. Do not tag until
     every job has really run and passed. The `coverage` job needs
     the data of all the systems, so it also runs again.
   - Claude reports the result of each run to the user, who tags only
     after both have passed.
3. The user signs and tags the exact commit which was tested, e.g.
   `git tag -s vX.Y.Z <hash> -m "vrfdir vX.Y.Z"`, and pushes the
   commit and the tag to `main`. Never push to `main` or create the
   tag; remind the user instead.
4. Once the tag is on origin, ask, then create the GitHub release:
   save the `[X.Y.Z]` section of docs/CHANGELOG.md, without its
   heading, to a scratchpad file, and save the `vrfdir` and
   `vrfdir-gui` scripts of the tag (`git show vX.Y.Z:src/vrfdir` and
   `git show vX.Y.Z:src/vrfdir-gui`, executable) to scratchpad files of
   the same names, so that the assets are the same as the tagged
   commit. Run
   `gh release create vX.Y.Z --verify-tag --title "vrfdir vX.Y.Z"
   --notes-file <file> <scratchpad>/vrfdir <scratchpad>/vrfdir-gui`.
   `--verify-tag` makes it fail when the tag has not been pushed. The
   scripts are attached as release assets so that users can download
   them directly. `vrfdir-gui` runs the `vrfdir` next to it, so the
   user downloads both to the same directory.
5. Once `origin/main` and the tag are on the release commit, make the
   post-release commit, subject `vrfdir: mark version as X.Y.Z+git`:
   set both `VERSION`s to `X.Y.Z+git`, add `## [Unreleased]` back above
   `[X.Y.Z]` in docs/CHANGELOG.md and its
   `[Unreleased]: .../compare/vX.Y.Z...HEAD` link reference. Run
   `tools/specs`, `tools/unit-tests` and `tools/lint`.
