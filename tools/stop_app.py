"""Stop a project's local run, through the same Run menu that started it.

Separate from `run_app` for the same reason `close_app` is separate from
`open_app`: they are two operations with two different preconditions, and a
single tool with a direction argument hides which one is about to happen.
"""

from engine import run_local
from tools._utils import current_branch, project_root, require_mpr, resolve_project


def stop_app(project: str = None) -> dict:
    """Adapter: resolve the project, read its branch, hand both to the engine."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}

    try:
        result = run_local.stop(mpr, git_branch=current_branch(project_root(mpr)))
    except OSError as e:
        return {"success": False, "project": key, "error": str(e)}

    return {"success": True, "project": key, **result}
