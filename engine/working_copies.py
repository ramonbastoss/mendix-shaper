"""Materialising a branch as a working copy, with plain git.

Studio Pro's own route for this is `Version Control > Download from Version
Control Server`, a two-screen wizard. This module does it with git instead, and
the reason it is allowed to is narrow enough to be worth stating: the thing that
forces an operation through the IDE is the note Studio Pro attaches to each
commit under `refs/notes/mx_metadata`, which is where the IDE's change list and
the build service's package both come from. **A checkout writes no commit**, so
there is no note to miss. The same holds for creating a branch ref that points
at a commit which already carries one. It does *not* hold for `commit` or
`pull`, which is why `engine/branch_lines.py` still exists and still drives the
IDE.

What that buys is a sequence made of git commands with exit codes, testable
against a throwaway repository, instead of a chain of dialogs selected by
English control names with no `AutomationId` behind them.

Measured end to end on 2026-11-26 against a Git-backed Mendix app: branch
created on the server, working copy produced by the sequence below, and Studio
Pro opened it in 105 seconds with a normal title. Everything that matters is
versioned - `.mendix-cache/`, `deployment/`, `.classpath`, `.project` and
`*.launch` are gitignored and the IDE regenerates them.

## Three steps that are bug fixes, not boilerplate

**`core.autocrlf` has to be false before the checkout, not after.** The Git for
Windows installer sets `core.autocrlf=true` in the system config, and a Mendix
working copy's own config says `false`. The failure is in the gap between those
two, and the mechanism is worth stating exactly, because the obvious version of
it is wrong.

Measured on 2026-12-07 with git 2.48: a clone made under `autocrlf=true` is
**clean**. Git writes CRLF into the working tree and converts back to LF when it
compares, so it round-trips and `git status` says nothing. It goes dirty the
moment `core.autocrlf` is set to `false` - at which point the CRLF already on
disk no longer round-trips to an LF blob, and every such file shows as modified
with equal insertion and deletion counts. On a real working copy that was 3,465
each across two files under `vendorlib/` and `widgets/`.

So the order below is not a preference. Clone first and replicate the config
afterwards - the natural way to write this - **is** the bug: it checks out under
the installer's `true` and then flips the switch that exposes it. `git clone -c`
persists the setting into the new repository *and* has it in force before the
first file is written, which is the only ordering where the bytes on disk and
the config that reads them never disagree.

**`--no-hardlinks`.** Cloning from a local path shares the object store by
hardlink. Two working copies that share objects are two working copies where
deleting one can corrupt the other.

**`git remote set-head origin -a`, and then checked.** `git clone` writes the
*source's* current branch into `refs/remotes/origin/HEAD`, and a later
`remote set-url` does not rewrite that symref. Studio Pro reads it to label the
main line, so a working copy cloned from a checkout of `some-branch` came up in
the Branch Line Manager announcing `Main line ('some-branch')` - the branch it
was cloned from presented as the trunk. It is cosmetic in git and it is not
cosmetic to a person reading the dialog to decide what to merge into. Here the
inherited symref is deleted immediately after the clone, re-derived from the
server, and then **verified against what the server announces**. A mismatch
fails the operation; it is never reported as a warning.

## Why the destination is required and never guessed

Studio Pro names working copies `<App>-<branch>` and resolves a branch to a
folder by that name, so a stale folder from a deleted-and-recreated branch is
re-opened as if it were the branch. Nothing here can tell a good convention from
a bad one on someone else's disk, so this module takes the folder it is given,
checks it hard, and picks nothing.
"""

import os
import re
import shutil
import subprocess
import unicodedata

# Short enough that a hung query is noticed, long enough for a remote behind a
# VPN to answer.
GIT_QUICK_TIMEOUT = 120

# Clone, fetch and checkout against a real app: the checkout alone ran 12.5
# seconds for ~5,800 units on a local disk, and the fetch leaves the machine.
GIT_LONG_TIMEOUT = 3600

# Windows resolves most paths against a 260-character limit, and a Mendix
# working copy is deep. Measured on a real checkout on 2026-11-24: the longest
# path inside it ran 182 characters past the working copy root, inside the
# `node_modules` tree that a JavaScript dependency brings along
# (`javascriptsource/<lib>/actions/node_modules/...`). That is not the model and
# nothing in Studio Pro controls it - it arrives with the dependency.
#
# So the usable budget for the root is what is left of MAX_PATH after that, and
# the headroom is thinner than it looks: a root like
# `C:\Users\<name>\Mendix\<AppName>-<Branch>` already spends about 50 of it.
MAX_PATH = 260
MEASURED_DEEPEST_RELATIVE = 182
ROOT_BUDGET = MAX_PATH - MEASURED_DEEPEST_RELATIVE  # 78

# Comfortable rather than merely legal. A root at the hard budget leaves exactly
# zero for a dependency deeper than the one measured, and `npm install` inside
# `javascriptsource` is how that happens.
ROOT_COMFORTABLE = 60

# Local configuration a Mendix working copy carries that `git clone` does not
# reproduce. Copied from the source checkout rather than written from a table,
# so a machine-specific or app-specific value cannot drift - except where the
# source is silent, in which case the fallback below is what Studio Pro writes.
#
# `mendix.sprintr-project-id` is the one that is not cosmetic: it is what ties
# the working copy to the app in the portal.
REPLICATED_CONFIG = (
    "core.longpaths",
    "core.symlinks",
    "core.filemode",
    "mendix.lineendingresetdone",
    "mendix.sprintr-project-id",
)
CONFIG_FALLBACK = {
    "core.longpaths": "true",
    "core.symlinks": "false",
    "core.filemode": "false",
}

# Applied at clone time instead of after, because it has to be in force before
# the first file is written. See the header.
EOL_CONFIG_KEY = "core.autocrlf"
EOL_CONFIG_FALLBACK = "false"


class GitError(RuntimeError):
    """A git command that failed, carrying what was run and what it said."""

    def __init__(self, args, returncode, stderr):
        self.args_run = args
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f"git {' '.join(args)} exited {returncode}: {stderr}")


def _git(repo, *args, timeout=GIT_QUICK_TIMEOUT, check=True):
    """Run git and return stdout, stripped.

    `--no-pager` and `stdin=DEVNULL` are not optional under the stdio
    transport: this process's stdin is the JSON-RPC pipe the client is reading,
    and a child that inherits it and waits on it hangs the whole server rather
    than one call. `GIT_TERMINAL_PROMPT=0` is the same argument applied to
    credentials - a remote that wants a password must fail, not wait forever
    for a terminal that is not there.
    """
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    command = ["git", "--no-pager"]
    if repo is not None:
        command += ["-C", repo]
    command += list(args)
    result = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        env=environment,
    )
    stdout = result.stdout.decode(errors="replace").strip()
    stderr = result.stderr.decode(errors="replace").strip()
    if check and result.returncode != 0:
        raise GitError(list(args), result.returncode, stderr or stdout)
    return stdout


def check_download_path(path: str) -> dict:
    """Whether a folder is safe to put a working copy in.

    Two separate problems, and they fail differently, which is why both are
    checked here rather than left to the IDE to complain about:

    **Length.** Nothing refuses a long root. The checkout succeeds, and then a
    tool that walks the tree - a build, an `npm install`, a `git` operation on a
    deep file - fails on one file with a path error that names that file and not
    the root that caused it.

    **Characters outside ASCII.** The model is fine with them; the toolchain
    around it is where they bite, because a Mendix working copy is also a Java
    source tree, a node project and a git repository, each with its own idea of
    the filesystem encoding. Accented characters in a working copy *path* have
    not been measured here, so this refuses them as a conservative rule rather
    than reporting a measurement - but the same class of problem has been seen
    inside this stack, where a bullet character came back as an inverted question
    mark after a round trip through a mis-declared charset.

    Returns `ok`, `warn` or `refuse` with the reason, and never touches the disk.
    """
    path = os.path.abspath(path)
    problems, warnings = [], []

    non_ascii = sorted({c for c in path if ord(c) > 127})
    if non_ascii:
        shown = ", ".join(f"{c!r} ({unicodedata.name(c, 'unnamed')})"
                          for c in non_ascii[:5])
        problems.append(
            f"The path contains characters outside ASCII: {shown}. A working "
            "copy is a Java source tree and a node project as well as a model, "
            "and those toolchains do not agree on the filesystem encoding."
        )

    # Reserved on Windows regardless of what created them.
    illegal = sorted(set(re.findall(r'[<>:"|?*]', path[2:])))
    if illegal:
        problems.append(
            f"The path contains characters Windows reserves: {illegal}."
        )

    if len(path) > ROOT_BUDGET:
        problems.append(
            f"The path is {len(path)} characters. A working copy measured on "
            f"2026-11-24 carried a file {MEASURED_DEEPEST_RELATIVE} characters "
            f"below its root, so a root beyond {ROOT_BUDGET} pushes that file "
            f"past the {MAX_PATH}-character limit. The failure will name that "
            "file, not this path."
        )
    elif len(path) > ROOT_COMFORTABLE:
        warnings.append(
            f"The path is {len(path)} characters, within the {ROOT_BUDGET} that "
            f"fits the deepest file measured but leaving under "
            f"{ROOT_BUDGET - len(path)} to spare. One dependency deeper than "
            "that one puts it over."
        )

    if " " in path:
        warnings.append(
            "The path contains a space. Nothing here has measured a failure "
            "from it, but the build toolchain is a long chain of quoting."
        )

    if problems:
        return {"status": "refuse", "path": path, "problems": problems,
                "warnings": warnings}
    return {"status": "warn" if warnings else "ok", "path": path,
            "warnings": warnings}


# --- reading the source checkout -------------------------------------------

def remote_url(repo: str) -> str:
    """The URL the source checkout pushes to.

    Derived rather than configured, for the same reason `mprcontents/` is found
    next to the `.mpr`: two places to write the same fact is a way for them to
    disagree, and the one that disagrees here points a new working copy at
    another app.
    """
    return _git(repo, "config", "--get", "remote.origin.url")


def local_config(repo: str, keys=REPLICATED_CONFIG) -> dict:
    """The subset of local config that is set, as `{key: value}`."""
    found = {}
    for key in keys:
        value = _git(repo, "config", "--local", "--get", key, check=False)
        if value:
            found[key] = value
    return found


def announced_head(repo: str) -> str:
    """The branch the remote says is its HEAD, asked of the remote itself.

    `git ls-remote --symref origin HEAD` answers with a `ref: refs/heads/<name>`
    line. This is the authority for `origin/HEAD`; the symref `git clone` leaves
    behind is a local artefact of where the clone came from.
    """
    output = _git(repo, "ls-remote", "--symref", "origin", "HEAD",
                  timeout=GIT_LONG_TIMEOUT)
    for line in output.splitlines():
        if line.startswith("ref:"):
            ref = line.split()[1]
            if ref.startswith("refs/heads/"):
                return ref[len("refs/heads/"):]
    raise GitError(["ls-remote", "--symref", "origin", "HEAD"], 0,
                   "The remote announced no symbolic HEAD, so there is nothing "
                   "to point origin/HEAD at. Without it Studio Pro has no main "
                   "line to name.")


def remote_branches(repo: str) -> dict:
    """`{branch: sha}` for every head the remote has."""
    output = _git(repo, "ls-remote", "--heads", "origin",
                  timeout=GIT_LONG_TIMEOUT)
    heads = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            heads[parts[1][len("refs/heads/"):]] = parts[0]
    return heads


def has_metadata_note(repo: str, sha: str) -> bool | None:
    """Whether a commit carries the note Studio Pro reads for its change list.

    `None` when the note ref has not been fetched into this checkout, which is
    the usual state and is not the same answer as "no note".
    """
    if not _git(repo, "rev-parse", "--verify", "--quiet",
                "refs/notes/mx_metadata", check=False):
        return None
    note = _git(repo, "notes", "--ref=mx_metadata", "show", sha, check=False)
    return bool(note)


def estimate_size(repo: str) -> int:
    """Bytes a clone of this repository is likely to need.

    `git count-objects -vH` reports the packed size without walking the tree,
    which matters because walking a working copy of this size is seconds of
    stat calls for a number only needed to compare against free space. The
    checkout is counted as roughly the same again, plus a margin.
    """
    output = _git(repo, "count-objects", "-v")
    packed = 0
    for line in output.splitlines():
        if line.startswith("size-pack:") or line.startswith("size:"):
            # Reported in KiB by the non-human form.
            packed += int(line.split(":")[1].strip()) * 1024
    return int(packed * 2.5)


def working_copies_on_branch(directory: str, branch: str,
                             ignoring: str = None) -> list:
    """Checkouts under `directory` already sitting on `branch`.

    Reported rather than refused. Studio Pro resolves a branch to a folder by
    name and reuses what it finds, so two checkouts of one branch is a state
    worth knowing about - someone edits one and commits from the other - but it
    is a legitimate thing to want and nothing here is damaged by it.
    """
    found = []
    if not os.path.isdir(directory):
        return found
    for entry in sorted(os.listdir(directory)):
        candidate = os.path.join(directory, entry)
        if not os.path.isdir(os.path.join(candidate, ".git")):
            continue
        if ignoring and os.path.abspath(candidate) == os.path.abspath(ignoring):
            continue
        current = _git(candidate, "rev-parse", "--abbrev-ref", "HEAD",
                       check=False)
        if current == branch:
            found.append(candidate)
    return found


# --- the plan ---------------------------------------------------------------

def plan(source_repo: str, branch: str, destination: str) -> dict:
    """Everything that can be decided without writing anything.

    Returns `problems` (each one a refusal), `warnings` (each one something to
    read) and `state`, which is the pair of facts the apply step re-checks: the
    commit this was planned against, and the destination still being absent.

    **Ordered cheapest first, and it stops.** Everything decidable from the
    arguments and the local disk is decided before the first query leaves the
    machine, so a destination that cannot work is refused instantly instead of
    after a round trip to a server behind a VPN. `branch_lines.py` makes the
    same call about putting a modal on someone's screen and then telling them
    the name was invalid - wrong order, same reason.
    """
    problems, warnings, facts = [], [], {}
    destination = os.path.abspath(destination)

    def answer():
        return {"problems": problems, "warnings": warnings,
                "destination": destination, "facts": facts,
                "state": {"sha": facts.get("sha"), "destination": destination}}

    path_check = check_download_path(destination)
    problems.extend(path_check.get("problems", []))
    warnings.extend(path_check.get("warnings", []))

    if os.path.exists(destination):
        problems.append(
            f"{destination} already exists. This never writes into a folder it "
            f"did not create: a half-populated checkout and a folder someone "
            f"else is using look the same from here."
        )
    parent = os.path.dirname(destination)
    if not os.path.isdir(parent):
        problems.append(
            f"The parent folder {parent} does not exist. Create it first - "
            f"creating directories nobody named is how a working copy ends up "
            f"somewhere nobody looks."
        )

    if not os.path.isdir(os.path.join(source_repo, ".git")):
        problems.append(f"{source_repo} is not a git working copy.")

    if problems:
        warnings.append(
            "Nothing was asked of the server: the problems above are decidable "
            "from the arguments and this disk, so the remote was not queried "
            "and the branch has not been checked to exist."
        )
        return answer()

    try:
        facts["remote_url"] = remote_url(source_repo)
    except GitError:
        problems.append(
            f"{source_repo} has no 'origin' remote, so there is no server to "
            f"take the branch from."
        )
        return answer()

    try:
        heads = remote_branches(source_repo)
    except (GitError, subprocess.TimeoutExpired) as e:
        problems.append(
            f"The remote did not answer, so nothing about {branch!r} could be "
            f"confirmed and nothing was written: {e}"
        )
        return answer()

    if branch not in heads:
        close = sorted(h for h in heads if branch.lower() in h.lower())
        problems.append(
            f"The remote has no branch called {branch!r}. It has "
            f"{len(heads)} branches"
            + (f"; closest by name: {', '.join(close[:8])}." if close else ".")
        )
    else:
        facts["sha"] = heads[branch]
        note = has_metadata_note(source_repo, heads[branch])
        facts["metadata_note"] = note
        if note is False:
            warnings.append(
                f"The head of {branch!r} carries no refs/notes/mx_metadata "
                f"note. Studio Pro reads that note for a commit's change list "
                f"and the build service reads it to package a revision, so a "
                f"commit made outside the IDE shows up with nothing to list "
                f"and does not build. The checkout is unaffected."
            )

    try:
        facts["announced_head"] = announced_head(source_repo)
    except (GitError, subprocess.TimeoutExpired) as e:
        problems.append(
            f"The remote announced no default branch, so origin/HEAD cannot be "
            f"set from it and Studio Pro would label the main line from "
            f"whatever the clone inherited. That is the mislabelling this "
            f"refuses to produce: {e}"
        )

    facts["objects_local"] = bool(
        _git(source_repo, "rev-parse", "--verify", "--quiet",
             f"refs/remotes/origin/{branch}", check=False)
    )
    if not facts["objects_local"]:
        warnings.append(
            f"The source checkout has no origin/{branch}, so the objects for "
            f"it come over the network rather than off this disk. It shares "
            f"nearly all its history with what is being cloned, so the "
            f"transfer is small - but it is not zero and it needs the remote."
        )

    facts["source_config"] = local_config(source_repo)
    missing = [k for k in REPLICATED_CONFIG if k not in facts["source_config"]]
    if "mendix.sprintr-project-id" in missing:
        warnings.append(
            "The source checkout has no mendix.sprintr-project-id, so the new "
            "one will not have it either. That setting is what ties a working "
            "copy to its app in the portal."
        )

    try:
        needed = estimate_size(source_repo)
        free = shutil.disk_usage(parent if os.path.isdir(parent)
                                 else source_repo).free
        facts["estimated_bytes"] = needed
        facts["free_bytes"] = free
        if free < needed:
            problems.append(
                f"Roughly {needed // (1024 ** 2)} MB is needed and "
                f"{free // (1024 ** 2)} MB is free on that volume."
            )
    except (GitError, OSError):
        pass

    siblings = working_copies_on_branch(parent, branch, ignoring=destination)
    if siblings:
        facts["other_checkouts"] = siblings
        warnings.append(
            f"There is already a checkout on {branch!r}: "
            f"{', '.join(siblings)}. Studio Pro resolves a branch to a folder "
            f"by name and reuses what it finds, so two of them is a state to "
            f"keep in mind - edits in one are invisible to the other until a "
            f"commit."
        )

    return answer()


# --- the sequence -----------------------------------------------------------

def create(source_repo: str, branch: str, destination: str,
           facts: dict) -> dict:
    """Clone, point at the server, check out, and make the config honest.

    Returns the steps that ran. Raises `GitError` with everything up to the
    failure attached, because a partly built checkout is a folder someone has
    to be told about by name - this never deletes one, on the same grounds that
    every other rollback in this repository is documented rather than offered.
    """
    destination = os.path.abspath(destination)
    steps = []

    def step(label, run):
        output = run()
        steps.append({"step": label, "output": output[:400]})
        return output

    url = facts["remote_url"]
    eol = facts.get("source_config", {}).get(
        EOL_CONFIG_KEY, EOL_CONFIG_FALLBACK)

    try:
        # `-c` here and not `config` afterwards: it persists into the new
        # repository *and* is in force before a single file is written, which
        # is the whole point. See the header.
        step("clone", lambda: _git(
            None, "clone", "-c", f"{EOL_CONFIG_KEY}={eol}",
            "--no-hardlinks", "--no-checkout", source_repo, destination,
            timeout=GIT_LONG_TIMEOUT))

        # The clone copied the source's own `refs/remotes/origin/HEAD`, which
        # names a branch of a different checkout. Wrong is worse than absent:
        # removed now, re-derived from the server below, and verified after.
        step("drop inherited origin/HEAD", lambda: _git(
            destination, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD",
            check=False))

        step("point origin at the server", lambda: _git(
            destination, "remote", "set-url", "origin", url))
        step("fetch", lambda: _git(
            destination, "fetch", "origin", "--prune",
            timeout=GIT_LONG_TIMEOUT))
        step("checkout", lambda: _git(
            destination, "checkout", "-B", branch, f"origin/{branch}",
            timeout=GIT_LONG_TIMEOUT))
        step("track", lambda: _git(
            destination, "branch", f"--set-upstream-to=origin/{branch}",
            branch))

        # The clone also brought the source's checked-out branch along as a
        # local ref. Left behind it is a second branch nobody asked for,
        # pointing at history this checkout is not for.
        stale = [b for b in _git(
            destination, "for-each-ref", "--format=%(refname:short)",
            "refs/heads").splitlines() if b and b != branch]
        for name in stale:
            step(f"drop inherited branch {name}", lambda n=name: _git(
                destination, "branch", "-D", n))

        step("set origin/HEAD from the server", lambda: _git(
            destination, "remote", "set-head", "origin", "-a",
            timeout=GIT_LONG_TIMEOUT))

        config = dict(CONFIG_FALLBACK)
        config.update(facts.get("source_config", {}))
        for key, value in sorted(config.items()):
            if key == EOL_CONFIG_KEY:
                continue
            step(f"config {key}", lambda k=key, v=value: _git(
                destination, "config", "--local", k, v))
    except (GitError, subprocess.TimeoutExpired) as e:
        raise GitError(
            getattr(e, "args_run", ["?"]), getattr(e, "returncode", -1),
            f"{e}\n\nSteps that ran: "
            f"{', '.join(s['step'] for s in steps) or 'none'}. "
            f"{destination} is a partly built checkout and was left in place "
            f"rather than deleted; remove it before running this again."
        ) from e

    return {"steps": steps, "destination": destination}


# --- the acceptance test ----------------------------------------------------

def verify_working_copy(destination: str, branch: str, facts: dict) -> list:
    """Every check that decides whether this checkout is usable.

    Run after `create`, and a failure here fails the operation. These are not
    reassurance: `git status` being empty is what catches the line-ending
    rewrite, and the `origin/HEAD` check is what catches the main line being
    labelled with the branch this was cloned from.
    """
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    head = _git(destination, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    check("HEAD is the branch asked for", head == branch,
          f"HEAD is on {head!r}")

    local = _git(destination, "rev-parse", "HEAD", check=False)
    remote_ref = _git(destination, "rev-parse", f"refs/remotes/origin/{branch}",
                      check=False)
    check("HEAD matches origin/" + branch, local and local == remote_ref,
          f"{local[:12]} against {remote_ref[:12]}")

    if facts.get("sha"):
        check("HEAD is the commit the plan named", local == facts["sha"],
              f"planned {facts['sha'][:12]}, got {local[:12]}")

    # The one the user asked never to see again. Checked against what the
    # server announces, not against a guess, and failing rather than warning.
    symref = _git(destination, "symbolic-ref", "refs/remotes/origin/HEAD",
                  check=False)
    expected = f"refs/remotes/origin/{facts.get('announced_head', '')}"
    check("origin/HEAD is the server's default branch",
          bool(facts.get("announced_head")) and symref == expected,
          f"origin/HEAD is {symref or 'unset'!r}, the server announces "
          f"{facts.get('announced_head')!r}. Studio Pro reads this to label "
          f"the main line in the Branch Line Manager.")

    others = _git(destination, "for-each-ref", "--format=%(refname:short)",
                  "refs/heads", check=False).splitlines()
    check("no branch left over from the clone",
          [b for b in others if b] == [branch],
          f"local branches: {', '.join(b for b in others if b) or 'none'}")

    status = _git(destination, "status", "--porcelain", check=False)
    dirty = [line for line in status.splitlines() if line.strip()]
    check("the checkout is clean", not dirty,
          f"{len(dirty)} path(s) already modified"
          + (f", first: {dirty[0]}" if dirty else "")
          + ". A fresh checkout that is dirty is a line-ending rewrite, not an "
            "edit.")

    mprs = [f for f in os.listdir(destination) if f.lower().endswith(".mpr")] \
        if os.path.isdir(destination) else []
    check("there is a .mpr", len(mprs) == 1,
          f"found {mprs or 'none'}")

    contents = os.path.join(destination, "mprcontents")
    units = 0
    if os.path.isdir(contents):
        for _, _, files in os.walk(contents):
            units += sum(1 for f in files if f.endswith(".mxunit"))
    check("mprcontents/ holds units", units > 0, f"{units} unit file(s)")

    config = local_config(destination, REPLICATED_CONFIG + (EOL_CONFIG_KEY,))
    wanted = dict(CONFIG_FALLBACK)
    wanted[EOL_CONFIG_KEY] = facts.get("source_config", {}).get(
        EOL_CONFIG_KEY, EOL_CONFIG_FALLBACK)
    wanted.update(facts.get("source_config", {}))
    wrong = {k: (config.get(k), v) for k, v in wanted.items()
             if (config.get(k) or "").lower() != (v or "").lower()}
    check("local config replicated", not wrong,
          "; ".join(f"{k} is {got!r}, expected {want!r}"
                    for k, (got, want) in wrong.items()) or "all set")

    return checks
