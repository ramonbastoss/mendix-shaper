"""Put a branch of the Team Server on disk as a new working copy.

Three decisions shape this adapter, and each is made somewhere else:

**The destination is an argument, never a derivation.** Studio Pro names
working copies `<App>-<branch>` and resolves a branch to a folder by that name,
so folder naming is a convention that already exists on the machine and this
server has no business inventing a second one. `engine/branch_lines.py` made
the same call about the IDE's download dialog and the reason has not changed:
it does not pick a folder on anyone's behalf.

**The source is another checkout, not the server.** A clone from a local path
copies the object store off this disk - 1.7 seconds measured, against minutes
over a VPN for the same history - and the fetch afterwards only has to collect
what that checkout was missing. The server is still the authority for which
commit the branch is on; the local copy is only where the bytes come from.

**Dry run first, same two-step as the editing tools.** What `expect_state`
guards here is not a unit's hash but the pair of facts the plan was built on:
the commit the branch was on when it was read, and the destination still being
absent. A plan reviewed against one commit and applied against another is a
checkout nobody looked at.

Unlike every tool that writes to the model, this one does **not** need Studio
Pro closed. It reads the source checkout's `.git` and writes somewhere else
entirely; what the IDE is holding in memory is not involved.
"""

import os

from engine import working_copies
from tools._utils import (mx_path, project_key_for, project_root,
                          project_taken, register_project, require_mpr,
                          resolve_project)


def _registration(destination: str, register_as: str = None) -> dict:
    folder = os.path.basename(os.path.abspath(destination))
    return {"key": register_as or project_key_for(folder), "name": folder}


def download_branch(branch: str, to: str, source_project: str = None,
                    register: bool = True, register_as: str = None,
                    dry_run: bool = True, expect_state: dict = None) -> dict:
    """Rehearse or perform the checkout."""
    try:
        key, proj = resolve_project(source_project)
        mpr = require_mpr(proj, key)
        source = project_root(mpr)
        exe = mx_path(proj)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}

    if not branch or not branch.strip():
        return {"success": False, "error": "A branch name is required."}
    if not to or not to.strip():
        return {
            "success": False,
            "error": (
                "A destination folder is required. This does not derive one: "
                "Studio Pro resolves a branch to a folder by name and the "
                "convention for that is already on your disk, so a folder "
                "invented here is a second convention competing with it."
            ),
        }

    rehearsal = working_copies.plan(source, branch, to)
    destination = rehearsal["destination"]
    facts = rehearsal["facts"]
    problems = list(rehearsal["problems"])
    registration = _registration(destination, register_as)

    if register:
        taken = project_taken(registration["key"])
        if taken:
            problems.append(
                f"projects.json already has an entry called "
                f"{registration['key']!r}, pointing at {taken}. Pass "
                f"register_as with a different key, or register=false. The "
                f"collision is reported now rather than after the checkout "
                f"exists, because an entry that moves under a tool is how a "
                f"later call writes to a different app than the one it named."
            )

    answer = {
        "success": not problems,
        "source_project": key,
        "branch": branch,
        "destination": destination,
        "remote": facts.get("remote_url"),
        "commit": facts.get("sha"),
        "main_line": facts.get("announced_head"),
        "objects_already_local": facts.get("objects_local"),
        "warnings": rehearsal["warnings"],
        "problems": problems,
        "applied": False,
    }
    if register:
        answer["would_register_as"] = registration["key"]

    if problems:
        answer["error"] = (
            f"{len(problems)} problem(s), so nothing was written. "
            + " ".join(problems)
        )
        return answer

    if dry_run:
        return {
            **answer,
            "state": rehearsal["state"],
            "next": (
                "Nothing was written. Read the warnings, then call again with "
                "dry_run=false and state passed back as expect_state, which "
                "refuses if the branch moved or the folder appeared in the "
                "meantime."
            ),
        }

    if not expect_state:
        return {
            **answer,
            "success": False,
            "error": (
                "Writing needs expect_state, which comes from the dry run's "
                "'state'. Without it this would clone whatever the branch "
                "points at now rather than the commit that was reviewed."
            ),
        }
    moved = _state_mismatch(expect_state, rehearsal["state"])
    if moved:
        return {
            **answer,
            "success": False,
            "error": moved,
        }

    try:
        built = working_copies.create(source, branch, destination, facts)
    except Exception as e:                           # noqa: BLE001 - reported
        return {**answer, "success": False, "applied": False, "error": str(e)}

    checks = working_copies.verify_working_copy(destination, branch, facts)
    failed = [c for c in checks if not c["ok"]]

    registered = None
    if register and not failed:
        found = [f for f in os.listdir(destination)
                 if f.lower().endswith(".mpr")]
        try:
            registered = register_project(
                registration["key"], registration["name"],
                os.path.join(destination, found[0]), exe)
        except (ValueError, FileNotFoundError, IndexError) as e:
            answer["warnings"] = answer["warnings"] + [
                f"The checkout is good but it was not added to projects.json: "
                f"{e}"
            ]

    result = {
        **answer,
        "applied": True,
        "success": not failed,
        "steps": [s["step"] for s in built["steps"]],
        "checks": checks,
        "registered": registered,
    }
    if failed:
        result["error"] = (
            f"The checkout was created at {destination} and "
            f"{len(failed)} check(s) failed, so it is not being reported as "
            f"usable: "
            + "; ".join(f"{c['check']} ({c['detail']})" for c in failed)
            + ". It was left in place rather than deleted. Nothing was added "
              "to projects.json."
        )
        return result

    result["next"] = (
        f"Open it in Studio Pro. The Branch Line Manager should name "
        f"{facts.get('announced_head')!r} as the main line; if it names "
        f"anything else, that is the bug this tool checks for and the check "
        f"above passed, so say so."
    )
    return result


def _state_mismatch(expected: dict, actual: dict) -> str:
    if not isinstance(expected, dict):
        return "expect_state must be the object the dry run returned as 'state'."
    if expected.get("destination") != actual.get("destination"):
        return (
            f"The plan was for {expected.get('destination')!r} and this call "
            f"names {actual.get('destination')!r}. Rehearse the folder that is "
            f"going to be used."
        )
    if expected.get("sha") != actual.get("sha"):
        return (
            f"The branch moved: it was on {str(expected.get('sha'))[:12]} when "
            f"the plan was made and is on {str(actual.get('sha'))[:12]} now, "
            f"so the commit that was reviewed is not the one that would be "
            f"checked out. Run the dry run again."
        )
    return ""
