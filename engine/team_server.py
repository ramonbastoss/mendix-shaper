"""Creating a branch line on the Team Server, with plain git.

Studio Pro's own route for this is `Version Control > Manage Branch Lines >
New`, and `engine/branch_lines.py` drives it. This module does it with git
instead, and the licence to do so is the same narrow one that lets
`engine/working_copies.py` check a branch out without the IDE.

What forces an operation through Studio Pro is the note it attaches to each
commit under `refs/notes/mx_metadata`: the IDE reads it for a revision's change
list and the build service reads it to package that revision, because MPRv2 has
no supported external diff. A commit made outside the IDE carries no note, shows
nothing in history and does not build.

**Creating a branch line writes no commit.** It writes a ref pointing at a
commit that is already on the server and already carries its note. There is no
note to miss, so there is nothing here that the IDE can do and git cannot - and
what git has instead is exit codes and a sequence testable against a throwaway
repository, rather than a chain of dialogs selected by English control names
whose confirming click has never been exercised.

That reasoning does *not* extend to `commit` or `pull`. Those write a revision,
so they stay behind the IDE.

## The hazard this is built around, measured on 2026-12-09 with git 2.48

`git push origin <sha>:refs/heads/<name>` is the obvious way to write the ref,
and on a name that is already taken it **succeeds**:

    $ git push origin $NEW:refs/heads/feat-a      # feat-a already exists
       dc6993f..3d74390  3d74390... -> feat-a
    $ echo $?
    0

The branch moved. Exit zero, output that reads like a creation, and the branch
line somebody else is working on now points somewhere else. Checking the name
against `ls-remote` first does not fix it either - that is a check in one
process and a write in another, with the window in between.

`--force-with-lease=refs/heads/<name>:` with an **empty** expected value asserts
that the ref does not exist, and the assertion is made by the server at the
moment of the push:

    $ git push --force-with-lease=refs/heads/feat-a: origin $SHA:refs/heads/feat-a
     ! [rejected]  dc6993f... -> feat-a (stale info)
    $ echo $?
    1

Nothing moved. So every push here carries that lease, which turns "create a
branch" into an operation that can only ever create one. The flag is named for
forcing and is used here to make force impossible, which is worth a comment
wherever it appears.

## The dry run is a rehearsal, not a prediction

Measured the same day: `git push --dry-run` **with** the lease contacts the
server, applies the lease against the server's real ref list, exits 1 on a name
that is taken, and creates nothing on a name that is free. So the rehearsal
exercises the same refusal the apply would hit, rather than reasoning about it
from an `ls-remote` taken moments earlier.

What it does not exercise is a server-side `update` hook, because `--dry-run`
negotiates and stops before sending. A Team Server that refuses branch creation
by hook would pass the rehearsal and fail the apply. That is reported honestly
rather than papered over.

## Objects are not uploaded

The commit is already on the server - that is what makes this a ref write rather
than a push of work. Nothing in the measurements above transferred an object.

## The note is read, and the reading has a side effect that is stated

`git clone` does not bring `refs/notes/mx_metadata`; measured, a fresh clone has
no such ref. So whether the base commit carries its note cannot be answered from
a checkout that has not fetched it, and "unknown" is a poor answer for the one
fact this whole module rests on.

`plan` therefore fetches that ref, **without force**. A local ref that is absent
or behind is created or advanced; a local ref that has diverged is refused by
git and left alone, and the note is reported unknown. Nothing can be destroyed
by it, and the result says it happened.

A base commit with no note is a **warning**, not a refusal: the missing note is
a property of a commit that is already the head of an existing branch, and
pointing a second ref at it makes nothing worse. It is worth saying out loud
because a branch line taken from it inherits a starting revision that does not
build.
"""

import os
import re
import subprocess
import unicodedata

# These are git plumbing, not checkout plumbing. They live in `working_copies`
# because a checkout needed them first, and they are imported rather than
# written again here - a primitive every caller reimplements is not out of
# scope, it is missing, and two `_git` wrappers would be two places for the
# stdin and credential guards to drift apart.
from engine.working_copies import (GIT_LONG_TIMEOUT, GitError,  # noqa: F401
                                   _git, announced_head, remote_branches,
                                   remote_url)

# `refs/notes/` is prefixed by git-notes to any ref name that does not already
# start with it, so a tidier namespace of this server's own is not reachable
# through `git notes --ref`. Measured: `--ref=refs/shaper/mx_metadata` reads
# `refs/notes/refs/shaper/mx_metadata` and finds nothing, silently.
NOTES_REF = "refs/notes/mx_metadata"

# Studio Pro names a working copy `<App>-<branch>` and resolves a branch to a
# folder by that name, so a branch name becomes part of a path on somebody's
# disk. `working_copies.check_download_path` refuses a path outside ASCII; a
# name that would produce one is warned about here, where it can still be
# changed, rather than at the checkout where the branch already exists.
NAME_WARN_BUDGET = 40


def check_branch_name(name: str) -> dict:
    """Whether a branch name can be created and later lived with.

    Two different authorities, and they disagree about more than you would
    expect, which is why both are consulted:

    **git** decides what is a legal ref, and `git check-ref-format --branch` is
    that decision rather than a regular expression guessing at it. Measured on
    2026-12-09: it refuses a space, a `~`, a `..`, a leading `-` and a `.lock`
    suffix, and it accepts a `/` and accented characters.

    **The folder convention** decides what is liveable. The two it accepts are
    the two worth saying something about: an accented name produces a working
    copy path this server's own `check_download_path` refuses, and a `/`
    produces a nested one. Neither is refused here - git allows them and this is
    not the place to invent a second rulebook - but a name chosen without
    knowing that is a name somebody regrets at checkout time.
    """
    problems, warnings = [], []
    name = (name or "").strip()

    if not name:
        return {"status": "refuse", "name": name,
                "problems": ["A branch name is required."], "warnings": []}

    result = subprocess.run(
        ["git", "check-ref-format", "--branch", name],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
    )
    if result.returncode != 0:
        problems.append(
            f"git refuses {name!r} as a branch name: "
            f"{result.stderr.decode(errors='replace').strip() or 'malformed'}. "
            f"A name is checked with 'git check-ref-format --branch' rather "
            f"than against a pattern written here, so this is git's own rule "
            f"and not a second opinion about it."
        )

    non_ascii = sorted({c for c in name if ord(c) > 127})
    if non_ascii:
        shown = ", ".join(f"{c!r} ({unicodedata.name(c, 'unnamed')})"
                          for c in non_ascii[:5])
        warnings.append(
            f"The name contains characters outside ASCII: {shown}. git accepts "
            f"them. Studio Pro names a working copy '<App>-<branch>', so this "
            f"branch's conventional folder is a path outside ASCII - and "
            f"check_download_path refuses one, because a working copy is a Java "
            f"source tree and a node project as well as a model."
        )

    if "/" in name:
        warnings.append(
            f"The name contains a '/', which git accepts as a ref hierarchy. "
            f"The conventional working copy folder for it is nested rather than "
            f"a single directory name."
        )

    if len(name) > NAME_WARN_BUDGET:
        warnings.append(
            f"The name is {len(name)} characters, and it is carried into the "
            f"working copy folder name, where the path budget is "
            f"{NAME_WARN_BUDGET} characters tighter for it."
        )

    if problems:
        return {"status": "refuse", "name": name, "problems": problems,
                "warnings": warnings}
    return {"status": "warn" if warnings else "ok", "name": name,
            "problems": [], "warnings": warnings}


# --- reading the server and the source checkout ------------------------------

def fetch_notes_ref(repo: str) -> dict:
    """Bring `refs/notes/mx_metadata` up to date, without force.

    Returns what happened, because it is a write to somebody's checkout and a
    tool that does one silently inside a dry run has no business calling itself
    one. A diverged local ref is left exactly as it is - git refuses the
    non-fast-forward, which is reported as `status: "refused"` and makes the
    note unknown rather than making it wrong.
    """
    had = bool(_git(repo, "rev-parse", "--verify", "--quiet", NOTES_REF,
                    check=False))
    try:
        _git(repo, "fetch", "origin", f"{NOTES_REF}:{NOTES_REF}",
             timeout=GIT_LONG_TIMEOUT)
    except (GitError, subprocess.TimeoutExpired) as e:
        return {"status": "refused", "had_ref": had, "detail": str(e)}
    now = bool(_git(repo, "rev-parse", "--verify", "--quiet", NOTES_REF,
                    check=False))
    return {"status": "created" if now and not had else "updated",
            "had_ref": had}


def note_for(repo: str, sha: str) -> str:
    """The `mx_metadata` note on a commit, or `""` when there is none."""
    return _git(repo, "notes", f"--ref={NOTES_REF}", "show", sha, check=False)


def branch_name_in_note(note: str) -> str:
    """The `BranchName` a note announces, without parsing the whole thing.

    Read rather than trusted: the note is Studio Pro's, its shape is not this
    server's to depend on, and a regular expression that finds nothing returns
    nothing instead of raising. It is reported for a person to read, never
    acted on.
    """
    found = re.search(r'"BranchName"\s*:\s*"([^"]*)"', note or "")
    return found.group(1) if found else ""


def commit_is_on(repo: str, sha: str, branch: str) -> bool | None:
    """Whether `sha` is in the history of `origin/<branch>` on this disk.

    `None` when the objects are not here to answer with, which is a different
    answer from "no" and is treated as one: branching off a commit nobody can
    place is how a branch line ends up carrying history that is not the line it
    claims to come from.
    """
    ref = f"refs/remotes/origin/{branch}"
    if not _git(repo, "rev-parse", "--verify", "--quiet", ref, check=False):
        return None
    if not _git(repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}",
                check=False):
        return None
    # `--is-ancestor` answers with its exit code and prints nothing, so it is
    # run directly rather than through `_git`, which reads stdout.
    probe = subprocess.run(
        ["git", "--no-pager", "-C", repo, "merge-base", "--is-ancestor",
         sha, ref],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
    )
    return probe.returncode == 0


def rehearse_push(repo: str, sha: str, branch: str) -> dict:
    """Ask the server whether this exact push would be accepted.

    `--dry-run` with the lease negotiates with the real server against its real
    ref list, so the refusal a taken name produces here is the refusal the apply
    would get, not a prediction of it. Measured on 2026-12-09: it creates
    nothing on a free name and exits 1 on a taken one.

    It stops before sending, so a server-side `update` hook never runs. A
    Team Server that refuses branch creation that way would pass this and fail
    the apply, and the caller is told so rather than being left to infer it.
    """
    probe = subprocess.run(
        ["git", "--no-pager", "-C", repo, "push", "--dry-run",
         f"--force-with-lease=refs/heads/{branch}:",
         "origin", f"{sha}:refs/heads/{branch}"],
        stdin=subprocess.DEVNULL, capture_output=True,
        timeout=GIT_LONG_TIMEOUT,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    output = (probe.stderr.decode(errors="replace").strip()
              or probe.stdout.decode(errors="replace").strip())
    return {"ok": probe.returncode == 0, "exit": probe.returncode,
            "output": output[:1000]}


# --- the plan ----------------------------------------------------------------

def plan(source_repo: str, new_branch: str, from_branch: str = None,
         at_commit: str = None) -> dict:
    """Everything that can be decided without creating the branch.

    Returns `problems` (each one a refusal), `warnings` (each one something to
    read) and `state`, which is what the apply re-checks: the commit the branch
    would be created at, and the name it would be created under.

    Ordered cheapest first and it stops, the same way `working_copies.plan`
    does: a malformed name is refused from the arguments alone, before anything
    leaves the machine for a server that may be behind a VPN.
    """
    problems, warnings, facts = [], [], {}
    new_branch = (new_branch or "").strip()

    def answer():
        return {"problems": problems, "warnings": warnings, "facts": facts,
                "state": {"branch": new_branch, "sha": facts.get("sha"),
                          "from_branch": facts.get("from_branch")}}

    name_check = check_branch_name(new_branch)
    facts["name_check"] = name_check
    problems.extend(name_check["problems"])
    warnings.extend(name_check["warnings"])

    if not os.path.isdir(os.path.join(source_repo, ".git")):
        problems.append(f"{source_repo} is not a git working copy.")

    if problems:
        warnings.append(
            "Nothing was asked of the server: the problems above are decidable "
            "from the arguments and this disk, so the remote was not queried "
            "and nothing about the branch has been confirmed."
        )
        return answer()

    # Record what the borrowed checkout is sitting on, so the verification
    # afterwards can show it was not disturbed.
    facts["source_head"] = _git(source_repo, "rev-parse", "HEAD", check=False)
    facts["source_branch"] = _git(source_repo, "rev-parse", "--abbrev-ref",
                                  "HEAD", check=False)

    try:
        facts["remote_url"] = remote_url(source_repo)
    except GitError:
        problems.append(
            f"{source_repo} has no 'origin' remote, so there is no server to "
            f"create a branch line on."
        )
        return answer()

    try:
        heads = remote_branches(source_repo)
    except (GitError, subprocess.TimeoutExpired) as e:
        problems.append(
            f"The remote did not answer, so nothing was confirmed and nothing "
            f"was written: {e}"
        )
        return answer()
    facts["branches_on_server"] = len(heads)

    if new_branch in heads:
        problems.append(
            f"The server already has a branch line called {new_branch!r}, at "
            f"{heads[new_branch][:12]}. Pushing onto a name that exists does "
            f"not fail - it MOVES that branch and reports success - so this is "
            f"refused here and the push itself carries a lease that refuses it "
            f"again at the server."
        )

    try:
        facts["announced_head"] = announced_head(source_repo)
    except (GitError, subprocess.TimeoutExpired) as e:
        facts["announced_head"] = None
        warnings.append(
            f"The remote announced no default branch, so the main line could "
            f"not be named: {e}"
        )

    base = (from_branch or "").strip()
    if not base:
        announced = facts.get("announced_head")
        others = sorted(h for h in heads if h != announced)
        problems.append(
            "No from_branch, so there is nothing to create from. This used to "
            "fall back to the branch the server announces as its default"
            + (f" ({announced!r})" if announced else "")
            + ", and that fallback is gone: a repository's announced default "
            "is a label, not a statement about which line the work is on. "
            "Measured on 2026-12-09, it named a branch seven weeks and 1036 "
            "commits behind the one being developed, and the branch line came "
            "out of that stale commit while reporting success. Name the line "
            "explicitly. The server has "
            + (f"{announced!r} and " if announced else "")
            + f"{len(others)} other(s)"
            + (f": {', '.join(others[:10])}" if others else "")
            + ("..." if len(others) > 10 else ".")
        )
        return answer()
    facts["from_branch"] = base

    if base not in heads:
        close = sorted(h for h in heads if base.lower() in h.lower())
        problems.append(
            f"The server has no branch line called {base!r} to create from. It "
            f"has {len(heads)}"
            + (f"; closest by name: {', '.join(close[:8])}." if close else ".")
        )
        return answer()

    facts["from_branch_head"] = heads[base]

    if at_commit:
        at_commit = at_commit.strip()
        resolved = _git(source_repo, "rev-parse", "--verify", "--quiet",
                        f"{at_commit}^{{commit}}", check=False)
        if not resolved:
            problems.append(
                f"{at_commit!r} is not a commit this checkout has, so it "
                f"cannot be placed in {base!r}'s history from here. Fetch it "
                f"first, or leave at_commit out to branch from the head."
            )
            return answer()
        on_branch = commit_is_on(source_repo, resolved, base)
        if on_branch is None:
            problems.append(
                f"This checkout has no origin/{base}, so whether "
                f"{resolved[:12]} belongs to that line cannot be answered "
                f"here. Run 'git fetch origin' in the source checkout first. "
                f"A branch created from a commit nobody could place is a "
                f"branch line carrying history that is not the line it names."
            )
            return answer()
        if not on_branch:
            problems.append(
                f"{resolved[:12]} is not an ancestor of origin/{base}, so a "
                f"branch created there would not come off that line at all."
            )
            return answer()
        facts["sha"] = resolved
        facts["at_head_of_branch"] = resolved == heads[base]
        if not facts["at_head_of_branch"]:
            warnings.append(
                f"This branches from {resolved[:12]}, which is behind the head "
                f"of {base!r} ({heads[base][:12]}). That is a legitimate thing "
                f"to want and it is said out loud because it is not the default."
            )
    else:
        facts["sha"] = heads[base]
        facts["at_head_of_branch"] = True

    # --- the note, and the fetch that makes it knowable ----------------------
    fetched = fetch_notes_ref(source_repo)
    facts["notes_ref"] = fetched
    if fetched["status"] == "refused":
        facts["metadata_note"] = None
        warnings.append(
            f"The local {NOTES_REF} could not be brought up to date and was "
            f"left untouched, so whether the base commit carries its note is "
            f"unknown: {fetched['detail']}"
        )
    else:
        note = note_for(source_repo, facts["sha"])
        facts["metadata_note"] = bool(note)
        if note:
            facts["note_branch_name"] = branch_name_in_note(note)
        else:
            warnings.append(
                f"{facts['sha'][:12]} carries no {NOTES_REF} note. Studio Pro "
                f"reads that note for a revision's change list and the build "
                f"service reads it to package one, so a commit made outside "
                f"the IDE shows up with nothing to list and does not build. "
                f"Creating this branch does not cause that - the commit is "
                f"already the head of a branch somebody has - but the new "
                f"branch line starts there."
            )

    if problems:
        return answer()

    # --- the server's own answer ---------------------------------------------
    rehearsal = rehearse_push(source_repo, facts["sha"], new_branch)
    facts["rehearsal"] = rehearsal
    if not rehearsal["ok"]:
        problems.append(
            f"The server refused the push when it was rehearsed, so nothing "
            f"was attempted: {rehearsal['output']}"
        )
    else:
        warnings.append(
            "The rehearsal was accepted by the server, which is the same "
            "refusal path the apply takes - but --dry-run stops before sending, "
            "so a server-side update hook has not run and would only surface "
            "on the apply."
        )

    return answer()


# --- the sequence ------------------------------------------------------------

def create(source_repo: str, new_branch: str, facts: dict) -> dict:
    """Write the ref, with the lease that makes it a creation and nothing else.

    One command. There is no partly-done state to recover from: either the
    server took the ref or it refused it, and a refusal leaves the server
    exactly as it was.
    """
    sha = facts["sha"]
    steps = []
    probe = subprocess.run(
        ["git", "--no-pager", "-C", source_repo, "push",
         # Named for forcing, used here to make force impossible: an empty
         # expected value asserts the ref does not exist, and the server makes
         # that assertion at the moment of the write rather than this process
         # making it moments earlier.
         f"--force-with-lease=refs/heads/{new_branch}:",
         "origin", f"{sha}:refs/heads/{new_branch}"],
        stdin=subprocess.DEVNULL, capture_output=True,
        timeout=GIT_LONG_TIMEOUT,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    output = (probe.stderr.decode(errors="replace").strip()
              or probe.stdout.decode(errors="replace").strip())
    steps.append({"step": f"push {sha[:12]} to refs/heads/{new_branch}",
                  "output": output[:600]})
    if probe.returncode != 0:
        raise GitError(["push", f"{sha}:refs/heads/{new_branch}"],
                       probe.returncode,
                       f"{output}\n\nNothing was created. The lease on this "
                       f"push asserts the branch does not exist, so a "
                       f"rejection reading 'stale info' means the name was "
                       f"taken between the rehearsal and now.")
    return {"steps": steps, "branch": new_branch, "sha": sha}


# --- the acceptance test -----------------------------------------------------

def verify_branch(source_repo: str, new_branch: str, facts: dict) -> list:
    """Every check that decides whether the branch line is usable.

    Run after `create`, and a failure here fails the operation. The last two are
    not about the branch at all: this operation borrows somebody's checkout to
    reach the server, and leaving it on a different commit or a different branch
    than it was found on would be a side effect nobody asked for.
    """
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    try:
        heads = remote_branches(source_repo)
    except (GitError, subprocess.TimeoutExpired) as e:
        check("the server lists the branch", False,
              f"the remote could not be asked: {e}")
        return checks

    on_server = heads.get(new_branch)
    check("the server lists the branch", bool(on_server),
          f"{len(heads)} branch line(s) on the server")
    check("it points at the commit that was planned",
          on_server == facts.get("sha"),
          f"planned {str(facts.get('sha'))[:12]}, server has "
          f"{str(on_server)[:12]}")

    if facts.get("metadata_note"):
        check("the commit still carries its mx_metadata note",
              bool(note_for(source_repo, facts["sha"])),
              "read from the note ref fetched during the plan")

    head = _git(source_repo, "rev-parse", "HEAD", check=False)
    check("the source checkout is on the commit it was found on",
          head == facts.get("source_head"),
          f"was {str(facts.get('source_head'))[:12]}, is {head[:12]}")

    branch = _git(source_repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    check("the source checkout is on the branch it was found on",
          branch == facts.get("source_branch"),
          f"was {facts.get('source_branch')!r}, is {branch!r}")

    return checks
