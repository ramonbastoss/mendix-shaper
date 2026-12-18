"""Apply a list of modelling intentions to one domain model.

The shape of the editing surface, in one tool. Three things decide it, and
each is a decision made somewhere else and honoured here.

**One tool per document type, carrying ops.** `write_unit` is already the
atomic quantum - one blob, one hash, one transaction - so a tool scoped to a
single document performs exactly one write and is all-or-nothing by
construction. There is no partial state to design around because there is no
second file. The history this comes from is also the argument for ops rather
than a tool per element: an entity has never been created on its own, it is
always an entity plus attributes plus an association, which a per-element
surface would turn into five calls and a half-edited document if the fourth
is refused.

**The argument is the sentence somebody said.** `{"op": "add_attribute",
"entity": "MyEntity", ...}` is reviewable at a permission prompt;
`{"path": "Entities[7].Attributes[2].Type.$Type"}` is the same write with the
engine removed and nobody able to read what it does.

**The dry run comes first, and it is structural.** An operation is a function
from one decoded document to another; not calling `write_unit` *is* the
rehearsal. What the flag adds is that the rehearsal happens by default and
hands back a fingerprint of what it read, so the write that follows can
refuse to land on a model that moved in between.
"""

from engine import associations, domain_model, storage, verify
from engine.model import Model
from tools._utils import require_mpr, resolve_project

DOMAIN_MODEL_TYPE = "DomainModels$DomainModel"

# Ops that exist, in the vocabulary of the model rather than of the file
# format. The rest of the seven the surface is planned to carry are absent
# because the rule is the same one that keeps this server small: no capture,
# no op. They are listed so that asking for one gets an answer rather than
# "unknown op".
BUILT = ("add_attribute", "move_association_end", "add_access_rule",
         "edit_access_rule", "set_member_rights")
PLANNED = ("create_entity", "change_attribute", "add_association",
           "replace_association_with_path", "delete_access_rule")


def _find_domain_model(model, module):
    """`(unit_id, document)` for a module's domain model."""
    for unit_id, document in model.documents(DOMAIN_MODEL_TYPE):
        if model.module_of(unit_id) == module:
            return unit_id, document
    known = sorted(model.module_names)
    raise ValueError(
        f"No module named {module!r} in this app, or it has no domain model. "
        f"The app has {len(known)} modules: {', '.join(known[:12])}"
        f"{'...' if len(known) > 12 else ''}"
    )


def _entity_by_id(document, entity_id):
    for name in domain_model.entity_names(document):
        entity = domain_model.find_entity(document, name)
        if entity is not None and entity.get("$ID") == entity_id:
            return entity
    return None


def _refuse_heirs_elsewhere(model, module, entity_name, what):
    outside = _heirs_elsewhere(model, module, entity_name)
    if outside:
        raise ValueError(
            f"{entity_name} is a generalisation of "
            f"{', '.join(sorted(outside))}, which "
            f"{'live' if len(outside) > 1 else 'lives'} outside {module}. "
            f"{what} means an entry in every access rule of every entity that "
            f"inherits it, and those are other documents - which one call "
            f"cannot write atomically. Doing only this module's half leaves "
            f"the app answering CE0066 and this tool reporting success. "
            f"Make this change in Studio Pro, or ask for a version of this "
            f"tool that spans units and says so."
        )


def _op_add_attribute(document, module, op, model):
    """`{entity, name, type, length?, default?, documentation?}`."""
    _need(op, "entity", "name", "type")
    _refuse_heirs_elsewhere(model, module, op["entity"], "Adding an attribute")
    type_doc = domain_model.attribute_type(op["type"], op.get("length"))
    return domain_model.add_attribute(
        document, module, op["entity"], op["name"], type_doc,
        default=op.get("default", ""),
        documentation=op.get("documentation", ""),
    )


def _op_move_association_end(document, module, op, model):
    """`{association, new_parent, rights_from?}` - `new_parent` is a name."""
    association, new_parent = _need(op, "association", "new_parent")

    # Both ends of the move touch access rules: the old owner's descendants
    # lose an entry and the new owner's gain one, so either side having an
    # heir in another module puts the edit outside one unit.
    current = associations.find(document, association)
    if current is not None:
        old = _entity_by_id(document, current.get("ParentPointer"))
        if old is not None:
            _refuse_heirs_elsewhere(model, module, old["Name"],
                                    "Moving an association's end")
    _refuse_heirs_elsewhere(model, module, new_parent,
                            "Moving an association's end")

    entity = domain_model.find_entity(document, new_parent)
    if entity is None:
        raise ValueError(
            f"No entity named {new_parent!r} in this domain model, so an "
            f"association cannot hang off it. An association whose ends are "
            f"in two modules is a CrossAssociation, which lives in a second "
            f"document and is outside what one call can write atomically. "
            f"This domain model holds: "
            f"{', '.join(domain_model.entity_names(document))}"
        )
    return associations.move_end(
        document, association, entity["$ID"], module,
        rights_from=op.get("rights_from"),
    )


def _check_roles(model, roles, what):
    """Refuse a role this app does not declare, listing the module's own.

    The engine cannot do this - it holds a document and the roles live in
    another unit - and `verify` catches it afterwards for the same reason it
    catches a dead entity reference. Doing it here is what makes the refusal
    name the alternatives instead of saying the write produced a problem.
    """
    unknown = [role for role in roles if role not in model.names["role"]]
    if not unknown:
        return
    module = unknown[0].split(".")[0]
    here = sorted(name for name in model.names["role"]
                  if name.startswith(f"{module}."))
    raise ValueError(
        f"{what} names {', '.join(repr(r) for r in unknown)}, which "
        f"{'are' if len(unknown) > 1 else 'is'} not a module role of this "
        f"app. {module} has: "
        f"{', '.join(here) if here else '<no roles, or no such module>'}"
    )


def _op_add_access_rule(document, module, op, model):
    """`{entity, roles, members_from, xpath?, allow_create?, allow_delete?,
       default_rights?, rights?, documentation?}`.

    `members_from` is a selector for the sibling rule whose member list this
    one copies - `{"role": "MyModule.MyRole"}`, `{"index": 0}`. It is
    required and has no default: picking "the first rule" would make the
    member rights of a new rule depend on list order, and the rights are the
    half of a rule that a reviewer is least able to check afterwards.
    """
    entity, roles, members_from = _need(op, "entity", "roles", "members_from")
    if isinstance(roles, str):
        roles = [roles]
    _check_roles(model, roles, "This access rule")
    return domain_model.add_access_rule(
        document, entity, roles, members_from,
        xpath=op.get("xpath", ""),
        allow_create=op.get("allow_create", False),
        allow_delete=op.get("allow_delete", False),
        default_rights=op.get("default_rights"),
        rights=op.get("rights"),
        documentation=op.get("documentation", ""),
    )


def _op_edit_access_rule(document, module, op, model):
    """`{entity, where, roles?, xpath?, allow_create?, allow_delete?,
       default_rights?, documentation?}`.

    Everything but `entity` and `where` is optional, and left out means
    *unchanged* - which is why `xpath` is read with a sentinel rather than
    with `_need`: `""` is a real value here and means "no constraint", the
    opposite of "not given".
    """
    entity, where = _need(op, "entity", "where")
    roles = op.get("roles")
    if isinstance(roles, str):
        roles = [roles]
    if roles:
        _check_roles(model, roles, "This access rule")
    return domain_model.edit_access_rule(
        document, entity, where, roles=roles,
        xpath=op.get("xpath"),
        allow_create=op.get("allow_create"),
        allow_delete=op.get("allow_delete"),
        default_rights=op.get("default_rights"),
        documentation=op.get("documentation"),
    )


def _op_set_member_rights(document, module, op, model):
    """`{entity, where, members}` - `members` is `{name: rights}`.

    Separate from `edit_access_rule` because the member list and the member
    rights fail differently: the list is what `CE0066` is about and this does
    not touch it, while the rights are the half of a rule nothing downstream
    checks at all. No `_refuse_heirs_elsewhere` here - an heir's own rules
    mention the same members whatever this rule grants, so the entry that
    would be missing from another unit is never created.
    """
    entity, where, members = _need(op, "entity", "where", "members")
    return domain_model.set_member_rights(document, entity, where, members)


HANDLERS = {
    "add_attribute": _op_add_attribute,
    "move_association_end": _op_move_association_end,
    "add_access_rule": _op_add_access_rule,
    "edit_access_rule": _op_edit_access_rule,
    "set_member_rights": _op_set_member_rights,
}


def _heirs_elsewhere(model, module, entity_name):
    """Entities outside this module that inherit from this one.

    Every one of them has an access rule that will need an entry for the
    member being added, and every one of them is a different unit - which is
    outside what one call can write atomically. So this is a refusal rather
    than a best effort: the alternative is an app that answers `CE0066` and a
    tool that reported success.

    This is the finding the first real run produced. The write passed every
    guard this engine had and `mx check` answered `CE0066` anyway, because the
    entity had three specialisations. Those were in the same module and are
    handled; the ones that are not cannot be.
    """
    qualified = f"{module}.{entity_name}"
    return [name for name in model.specialisations_of(qualified)
            if name.split(".")[0] != module]


def _need(op, *keys):
    """Refuse once, naming every argument that is missing.

    All of them rather than the first, because a caller that fixes one and
    calls again to be told about the next is a caller discovering the
    operation's shape one refusal at a time.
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


def _apply(document, module, operations, model):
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
        document, lines = HANDLERS[name](document, module, op, model)
        changes.extend(f"{position + 1}. {line}" for line in lines)
    return document, changes


def edit_domainmodel(module: str, operations: list, project: str = None,
                     dry_run: bool = True, expect_state: dict = None) -> dict:
    """Rehearse or apply a list of ops against one module's domain model."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}
    return apply_operations(mpr, module, operations, dry_run, expect_state,
                            project=key)


def apply_operations(mpr: str, module: str, operations: list,
                     dry_run: bool = True, expect_state: dict = None,
                     project: str = None) -> dict:
    """The tool, against one `.mpr`, with the configuration already resolved.

    Separated from the adapter above so that it can be exercised against a
    throwaway app in a temp directory - which is the only way to test the
    write half without an app, and therefore the only way it gets tested at
    all on a machine that has none.
    """
    key = project
    if not operations:
        return {"success": False, "error": "No operations given."}

    try:
        model = Model.load(mpr)
        unit_id, _ = _find_domain_model(model, module)
        before, fingerprint = storage.read_unit(mpr, unit_id)
        after, changes = _apply(before, module, operations, model)
    except Exception as e:                           # noqa: BLE001 - reported
        return {"success": False, "project": key, "error": str(e)}

    state = {unit_id: fingerprint}
    problems = verify.check(
        model, [verify.Write(module, after, before=before)])

    if problems:
        return {
            "success": False,
            "project": key,
            "module": module,
            "unit_id": unit_id,
            "applied": False,
            "changes": changes,
            "problems": problems,
            "error": (
                f"{len(problems)} problem(s) with what these operations "
                f"produce, so nothing was written. Each one is a name that "
                f"would resolve to nothing or a document that would not "
                f"survive the encoder - both are damage that surfaces far "
                f"from here."
            ),
        }

    if dry_run:
        return {
            "success": True,
            "project": key,
            "module": module,
            "unit_id": unit_id,
            "applied": False,
            "changes": changes,
            "problems": [],
            "state": state,
            "next": (
                "Nothing was written. Read the changes above, then call again "
                "with dry_run=false and state passed back as expect_state, "
                "which refuses the write if this unit moved in the meantime."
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
                "unit_id": unit_id, "applied": False, "changes": changes,
                "error": str(e)}

    return {
        "success": True,
        "project": key,
        "module": module,
        "applied": written["changed"],
        "changes": changes,
        **written,
        "next": (
            "Run tool_validate_model to see what the model makes of it. "
            "Undoing this is `git checkout` on mprcontents/ and the .mpr, "
            "which this server does not run for you."
        ),
    }
