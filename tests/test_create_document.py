"""Creating documents: the plan, the names, and the containers.

Builds a throwaway app in a temp directory. Run it directly:

    python tests/test_create_document.py

Two cases carry the weight. A folder created earlier in the same call has to
be a container for what comes after it, or the ordinary shape of a feature is
two calls and the second one is the first thing that can half-apply. And a
batch that would take a name the module already uses is refused before
anything is created, because two documents of one name in one module is not a
model that fails to load - it is one where every reference to that name is
ambiguous, reported far away and on the wrong unit.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import domain_model as dm                 # noqa: E402
from engine import projects, storage                  # noqa: E402
from engine.model import Model                        # noqa: E402
from engine.shapes import M_DOMAIN, doc, lst          # noqa: E402
from tools.create_document import create_in           # noqa: E402

PASSED = FAILED = 0
WORKSPACE = MPR = None

SCHEMA = {
    "entity": "MyModule.MyEntity",
    "fields": {
        "name": {"attribute": "Name", "type": "String"},
        "lines": {"list": {
            "entity": "MyModule.MyOtherEntity",
            "association": "MyModule.MyEntity_MyOtherEntity",
            "fields": {"label": {"attribute": "Label", "type": "String"}},
        }},
    },
}


def case(title, fn, expect_error=False):
    global PASSED, FAILED
    try:
        fn()
        raised, message = False, ""
    except Exception as exc:                        # noqa: BLE001 - asserted
        raised, message = True, str(exc)
    if raised == expect_error:
        PASSED += 1
        print(f"[PASS] {title}")
    else:
        FAILED += 1
        print(f"[FAIL] {title}")
        print(f"       expected {'an error' if expect_error else 'no error'}, "
              f"got {'an error' if raised else 'none'}")
        if message:
            print(f"       {message[:300]}")


def fresh_app():
    """A module holding a domain model, one folder, and a microflow."""
    global WORKSPACE, MPR
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-create-test-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")

    module = doc("Projects$ModuleImpl", Name="MyModule")
    parent = dm.entity("MyEntity", [dm.attribute("Name", dm.a_string())],
                       x=0, y=0)
    child = dm.entity("MyOtherEntity",
                      [dm.attribute("Label", dm.a_string())], x=0, y=200)
    link = dm.association("MyEntity_MyOtherEntity", parent["$ID"],
                          child["$ID"])
    domain = doc("DomainModels$DomainModel",
                 Associations=lst(M_DOMAIN, [link]),
                 CrossAssociations=lst(M_DOMAIN),
                 Entities=lst(M_DOMAIN, [parent, child]))
    existing_folder = projects.folder("Existing")
    microflow = doc("Microflows$Microflow", Name="PRS_MyEntity_Get",
                    Flows=lst(3),
                    ObjectCollection=doc(
                        "Microflows$MicroflowObjectCollection",
                        Objects=lst(3)))
    security = doc("Security$ModuleSecurity",
                   ModuleRoles=lst(1, [doc("Security$ModuleRole",
                                           Name="MyRole")]))

    rows = [
        (module, None, ""),
        (domain, module["$ID"], "DomainModel"),
        (security, module["$ID"], "ModuleSecurity"),
        (existing_folder, module["$ID"], "Folders"),
        (microflow, module["$ID"], "Documents"),
    ]
    connection = sqlite3.connect(MPR)
    try:
        connection.execute(
            "CREATE TABLE Unit(UnitID BLOB NOT NULL, ContainerID BLOB, "
            "ContainmentName TEXT, TreeConflict LONG, ContentsHash TEXT, "
            "ContentsConflicts TEXT, PRIMARY KEY(UnitID))")
        for document, container, containment in rows:
            blob = storage.encode(document)
            path = storage.unit_path(
                MPR, str(uuid.UUID(bytes_le=document["$ID"])))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(blob)
            connection.execute(
                "INSERT INTO Unit VALUES (?, ?, ?, 0, ?, '')",
                (document["$ID"], container, containment,
                 storage.content_hash(blob)))
        connection.commit()
    finally:
        connection.close()


def apply(documents):
    """Rehearse then apply, which is how the tool is meant to be used."""
    plan = create_in(MPR, "MyModule", documents)
    assert plan["success"], plan
    return create_in(MPR, "MyModule", documents, dry_run=False,
                     expect_state=plan["state"])


def names_in(module="MyModule"):
    model = Model.load(MPR)
    return {n for n in model.names["document"] if n.startswith(module + ".")}


# -- the contract -------------------------------------------------------------

def creates_a_contract():
    fresh_app()
    result = apply([
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA},
        {"kind": "export_mapping", "name": "EXM_MyThing",
         "structure": "JSON_MyThing", "schema": SCHEMA},
        {"kind": "import_mapping", "name": "IMM_MyThing",
         "structure": "JSON_MyThing", "schema": SCHEMA, "keys": ["name"]},
    ])
    assert result["success"] is True, result
    assert len(result["created"]) == 3, result
    assert names_in() >= {"MyModule.JSON_MyThing", "MyModule.EXM_MyThing",
                          "MyModule.IMM_MyThing"}, names_in()


case("a structure and its two mappings are created together",
     creates_a_contract)


def each_unit_is_whole():
    fresh_app()
    result = apply([
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA}])
    unit_id = result["created"][0]["unit_id"]
    # read_unit refuses a root $ID that is not the id it is stored as, and a
    # blob whose hash the .mpr row does not carry
    document, _ = storage.read_unit(MPR, unit_id)
    storage.assert_root_identity(unit_id, document)
    assert document["Name"] == "JSON_MyThing"


case("a created unit's id, file name and root $ID are one value",
     each_unit_is_whole)


# -- folders ------------------------------------------------------------------

def a_folder_made_here_holds_what_follows():
    fresh_app()
    result = apply([
        {"kind": "folder", "name": "MyFeature"},
        {"kind": "json_structure", "name": "JSON_MyThing",
         "folder": "MyFeature", "schema": SCHEMA},
    ])
    assert result["success"] is True, result
    model = Model.load(MPR)
    folder = result["created"][0]["unit_id"]
    assert model.name_of(folder) == "MyFeature"
    assert result["created"][1]["unit_id"] in model.children(folder), \
        "the structure did not land in the folder made beside it"


case("a folder created in the same call is a container for what follows",
     a_folder_made_here_holds_what_follows)


def nested_folders():
    fresh_app()
    result = apply([
        {"kind": "folder", "name": "Outer"},
        {"kind": "folder", "name": "Inner", "folder": "Outer"},
        {"kind": "json_structure", "name": "JSON_MyThing",
         "folder": "Outer/Inner", "schema": SCHEMA},
    ])
    assert result["success"] is True, result
    model = Model.load(MPR)
    inner = result["created"][1]["unit_id"]
    assert result["created"][2]["unit_id"] in model.children(inner), result


case("a folder inside a folder, both made here, still holds it", nested_folders)


def an_existing_folder():
    fresh_app()
    result = apply([{"kind": "json_structure", "name": "JSON_MyThing",
                     "folder": "Existing", "schema": SCHEMA}])
    assert result["success"] is True, result


case("a folder the module already had is a container too", an_existing_folder)


def no_such_folder():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_MyThing",
         "folder": "NotThere", "schema": SCHEMA}])
    assert result["success"] is False, result
    assert "Existing" in result["error"], "it should say what folders there are"


case("a folder that is not there is refused, naming the ones that are",
     no_such_folder)


# -- names --------------------------------------------------------------------

def a_name_the_module_already_uses():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "PRS_MyEntity_Get",
         "schema": SCHEMA}])
    assert result["success"] is False, result
    assert "ambiguous" in result["error"], result
    assert result["created"] == [], result


case("a name the module already uses is refused before anything is created",
     a_name_the_module_already_uses)


def two_of_one_name_in_one_call():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA},
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA}])
    assert result["success"] is False, result


case("two documents of one name in one call is refused",
     two_of_one_name_in_one_call)


def someone_took_the_name_in_between():
    fresh_app()
    plan = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA}])
    apply([{"kind": "json_structure", "name": "JSON_MyThing",
            "schema": SCHEMA}])
    late = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA}],
        dry_run=False, expect_state=plan["state"])
    assert late["success"] is False, late
    assert "already has a document called" in late["error"], late
    assert late["created"] == [], late


case("a plan whose name was taken while it waited is refused",
     someone_took_the_name_in_between)


# -- references ---------------------------------------------------------------

def a_mapping_onto_an_entity_that_is_not_there():
    fresh_app()
    broken = {"entity": "MyModule.NoSuchEntity",
              "fields": {"name": {"attribute": "Name", "type": "String"}}}
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_X", "schema": broken},
        {"kind": "export_mapping", "name": "EXM_X", "structure": "JSON_X",
         "schema": broken}])
    assert result["success"] is False, result
    assert any("NoSuchEntity" in p for p in result["problems"]), result


case("a mapping binding to an entity that does not exist is refused",
     a_mapping_onto_an_entity_that_is_not_there)


def a_structure_binding_to_nothing():
    fresh_app()
    # A JSON structure carries no binding at all - the entity and attribute
    # live only in the mapping - so verify has nothing to look at here. The
    # schema is still a statement about the model, and the mapping built from
    # it later will be wrong in exactly this way.
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_X",
         "schema": {"entity": "MyModule.MyEntity",
                    "fields": {"n": {"attribute": "NotThere",
                                     "type": "String"}}}}])
    assert result["success"] is False, result
    assert any("NotThere" in p for p in result["problems"]), result


case("a schema naming an attribute that does not exist is refused, even "
     "where nothing would carry it", a_structure_binding_to_nothing)


def an_inherited_member_is_not_missing():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_X",
         "schema": {"entity": "MyModule.MyEntity",
                    "fields": {"when": {"attribute": "createdDate",
                                        "type": "DateTime"}}}}])
    assert result["success"] is True, result


case("a member every entity inherits from the platform is not called dead",
     an_inherited_member_is_not_missing)


def a_schema_naming_an_association_that_is_not_there():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_X",
         "schema": {"entity": "MyModule.MyEntity",
                    "fields": {"lines": {"list": {
                        "entity": "MyModule.MyOtherEntity",
                        "association": "MyModule.NoSuchAssociation",
                        "fields": {"l": {"attribute": "Label"}}}}}}}])
    assert result["success"] is False, result
    assert any("NoSuchAssociation" in p for p in result["problems"]), result


case("and the association a nested object is reached through is checked too",
     a_schema_naming_an_association_that_is_not_there)


def a_mapping_onto_a_structure_made_beside_it():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA},
        {"kind": "export_mapping", "name": "EXM_MyThing",
         "structure": "JSON_MyThing", "schema": SCHEMA}])
    assert result["success"] is True, result
    assert result["problems"] == [], result


case("a mapping pointing at the structure beside it in the batch resolves",
     a_mapping_onto_a_structure_made_beside_it)


# -- the service --------------------------------------------------------------

def a_rest_service():
    fresh_app()
    result = apply([
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA},
        {"kind": "export_mapping", "name": "EXM_MyThing",
         "structure": "JSON_MyThing", "schema": SCHEMA},
        {"kind": "rest_service", "name": "MyService", "path": "myservice",
         "roles": ["MyRole"],
         "resources": [{"name": "things", "operations": [
             {"method": "get", "path": "/things",
              "microflow": "PRS_MyEntity_Get",
              "export_mapping": "EXM_MyThing", "summary": "All of them"}]}]},
    ])
    assert result["success"] is True, result
    model = Model.load(MPR)
    service = [d for _, d in model.documents("Rest$PublishedRestService")][0]
    operation = service["Resources"][1]["Operations"][1]
    assert operation["HttpMethod"] == "GET", "the method was not normalised"
    assert operation["Microflow"] == "MyModule.PRS_MyEntity_Get", operation
    assert operation["ExportMapping"] == "MyModule.EXM_MyThing", operation


case("a REST service is created, with its short names qualified",
     a_rest_service)


def a_service_pointing_at_no_microflow():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "rest_service", "name": "MyService", "path": "myservice",
         "roles": ["MyRole"],
         "resources": [{"name": "things", "operations": [
             {"method": "GET", "path": "/things",
              "microflow": "PRS_LongGone"}]}]}])
    assert result["success"] is False, result
    assert any("PRS_LongGone" in p for p in result["problems"]), result


case("an operation behind a microflow that is not there is refused",
     a_service_pointing_at_no_microflow)


def a_resource_with_no_operations():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "rest_service", "name": "MyService", "path": "myservice",
         "resources": [{"name": "things", "operations": []}]}])
    assert result["success"] is False, result


case("a resource with no operations is refused", a_resource_with_no_operations)


# -- the vocabulary -----------------------------------------------------------

def an_enumeration_is_not_made_here():
    fresh_app()
    result = create_in(MPR, "MyModule",
                       [{"kind": "enumeration", "name": "ENUM_Whatever"}])
    assert "not created here yet" in result["error"], result
    assert "shape IS measured" in result["error"], result
    assert "tool_edit_document" in result["error"], result


def a_constant_is_created():
    fresh_app()
    result = apply([{"kind": "constant", "name": "CONST_Token",
                     "type": "String", "value": "a-placeholder"}])
    assert result["success"] is True, result
    model = Model.load(MPR)
    constant = [d for _, d in model.documents("Constants$Constant")][0]
    assert constant["Name"] == "CONST_Token", constant
    assert constant["DefaultValue"] == "a-placeholder", constant
    assert constant["Type"]["$Type"] == "DataTypes$StringType", constant
    # Off unless asked for: an exposed constant is sent to every browser that
    # loads the app, signed in or not.
    assert constant["ExposedToClient"] is False, constant


def a_constant_with_no_value():
    """Missing is refused; empty is a value, and `_need` would conflate them."""
    fresh_app()
    result = create_in(MPR, "MyModule",
                       [{"kind": "constant", "name": "CONST_Token",
                         "type": "String"}])
    assert "needs a 'value'" in result["error"], result

    plan = create_in(MPR, "MyModule",
                     [{"kind": "constant", "name": "CONST_Token",
                       "type": "String", "value": ""}])
    assert plan["success"] is True, plan


def a_microflow_with_a_split_is_created():
    """The shape a created microflow has that a spliced body cannot.

    Both branches end on their own, so the body has no exits at all - which
    `insert_steps` refuses and this path is for. The assertions are on the
    four key names that cost a capture each: an association retrieve holds
    `AssociationId`, a find is a `ListOperationsAction` - plural - holding
    its operation under `NewOperation` and its list under `ListName`, and a
    log message's node is an expression, stored with its quotes.
    """
    fresh_app()
    result = apply([{
        "kind": "microflow", "name": "ACT_MyEntity_Check",
        "parameters": [{"name": "Thing", "entity": "MyModule.MyEntity"}],
        "returns": {"entity": "MyModule.MyOtherEntity"},
        "roles": ["MyModule.MyRole"],
        "body": [
            {"step": "retrieve", "from": "Thing",
             "association": "MyModule.MyEntity_MyOtherEntity",
             "variable": "Lines"},
            {"step": "find", "list": "Lines",
             "attribute": "MyModule.MyOtherEntity.Label",
             "expression": "'wanted'", "variable": "Found"},
            {"step": "split", "caption": "Found?",
             "expression": "$Found != empty",
             "true": [{"step": "end", "value": "$Found"}],
             "false": [
                 {"step": "log", "level": "Warning", "node": "MyAudit",
                  "text": "Nothing matched."},
                 {"step": "end", "value": "empty"}]},
        ]}])
    assert result["success"] is True, result

    model = Model.load(MPR)
    flow = [d for _, d in model.documents("Microflows$Microflow")
            if d["Name"] == "ACT_MyEntity_Check"][0]
    nodes = {n.get("Action", n).get("$Type"): n.get("Action", n)
             for n in flow["ObjectCollection"]["Objects"][1:]}

    over = [n for n in nodes.values()
            if n.get("$Type") == "Microflows$RetrieveAction"
            and n["RetrieveSource"]["$Type"]
            == "Microflows$AssociationRetrieveSource"][0]
    assert over["RetrieveSource"]["AssociationId"] == \
        "MyModule.MyEntity_MyOtherEntity", over
    assert over["RetrieveSource"]["StartVariableName"] == "Thing", over

    find = nodes["Microflows$ListOperationsAction"]
    assert find["NewOperation"]["$Type"] == "Microflows$Find", find
    assert find["NewOperation"]["ListName"] == "Lines", find
    assert find["ResultVariableName"] == "Found", find

    log = nodes["Microflows$LogMessageAction"]
    assert log["Node"] == "'MyAudit'", "the node lost its quotes"
    assert log["Level"] == "Warning", log

    assert len([n for n in flow["ObjectCollection"]["Objects"][1:]
                if n.get("$Type") == "Microflows$EndEvent"]) == 2, \
        "each branch ends on its own"
    assert flow["AllowedModuleRoles"][1:] == ["MyModule.MyRole"], flow


def a_branch_that_does_not_end():
    """Refused rather than ended here: an end added would invent a return."""
    fresh_app()
    result = create_in(MPR, "MyModule", [{
        "kind": "microflow", "name": "ACT_MyEntity_Check",
        "returns": {"entity": "MyModule.MyEntity"},
        "body": [{"step": "retrieve", "entity": "MyModule.MyEntity",
                  "variable": "Thing", "single": True}]}])
    assert "do not end" in result["error"], result
    assert "invent a return value" in result["error"], result


def a_void_microflow_gets_its_end():
    fresh_app()
    result = apply([{
        "kind": "microflow", "name": "SUB_MyEntity_Touch",
        "body": [{"step": "retrieve", "entity": "MyModule.MyEntity",
                  "variable": "Thing", "single": True}]}])
    assert result["success"] is True, result
    model = Model.load(MPR)
    flow = [d for _, d in model.documents("Microflows$Microflow")
            if d["Name"] == "SUB_MyEntity_Touch"][0]
    ends = [n for n in flow["ObjectCollection"]["Objects"][1:]
            if n.get("$Type") == "Microflows$EndEvent"]
    assert len(ends) == 1, "a void body is closed for you"
    assert ends[0]["ReturnValue"] == "", ends[0]


def a_retrieve_that_names_both_sources():
    fresh_app()
    result = create_in(MPR, "MyModule", [{
        "kind": "microflow", "name": "SUB_MyEntity_Touch",
        "body": [{"step": "retrieve", "entity": "MyModule.MyEntity",
                  "association": "MyModule.MyEntity_MyOtherEntity",
                  "from": "Thing", "variable": "Lines"}]}])
    assert "names both" in result["error"], result


case("an enumeration says why it is not made here, not that it is unknown",
     an_enumeration_is_not_made_here)

case("a constant is created with the value it holds", a_constant_is_created)

case("a constant with no value is refused, and an empty one is not",
     a_constant_with_no_value)

case("a microflow is created with a split whose branches each end",
     a_microflow_with_a_split_is_created)

case("a branch left open in a microflow that returns something is refused",
     a_branch_that_does_not_end)

case("a void microflow has its single end added", a_void_microflow_gets_its_end)

case("a retrieve naming an entity and an association is refused",
     a_retrieve_that_names_both_sources)


def a_schema_leaf_that_says_nothing():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_X",
         "schema": {"entity": "MyModule.MyEntity",
                    "fields": {"name": {"type": "String"}}}}])
    assert result["success"] is False, result
    assert "binds to" in result["error"], result


case("a schema leaf that does not say what it binds to is refused",
     a_schema_leaf_that_says_nothing)


def a_primitive_with_no_value_type():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_X",
         "schema": {"entity": "MyModule.MyEntity",
                    "fields": {"n": {"attribute": "Name",
                                     "type": "Decimal"}}}}])
    assert result["success"] is False, result
    assert "Decimal" in result["error"], result


case("a primitive with no measured value type is refused up front",
     a_primitive_with_no_value_type)


def nothing_written_without_state():
    fresh_app()
    result = create_in(MPR, "MyModule", [
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA}],
        dry_run=False)
    assert result["success"] is False, result
    assert "expect_state" in result["error"], result
    assert names_in() == {"MyModule.PRS_MyEntity_Get"}, names_in()


case("creating without a plan behind it is refused",
     nothing_written_without_state)


def the_dry_run_creates_nothing():
    fresh_app()
    before = names_in()
    result = create_in(MPR, "MyModule", [
        {"kind": "folder", "name": "MyFeature"},
        {"kind": "json_structure", "name": "JSON_MyThing", "schema": SCHEMA}])
    assert result["success"] is True and result["applied"] is False, result
    assert result["created"] == [], result
    assert names_in() == before, "the dry run created something"


case("a dry run creates nothing at all", the_dry_run_creates_nothing)


if WORKSPACE:
    shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
