"""Apply a list of modelling intentions to one microflow.

The same shape as `tool_edit_domainmodel`, one document type along: a tool
scoped to a single unit, carrying ops in the vocabulary of the model, dry by
default. What is different is not the shell but the target, and the difference
is worth stating because it decided most of `engine/microflows.py`'s editing
half.

**A domain model is a list of named things; a microflow is a graph of unnamed
ones.** `entity: "MyEntity"` is an argument a reviewer can read. A microflow's
`RetrieveAction` has no name at all - only a `$ID` of sixteen raw bytes and a
`Caption` Studio Pro generates - so the first thing this tool needed was a way
to say *which node*. It is a selector, resolved against the document and
refused when it matches none or several. See the long note in
`engine/microflows.py`; the short version is that the step number the mapper
prints would have been nicer to write and would have put a second
implementation of that numbering in a second repository, where the two drifting
apart edits a different node and reports success.

**Scope is one microflow, not one module.** A module holds hundreds, and the
unit that gets written is the one named here - so the argument says which, and
`expect_state` fingerprints that one unit. Everything the domain-model tool
gets for free from being scoped to a document, this gets the same way.

**A nanoflow is reached by the same tool and is not a second one.** It is the
same document under another `$Type` - same keys, same actions, same return
type - so a second tool would be the same code twice with the same ops. The
name alone picks either, measured safe: no module of either real app holds a
microflow and a nanoflow of one name. `kind` breaks the tie where one does.
What the difference actually costs is invisible and is handled in the engine:
every action carries an `ErrorHandlingType` whose value is decided by the kind
of flow, `Rollback` against `Abort`, with no overlap at all in a real app.
"""

from engine import microflows, shapes, storage, verify
from engine.model import Model
from tools._utils import require_mpr, resolve_project

MICROFLOW_TYPE = microflows.MICROFLOW_TYPE
NANOFLOW_TYPE = microflows.NANOFLOW_TYPE

# Ops that exist. The three value edits first and the splice after them, which
# is the order `BACKLOG.md` asks for - *start with value edits, not structure* -
# applied within one tool rather than across the surface. `set_allowed_roles`
# and `set_return_type` join the value edits: each is one key on the root, and
# neither creates an object.
#
# The rest are listed rather than left to "unknown op" so that asking for one
# gets an answer. Each is held up by the same gate every op in this server is
# held up by: **no capture, no op.** Nothing has measured what Studio Pro
# writes when it deletes a step and heals the flows around it, or when it
# changes a microflow's parameters, and a shape this server has not read back
# from the IDE is a shape it does not build.
BUILT = ("set_expression", "set_xpath", "set_return", "set_allowed_roles",
         "set_return_type", "set_result_variable", "remove_change_member",
         "insert_steps", "merge_branches", "move_step")
PLANNED = ("replace_action", "delete_step", "add_error_handler",
           "set_parameters", "insert_loop")

# The flows whose declared return type says whether a call has anything to
# capture, and the key each kind of document spells it under. Neither document
# puts its own name in the key - a nanoflow says `MicroflowReturnType` and a
# JavaScript action says `JavaReturnType` - so this is read off the units
# rather than written from the names: 370 nanoflows and 92 JavaScript actions
# of a real app, every one of them.
RETURN_TYPE_UNITS = {
    "Microflow": (MICROFLOW_TYPE, "MicroflowReturnType"),
    "Nanoflow": (NANOFLOW_TYPE, "MicroflowReturnType"),
    "JavaAction": ("JavaActions$JavaAction", "JavaReturnType"),
    "JavaScriptAction": ("JavaScriptActions$JavaScriptAction",
                         "JavaReturnType"),
}


def _find_flow(model, module, name, kind=None):
    """`(unit_id, document)` for one microflow **or nanoflow**, by name.

    Both, because they are one document type with two `$Type`s and because
    the ops here apply to either - a JavaScript call only exists in a
    nanoflow at all. Which one it is decides the `ErrorHandlingType` every
    spliced step carries, and that is read off the document rather than
    asked for.

    Measured before allowing the name alone to pick either: across two real
    apps, **no module has a microflow and a nanoflow of the same name**. The
    refusal below is kept for the app where that stops being true, and takes
    `kind` to break the tie rather than guessing.
    """
    wanted = (kind,) if kind else (MICROFLOW_TYPE, NANOFLOW_TYPE)
    found = [(unit_id, document)
             for this_kind in wanted
             for unit_id, document in model.documents(this_kind)
             if model.module_of(unit_id) == module
             and document.get("Name") == name]
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise ValueError(
            f"{module} has {len(found)} documents named {name!r} - "
            f"{', '.join(sorted(d['$Type'].split('$')[-1] for _, d in found))}"
            f". Pass 'kind' as 'microflow' or 'nanoflow' to say which."
        )

    here = sorted(
        f"{document.get('Name') or '?'} "
        f"({document['$Type'].split('$')[-1].lower()})"
        for this_kind in (MICROFLOW_TYPE, NANOFLOW_TYPE)
        for unit_id, document in model.documents(this_kind)
        if model.module_of(unit_id) == module)
    if not here:
        known = sorted(model.module_names)
        raise ValueError(
            f"No module named {module!r} in this app, or it has no microflows "
            f"and no nanoflows. The app has {len(known)} modules: "
            f"{', '.join(known[:12])}{'...' if len(known) > 12 else ''}"
        )
    near = [n for n in here if name.lower() in n.lower()]
    raise ValueError(
        f"No microflow or nanoflow named {name!r} in {module}. "
        f"{'Did you mean: ' + ', '.join(near[:8]) + '. ' if near else ''}"
        f"The module has {len(here)} of them."
    )


KINDS = {"microflow": MICROFLOW_TYPE, "nanoflow": NANOFLOW_TYPE}


def _need(op, *keys):
    """Refuse once, naming every argument that is missing.

    All of them rather than the first, for the reason the domain-model tool
    gives: a caller that fixes one and calls again to be told about the next
    is a caller discovering the operation's shape one refusal at a time.
    """
    missing = [key for key in keys if op.get(key) in (None, "")]
    if missing:
        raise ValueError(
            f"Operation {op.get('op')!r} needs "
            f"{', '.join(repr(key) for key in missing)}, and "
            f"{'they were' if len(missing) > 1 else 'it was'} not given. It "
            f"was called with: {sorted(k for k in op if k != 'op')}"
        )
    return [op[key] for key in keys]


def _op_set_expression(document, op, context):
    """`{where, expression}` - a split's condition or a variable's value."""
    where, expression = _need(op, "where", "expression")
    return microflows.set_expression(document, where, expression)


def _op_set_allowed_roles(document, op, context):
    """`{roles, mode?}` - which module roles may run this flow.

    The roles are checked against the app before anything is written, and
    that check lives here rather than in the engine because only the tool
    layer holds the model. It matters more than it looks: a role that does
    not exist is not an `mx check` error and not a runtime error - it is a
    handler that quietly does not run, which is the whole reason this op was
    asked for.
    """
    roles, = _need(op, "roles")
    if isinstance(roles, str):
        roles = [roles]
    model = context["model"]
    unknown = [role for role in roles if role not in model.names["role"]]
    if unknown:
        module = unknown[0].split(".")[0]
        here = sorted(name for name in model.names["role"]
                      if name.startswith(f"{module}."))
        raise ValueError(
            f"{', '.join(repr(r) for r in unknown)} "
            f"{'are' if len(unknown) > 1 else 'is'} not a module role of this "
            f"app. A role that does not exist is not caught by mx check and "
            f"not caught at runtime - the flow simply never runs for anybody. "
            f"{module} has: {', '.join(here) if here else '<no roles, or no such module>'}"
        )
    return microflows.set_allowed_roles(document, roles,
                                        op.get("mode", "replace"))


def _op_set_return_type(document, op, context):
    """`{type, of?}` - the signature this flow promises its callers.

    The answer carries the callers this app can see, because changing a
    signature is the one edit here whose reach is outside the unit being
    written and `mx check` is the only thing that reads the other side.
    """
    kind, = _need(op, "type")
    type_doc = shapes.value_type(kind, op.get("of"))
    document, changes = microflows.set_return_type(document, type_doc)

    name = f"{context['module']}.{document.get('Name')}"
    callers = sorted(context["model"].callers_of(name))
    if callers:
        changes.append(
            f"{len(callers)} caller(s) of {name} are NOT edited by this and "
            f"may now capture a value of a different type: "
            f"{', '.join(callers[:8])}"
            f"{', ...' if len(callers) > 8 else ''}. mx check is the oracle "
            f"for that - run tool_validate_model after writing."
        )
    return document, changes


def _op_set_xpath(document, op, context):
    """`{where, xpath}` - the constraint on a database retrieve.

    `xpath` is allowed to be empty, which is how a constraint is removed, so
    it is read rather than required: `_need` treats `""` as missing and that
    is right for a name and wrong for this.
    """
    where, = _need(op, "where")
    return microflows.set_xpath(document, where, op.get("xpath", ""))


def _op_set_return(document, op, context):
    """`{where, value}` - what an end event answers with. May be empty."""
    where, = _need(op, "where")
    return microflows.set_return(document, where, op.get("value", ""))


def _declared_return(model, callee, spec):
    """The `$Type` the callee declares it returns, or `None` if unreadable."""
    unit_type, return_key = RETURN_TYPE_UNITS[spec["callee"]]
    module, _, name = callee.rpartition(".")
    for unit_id, document in model.documents(unit_type):
        if model.module_of(unit_id) == module and document.get("Name") == name:
            return (document.get(return_key) or {}).get("$Type")
    return None


def _op_set_result_variable(document, op, context):
    """`{where, variable}` - capture what a call already in the flow returns.

    The op `set_return_type` needed to be worth anything. Turning a void
    sub-flow into one that answers `true` or `false` is only half an edit: the
    caller has to read the answer, and the caller already holds its call node,
    so inserting a second call would run the thing twice - which is the wrong
    edit whenever the first call did something, and in the case this was built
    for it would have uploaded the file again.

    🔴 **A call whose callee returns nothing is refused, and that check lives
    here because only the tool layer holds the model** - the callee is another
    unit. Measured over two apps, calls that capture a result from a callee
    declared `void`: 37 and 31 microflow calls, 31 and 23 Java calls, and
    **0 of 51** nanoflow calls either time. `mx check` reports none of them.
    So it is rare, it is silent, and it is exactly the shape of wrongness this
    server exists to refuse - the fix is to give the callee a return type
    first, in its own call, and then come back here.

    ⚠️ **A JavaScript action is the measured exception and is not refused.**
    249 of its 251 void-callee calls capture a result in one app, 239 of 241
    in the other: the IDE writes `UseReturnVariable` true with its own
    placeholder name whatever the action returns. Refusing those would refuse
    the normal state of a real app.
    """
    where, = _need(op, "where")
    if "variable" not in op:
        raise ValueError(
            "Operation 'set_result_variable' needs 'variable' - the name the "
            "result is captured under. It is read rather than required so "
            "that an empty string stays legal: that is how a capture is "
            "removed."
        )
    variable = op["variable"]

    if variable:
        node, _ = microflows.select(document, where)
        _, spec, callee = microflows.call_of(node)
        declared = _declared_return(context["model"], callee, spec)
        if declared == "DataTypes$VoidType" and \
                spec["callee"] != "JavaScriptAction":
            raise ValueError(
                f"The {spec['word']} {callee!r} declares that it returns "
                f"nothing, so there is no result to capture and the variable "
                f"would never be assigned. mx check does not report this - "
                f"measured over two real apps, 37 and 31 microflow calls are "
                f"in that state and both apps pass. Give {callee!r} a return "
                f"type first, with set_return_type in its own call, then set "
                f"the variable here."
            )
    return microflows.set_result_variable(document, where, variable)


def _op_remove_change_member(document, op, context):
    """`{where, member}` - stop a change assigning one attribute or association.

    The one op here that removes an object, and the measurements that separate
    it from `delete_step` are in `engine/microflows.py`. The short version is
    that nothing in either real app points at an item's `$ID`, no sequence flow
    moves, and the item comes back whole in the answer - so there is something
    left to compare against, which is the objection that keeps `delete_step`
    unbuilt.

    ⚠️ **What it cannot check is whether the member still ought to be written,
    and that is the whole reason somebody reaches for it.** Removing an
    assignment because the user running the flow has no write access to that
    member is a fix `mx check` says nothing about either way: entity access is
    applied at runtime, and a microflow with `applyEntityAccess=false` writes
    members its caller could never write. The oracle is the screen.
    """
    where, member = _need(op, "where", "member")
    return microflows.remove_change_member(document, where, member)


def _op_merge_branches(document, op, context):
    """`{ends}` - put a merge where branches arrive at something that is not one.

    The repair for `CE0709`. Only an `ExclusiveMerge` accepts more than one
    sequence flow arriving - 1,354 and 1,330 of them across two real apps,
    against a single `ContinueEvent` and nothing else - so branches that come
    together anywhere else are a unit `mx check` refuses after it is written.

    To put a step after the new merge, add an `insert_steps` op to this same
    call and anchor it with `{"step": "merge", "after": {...}}`: a merge
    carries four keys and none of them is a name, so it is named by what
    precedes it.
    """
    ends, = _need(op, "ends")
    return microflows.merge_branches(document, ends)


def _op_move_step(document, op, context):
    """`{what, after, branch?}` - take one step out of the chain, put it back.

    Built instead of `delete_step` plus a re-insert, and the reason is a
    count: rebuilding a step means re-authoring its action, this server can
    author 13 kinds, and a real app's flows hold 29. See the note in
    `engine/microflows.py`.
    """
    what, after = _need(op, "what", "after")
    return microflows.move_step(document, what, after, op.get("branch"))


def _op_insert_steps(document, op, context):
    """`{after, body, branch?}` - splice a body onto the flow leaving a node."""
    after, body = _need(op, "after", "body")
    if not isinstance(body, list):
        raise ValueError(
            f"'body' is a list of steps, and this one is a "
            f"{type(body).__name__}. A single step is a list of one."
        )
    return microflows.insert_steps(document, after, body, op.get("branch"))


HANDLERS = {
    "set_expression": _op_set_expression,
    "set_xpath": _op_set_xpath,
    "set_return": _op_set_return,
    "set_allowed_roles": _op_set_allowed_roles,
    "set_return_type": _op_set_return_type,
    "set_result_variable": _op_set_result_variable,
    "remove_change_member": _op_remove_change_member,
    "insert_steps": _op_insert_steps,
    "merge_branches": _op_merge_branches,
    "move_step": _op_move_step,
}


def _apply(document, operations, context):
    """Every op in order, as a function from one document to the next."""
    changes = []
    for position, op in enumerate(operations):
        if not isinstance(op, dict):
            raise ValueError(
                f"Operation {position + 1} is a {type(op).__name__}, and an "
                f"operation is an object with an 'op' key."
            )
        name = op.get("op")
        if name in PLANNED:
            raise ValueError(
                f"Operation {name!r} is not built yet. It is part of this "
                f"tool's intended surface and is waiting on a measurement of "
                f"what Studio Pro writes for it - this server only builds "
                f"shapes it has read back from the IDE. Built today: "
                f"{', '.join(BUILT)}"
            )
        if name not in HANDLERS:
            raise ValueError(
                f"No operation named {name!r}. This tool knows: "
                f"{', '.join(BUILT)}"
            )
        document, lines = HANDLERS[name](document, op, context)
        changes.extend(f"{position + 1}. {line}" for line in lines)
    return document, changes


def edit_microflow(module: str, microflow: str, operations: list,
                   project: str = None, dry_run: bool = True,
                   expect_state: dict = None, kind: str = None) -> dict:
    """Rehearse or apply a list of ops against one microflow or nanoflow."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}
    return apply_operations(mpr, module, microflow, operations, dry_run,
                            expect_state, project=key, kind=kind)


def apply_operations(mpr: str, module: str, microflow: str, operations: list,
                     dry_run: bool = True, expect_state: dict = None,
                     project: str = None, kind: str = None) -> dict:
    """The tool, against one `.mpr`, with the configuration already resolved.

    Separated from the adapter above for the reason the domain-model tool
    gives: it is the only way to exercise the write half against a throwaway
    app in a temp directory, and therefore the only way it gets tested at all
    on a machine that has no Mendix app on it.
    """
    key = project
    if not operations:
        return {"success": False, "error": "No operations given."}
    if kind is not None and kind not in KINDS:
        return {"success": False, "project": key,
                "error": f"'kind' is 'microflow' or 'nanoflow', and this one "
                         f"is {kind!r}."}

    try:
        model = Model.load(mpr)
        unit_id, document = _find_flow(model, module, microflow,
                                       KINDS.get(kind))
        found_kind = document["$Type"].split("$")[-1].lower()
        before, fingerprint = storage.read_unit(mpr, unit_id)
        after, changes = _apply(before, operations,
                                {"model": model, "module": module})
    except Exception as e:                           # noqa: BLE001 - reported
        return {"success": False, "project": key, "error": str(e)}

    state = {unit_id: fingerprint}

    # Two checks, and the second is the one this tool needs more than the
    # domain-model one does. `verify.check` runs the name resolution and the
    # encoder round-trip for any document; it also runs `check_microflow` on
    # this one, which asks whether the graph still hangs together - every node
    # reachable, every pointer naming a node of this microflow, every split
    # covering what it can answer. An insertion that redirects one flow and
    # forgets another is exactly what that catches, and nothing downstream
    # would: a microflow with an unreachable tail passes `mx check`.
    problems = verify.check(
        model, [verify.Write(module, after, before=before)])

    if problems:
        return {
            "success": False,
            "project": key,
            "module": module,
            "microflow": microflow,
            "kind": found_kind,
            "unit_id": unit_id,
            "applied": False,
            "changes": changes,
            "problems": problems,
            "error": (
                f"{len(problems)} problem(s) with what these operations "
                f"produce, so nothing was written. A name that would resolve "
                f"to nothing is CE1613; a graph that no longer hangs together "
                f"is a microflow that stops halfway at runtime and that "
                f"mx check reports nothing about."
            ),
        }

    if dry_run:
        return {
            "success": True,
            "project": key,
            "module": module,
            "microflow": microflow,
            "kind": found_kind,
            "unit_id": unit_id,
            "applied": False,
            "changes": changes,
            "problems": [],
            "state": state,
            "next": (
                "Nothing was written. Read the changes above - they name each "
                "node the selectors resolved to, which is the half worth "
                "checking - then call again with dry_run=false and state "
                "passed back as expect_state, which refuses the write if this "
                "unit moved in the meantime."
            ),
        }

    if not expect_state:
        return {
            "success": False,
            "project": key,
            "error": (
                "Writing needs expect_state, which comes from the dry run's "
                "'state'. It is what ties the write to the plan that was "
                "reviewed: without it this would apply a plan computed from "
                "some state of the model to whatever state it is in now. Call "
                "with dry_run=true first and pass its 'state' back."
            ),
        }

    try:
        storage.assert_unchanged(mpr, expect_state)
        written = storage.write_unit(mpr, unit_id, after)
    except Exception as e:                           # noqa: BLE001 - reported
        return {"success": False, "project": key, "module": module,
                "microflow": microflow, "kind": found_kind,
                "unit_id": unit_id, "applied": False,
                "changes": changes, "error": str(e)}

    return {
        "success": True,
        "project": key,
        "module": module,
        "microflow": microflow,
        "kind": found_kind,
        "applied": written["changed"],
        "changes": changes,
        **written,
        "next": (
            "Run tool_validate_model to see what the model makes of it, and "
            "read the microflow back with the mapper to see the graph. "
            "Undoing this is `git checkout` on mprcontents/ and the .mpr, "
            "which this server does not run for you."
        ),
    }
