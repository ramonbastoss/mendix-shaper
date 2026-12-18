"""Materialising a working copy, exercised against throwaway repositories.

Run it directly:

    python tests/test_working_copies.py

Prints one line per case and exits non-zero on failure, the same shape as the
other test files here - no test runner is a dependency of this repo yet.

Two halves. The first is `check_download_path`, which is pure and needs
nothing. The second builds a real bare "server", a real source checkout and
then runs the whole sequence into a real destination, which is the point: the
IDE-driven route in `engine/branch_lines.py` could never be tested this way,
and the code after its one irreversible click has still never run. Here every
step has an exit code and a temp directory.

The case that matters most is **origin/HEAD is the server's default branch,
not the source checkout's**. That is the bug this exists to make impossible:
`git clone` writes the source's current branch into `refs/remotes/origin/HEAD`,
`remote set-url` does not rewrite it, and Studio Pro reads it to label the main
line - so a checkout cloned from a feature branch announced that feature branch
as the trunk in the Branch Line Manager. The source checkout below is
deliberately left sitting on a feature branch so that a regression reproduces
the original conditions rather than a tidier version of them.
"""

import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import working_copies as wc  # noqa: E402

PASSED = FAILED = 0
WORKSPACE = None

SERVER_DEFAULT = "main"
FEATURE = "a-feature-branch"
WANTED = "the-branch-to-download"
SPRINTR_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"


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


# --- half one: the path budget, pure ----------------------------------------

ok("a short ASCII path is fine",
   wc.check_download_path(r"C:\Mendix\App-Branch")["status"] == "ok")

# Written as an escape so this file stays pure ASCII while still exercising a
# path that is not. A literal here would be a non-ASCII byte in a repository
# that is deliberately all ASCII, which is the thing the leak checker reads as
# a signal.
ok("an accented path is refused",
   wc.check_download_path(r"C:\Mendix\App-Br" + "\u00e4nch")["status"]
   == "refuse")

ok("a path past the measured budget is refused",
   wc.check_download_path("C:\\" + "d" * wc.ROOT_BUDGET)["status"] == "refuse")

ok("a path past comfortable but inside the budget only warns",
   wc.check_download_path(
       "C:\\" + "d" * (wc.ROOT_COMFORTABLE + 5))["status"] == "warn")

ok("a reserved character is refused",
   wc.check_download_path(r"C:\Mendix\App|Branch")["status"] == "refuse")

ok("a space warns rather than refusing",
   wc.check_download_path(r"C:\Mendix\App Branch")["status"] == "warn")


# --- half two: the sequence, against real repositories ----------------------

def build_world():
    """A bare server with three branches, and a checkout sitting on a feature.

    The source is left on `FEATURE` on purpose: that is what puts the wrong
    branch into the clone's `origin/HEAD` and makes the main-line check mean
    something.
    """
    global WORKSPACE
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-wc-test-")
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

    os.makedirs(os.path.join(seed, "mprcontents", "ab", "cd"))
    with open(os.path.join(seed, "App.mpr"), "wb") as f:
        f.write(b"not really a model, but it is the file that must be there")
    with open(os.path.join(seed, "mprcontents", "ab", "cd", "a-unit.mxunit"),
              "wb") as f:
        f.write(b"\x00bson would go here")
    # A text file stored with LF, which is what a blob holds. Checked out under
    # `core.autocrlf=true` it is written as CRLF, and the CRLF on disk stops
    # round-tripping the moment the config says `false` - see the autocrlf case
    # at the bottom of this file.
    with open(os.path.join(seed, "vendorlib-sbom.json"), "wb") as f:
        f.write(b'{\n  "components": []\n}\n')

    git(seed, "add", "-A")
    git(seed, "commit", "-m", "the model")
    git(seed, "remote", "add", "origin", server)
    git(seed, "push", "origin", SERVER_DEFAULT)
    for branch in (FEATURE, WANTED):
        git(seed, "branch", branch)
        git(seed, "push", "origin", branch)

    git(None, "clone", server, source)
    git(source, "checkout", FEATURE)
    git(source, "config", "--local", "core.longpaths", "true")
    git(source, "config", "--local", "core.symlinks", "false")
    git(source, "config", "--local", "core.filemode", "false")
    git(source, "config", "--local", "core.autocrlf", "false")
    git(source, "config", "--local", "mendix.lineendingresetdone", "True")
    git(source, "config", "--local", "mendix.sprintr-project-id", SPRINTR_ID)
    return server, source


try:
    git(None, "--version")
    HAVE_GIT = True
except Exception:                               # noqa: BLE001
    HAVE_GIT = False

if not HAVE_GIT:
    print("[SKIP] git is not on PATH; the sequence half did not run")
else:
    SERVER, SOURCE = build_world()
    DEST = os.path.join(WORKSPACE, "App-Wanted")

    # --- reading the source -------------------------------------------------
    ok("the remote URL is read off the source checkout",
       os.path.abspath(wc.remote_url(SOURCE)) == os.path.abspath(SERVER),
       wc.remote_url(SOURCE))

    ok("the server's announced HEAD is the server's, not the source's",
       wc.announced_head(SOURCE) == SERVER_DEFAULT,
       f"announced {wc.announced_head(SOURCE)!r}, source is on {FEATURE!r}")

    ok("every remote branch is listed",
       set(wc.remote_branches(SOURCE)) == {SERVER_DEFAULT, FEATURE, WANTED})

    ok("the Mendix-specific local config is read back",
       wc.local_config(SOURCE).get("mendix.sprintr-project-id") == SPRINTR_ID)

    ok("a commit with no mx_metadata note is reported as unknown, not absent",
       wc.has_metadata_note(SOURCE, "HEAD") is None,
       "the note ref was never fetched, which is not the same as 'no note'")

    # --- the plan -----------------------------------------------------------
    plan = wc.plan(SOURCE, WANTED, DEST)
    ok("a clean plan has no problems", not plan["problems"],
       str(plan["problems"]))
    ok("the plan names the commit it was built against",
       plan["state"]["sha"] == wc.remote_branches(SOURCE)[WANTED])

    ok("a branch the server does not have is refused",
       any("no branch called" in p
           for p in wc.plan(SOURCE, "no-such-branch", DEST)["problems"]))

    ok("an existing destination is refused",
       any("already exists" in p
           for p in wc.plan(SOURCE, WANTED, SOURCE)["problems"]))

    ok("a destination whose parent is missing is refused",
       any("does not exist" in p for p in wc.plan(
           SOURCE, WANTED, os.path.join(WORKSPACE, "nope", "deeper"))
           ["problems"]))

    # Found by a stdio handshake: a call whose destination was already refused
    # still went to the server, and a slow round trip looked like a server that
    # drops replies. Cheapest checks first, and stop.
    local_only = wc.plan(SOURCE, "no-such-branch",
                         os.path.join(WORKSPACE, "App-Feature"))
    ok("a locally refusable plan does not query the remote at all",
       any("Nothing was asked of the server" in w
           for w in local_only["warnings"])
       and not any("no branch called" in p for p in local_only["problems"]),
       str(local_only["problems"]))

    ok("another checkout on the same branch is a warning, not a refusal",
       not wc.plan(SOURCE, FEATURE,
                   os.path.join(WORKSPACE, "App-Feature-again"))["problems"]
       and any("already a checkout" in w for w in wc.plan(
           SOURCE, FEATURE,
           os.path.join(WORKSPACE, "App-Feature-again"))["warnings"]))

    # --- the sequence -------------------------------------------------------
    built = wc.create(SOURCE, WANTED, DEST, plan["facts"])
    checks = wc.verify_working_copy(DEST, WANTED, plan["facts"])
    by_name = {c["check"]: c for c in checks}

    for name, check in by_name.items():
        ok(f"verify: {name}", check["ok"], check["detail"])

    ok("the clone did not hardlink the object store",
       not os.path.exists(os.path.join(DEST, ".git", "objects", "info",
                                       "alternates")))

    ok("origin points at the server, not at the source checkout",
       os.path.abspath(wc.remote_url(DEST)) == os.path.abspath(SERVER),
       wc.remote_url(DEST))

    ok("the feature branch the source was on did not come along",
       git(DEST, "for-each-ref", "--format=%(refname:short)",
           "refs/heads").split() == [WANTED])

    ok("the upstream is set",
       git(DEST, "rev-parse", "--abbrev-ref", f"{WANTED}@{{upstream}}")
       == f"origin/{WANTED}")

    ok("sprintr-project-id came across",
       git(DEST, "config", "--local", "--get",
           "mendix.sprintr-project-id") == SPRINTR_ID)

    # --- the regression, reproduced and then caught -------------------------
    #
    # Put the symref back the way a plain clone leaves it and confirm the check
    # fails. Without this the check could be asserting nothing: a verifier that
    # has never seen the state it rejects is a verifier nobody has tested.
    git(DEST, "symbolic-ref", "refs/remotes/origin/HEAD",
        f"refs/remotes/origin/{FEATURE}")
    regressed = {c["check"]: c for c in
                 wc.verify_working_copy(DEST, WANTED, plan["facts"])}
    ok("origin/HEAD pointing at the source's branch FAILS the check",
       not regressed["origin/HEAD is the server's default branch"]["ok"],
       "this is the Branch Line Manager mislabelling its main line")
    git(DEST, "remote", "set-head", "origin", "-a")

    # --- the line-ending rewrite, reproduced and then caught ----------------
    #
    # This is the wrong order written out: check out under the installer's
    # `core.autocrlf=true`, then replicate the source's config afterwards. The
    # checkout itself is clean - git round-trips CRLF on disk against an LF blob
    # quite happily - and it is the *second* step, the one that looks like
    # tidying up, that puts 3,465 phantom modifications in `git status`.
    #
    # Worth having as a case because the intuition is backwards: nothing goes
    # wrong at the moment the files are written, so a test that only looked
    # right after the clone would have passed.
    DIRTY = os.path.join(WORKSPACE, "App-Dirty")
    git(None, "clone", "-c", "core.autocrlf=true", "--no-hardlinks",
        "--no-checkout", SOURCE, DIRTY)
    git(DIRTY, "remote", "set-url", "origin", SERVER)
    git(DIRTY, "fetch", "origin", "--prune")
    git(DIRTY, "checkout", "-B", WANTED, f"origin/{WANTED}")
    ok("checking out under autocrlf=true is clean until the config is fixed",
       not git(DIRTY, "status", "--porcelain"),
       "this is why the naive ordering looks like it works")

    git(DIRTY, "config", "--local", "core.autocrlf", "false")
    dirty_checks = {c["check"]: c for c in
                    wc.verify_working_copy(DIRTY, WANTED, plan["facts"])}
    ok("replicating core.autocrlf AFTER the checkout FAILS the clean check",
       not dirty_checks["the checkout is clean"]["ok"],
       dirty_checks["the checkout is clean"]["detail"])

    ok("the real sequence puts core.autocrlf in force before the checkout",
       git(DEST, "config", "--local", "--get", "core.autocrlf").lower()
       == "false" and not git(DEST, "status", "--porcelain"))

    # --- refusing to write into a folder it did not create ------------------
    raises("create into an existing folder is refused by the plan, not by git",
           lambda: wc.create(SOURCE, WANTED, DEST, plan["facts"]), True)

if WORKSPACE:
    shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
