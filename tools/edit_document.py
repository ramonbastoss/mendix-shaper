"""Edit the documents that are a value rather than a graph.

The third editing tool, and the first one whose scope is drawn by the *form*
of what is being edited instead of by the type of document it sits in. A
constant, an enumeration and a JSON structure have nothing in common in the
metamodel and one thing in common here: the whole of what they say fits in the
arguments of a call. There is no node inside one to point at, so none of these
ops carries a selector, and the `where` that `tool_edit_microflow` needed
simply does not arise.

**A published REST service is here on that same test, and only partly.** Its
authentication is two keys on the service itself and reads exactly like a
constant's value; its resources and their operations are a graph, with nodes
that would need a selector. So `set_authentication` is taken here and the
resources are not reachable from this tool at all. That line is worth stating
out loud, because the version of it that goes unsaid - "whichever parts of a
document happen to be flat" - is not a line.

**That is the line, and the other side of it is the reason this is not a
`tool_edit_anything`.** A microflow and a domain model are graphs of unnamed
nodes: naming one needs a selector, and a selector for a split has nothing in
common with a selector for an access rule. Putting all five document types
behind one tool would make a description that is five descriptions, where the
cost of the fourth is paid on every call that wanted the first. So this one
refuses a microflow or a domain model **by name**, pointing at the tool that
does take it, rather than by falling through to "unknown document".

**The kind is read off the document, never passed in.** The caller names a
module and a document; what it is decides which ops are legal, and an op that
belongs to another kind is refused with the list of the ones that do apply
here. A `kind` argument would let those two disagree, and the shape of that
disagreement is an op applied to the wrong document reporting success.

**Nothing here rebuilds a document.** Every op assigns into the one that came
off disk. That is not tidiness: measured across two real apps, 45 objects
carry their keys in an order today's Studio Pro does not write - `Name` first
rather than alphabetical - and a rebuild would normalise those silently. BSON
keeps insertion order, so that is every byte of the unit changing under a
one-word edit, in a format where `git diff` says `Bin 16361 -> 16307 bytes`
and stops.
"""

from engine import constants, contracts, enumerations, rest, storage, verify
from engine.documents import leaf_key, walk
from engine.model import Model
from tools._utils import require_mpr, resolve_project

# The documents this tool takes, and the word each one is called by.
HANDLED = {
    constants.CONSTANT_TYPE: "constant",
    enumerations.ENUMERATION_TYPE: "enumeration",
    "JsonStructures$JsonStructure": "json_structure",
    rest.SERVICE_TYPE: "rest_service",
}

# The documents it refuses *by name*. Falling through to "this tool does not
# know that kind" would be true and useless: the caller wants to edit a
# microflow and there is a tool for it.
ELSEWHERE = {
    "Microflows$Microflow": "tool_edit_microflow",
    "Microflows$Nanoflow": "tool_edit_microflow",
    "DomainModels$DomainModel": "tool_edit_domainmodel",
}

# Where an export or an import mapping records the structure it reads.
MAPPING_TYPES = ("ExportMappings$ExportMapping",
                 "ImportMappings$ImportMapping")

# The two keys that hold a **bare** enumeration value name - no module, no
# enumeration. A split's case, and a widget's conditional visibility. Neither
# can be tied back to the enumeration it belongs to without inferring the
# type of the expression or the attribute above it, which this server does
# not do, so they are counted and reported rather than resolved. Measured in
# one real app: 1,293 cases and 790 conditions.
BARE_VALUE_KEYS = ("Value", "AttributeValue")
BARE_VALUE_TYPES = ("Microflows$EnumerationCase", "Enumerations$Condition")


def _need(op, *keys):
    missing = [key for key in keys if op.get(key) in (None, "")]
    if missing:
        raise ValueError(
            f"Operation {op.get('op')!r} needs "
            f"{', '.join(repr(key) for key in missing)}, and "
            f"{'they were' if len(missing) > 1 else 'it was'} not given. It "
            f"was called with: {sorted(k for k in op if k != 'op')}"
        )
    return [op[key] for key in keys]


def _find_document(model, module, name):
    """`(unit_id, document)` for one document of a module, by name."""
    found = [(unit_id, document)
             for unit_id, document in model.documents()
             if document.get("Name") == name
             and model.module_of(unit_id) == module]
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        kinds = ', '.join(sorted(d.get("$Type", "?").split("$")[-1]
                                 for _, d in found))
        raise ValueError(
            f"{module} has {len(found)} documents named {name!r} ({kinds}), "
            f"which is a model where every reference to that name is "
            f"ambiguous. Nothing is edited until that is resolved."
        )

    here = sorted(
        f"{document.get('Name')} ({HANDLED[document['$Type']]})"
        for unit_id, document in model.documents()
        if document.get("$Type") in HANDLED
        and model.module_of(unit_id) == module)
    if module not in model.module_names:
        known = sorted(model.module_names)
        raise ValueError(
            f"No module named {module!r} in this app. It has {len(known)}: "
            f"{', '.join(known[:12])}{'...' if len(known) > 12 else ''}"
        )
    near = [n for n in here if name.lower() in n.lower()]
    raise ValueError(
        f"No document named {name!r} in {module}. "
        f"{'Did you mean: ' + ', '.join(near[:8]) + '. ' if near else ''}"
        f"{module} has {len(here)} document(s) this tool can edit"
        f"{': ' + ', '.join(here[:12]) if here and not near else ''}"
        f"{'...' if len(here) > 12 else ''}"
    )


def _kind_of(document, module, name):
    """The word for this document's type, or a refusal that points somewhere."""
    kind = document.get("$Type", "")
    if kind in HANDLED:
        return HANDLED[kind]
    if kind in ELSEWHERE:
        raise ValueError(
            f"{module}.{name} is a {kind.split('$')[-1]}, which this tool "
            f"does not edit: it is a graph of nodes that have no name, so "
            f"every op on it needs a selector saying which node. "
            f"{ELSEWHERE[kind]} is the tool that takes it."
        )
    raise ValueError(
        f"{module}.{name} is a {kind.split('$')[-1] or '?'}. This tool edits "
        f"what a call can say in full, with no node to point at - "
        f"{', '.join(sorted(HANDLED.values()))} - and that is not one of "
        f"them. Nothing in this server edits a "
        f"{kind.split('$')[-1] or 'document of that kind'} yet."
    )


# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

def _op_set_value(document, op, context):
    """`{value}` - the constant's default, checked against its type."""
    if "value" not in op:
        raise ValueError(
            "Operation 'set_value' needs 'value'. An empty string is a value "
            "a String constant can hold, so it is read rather than required.")
    return constants.set_value(document, op["value"])


def _op_set_constant_type(document, op, context):
    """`{type, value?}` - String, Boolean or Integer, with a value that fits."""
    type_name, = _need(op, "type")
    return constants.set_type(document, type_name, op.get("value"))


def _op_set_exposed_to_client(document, op, context):
    """`{exposed}` - whether every browser gets to read this constant."""
    if "exposed" not in op:
        raise ValueError("Operation 'set_exposed_to_client' needs 'exposed'.")
    return constants.set_exposed_to_client(document, op["exposed"])


# --------------------------------------------------------------------------
# Enumerations
# --------------------------------------------------------------------------

def _op_add_value(document, op, context):
    """`{name, caption, languages?, image?, after?}`."""
    name, caption = _need(op, "name", "caption")
    return enumerations.add_value(
        document, name, caption, languages=op.get("languages"),
        image=op.get("image", ""), after=op.get("after"))


def _op_set_caption(document, op, context):
    """`{value, caption, languages?}` - what a value shows, not what it is."""
    value_name, caption = _need(op, "value", "caption")
    return enumerations.set_caption(document, value_name, caption,
                                    languages=op.get("languages"))


def _op_remove_value(document, op, context):
    """`{value}` - take a value out, after looking for what points at it."""
    value_name, = _need(op, "value")
    enumerations.find_value(document, value_name)        # refuse early
    _refuse_if_referenced(context, document, value_name, "Removing")
    document, changes = enumerations.remove_value(document, value_name)
    return document, changes + _bare_warning(context, document, value_name)


def _op_rename_value(document, op, context):
    """`{value, name}` - change the string the database stores."""
    value_name, new_name = _need(op, "value", "name")
    enumerations.find_value(document, value_name)
    _refuse_if_referenced(context, document, value_name, "Renaming")
    document, changes = enumerations.rename_value(document, value_name,
                                                  new_name)
    return document, changes + _bare_warning(context, document, value_name)


def _qualified_references(context, document, value_name):
    """Units holding `Module.Enumeration.Value` as a string, and under which key.

    The half of the question that can be answered: a qualified reference says
    which enumeration it means, so finding one is proof. Measured in one real
    app: 556 of them across 64 values, under `Argument`, `Value`,
    `Expression`, `DynamicClasses`, `ReturnValue`, `Node` and `Caption`.
    """
    model = context["model"]
    needle = f"{context['module']}.{document.get('Name')}.{value_name}"
    found = []
    for unit_id, unit in model.documents():
        if unit_id == context["unit_id"]:
            continue
        keys = {leaf_key(path) for path, leaf in walk(unit)
                if isinstance(leaf, str) and needle in leaf}
        if keys:
            found.append(f"{model.module_of(unit_id)}."
                         f"{unit.get('Name') or unit.get('$Type')} "
                         f"({', '.join(sorted(keys))})")
    return sorted(found)


def _refuse_if_referenced(context, document, value_name, verb):
    found = _qualified_references(context, document, value_name)
    if not found:
        return
    raise ValueError(
        f"{verb} {value_name!r} would leave {len(found)} document(s) naming "
        f"it: {', '.join(found[:10])}{', ...' if len(found) > 10 else ''}. "
        f"Each of those is a reference that stops resolving, which mx check "
        f"does report - but it reports it on every one of them at once, far "
        f"from here. Change them first, or leave the value in place."
    )


def _bare_holders(unit, value_name):
    """Whether this unit holds `value_name` in a slot that takes a bare one.

    Matched on the **object's `$Type`**, not on the key alone. `Value` is a
    key 3,436 objects of one real app carry, almost none of them an
    enumeration case, so keying off it would report a reference in half the
    model. `Microflows$EnumerationCase` and `Enumerations$Condition` are the
    two that do, measured at 1,293 and 790 in that app.
    """
    def scan(node):
        if isinstance(node, dict):
            if node.get("$Type") in BARE_VALUE_TYPES:
                if any(node.get(key) == value_name
                       for key in BARE_VALUE_KEYS):
                    return True
            return any(scan(value) for value in node.values())
        if isinstance(node, list):
            return any(scan(value) for value in node)
        return False

    return scan(unit)


def _bare_warning(context, document, value_name):
    """What the search above cannot see, counted rather than claimed.

    A split's case and a widget's conditional visibility hold the value's
    name with no enumeration in front of it, so a match is a coincidence as
    often as it is a reference. Counting them is still worth doing: a value
    named `Running` matching 12 of those is a list a person can check in a
    minute, and silence here would read as "nothing points at it".
    """
    model = context["model"]
    hits = sorted({
        f"{model.module_of(unit_id)}.{unit.get('Name') or unit.get('$Type')}"
        for unit_id, unit in model.documents()
        if unit_id != context["unit_id"] and _bare_holders(unit, value_name)
    })
    lines = [
        "WARNING: rows already written hold this value as a plain string, "
        "and nothing in this server reads a database. Nothing below is "
        "about those."
    ]
    if hits:
        lines.append(
            f"WARNING: {len(hits)} document(s) hold the bare string "
            f"{value_name!r} in a slot that takes an enumeration value - a "
            f"split's case or a widget's condition - and neither carries the "
            f"enumeration's name, so this cannot tell a reference from a "
            f"coincidence: {', '.join(hits[:10])}"
            f"{', ...' if len(hits) > 10 else ''}. Check them."
        )
    return lines


# --------------------------------------------------------------------------
# JSON structures
# --------------------------------------------------------------------------

def _op_set_schema(document, op, context):
    """`{schema, as_array?}` - reshape the structure from a bound schema."""
    schema, = _need(op, "schema")
    built = contracts.schema_structure(
        document.get("Name"), contracts.schema_from_json(schema),
        as_array=bool(op.get("as_array")))
    return _reshape(document, built, context, schema=schema)


def _op_set_sample(document, op, context):
    """`{sample, primitives?}` - reshape it from a payload."""
    if "sample" not in op:
        raise ValueError("Operation 'set_sample' needs 'sample', a payload "
                         "to read the shape off.")
    built = contracts.json_structure(
        document.get("Name"), op["sample"],
        primitives=op.get("primitives"))
    return _reshape(document, built, context)


def _reshape(document, built, context, schema=None):
    """Swap in a new shape, having checked who reads the old one."""
    before = contracts.element_paths(document)
    orphaned = _mapping_drift(context, document, before,
                              contracts.element_paths(built))
    if orphaned:
        raise ValueError(
            f"Reshaping {document.get('Name')!r} would leave "
            f"{len(orphaned)} mapping leaf/leaves pointing at a path the "
            f"structure no longer has: "
            f"{'; '.join(orphaned[:10])}"
            f"{'; ...' if len(orphaned) > 10 else ''}. **Mendix reports "
            f"nothing about this.** A mapping whose JsonPath is not in its "
            f"structure is not an error - it is a leaf that silently carries "
            f"nothing, so the payload loses a field and the model stays "
            f"green. Edit the mappings in the same breath, or keep the path."
        )
    document, changes = contracts.replace_elements(document, built)
    if schema is not None:
        changes.extend(_binding_problems(context, schema))
    return document, changes


def _mapping_drift(context, document, before_paths, after_paths):
    """Mapping leaves that resolve today and would not after the reshape.

    Only the ones that resolve today. A model can already carry a mapping
    that disagrees with its structure - none of the 99 measured across two
    real apps does, but `verify.Write` keeps the same discipline for the same
    reason - and the moment somebody reshapes a structure for an unrelated
    reason is not when they should be made to answer for it.
    """
    model = context["model"]
    qualified = f"{context['module']}.{document.get('Name')}"
    orphaned = []
    for unit_id, unit in model.documents():
        if unit.get("$Type") not in MAPPING_TYPES:
            continue
        if unit.get("JsonStructure") != qualified:
            continue
        gone = sorted(path for path in contracts.mapping_paths(unit)
                      if path in before_paths and path not in after_paths)
        if gone:
            orphaned.append(
                f"{model.module_of(unit_id)}.{unit.get('Name')} -> "
                f"{', '.join(gone[:5])}{', ...' if len(gone) > 5 else ''}")
    return orphaned


def _binding_problems(context, schema):
    """What a schema claims to bind to that the model does not have.

    A structure carries no binding at all, so none of this reaches the
    document being written and `verify` has nothing to look at. It is still
    the caller's statement about the model, and the mapping built over this
    schema later will be wrong in exactly the way it is - the same reason
    `tool_create_document` checks it where it is written.
    """
    model = context["model"]
    problems = []
    for kind, value in contracts.bindings(schema):
        if value.split(".")[0] in verify.UNINDEXED_MODULES:
            continue
        found = (model.has_attribute(value) if kind == "member"
                 else verify.resolves(model.names, value, kind))
        if not found:
            problems.append(
                f"WARNING: the schema binds to {kind} {value!r}, which "
                f"resolves to nothing. A structure holds no binding, so this "
                f"breaks nothing today - and a mapping written over this "
                f"schema will carry the same name.")
    return problems


# --------------------------------------------------------------------------
# Shared
# --------------------------------------------------------------------------

def _op_set_documentation(document, op, context):
    """`{documentation}` - the note Studio Pro shows beside the document."""
    if "documentation" not in op:
        raise ValueError("Operation 'set_documentation' needs "
                         "'documentation'. Pass '' to clear it.")
    text = op["documentation"]
    if not isinstance(text, str):
        raise ValueError(f"'documentation' is text, and this is a "
                         f"{type(text).__name__}.")
    before = document.get("Documentation", "")
    document["Documentation"] = text
    if before == text:
        return document, ["Documentation is already that"]
    return document, [f"Documentation {before!r} -> {text!r}"]


# --------------------------------------------------------------------------
# Published REST service
#
# ⚠️ The first document here that is NOT wholly a value, and the line is
# worth stating rather than blurring. A service carries its resources and
# every operation in them - a graph, with nodes that would need a selector.
# What this tool edits is the keys on the service *itself*, which have no
# node to point at and read exactly like a constant's. The resources are not
# reachable from here and saying so is the point: a tool whose scope is "the
# parts of this document that happen to be flat" has no line at all.
# --------------------------------------------------------------------------

def _op_set_authentication(document, op, context):
    """`{types, microflow}` - who the runtime lets in, in one call.

    Both keys together, because each without the other is a service that
    answers wrongly and reports nothing. `engine.rest.set_authentication`
    holds the measurement and the refusal; this is the adapter.
    """
    if "types" not in op and "microflow" not in op:
        raise ValueError(
            "Operation 'set_authentication' needs 'types', 'microflow' or "
            "both. 'types' is a list - any of "
            f"{', '.join(rest.AUTHENTICATION_TYPES)}, or [] for a service "
            "that authenticates nobody. 'microflow' is the qualified name of "
            "the microflow the runtime calls on every request, or '' to drop "
            "it. Passing one leaves the other as it is."
        )
    types = op.get("types")
    if types is not None and not isinstance(types, list):
        raise ValueError(
            f"'types' is a list of authentication types, and this is a "
            f"{type(types).__name__}. One type is still a list of one."
        )
    microflow = op.get("microflow")
    if microflow is not None and not isinstance(microflow, str):
        raise ValueError(
            f"'microflow' is a qualified name - MyModule.MyMicroflow - and "
            f"this is a {type(microflow).__name__}."
        )
    if microflow:
        if "." not in microflow:
            microflow = f"{context['module']}.{microflow}"
        # 🔴 A name that points at nothing is the quiet half of this op. The
        # runtime calls the authentication microflow on every request, so a
        # service naming one that does not exist is a service nobody can
        # reach - and the model carries the name as a plain string, so there
        # is no broken link for anything to notice.
        if not context["model"].resolve(microflow, "microflow"):
            raise ValueError(
                f"No microflow named {microflow!r}. The authentication "
                f"microflow is held as a qualified name and nothing resolves "
                f"it until a request arrives, so a misspelling here is a "
                f"service that refuses every caller."
            )

    before_types = [t for t in (document.get("AuthenticationTypes") or [])
                    if isinstance(t, str)]
    before_microflow = document.get("AuthenticationMicroflow") or ""

    after = rest.set_authentication(document, types=types, microflow=microflow)

    after_types = [t for t in (after.get("AuthenticationTypes") or [])
                   if isinstance(t, str)]
    after_microflow = after.get("AuthenticationMicroflow") or ""
    changes = []
    if before_types != after_types:
        changes.append(f"Authentication {before_types or ['<none>']} -> "
                       f"{after_types or ['<none>']}")
    if before_microflow != after_microflow:
        changes.append(f"Authentication microflow {before_microflow or '<none>'}"
                       f" -> {after_microflow or '<none>'}")
    return after, changes or ["Authentication is already that"]


SHARED = {"set_documentation": _op_set_documentation}

OPS = {
    "rest_service": {
        "set_authentication": _op_set_authentication,
        **SHARED,
    },
    "constant": {
        "set_value": _op_set_value,
        "set_type": _op_set_constant_type,
        "set_exposed_to_client": _op_set_exposed_to_client,
        **SHARED,
    },
    "enumeration": {
        "add_value": _op_add_value,
        "set_caption": _op_set_caption,
        "remove_value": _op_remove_value,
        "rename_value": _op_rename_value,
        **SHARED,
    },
    "json_structure": {
        "set_schema": _op_set_schema,
        "set_sample": _op_set_sample,
        **SHARED,
    },
}

# Ops asked for and not built, each held up by the same gate every op in this
# server is held up by: no capture, no op.
PLANNED = {
    "reorder_values": "enumeration",
    "set_image": "enumeration",
}


def _apply(document, operations, context):
    kind = context["kind"]
    handlers = OPS[kind]
    changes = []
    for position, op in enumerate(operations):
        if not isinstance(op, dict):
            raise ValueError(
                f"Operation {position + 1} is a {type(op).__name__}, and an "
                f"operation is an object with an 'op' key.")
        name = op.get("op")
        if name in handlers:
            document, lines = handlers[name](document, op, context)
            changes.extend(f"{position + 1}. {line}" for line in lines)
            continue
        if name in PLANNED:
            raise ValueError(
                f"Operation {name!r} is not built yet. It is part of this "
                f"tool's intended surface and is waiting on a measurement of "
                f"what Studio Pro writes for it.")
        elsewhere = sorted(other for other, ops in OPS.items()
                           if name in ops and other != kind)
        if elsewhere:
            raise ValueError(
                f"Operation {name!r} belongs to a {' or a '.join(elsewhere)}, "
                f"and {context['module']}.{context['name']} is a {kind}. A "
                f"{kind} takes: {', '.join(sorted(handlers))}")
        raise ValueError(
            f"No operation named {name!r}. A {kind} takes: "
            f"{', '.join(sorted(handlers))}")
    return document, changes


def edit_document(module: str, document: str, operations: list,
                  project: str = None, dry_run: bool = True,
                  expect_state: dict = None) -> dict:
    """Rehearse or apply ops against one constant, enumeration or structure."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}
    return apply_operations(mpr, module, document, operations, dry_run,
                            expect_state, project=key)


def apply_operations(mpr: str, module: str, name: str, operations: list,
                     dry_run: bool = True, expect_state: dict = None,
                     project: str = None) -> dict:
    """The tool, against one `.mpr`, with the configuration already resolved.

    Separated from the adapter above for the reason the other two editing
    tools give: it is the only way to exercise the write half against a
    throwaway app in a temp directory, and therefore the only way it is
    tested at all on a machine with no Mendix app on it.
    """
    key = project
    if not operations:
        return {"success": False, "error": "No operations given."}

    try:
        model = Model.load(mpr)
        unit_id, found = _find_document(model, module, name)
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
              "document": name, "kind": kind, "unit_id": unit_id}

    if problems:
        return {
            **common, "success": False, "applied": False,
            "changes": changes, "problems": problems,
            "error": (
                f"{len(problems)} problem(s) with what these operations "
                f"produce, so nothing was written. A name that would resolve "
                f"to nothing is CE1613; a document that does not survive the "
                f"encoder is bytes Mendix cannot load."
            ),
        }

    if dry_run:
        return {
            **common, "applied": False, "changes": changes, "problems": [],
            "state": state,
            "next": (
                "Nothing was written. Read the changes above - the lines "
                "starting with WARNING are the half worth checking, because "
                "nothing downstream reports what they are about - then call "
                "again with dry_run=false and state passed back as "
                "expect_state, which refuses the write if this unit moved in "
                "the meantime."
            ),
        }

    if not expect_state:
        return {
            "success": False, "project": key,
            "error": (
                "Writing needs expect_state, which comes from the dry run's "
                "'state'. It is what ties the write to the plan that was "
                "reviewed: without it this would apply a plan computed from "
                "some state of the model to whatever state it is in now."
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
            "Run tool_validate_model to see what the model makes of it. "
            "Undoing this is `git checkout` on mprcontents/ and the .mpr, "
            "which this server does not run for you."
        ),
    }
