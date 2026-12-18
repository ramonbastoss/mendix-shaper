"""Create a branch line on the Team Server.

Three decisions shape this adapter, and the first two are made elsewhere:

**It creates a branch and stops.** It does not put a working copy on disk.
`tool_download_branch` does that, it already exists, and one call that creates a
ref on a server and then clones a repository is a call with no atomic failure to
report - the branch would exist and the reply would be about a checkout that
does not.

**Dry run first, same two-step as every other writing tool here.** What
`expect_state` guards is the pair of facts the plan was built on: the commit the
branch would start at, and the name still being free. Unlike the editing tools,
the apply does not rely on that guard alone - the push itself carries a lease
asserting the ref does not exist, so the server refuses a name taken in the
meantime even if nothing here noticed.

**The source checkout is borrowed, not changed.** It is where the remote URL
comes from and where git runs; its HEAD and its branch are recorded before the
push and checked afterwards. The one thing the operation does write into it is
the `refs/notes/mx_metadata` ref, fetched so that the base commit's note can be
read at all, and the reply says when that happened.

Unlike every tool that writes to the model, this one does **not** need Studio
Pro closed. It writes a ref on a server; what the IDE holds in memory is not
involved.
"""

from engine import team_server
from tools._utils import (project_root, require_mpr, resolve_project)


def create_branch(name: str, from_branch: str = None, at_commit: str = None,
                  source_project: str = None, dry_run: bool = True,
                  expect_state: dict = None) -> dict:
    """Rehearse or perform the creation."""
    try:
        key, proj = resolve_project(source_project)
        mpr = require_mpr(proj, key)
        source = project_root(mpr)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}

    rehearsal = team_server.plan(source, name, from_branch, at_commit)
    facts = rehearsal["facts"]
    problems = list(rehearsal["problems"])

    answer = {
        "success": not problems,
        "source_project": key,
        "branch": name,
        "from_branch": facts.get("from_branch"),
        "commit": facts.get("sha"),
        "at_head_of_branch": facts.get("at_head_of_branch"),
        "main_line": facts.get("announced_head"),
        "remote": facts.get("remote_url"),
        "metadata_note": facts.get("metadata_note"),
        "notes_ref": facts.get("notes_ref"),
        "warnings": rehearsal["warnings"],
        "problems": problems,
        "applied": False,
    }
    if facts.get("note_branch_name"):
        answer["note_branch_name"] = facts["note_branch_name"]

    if problems:
        answer["error"] = (
            f"{len(problems)} problem(s), so nothing was created. "
            + " ".join(problems)
        )
        return answer

    if dry_run:
        return {
            **answer,
            "rehearsal": facts.get("rehearsal"),
            "state": rehearsal["state"],
            "next": (
                "Nothing was created. The server was asked whether it would "
                "accept this exact push and said yes. Read the warnings, then "
                "call again with dry_run=false and state passed back as "
                "expect_state."
            ),
        }

    if not expect_state:
        return {
            **answer,
            "success": False,
            "error": (
                "Writing needs expect_state, which comes from the dry run's "
                "'state'. Without it this would branch from whatever the "
                "source branch points at now rather than the commit that was "
                "reviewed."
            ),
        }
    moved = _state_mismatch(expect_state, rehearsal["state"])
    if moved:
        return {**answer, "success": False, "error": moved}

    try:
        built = team_server.create(source, name, facts)
    except Exception as e:                           # noqa: BLE001 - reported
        return {**answer, "success": False, "applied": False, "error": str(e)}

    checks = team_server.verify_branch(source, name, facts)
    failed = [c for c in checks if not c["ok"]]

    result = {
        **answer,
        "applied": True,
        "success": not failed,
        "steps": [s["step"] for s in built["steps"]],
        "checks": checks,
    }
    if failed:
        result["error"] = (
            f"The push reported success and {len(failed)} check(s) failed "
            f"afterwards, so the branch line is not being reported as usable: "
            + "; ".join(f"{c['check']} ({c['detail']})" for c in failed)
            + ". Nothing was undone - deleting a branch on a server is not "
              "something this does on its own initiative."
        )
        return result

    result["next"] = (
        f"The branch line exists on the server at {facts['sha'][:12]}. Nothing "
        f"is on disk: call tool_download_branch with branch={name!r} to put a "
        f"working copy there. Studio Pro instances already open will not list "
        f"it until they refresh from the server."
    )
    return result


def _state_mismatch(expected: dict, actual: dict) -> str:
    if not isinstance(expected, dict):
        return "expect_state must be the object the dry run returned as 'state'."
    if expected.get("branch") != actual.get("branch"):
        return (
            f"The plan was for a branch called {expected.get('branch')!r} and "
            f"this call names {actual.get('branch')!r}. Rehearse the name that "
            f"is going to be created."
        )
    if expected.get("sha") != actual.get("sha"):
        return (
            f"The starting commit moved: the plan was made against "
            f"{str(expected.get('sha'))[:12]} and this call would branch from "
            f"{str(actual.get('sha'))[:12]}, so the revision that was reviewed "
            f"is not the one the branch line would start at. Run the dry run "
            f"again."
        )
    if expected.get("from_branch") != actual.get("from_branch"):
        return (
            f"The plan branched from {expected.get('from_branch')!r} and this "
            f"call branches from {actual.get('from_branch')!r}."
        )
    return ""
