# Downloading a working copy with plain git

Studio Pro's own route for this is `Version Control > Download from Version
Control Server`, a two-screen wizard. Plain git does the same job, and the
reason it is allowed to is narrow enough to be worth stating before anything
else.

## Why git is allowed here and not for a commit

Studio Pro attaches a note to every commit it makes, under
`refs/notes/mx_metadata`:

```json
{"BranchName":"...","ModelerVersion":"...",
 "ModelChanges":[{"Status":"Modified","UnitID":"...","UnitType":"Forms$Page",
                  "UnitName":"...","Module":"..."}],
 "RelatedStories":[],"MPRFormatVersion":"Version2"}
```

`ModelChanges` is where the IDE's change list for a revision comes from — it is
*read* from the note, not computed by diffing, because MPRv2 has no supported
external diff. The build service reads the same note to assemble a deployment
package. A commit made by plain git therefore appears in history with nothing to
list and does not build. That is the finding in
[driving-studio-pro.md](driving-studio-pro.md), and it is why
`engine/branch_lines.py` drives the IDE through UI Automation instead.

**It does not apply to a checkout, because a checkout writes no commit.** It
also does not apply to creating a branch ref that points at a commit which
already carries a note. So the line between the two modules is:

| | route | why |
|---|---|---|
| checkout, branch ref | plain git | no commit is written, so no note is missed |
| `commit`, `pull` | the IDE | a commit without the note is a revision that does not build |

What the git route buys is a sequence of commands with exit codes, testable
against throwaway repositories in a temp directory. The IDE route cannot be
tested that way: its confirming click has still never been exercised, because
exercising it means creating a branch on a real server.

Measured end to end on 2026-11-26 against a Git-backed Mendix app, and the
sequence re-measured against synthetic repositories on 2026-12-07 with git
2.48. Studio Pro opened the resulting working copy in 105 seconds with a normal
title. Everything that matters is versioned; `.mendix-cache/`, `deployment/`,
`.classpath`, `.project` and `*.launch` are gitignored and the IDE regenerates
them.

## The sequence

```
git clone -c core.autocrlf=false --no-hardlinks --no-checkout <source-wc> <dest>
git -C <dest> symbolic-ref --delete refs/remotes/origin/HEAD
git -C <dest> remote set-url origin <the real remote>
git -C <dest> fetch origin --prune
git -C <dest> checkout -B <branch> origin/<branch>
git -C <dest> branch --set-upstream-to=origin/<branch> <branch>
git -C <dest> branch -D <the branch the clone inherited>
git -C <dest> remote set-head origin -a
git -C <dest> config --local <core.longpaths, core.symlinks, core.filemode,
                              mendix.lineendingresetdone,
                              mendix.sprintr-project-id>
```

Cloning from **another working copy of the same app** rather than from the
server is the difference between 1.7 seconds and minutes over a VPN: the object
store is copied off the local disk and the `fetch` that follows only has to
collect what that checkout was missing. The server is still the authority for
which commit the branch is on — the local copy is only where the bytes come
from.

Three of those lines are fixes for measured failures rather than boilerplate.

## 1. `core.autocrlf` has to be in force before the checkout

The Git for Windows installer sets `core.autocrlf=true` in the **system**
config. A Mendix working copy's own config says `false`. The failure lives in
the gap, and the obvious account of it is wrong.

Measured on 2026-12-07 with git 2.48, cloning a repository whose blobs hold LF:

| | `git status` |
|---|---|
| clone under `core.autocrlf=true` | **clean** |
| …then set `core.autocrlf=false` | **every text file modified** |
| clone under `core.autocrlf=false` | clean |

A clone under `true` round-trips: git writes CRLF into the working tree and
converts back to LF when it compares, so nothing is reported. It goes dirty the
moment the config says `false`, because the CRLF already on disk no longer
round-trips to an LF blob. On a real working copy that was 3,465 insertions and
3,465 deletions across two files, under `vendorlib/` and `widgets/` — equal
counts being the signature of a line-ending rewrite rather than an edit.

**So clone-then-replicate-the-config, which is the natural way to write this,
*is* the bug.** It checks out under the installer's `true` and then flips the
switch that exposes it. `git clone -c` persists the setting into the new
repository *and* has it in force before the first file is written, which is the
only ordering where the bytes on disk and the config that reads them never
disagree.

The consequence is not cosmetic: a working copy that is born dirty has no clean
baseline, so `git checkout .` — the only rollback a write made outside the IDE
has — stops being able to separate the write from the noise.

## 2. `origin/HEAD` is inherited from the clone's source, and Studio Pro reads it

`git clone` writes the **source's** current branch into
`refs/remotes/origin/HEAD`. A later `remote set-url` does not rewrite that
symref: it is a local artefact of where the clone came from, and nothing
re-derives it on its own.

Studio Pro reads it to label the main line. A working copy cloned from a
checkout that happened to be sitting on a feature branch came up in the Branch
Line Manager announcing:

```
Main line ('some-feature-branch')
```

— the branch it was cloned from, presented as the trunk, with the real trunk
listed below as an ordinary branch line. Measured across 31 working copies on
one machine: one diverged, the thirty others held `origin/main`, which is what
`git ls-remote --symref origin HEAD` says the server announces. Confirmed in
both directions: a working copy whose symref is `main` shows
`Main line ('main')`.

It is cosmetic to git and it is not cosmetic to a person reading that dialog to
decide what to merge into. Three steps, because fixing it is cheap and getting
it wrong is quiet:

- **delete the inherited symref immediately after the clone.** Absent is honest;
  wrong is the bug.
- **`git remote set-head origin -a`**, which asks the server.
- **verify the result against `git ls-remote --symref origin HEAD`.** A
  mismatch fails the operation. It is never reported as a warning, because a
  warning on a cosmetic-looking field is a warning nobody reads.

The fix is local, reversible and does not reach the server. It affects no
commit and no push.

## 3. `--no-hardlinks`

Cloning from a local path shares the object store by hardlink. Two working
copies that share objects are two working copies where deleting one can corrupt
the other.

## What `git clone` does not carry

Local config is not cloned. A Mendix working copy carries these, and they are
copied from the source checkout rather than written from a table, so that a
machine-specific or app-specific value cannot drift:

| | |
|---|---|
| `core.autocrlf` | above; applied at clone time, not after |
| `core.longpaths` | a working copy is deep enough to need it |
| `core.symlinks`, `core.filemode` | what Studio Pro writes on Windows |
| `mendix.lineendingresetdone` | Studio Pro's own marker |
| `mendix.sprintr-project-id` | **what ties the working copy to its app in the portal** |

## The path budget

Windows resolves most paths against a 260-character limit. Measured on a real
checkout on 2026-11-24: the deepest file sat **182 characters** below the
working copy root, inside the `node_modules` tree a JavaScript dependency
brings along. That is not the model, and nothing in Studio Pro controls it.

So the root has `260 − 182 = 78` characters to spend, and a root like
`C:\path\to\Mendix\<AppName>-<Branch>` already spends most of it. Nothing
refuses a long root: the checkout succeeds, and then some tool that walks the
tree fails on one file with an error naming that file rather than the root that
caused it.

Characters outside ASCII in the *path* are refused as a conservative rule, not
as a measurement — labelled as a guess rather than reported as a fact. The
reasoning is that a working copy is also a Java source tree, a node project and
a git repository, and those toolchains do not agree on the filesystem encoding.

## What the destination is not

Studio Pro names working copies `<App>-<branch>` and **resolves a branch to a
folder by that name, reusing what it finds rather than downloading again**. A
branch deleted and recreated on the server with the same name therefore reopens
the stale folder, whose history has no common ancestor with the branch that now
exists — you edit an old model believing it is the new branch.

That is a property of the IDE's own download, not of this sequence, which
always produces a fresh checkout at a folder it was given. The useful thing to
do about it here is to **report** other checkouts already sitting on the same
branch, and not to refuse: two checkouts of one branch is a legitimate thing to
want, and nothing is damaged by it. What is not legitimate is inventing a folder
naming convention to compete with the one already on the disk — so the
destination is an argument, and nothing derives it.

## The checks that decide whether it worked

Run after the sequence, and a failure fails the operation:

| check | what it catches |
|---|---|
| `git status` is empty | the line-ending rewrite above — a fresh checkout that is dirty is not an edit |
| HEAD is the branch, and the commit the plan named | a branch that moved between the rehearsal and the run |
| `origin/HEAD` is the branch the **server** announces | the mislabelled main line above |
| no branch left over from the clone | the source's branch arriving as a second local ref |
| a `.mpr` is present, `mprcontents/` holds units | a checkout that completed but produced no model |
| the local config above is replicated | a working copy not tied to its app in the portal |

A partly built checkout is **left on disk and named**, never deleted. Rollback
in this repository is documented rather than offered, and a directory tree is
the last place to make an exception.
