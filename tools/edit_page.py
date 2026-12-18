"""Edit one form: a page, a snippet, a layout, a template or a building block.

The fourth editing tool, and the second whose nodes need a selector. The
backlog predicted that cost and predicted it right - "a page's widget tree has
the same property and will want the same answer" - but only half of it came
due. A widget **has** a name: Studio Pro keeps it unique within the form and
the client publishes it as `mx-name-<name>`. Measured on one real app, all
2,685 custom widgets carry one and none is missing. So `{"name": "combobox3"}`
is an address a reviewer can read, and the machinery `tool_edit_microflow`
needed to invent for unnamed nodes is not needed again at this level.

**The half that did come due is one level down, inside the widget.** A
pluggable widget's events are not fields on it; they are entries in a property
list whose meaning lives in the widget's own definition, outside the model.
`engine.pages.repoint_action` holds the measurement that decides how an event
is addressed here and why the obvious ways do not work.

**Scope is one unit, so atomicity is free** - the same line the backlog draws
between the document editors and `rename`. Every op is a pure function from
the decoded form to a new one; not writing is the dry run.
"""

from engine import pages, storage, verify
from engine.model import Model
from tools._utils import require_mpr, resolve_project

# What this tool takes. The five unit types whose contents are a widget tree.
HANDLED = {
    "Forms$Page": "page",
    "Forms$Snippet": "snippet",
    "Forms$Layout": "layout",
    "Forms$PageTemplate": "page_template",
    "Forms$BuildingBlock": "building_block",
}

# Refused *by name*, for the reason `edit_document` gives: falling through to
# "this tool does not know that kind" is true and useless when the caller
# wanted a microflow and there is a tool for it.
ELSEWHERE = {
    "Microflows$Microflow": "tool_edit_microflow",
    "Microflows$Nanoflow": "tool_edit_microflow",
    "DomainModels$DomainModel": "tool_edit_domainmodel",
    "Constants$Constant": "tool_edit_document",
    "Enumerations$Enumeration": "tool_edit_document",
    "JsonStructures$JsonStructure": "tool_edit_document",
}


def _need(op, *keys):
    missing = [key for key in keys if op.get(key) in (None, "")]
    if missing:
        raise ValueError(
            f"Operation {op.get('op')!r} needs "
            f"{', '.join(repr(key) for key in missing)}, and "
            f"{'they were' if len(missing) > 1 else 'it was'} not given. It "
            f"was called with: {sorted(k for k in op if k != 'op')}")
    return [op[key] for key in keys]


def _find_form(model, module, name):
    """`(unit_id, document)` for one form of a module, by name."""
    found = [(unit_id, document)
             for unit_id, document in model.documents()
             if document.get("Name") == name
             and model.module_of(unit_id) == module]
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        kinds = ", ".join(sorted(d.get("$Type", "?").split("$")[-1]
                                 for _, d in found))
        raise ValueError(
            f"{module} has {len(found)} documents named {name!r} ({kinds}), "
            f"which is a model where every reference to that name is "
            f"ambiguous. Nothing is edited until that is resolved.")

    if module not in model.module_names:
        known = sorted(model.module_names)
        raise ValueError(
            f"No module named {module!r} in this app. It has {len(known)}: "
            f"{', '.join(known[:12])}{'...' if len(known) > 12 else ''}")
    here = sorted(d.get("Name") for unit_id, d in model.documents()
                  if d.get("$Type") in HANDLED
                  and model.module_of(unit_id) == module)
    near = [n for n in here if name.lower() in (n or "").lower()]
    raise ValueError(
        f"No document named {name!r} in {module}. "
        f"{'Did you mean: ' + ', '.join(near[:8]) + '. ' if near else ''}"
        f"{module} has {len(here)} form(s)"
        f"{': ' + ', '.join(here[:12]) if here and not near else ''}"
        f"{'...' if len(here) > 12 else ''}")


def _kind_of(document, module, name):
    kind = document.get("$Type", "")
    if kind in HANDLED:
        return HANDLED[kind]
    if kind in ELSEWHERE:
        raise ValueError(
            f"{module}.{name} is a {kind.split('$')[-1]}, which this tool "
            f"does not edit. {ELSEWHERE[kind]} is the tool that takes it.")
    raise ValueError(
        f"{module}.{name} is a {kind.split('$')[-1] or '?'}. This tool edits "
        f"the documents whose contents are a tree of widgets - "
        f"{', '.join(sorted(HANDLED.values()))} - and that is not one of them.")


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------

def _op_repoint_action(document, op, context):
    """`{where, from, to}` - make an event call something else."""
    where, call_from, call_to = _need(op, "where", "from", "to")
    if not isinstance(call_to, str):
        raise ValueError(f"'to' is a qualified name - MyModule.MyNanoflow - "
                         f"and this is a {type(call_to).__name__}.")
    if "." not in call_to:
        call_to = f"{context['module']}.{call_to}"

    # 🔴 The quiet half. A widget holds the thing it calls as a plain string,
    # and nothing resolves it until somebody opens the screen. A misspelling
    # here is an event that does nothing - and unlike a broken microflow call,
    # the page still renders, so the first report of it is a user saying the
    # field stopped reacting.
    # 🔑 Checked against `document`, not `microflow`. The microflow index holds
    # only `Microflows$Microflow` and `Microflows$Rule` - a **nanoflow is not
    # in it** - and an onChange calls a nanoflow more often than anything else,
    # so the narrower index would refuse the commonest correct call.
    model = context["model"]
    if not model.resolve(call_to, "document"):
        raise ValueError(
            f"Nothing in this app is named {call_to!r}. An event holds a "
            f"qualified name as a string, so this would be a widget that "
            f"calls nothing - and the screen still renders.")
    return pages.repoint_action(document, where, call_from, call_to)


def _op_set_visibility(document, op, context):
    """`{where, roles?, expression?}` - who sees a widget, or when."""
    where, = _need(op, "where")
    if "roles" not in op and "expression" not in op:
        raise ValueError(
            "Operation 'set_visibility' needs 'roles' or 'expression'. Pass "
            "roles=[] to make the widget always visible.")
    return pages.set_visibility(document, where, roles=op.get("roles"),
                                expression=op.get("expression"))


def _op_set_snippet_call(document, op, context):
    """`{where, snippet}` - which snippet a snippet call calls."""
    where, snippet = _need(op, "where", "snippet")
    if "." not in snippet:
        snippet = f"{context['module']}.{snippet}"
    if not context["model"].resolve(snippet, "document"):
        raise ValueError(f"No document named {snippet!r} in this app.")
    return pages.set_snippet_call(document, where, snippet)


OPS = {
    "repoint_action": _op_repoint_action,
    "set_visibility": _op_set_visibility,
    "set_snippet_call": _op_set_snippet_call,
}

# Asked for and not built, each held up by the gate every op here is held up
# by: no capture of what Studio Pro writes, no op.
PLANNED = {
    "wrap_in_dataview": "built in engine.pages, not exposed: its captures "
                        "have not been replayed against a unit the IDE wrote",
    "set_caption": "no capture",
    "add_widget": "no capture",
    "remove_widget": "no capture - and the same argument that keeps "
                     "delete_step out of tool_edit_microflow applies here",
}


def _apply(document, operations, context):
    changes = []
    for position, op in enumerate(operations):
        if not isinstance(op, dict):
            raise ValueError(
                f"Operation {position + 1} is a {type(op).__name__}, and an "
                f"operation is an object with an 'op' key.")
        name = op.get("op")
        if name in OPS:
            document, lines = OPS[name](document, op, context)
            changes.extend(f"{position + 1}. {line}" for line in lines)
            continue
        if name in PLANNED:
            raise ValueError(
                f"Operation {name!r} is not built yet ({PLANNED[name]}).")
        raise ValueError(
            f"No operation named {name!r}. This tool takes: "
            f"{', '.join(sorted(OPS))}")
    return document, changes


def edit_page(module: str, page: str, operations: list,
              project: str = None, dry_run: bool = True,
              expect_state: dict = None) -> dict:
    """Rehearse or apply ops against one form."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}
    return apply_operations(mpr, module, page, operations, dry_run,
                            expect_state, project=key)


def apply_operations(mpr: str, module: str, name: str, operations: list,
                     dry_run: bool = True, expect_state: dict = None,
                     project: str = None) -> dict:
    """The tool against one `.mpr`, configuration already resolved.

    Separated from the adapter for the reason the other editing tools give: it
    is the only way to exercise the write half against a throwaway app, and so
    the only way it is tested on a machine with no Mendix app on it.
    """
    key = project
    if not operations:
        return {"success": False, "error": "No operations given."}

    try:
        model = Model.load(mpr)
        unit_id, found = _find_form(model, module, name)
        kind = _kind_of(found, module, name)
        before, fingerprint = storage.read_unit(mpr, unit_id)
        after, changes = _apply(before, operations, {
            "model": model, "module": module, "name": name,
            "kind": kind, "unit_id": unit_id,
        })
    except Exception as e:                           # noqa: BLE001 - reported
        return {"success": False, "project": key, "error": str(e)}

    state = {unit_id: fingerprint}
    problems = verify.check(model, [verify.Write(module, after, before=before)])

    common = {"success": True, "project": key, "module": module,
              "page": name, "kind": kind, "unit_id": unit_id}

    if problems:
        return {
            **common, "success": False, "applied": False,
            "changes": changes, "problems": problems,
            "error": (
                f"{len(problems)} problem(s) with what these operations "
                f"produce, so nothing was written."
            ),
        }

    if dry_run:
        return {
            **common, "applied": False, "changes": changes, "problems": [],
            "state": state,
            "next": (
                "Nothing was written. Read the changes above - they name the "
                "widget each selector resolved to, which is the half worth "
                "checking - then call again with dry_run=false and state "
                "passed back as expect_state, which refuses the write if this "
                "unit moved in the meantime."
            ),
        }

    if not expect_state:
        return {
            "success": False, "project": key,
            "error": (
                "Writing needs expect_state, which comes from the dry run's "
                "'state'. It is what ties the write to the plan that was "
                "reviewed."
            ),
        }

    try:
        storage.assert_unchanged(mpr, expect_state)
        written = storage.write_unit(mpr, unit_id, after)
    except Exception as e:                           # noqa: BLE001 - reported
        return {**common, "success": False, "applied": False,
                "changes": changes, "error": str(e)}

    return {
        **common, "applied": written["changed"], "changes": changes,
        **written,
        "next": (
            "Run tool_validate_model to see what the model makes of it, and "
            "read the page back with the mapper. A repointed event is not "
            "something mx check can judge - it resolves either way - so the "
            "oracle is the screen."
        ),
    }
