# Creating a branch line

Measured on 2026-12-09 with git 2.48.1 on Windows 11, against throwaway
repositories built for the purpose. The Studio Pro behaviour it reasons about
was measured on 10.24.13 and is recorded in
[driving-studio-pro.md](driving-studio-pro.md).

## Why plain git is allowed to do this

What forces an operation through Studio Pro is the note it attaches to each
commit under `refs/notes/mx_metadata`. The IDE reads that note for a revision's
change list, and the build service reads it to package the revision — neither
is computed, because MPRv2 has no supported external diff. A commit made outside
the IDE carries no note, shows up in history with nothing to list, and does not
build.

Creating a branch line writes **no commit**. It writes a ref pointing at a
commit that is already on the server and already carries its note. There is
nothing for the IDE to contribute, and what git offers instead is exit codes and
a sequence testable against a bare repository in a temp folder — against a
dialog chain whose confirming click has never been exercised.

The same licence covers a checkout
([downloading-a-working-copy.md](downloading-a-working-copy.md)) and does **not**
cover `commit` or `pull`, which write a revision and stay behind the IDE.

## The hazard: the obvious command succeeds on the wrong name

Three commits on `main`, a branch `feat-a` already pointing at the oldest:

```
$ git push origin $NEWER:refs/heads/feat-a
   dc6993f..3d74390  3d74390... -> feat-a
$ echo $?
0
```

The branch moved. Exit zero, output that reads like a creation, and a branch
line somebody else is working on now points at different history. Nothing in
that transcript is an error to catch.

**The direction matters, and the intuition is backwards.** A push that would
move a branch *backwards* is a non-fast-forward and git refuses it on its own —
so a guard tested in that direction passes whether the guard exists or not. The
dangerous direction is forward, and forward is the direction a branch name
collision normally takes: a name reused for a second attempt at the same work.

Checking the name against `ls-remote` first does not close it either. That is a
check in one process and a write in another, and the window between them is
exactly as long as the operation takes.

## The guard: a lease with an empty expected value

```
$ git push --force-with-lease=refs/heads/feat-a: origin $SHA:refs/heads/feat-a
 ! [rejected]  dc6993f... -> feat-a (stale info)
$ echo $?
1
```

`--force-with-lease=<ref>:` with **nothing** after the colon asserts that the
ref does not exist, and the assertion is made by the server at the moment of the
write. Nothing moved; `feat-a` was still on its old commit afterwards.

So every push here carries that lease, which turns "create a branch" into an
operation that *can only ever create one*. The flag is named for forcing and is
used to make force impossible, which is worth a comment wherever it appears.

## The dry run is a rehearsal, not a prediction

```
$ git push --dry-run --force-with-lease=refs/heads/feat-a: origin $SHA:refs/heads/feat-a
 ! [rejected]  dc6993f... -> feat-a (stale info)       exit 1

$ git push --dry-run --force-with-lease=refs/heads/feat-c: origin $SHA:refs/heads/feat-c
 * [new branch]  dc6993f... -> feat-c                  exit 0
$ git ls-remote --heads origin | grep feat-c
(nothing)
```

`--dry-run` contacts the server and applies the lease against the server's real
ref list, so the refusal a taken name produces in the rehearsal is the refusal
the apply would get. And it creates nothing: `feat-c` was absent afterwards.

**What it does not exercise is a server-side `update` hook**, because
`--dry-run` negotiates and stops before sending. A Team Server that refuses
branch creation that way would pass the rehearsal and fail the apply. That is a
known ceiling, not a bug to chase.

No objects were transferred in any of the above. The commit is already on the
server; that is what makes this a ref write rather than a push of work.

## The second hazard: the branch the server announces is not the trunk

`git ls-remote --symref origin HEAD` names a branch, and Studio Pro reads the
same symref to label the main line in its Branch Line Manager. It is tempting
to make that the default to branch from, because it is the only branch the
server volunteers without being asked. That was the default here, and it was
wrong.

Measured on 2026-12-09 against a real Team Server, names changed. The announced
default was `main`, last written seven weeks earlier. The line the team was
developing on was another branch entirely — call it `develop`:

```
$ git rev-list --left-right --count origin/main...origin/develop
0    1036
```

The branch line was created, the push exited zero, every acceptance check
passed, and the reply was correct in every field — the branch really did exist,
at the commit it said, and that commit really did carry its note. What no field
said is that the commit was from October. The working copy came down carrying a
seven-week-old model, and the first thing it needed was a merge of the real
line into it, which is a merge of MPRv2 content outside the IDE — the one
operation this repository refuses to do.

**A default that can pick the wrong trunk is a failure that reports success**,
which is the shape of every hazard in this file. `from_branch` is now required:
no fallback, and the refusal lists the branches the server has. The announced
head is still read and still reported, as a fact about the repository rather
than as a decision made on the caller's behalf.

The symref is not useless — `working_copies` needs it, because
`origin/HEAD` is exactly what Studio Pro labels the main line from, and a
checkout whose symref points elsewhere mislabels it. It answers *what does the
IDE call the main line*. It does not answer *where is the work*.

## A branch name has two authorities, and they disagree

`git check-ref-format --branch <name>` is git's own rule, consulted rather than
reimplemented as a pattern. Measured:

| name | git |
|---|---|
| `My-Branch-Name` | accepted |
| `has a space` | refused |
| `has~tilde` | refused |
| `a..b` | refused |
| `-leading-hyphen` | refused |
| `ends.lock` | refused |
| `nested/name` | **accepted** |
| a name with an accented character | **accepted** |

The last two are the interesting ones, because the second authority is the
**folder convention**: Studio Pro names a working copy `<App>-<branch>`, so a
branch name becomes part of a path on somebody's disk. An accented name produces
a working copy path that `check_download_path` refuses outright
([downloading-a-working-copy.md](downloading-a-working-copy.md)), and a `/`
produces a nested one.

Neither is refused when the branch is created — git allows them, and this is not
the place to invent a second rulebook. Both are warned about, where the name can
still be changed, rather than at the checkout where the branch already exists.

## Reading the base commit's note costs a fetch, and that is said out loud

`git clone` brings no `refs/notes/*`. Measured on a fresh clone of a server that
had the note ref:

```
$ git rev-parse --verify --quiet refs/notes/mx_metadata
$ echo $?
1
```

So whether the base commit carries its note is **unanswerable** from a normal
checkout, and "unknown" is a poor answer for the one fact the whole operation
rests on. The plan therefore fetches that ref, **without force**:

| local ref | `git fetch origin refs/notes/mx_metadata:refs/notes/mx_metadata` |
|---|---|
| absent | `[new ref]`, exit 0 |
| already current | exit 0, nothing printed — idempotent |
| diverged from the server's | `! [rejected] (non-fast-forward)`, exit 1, local ref untouched |

Nothing can be destroyed by it, and it is the only thing the operation writes
into the checkout it borrows. The reply reports that it happened.

A base commit with **no** note is a warning, not a refusal. The missing note is
a property of a commit that is already the head of an existing branch line;
pointing a second ref at it makes nothing worse. It is worth saying out loud
because the new branch line starts from a revision that does not build.

## Branching from an older revision

Studio Pro's `Create Branch Line` dialog offers a `Select Revision` grid, newest
first, so the IDE route addresses a revision by **index into a paged list**. git
addresses it by sha, which is the honest identity and does not shift when
somebody commits.

A sha is accepted only when this checkout can place it in the history of the
branch being branched from (`git merge-base --is-ancestor`). A commit the
checkout does not have, or has but cannot place, is refused rather than
branched: a branch line created from a commit nobody could place is a branch
line carrying history that is not the line it claims to come from.

Branching from behind the head is allowed and warned about, because it is
legitimate and it is not what anyone assumes by default.
