"""Creating a branch line, exercised against throwaway repositories.

Run it directly:

    python tests/test_team_server.py

Prints one line per case and exits non-zero on failure, the same shape as the
other test files here - no test runner is a dependency of this repo yet.

Two halves. The first is `check_branch_name`, which needs only git's own
`check-ref-format`. The second builds a real bare "server" with real
`refs/notes/mx_metadata` notes on it, a real source checkout, and then creates
branch lines on it for real. That is the whole argument for the git route: the
IDE-driven route in `engine/branch_lines.py` could never be tested this way, and
the code after its one irreversible click has still never run.

**The case this file exists for is "a push onto a name that exists moves it".**
That is not a hypothetical - measured on 2026-12-09, `git push origin
<sha>:refs/heads/<name>` onto a branch somebody else is working on fast-forwards
it and exits zero. It is reproduced here twice: once as the plan refusing the
name, and once with the plan bypassed entirely, so that the lease on the push is
shown to be what actually stops it rather than the check that comes first.
"""

import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import team_server as ts  # noqa: E402
from engine import working_copies as wc  # noqa: E402

PASSED = FAILED = 0
WORKSPACE = None

SERVER_DEFAULT = "main"
FEATURE = "a-feature-branch"
NOTE = '{"BranchName":"main","ModelerVersion":"10.24.13","ModelChanges":[]}'


def ok(title, condition, detail=""):
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f"[PASS] {title}")
    else:
        FAILED += 1
        print(f"[FAIL] {title}")
        if detail:
            print(f"       {detail}")


def raises(title, fn, expect_error):
    try:
        fn()
        raised, message = False, ""
    except Exception as exc:                   # noqa: BLE001 - that is the assertion
        raised, message = True, str(exc)
    ok(title, raised == expect_error,
       f"expected {'an error' if expect_error else 'none'}, "
       f"got {'an error' if raised else 'none'}: {message[:200]}")


def git(repo, *args):
    return wc._git(repo, *args)


# --- half one: the name, pure apart from git's own rule ----------------------

ok("an ordinary name is accepted",
   ts.check_branch_name("TEAM-aliceFeature")["status"] == "ok")

ok("an empty name is refused",
   ts.check_branch_name("   ")["status"] == "refuse")

for bad, why in [("com espaco", "a space"), ("tem~til", "a tilde"),
                 ("a..b", "a double dot"), ("-leading-hyphen", "a leading -"),
                 ("ends.lock", "a .lock suffix")]:
    ok(f"git refuses {why}",
       ts.check_branch_name(bad)["status"] == "refuse",
       f"{bad!r} came back {ts.check_branch_name(bad)['status']!r}")

# Written as an escape so this file stays pure ASCII while still exercising a
# name that is not. A literal here would be a non-ASCII byte in a repository
# that is deliberately all ASCII, which is the thing the leak checker reads as
# a signal.
ok("an accented name warns rather than refusing, because git accepts it",
   ts.check_branch_name("branch-ca" + "\u00e7" + "a")["status"] == "warn",
   "the warning is about the working copy folder it implies, not about git")

ok("a slash warns rather than refusing",
   ts.check_branch_name("feature/thing")["status"] == "warn")


# --- half two: the sequence, against real repositories -----------------------

def build_world():
    """A bare server with two branches, notes on some commits, and a checkout.

    Three commits on `main`, and the note is deliberately attached to only two
    of them: the head carries one, and the middle commit does not. That is what
    makes the `at_commit` case able to show a missing note as a warning rather
    than having to assert its absence from a repository where no note exists at
    all.
    """
    global WORKSPACE
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-ts-test-")
    server = os.path.join(WORKSPACE, "server.git")
    seed = os.path.join(WORKSPACE, "seed")
    source = os.path.join(WORKSPACE, "App-Feature")

    git(None, "init", "--bare", "-b", SERVER_DEFAULT, server)
    git(None, "init", "-b", SERVER_DEFAULT, seed)
    # Not an address. git accepts any string here, and a repository that is
    # scanned for leaked contact details is better off without a shape that
    # has to be triaged as a false positive every time.
    git(seed, "config", "user.email", "tests")
    git(seed, "config", "user.name", "Test")

    with open(os.path.join(seed, "App.mpr"), "wb") as f:
        f.write(b"not really a model, but it is the file that must be there")
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "the model")
    first = git(seed, "rev-parse", "HEAD")
    git(seed, "notes", f"--ref={ts.NOTES_REF}", "add", "-m", NOTE, "HEAD")

    for message in ("a revision made outside the IDE", "another revision"):
        with open(os.path.join(seed, "App.mpr"), "ab") as f:
            f.write(b"\x00more")
        git(seed, "commit", "-am", message)
    middle = git(seed, "rev-parse", "HEAD~1")
    head = git(seed, "rev-parse", "HEAD")
    # Only the head gets one, so `middle` is a commit on the line with no note.
    git(seed, "notes", f"--ref={ts.NOTES_REF}", "add", "-m", NOTE, "HEAD")

    git(seed, "remote", "add", "origin", server)
    git(seed, "push", "origin", SERVER_DEFAULT)
    git(seed, "push", "origin", ts.NOTES_REF)
    git(seed, "branch", FEATURE)
    git(seed, "push", "origin", FEATURE)

    git(None, "clone", server, source)
    git(source, "checkout", FEATURE)
    return server, source, {"first": first, "middle": middle, "head": head}


try:
    git(None, "--version")
    HAVE_GIT = True
except Exception:                               # noqa: BLE001
    HAVE_GIT = False

if not HAVE_GIT:
    print("[SKIP] git is not on PATH; the sequence half did not run")
else:
    SERVER, SOURCE, SHAS = build_world()

    # --- what a fresh checkout can and cannot answer -------------------------
    ok("a clone does not bring the note ref, so the note starts unknown",
       not wc._git(SOURCE, "rev-parse", "--verify", "--quiet", ts.NOTES_REF,
                   check=False),
       "measured: git clone fetches no refs/notes/*")

    # --- a plan with no from_branch at all -----------------------------------
    #
    # It used to fall back to the branch the server announces as its default.
    # Measured on 2026-12-09 against a real Team Server: that branch was 1036
    # commits behind the line the work was on, and the branch line was created
    # off it, reporting success. The fallback is the whole failure - a default
    # that picks the wrong trunk is indistinguishable from the right answer in
    # the reply - so there is no default now.
    unnamed = ts.plan(SOURCE, "a-new-branch-line")
    ok("a plan with no from_branch is refused, not defaulted",
       any("No from_branch" in p for p in unnamed["problems"]),
       "; ".join(unnamed["problems"]) or "no problems at all")
    ok("and the refusal names the lines it could have been",
       all(any(h in p for p in unnamed["problems"]) for h in (SERVER_DEFAULT,
                                                              FEATURE)),
       "; ".join(unnamed["problems"]))
    ok("nothing was created by the refused plan",
       "a-new-branch-line" not in wc.remote_branches(SOURCE))

    # --- the plan, from a branch named out loud ------------------------------
    plan = ts.plan(SOURCE, "a-new-branch-line", from_branch=SERVER_DEFAULT)
    ok("the plan has no problems", not plan["problems"],
       "; ".join(plan["problems"]))
    ok("it branches from the branch that was named, not the checkout's",
       plan["facts"]["from_branch"] == SERVER_DEFAULT,
       f"planned from {plan['facts'].get('from_branch')!r}, source checkout "
       f"is on {FEATURE!r}")
    ok("it branches from that branch's head",
       plan["facts"]["sha"] == SHAS["head"])
    ok("the base commit's note was found, because the plan fetched the ref",
       plan["facts"]["metadata_note"] is True,
       f"notes_ref: {plan['facts'].get('notes_ref')}")
    ok("the note ref fetch is reported, not silent",
       plan["facts"]["notes_ref"]["status"] == "created",
       str(plan["facts"].get("notes_ref")))
    ok("the server accepted the rehearsal",
       plan["facts"]["rehearsal"]["ok"],
       plan["facts"]["rehearsal"]["output"])
    ok("the rehearsal created nothing on the server",
       "a-new-branch-line" not in wc.remote_branches(SOURCE),
       "a --dry-run push that left a branch behind is not a dry run")

    # --- the apply -----------------------------------------------------------
    built = ts.create(SOURCE, "a-new-branch-line", plan["facts"])
    ok("the branch is on the server at the planned commit",
       wc.remote_branches(SOURCE).get("a-new-branch-line") == SHAS["head"],
       str(built["steps"]))

    checks = {c["check"]: c for c in
              ts.verify_branch(SOURCE, "a-new-branch-line", plan["facts"])}
    ok("every acceptance check passes",
       all(c["ok"] for c in checks.values()),
       "; ".join(f"{k}: {v['detail']}" for k, v in checks.items()
                 if not v["ok"]))
    ok("the borrowed checkout was left on the branch it was found on",
       git(SOURCE, "rev-parse", "--abbrev-ref", "HEAD") == FEATURE)

    # --- THE case: a name that exists ----------------------------------------
    #
    # First the plan refusing it, which is the ordinary path.
    taken = ts.plan(SOURCE, "a-new-branch-line", from_branch=SERVER_DEFAULT)
    ok("a name already on the server is refused by the plan",
       any("already has a branch line" in p for p in taken["problems"]),
       "; ".join(taken["problems"]))

    # Then with the plan bypassed, to show the lease is what stops it rather
    # than the check that happens to run first. `facts` is hand-built here on
    # purpose: this is the call a race would make, where the name was free when
    # it was checked and taken by the time it was pushed.
    #
    # It has to be a FAST-FORWARD to be worth testing. A push that would move a
    # branch backwards is refused by git on its own, so a case built that way
    # passes whether the lease is there or not - which is a test that proves
    # nothing about the guard. The hazard measured on 2026-12-09 is the forward
    # direction: it is accepted, it exits zero, and it silently takes over a
    # branch line somebody else is working on.
    git(SOURCE, "push", "origin", f"{SHAS['first']}:refs/heads/a-line-behind")
    raises("the lease refuses a fast-forward onto a name that exists",
           lambda: ts.create(SOURCE, "a-line-behind",
                             {"sha": SHAS["head"]}), True)
    ok("and that branch did not move",
       wc.remote_branches(SOURCE)["a-line-behind"] == SHAS["first"],
       f"should still be {SHAS['first'][:12]}, is "
       f"{wc.remote_branches(SOURCE)['a-line-behind'][:12]}")

    # The control, so the guard is not trusted on the strength of a comment:
    # the identical push WITHOUT the lease is accepted.
    moved = subprocess.run(
        ["git", "-C", SOURCE, "push", "origin",
         f"{SHAS['head']}:refs/heads/a-line-behind"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    ok("without the lease, that same push succeeds and moves the branch",
       moved.returncode == 0
       and wc.remote_branches(SOURCE)["a-line-behind"] == SHAS["head"],
       f"exit {moved.returncode}: "
       f"{moved.stderr.decode(errors='replace').strip()[:200]}")

    # --- from a branch the server does not have ------------------------------
    missing = ts.plan(SOURCE, "another-line", from_branch="no-such-branch")
    ok("an unknown from_branch is refused",
       any("no branch line called" in p for p in missing["problems"]),
       "; ".join(missing["problems"]))

    # --- at_commit -----------------------------------------------------------
    older = ts.plan(SOURCE, "from-an-older-revision", from_branch=SERVER_DEFAULT,
                    at_commit=SHAS["middle"])
    ok("branching from an older revision of the line is allowed",
       not older["problems"], "; ".join(older["problems"]))
    ok("and it says out loud that it is behind the head",
       older["facts"]["at_head_of_branch"] is False
       and any("behind the head" in w for w in older["warnings"]))
    ok("a base commit with no note is a warning, not a refusal",
       older["facts"]["metadata_note"] is False
       and any("carries no" in w for w in older["warnings"]),
       "; ".join(older["warnings"]))

    unknown = ts.plan(SOURCE, "from-nowhere", from_branch=SERVER_DEFAULT,
                      at_commit="0" * 40)
    ok("an at_commit this checkout does not have is refused",
       any("not a commit this checkout has" in p for p in unknown["problems"]),
       "; ".join(unknown["problems"]))

    # A commit that exists but belongs to no line of the server's.
    git(SOURCE, "config", "user.email", "tests")
    git(SOURCE, "config", "user.name", "Test")
    git(SOURCE, "checkout", "-q", "-b", "local-only", SHAS["first"])
    with open(os.path.join(SOURCE, "App.mpr"), "ab") as f:
        f.write(b"\x00local work")
    git(SOURCE, "commit", "-am", "never pushed")
    orphan = git(SOURCE, "rev-parse", "HEAD")
    git(SOURCE, "checkout", "-q", FEATURE)

    off_line = ts.plan(SOURCE, "off-the-line", from_branch=SERVER_DEFAULT,
                       at_commit=orphan)
    ok("an at_commit that is not an ancestor of the line is refused",
       any("not an ancestor" in p for p in off_line["problems"]),
       "; ".join(off_line["problems"]))
    ok("nothing was pushed for it either",
       "off-the-line" not in wc.remote_branches(SOURCE))

    # --- the arguments alone -------------------------------------------------
    nowhere = ts.plan(os.path.join(WORKSPACE, "not-a-repo"), "whatever")
    ok("a source that is not a git working copy is refused without a query",
       any("not a git working copy" in p for p in nowhere["problems"])
       and any("Nothing was asked of the server" in w
               for w in nowhere["warnings"]),
       "; ".join(nowhere["problems"]))

    bad_name = ts.plan(SOURCE, "has a space")
    ok("a malformed name is refused before the remote is touched",
       bad_name["problems"]
       and any("Nothing was asked of the server" in w
               for w in bad_name["warnings"]),
       "; ".join(bad_name["problems"]))

if WORKSPACE:
    shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
