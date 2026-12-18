"""Run a project's app locally, through the Studio Pro that has it open.

Unlike every tool that writes to the model, this one needs the IDE **open**
rather than closed: it is the IDE's own `Run > Run Locally` being invoked. The
pairing with `tool_close_app` is therefore write, reopen, run - in that order.
"""

from engine import run_local
from tools._utils import current_branch, project_root, require_mpr, resolve_project


def run_app(project: str = None, wait: bool = True, timeout: int = None) -> dict:
    """Adapter: resolve the project, read its branch, hand both to the engine."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}

    try:
        result = run_local.start(
            mpr,
            git_branch=current_branch(project_root(mpr)),
            wait=wait,
            timeout=timeout or run_local.DEFAULT_READY_TIMEOUT,
        )
    except OSError as e:
        return {"success": False, "project": key, "error": str(e)}

    # `success` is about the call, not about the app - the same split
    # `tool_open_app` already makes. A timeout, a refusal and an unanswered
    # dialog are all true reports of what happened; `status` is what says
    # whether anything is serving.
    return {"success": True, "project": key, **result}
