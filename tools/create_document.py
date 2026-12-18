"""Create documents in a module: the contract, the service, the folders.

Creating is not writing, and the engine draws that line already: `write_unit`
refuses a unit that is not there, because a new document needs its row
inserted and a container to insert it under. Containment lives only in the
`.mpr` - a blob does not record who holds it - so a document alone is not a
unit.

**This is the tool that does not get atomicity for free.** One domain model
is one unit, so editing it is one write and all-or-nothing; a contract is a
structure *and* an export mapping *and* an import mapping, which are three
units, and three creates are three transactions. So the shape the BACKLOG
asks for is the one used here: every guard over the whole plan in a dry loop,
and the creating loop opened only if all of them pass. What remains after
that is a disk failing halfway, and the reply says exactly which documents
exist if it does.

**The trap this closes by construction.** A script that imported another
script to reuse its builders ran the second one's module body, which read the
same "apply" flag out of the environment and created ten units of its own
while the outer loop was rewriting the originals - twenty ambiguous-reference
errors from one import. Inside a tool there is one loop and one thing
deciding what reaches disk.
"""

from engine import (constants, contracts, microflows, projects, rest, storage,
                    verify)
from engine.model import Model
from engine.shapes import new_id, as_str
from tools._utils import require_mpr, resolve_project

# What a document can be. A microflow is created *and filled* in one call -
# an empty one is not a sentence anybody says - so it arrives with the same
# step vocabulary the editing tool splices, and one builder per action serves
# both paths.
BUILT = ("folder", "json_structure", "export_mapping", "import_mapping",
         "rest_service", "constant", "microflow")
PLANNED = ("enumeration",)

# Which collection of its container a unit joins. Measured across 5,772 rows:
# `Documents` for a document in a module or a folder, `Folders` for a folder.
CONTAINMENT = {"folder": "Folders"}


def _need(spec, *keys):
    missing = [key for key in keys if spec.get(key) in (None, "")]
    if missing:
        raise ValueError(
            f"A {spec.get('kind')!r} needs "
            f"{', '.join(repr(key) for key in missing)}, and "
            f"{'they were' if len(missing) > 1 else 'it was'} not given. It "
            f"was given: {sorted(k for k in spec if k != 'kind')}"
        )
    return [spec[key] for key in keys]


def _build_folder(spec, module, _id):
    return projects.folder(_need(spec, "name")[0], _id=_id)


def _build_json_structure(spec, module, _id):
    name, = _need(spec, "name")
    if "schema" in spec:
        return contracts.schema_structure(
            name, contracts.schema_from_json(spec["schema"]),
            as_array=bool(spec.get("as_array")), _id=_id)
    if "sample" in spec:
        return contracts.json_structure(
            name, spec["sample"], primitives=spec.get("primitives"), _id=_id)
    raise ValueError(
        f"The structure {name!r} needs either a 'sample' - a payload to read "
        f"the shape off - or a 'schema', which says the same thing and also "
        f"says which entity and attribute each piece binds to. A structure "
        f"built from a schema and the mappings over it cannot drift apart."
    )


def _build_export_mapping(spec, module, _id):
    name, structure, schema = _need(spec, "name", "structure", "schema")
    return contracts.export_mapping(
        name, _qualify(structure, module),
        contracts.schema_from_json(schema),
        as_array=bool(spec.get("as_array")), _id=_id)


def _build_import_mapping(spec, module, _id):
    name, structure, schema = _need(spec, "name", "structure", "schema")
    return contracts.import_mapping(
        name, _qualify(structure, module),
        contracts.schema_from_json(schema),
        keys=tuple(spec.get("keys") or ()),
        as_array=bool(spec.get("as_array")), _id=_id)


def _build_constant(spec, module, _id):
    """A constant, with the value it holds when nobody overrides it.

    ⚠️ `exposed_to_client` is not a formatting flag. An exposed constant is
    sent to every browser that loads the app, signed in or not, so a secret
    in one is a secret published - which is why it is off unless asked for,
    and why a deployment overrides the value per environment rather than the
    model carrying the real one.
    """
    name, kind = _need(spec, "name", "type")
    if "value" not in spec:
        raise ValueError(
            f"The constant {name!r} needs a 'value' - what it holds when no "
            f"environment overrides it. It is read rather than required so "
            f"that an empty string stays a legal default; leaving the key out "
            f"is the mistake."
        )
    return constants.constant(
        name, kind, spec["value"],
        exposed_to_client=bool(spec.get("exposed_to_client")),
        documentation=spec.get("documentation", ""), _id=_id)


def _build_microflow(spec, module, _id):
    """A microflow, parameters and body and all, in one document.

    The body is the step vocabulary of `tool_edit_microflow`'s `insert_steps`,
    with one thing a spliced body cannot have: a `split` whose branches each
    end on their own. Splicing has to rejoin what it cut into; this is laying
    down a graph that joins nothing.
    """
    name, body = _need(spec, "name", "body")
    return microflows.build_flow(
        name, body,
        parameters=spec.get("parameters") or (),
        returns=spec.get("returns"),
        roles=tuple(spec.get("roles") or ()),
        documentation=spec.get("documentation", ""), _id=_id)


def _build_rest_service(spec, module, _id):
    name, path, resources = _need(spec, "name", "path", "resources")
    built = []
    for resource in resources:
        operations = []
        for operation in resource.get("operations") or ():
            method, op_path, microflow = _need(
                {**operation, "kind": "operation"},
                "method", "path", "microflow")
            operations.append(rest.rest_operation(
                method.upper(), op_path, _qualify(microflow, module),
                summary=operation.get("summary", ""),
                documentation=operation.get("documentation", ""),
                import_mapping=_qualify(operation.get("import_mapping"),
                                        module),
                export_mapping=_qualify(operation.get("export_mapping"),
                                        module),
            ))
        if not operations:
            raise ValueError(
                f"The resource {resource.get('name')!r} has no operations, "
                f"and a resource is a group of them.")
        built.append(rest.rest_resource(
            _need({**resource, "kind": "resource"}, "name")[0], operations,
            documentation=resource.get("documentation", "")))
    return rest.rest_service(
        name, path, spec.get("service_name") or name, built,
        [_qualify(role, module) for role in (spec.get("roles") or ())],
        authentication=tuple(spec.get("authentication")
                             or ("Basic", "Session")),
        version=spec.get("version", "1.0.0"),
        documentation=spec.get("documentation", ""), _id=_id)


BUILDERS = {
    "folder": _build_folder,
    "json_structure": _build_json_structure,
    "export_mapping": _build_export_mapping,
    "import_mapping": _build_import_mapping,
    "rest_service": _build_rest_service,
    "constant": _build_constant,
    "microflow": _build_microflow,
}


def _qualify(name, module):
    """A name written short is this module's; one with a dot is as written."""
    if not name:
        return ""
    return name if "." in name else f"{module}.{name}"


def _plan(model, module, documents):
    """`[(spec, unit_id, document, container_id, containment)]`, nothing written.

    Identities are minted here, before anything is checked, because the id is
    what a reference to a document created in the same batch has to point at,
    and because `create_unit` takes the id from the document rather than
    beside it - which is what stops a file name and a root `$ID` disagreeing.
    """
    planned = []
    claimed = {}
    # A folder created in this same call is a container for what comes after
    # it, and the model on disk has never heard of it. Without this, the
    # ordinary shape of a feature - make a folder, then fill it - is two
    # calls, and the second one is the first thing that can half-apply.
    pending_folders = {}
    for position, spec in enumerate(documents):
        where = f"Document {position + 1}"
        if not isinstance(spec, dict):
            raise ValueError(f"{where} is a {type(spec).__name__}, and a "
                             f"document is an object with a 'kind'.")
        kind = spec.get("kind")
        if kind in PLANNED:
            raise ValueError(
                f"{where}: {kind!r} is not created here yet. Its shape IS "
                f"measured - see `engine/enumerations.py` and "
                f"`docs/editing-value-documents.md`, and tool_edit_document "
                f"adds, renames and removes its values - but creating one "
                f"from nothing is not wired into this tool. What stops it is "
                f"not the document: an enumeration created empty is a "
                f"half-thing, and its values carry captions per language, "
                f"which is a second vocabulary this tool does not speak yet. "
                f"Built today: {', '.join(BUILT)}")
        if kind not in BUILDERS:
            raise ValueError(f"{where}: no document kind named {kind!r}. "
                             f"This tool makes: {', '.join(BUILT)}")

        unit_id = as_str(new_id())
        # Built before the name is checked, because the builder is what
        # refuses a spec with no name at all - and "two documents called
        # None" is a worse answer than "this one needs a name".
        document = BUILDERS[kind](spec, module, unit_id)
        name = document.get("Name")
        if kind != "folder":
            if name in claimed:
                raise ValueError(
                    f"{where}: two documents in this call are both called "
                    f"{name!r}. Inside one module that is two documents one "
                    f"qualified name resolves to, which is ambiguous rather "
                    f"than broken - so nothing points at the one that was "
                    f"meant.")
            claimed[name] = position
        # A folder is not a document and goes under its container's `Folders`;
        # everything else joins `Documents`.
        containment = CONTAINMENT.get(kind, "Documents")
        folder_path = _normalise(spec.get("folder"))
        if folder_path in pending_folders:
            container = pending_folders[folder_path]
        else:
            container = model.container_id(module, folder_path)
        if kind == "folder":
            own_path = "/".join(filter(None, [folder_path, name]))
            if own_path in pending_folders:
                raise ValueError(
                    f"{where}: two folders called {name!r} in the same place.")
            pending_folders[own_path] = unit_id
        planned.append((spec, unit_id, document, container, containment))
    return planned


def _normalise(folder_path):
    if not folder_path:
        return ""
    return "/".join(part for part in
                    str(folder_path).replace("\\", "/").split("/") if part)


def _check_bindings(model, planned):
    """Problems with what a `schema` says it binds to.

    A JSON structure carries no binding at all - it is the shape of the
    payload and nothing else - so the entity and attribute named in its
    schema reach no document and `verify` has nothing to look at. They are
    still the caller's statement about the model, and the mapping built from
    the same schema later will be wrong in exactly the way they are. Checking
    them where they are written beats refusing two calls later on a document
    that merely quotes them.
    """
    problems = []
    for spec, _, document, _, _ in planned:
        schema = spec.get("schema")
        if not isinstance(schema, dict):
            continue
        for kind, value in contracts.bindings(schema):
            if value.split(".")[0] in verify.UNINDEXED_MODULES:
                continue
            # `member` is checked through the inheritance chain here rather
            # than on the entity alone, because this is a binding somebody
            # wrote down and the attribute that does not exist is exactly
            # what there is to catch.
            found = (model.has_attribute(value) if kind == "member"
                     else verify.resolves(model.names, value, kind))
            if not found:
                problems.append(
                    f"{document.get('Name')}: the schema binds to {kind} "
                    f"{value!r}, which resolves to nothing")
    return problems


def _already_there(model, module, planned):
    """Names in this module that a document in the plan would take over."""
    taken = []
    for spec, _, document, _, _ in planned:
        name = document.get("Name")
        if spec.get("kind") == "folder":
            continue
        if f"{module}.{name}" in model.names["document"]:
            taken.append(name)
    return taken


def create_document(module: str, documents: list, project: str = None,
                    dry_run: bool = True, expect_state: dict = None) -> dict:
    """Rehearse or apply the creation of documents in one module."""
    try:
        key, proj = resolve_project(project)
        mpr = require_mpr(proj, key)
    except (ValueError, FileNotFoundError) as e:
        return {"success": False, "error": str(e)}
    return create_in(mpr, module, documents, dry_run, expect_state,
                     project=key)


def create_in(mpr: str, module: str, documents: list, dry_run: bool = True,
              expect_state: dict = None, project: str = None) -> dict:
    """The tool, against one `.mpr`, with the configuration resolved."""
    key = project
    if not documents:
        return {"success": False, "error": "No documents given."}

    try:
        model = Model.load(mpr)
        planned = _plan(model, module, documents)
    except Exception as e:                           # noqa: BLE001 - reported
        return {"success": False, "project": key, "error": str(e)}

    taken = _already_there(model, module, planned)
    if taken:
        return {
            "success": False, "project": key, "module": module,
            "created": [],
            "error": (
                f"{module} already has a document called "
                f"{', '.join(repr(n) for n in taken)}. Two documents of one "
                f"name in one module is not a model that fails to load - it "
                f"is one where every reference to that name is ambiguous, "
                f"which is reported far from here and on the wrong unit."
            ),
        }

    problems = _check_bindings(model, planned)
    problems.extend(verify.check(
        model, [verify.Write(module, document) for _, _, document, _, _
                in planned]))
    changes = [f"{spec['kind']}: {module}.{document.get('Name')}"
               f"{' in ' + spec['folder'] if spec.get('folder') else ''}"
               for spec, _, document, _, _ in planned]

    if problems:
        return {
            "success": False, "project": key, "module": module,
            "applied": False, "changes": changes, "problems": problems,
            "created": [],
            "error": (
                f"{len(problems)} problem(s) with what these documents say, "
                f"so none of them was created. A name that resolves to "
                f"nothing is CE1613 once the model is checked; one that "
                f"resolves to the wrong thing is no error at all."
            ),
        }

    # The state of a creation is the names it is about to take and the
    # containers it is about to go into: nothing else can have claimed them
    # in between.
    state = {
        "names": sorted(f"{module}.{document.get('Name')}"
                        for _, _, document, _, _ in planned),
        # Only the containers that exist today. A folder created earlier in
        # this same plan is a container too, and holding the plan to an id
        # that is not in the model yet would refuse every batch that makes a
        # folder and fills it.
        "containers": sorted({container for _, _, _, container, _ in planned
                              if container in model.units}),
    }

    if dry_run:
        return {
            "success": True, "project": key, "module": module,
            "applied": False, "changes": changes, "problems": [],
            "state": state, "created": [],
            "next": (
                "Nothing was created. Read the list above, then call again "
                "with dry_run=false and state passed back as expect_state - "
                "which refuses if anything has since taken one of these names "
                "or removed one of these containers."
            ),
        }

    if not expect_state:
        return {
            "success": False, "project": key,
            "error": (
                "Creating needs expect_state, which comes from the dry run's "
                "'state'. Without it this would create documents against "
                "whatever the module holds now, rather than against the "
                "module the plan was read from."
            ),
        }

    stale = _check_state(model, module, expect_state, state)
    if stale:
        return {"success": False, "project": key, "module": module,
                "created": [], "error": stale}

    created = []
    try:
        for spec, unit_id, document, container, containment in planned:
            storage.create_unit(mpr, document, container, containment)
            created.append({"kind": spec["kind"],
                            "name": document.get("Name"),
                            "unit_id": unit_id})
    except Exception as e:                           # noqa: BLE001 - reported
        return {
            "success": False, "project": key, "module": module,
            "created": created,
            "error": (
                f"Creating stopped after {len(created)} of {len(planned)} "
                f"document(s), and the ones listed in 'created' are on disk. "
                f"Undo them with `git checkout` on mprcontents/ and the .mpr "
                f"rather than deleting them by hand. {e}"
            ),
        }

    return {
        "success": True, "project": key, "module": module, "applied": True,
        "changes": changes, "created": created,
        "next": (
            "Run tool_validate_model to see what the model makes of them. "
            "Undoing this is `git checkout` on mprcontents/ and the .mpr, "
            "which this server does not run for you."
        ),
    }


def _check_state(model, module, expected, now):
    """Whether the module is still the one the plan was read from."""
    if sorted(expected.get("names") or ()) != now["names"]:
        return (
            "The documents being created are not the ones the plan was made "
            "for. Run the dry run again and read it before applying."
        )
    # A name taken in the meantime is not checked here: the model is loaded
    # fresh on this call, so the name check above the plan already sees it and
    # refuses with the better message. Checking it twice would be a branch
    # that cannot fire, which reads like protection and is not.
    for container in expected.get("containers") or ():
        if container not in model.units and container != model.module_id(module):
            return (
                f"The container {container} the plan was going to write into "
                f"is no longer in the model. Nothing was created."
            )
    return None
