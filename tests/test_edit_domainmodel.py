"""The first tool that writes: rehearse, then apply, against a throwaway app.

Builds a two-unit `.mpr` in a temp directory - a module and its domain model
- so no Mendix app is required. Run it directly:

    python tests/test_edit_domainmodel.py

The pair of cases that earns the test is the state check. A dry run is a plan
computed from a particular state of the model; applying it to a different one
would write a decision nobody reviewed over work nobody saw, and Studio Pro
saving in between is the ordinary way that happens.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import domain_model as dm                 # noqa: E402
from engine import storage                            # noqa: E402
from engine.documents import objects                  # noqa: E402
from engine.shapes import M_DOMAIN, doc, lst, new_id  # noqa: E402
from tools.edit_domainmodel import apply_operations   # noqa: E402

PASSED = FAILED = 0
WORKSPACE = MPR = None
MODULE_ID = DOMAIN_ID = None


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


def rule(default):
    return doc("DomainModels$AccessRule",
               AllowCreate=False, AllowDelete=False,
               DefaultMemberAccessRights=default,
               MemberAccesses=lst(M_DOMAIN), XPathConstraint="")


def fresh_app():
    """A temp app: one module, one domain model, two entities."""
    global WORKSPACE, MPR, MODULE_ID, DOMAIN_ID
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-tool-test-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")

    module = doc("Projects$ModuleImpl", Name="MyModule")
    parent = dm.entity("MyEntity", [dm.attribute("Existing", dm.a_string())],
                       x=100, y=100,
                       access_rules=[rule("ReadWrite"), rule("ReadOnly")])
    child = dm.entity("MyOtherEntity", [], x=100, y=400,
                      access_rules=[rule("ReadWrite")])
    third = dm.entity("MyThirdEntity", [], x=400, y=400,
                      access_rules=[rule("ReadOnly")])
    # An entity whose only distinguishing feature is that something in
    # another module inherits from it.
    inherited = dm.entity("MyInheritedEntity", [], x=700, y=100,
                          access_rules=[rule("ReadWrite")])
    link = dm.association("MyEntity_MyOtherEntity", parent["$ID"],
                          child["$ID"])
    parent["AccessRules"][1]["MemberAccesses"].append(
        dm.member_access("ReadWrite",
                         association_name="MyModule.MyEntity_MyOtherEntity"))
    domain = doc("DomainModels$DomainModel",
                 Associations=lst(M_DOMAIN, [link]),
                 CrossAssociations=lst(M_DOMAIN),
                 Entities=lst(M_DOMAIN, [parent, child, third, inherited]))

    other_module = doc("Projects$ModuleImpl", Name="OtherModule")
    foreign_heir = dm.entity("ForeignHeir", [], x=0, y=0,
                             access_rules=[rule("ReadWrite")])
    foreign_heir["MaybeGeneralization"] = {
        "$ID": new_id(), "$Type": "DomainModels$Generalization",
        "Generalization": "MyModule.MyInheritedEntity",
    }
    other_domain = doc("DomainModels$DomainModel",
                       Associations=lst(M_DOMAIN),
                       CrossAssociations=lst(M_DOMAIN),
                       Entities=lst(M_DOMAIN, [foreign_heir]))

    MODULE_ID = str(uuid.UUID(bytes_le=module["$ID"]))
    DOMAIN_ID = str(uuid.UUID(bytes_le=domain["$ID"]))

    connection = sqlite3.connect(MPR)
    try:
        connection.execute(
            "CREATE TABLE Unit(UnitID BLOB NOT NULL, ContainerID BLOB, "
            "ContainmentName TEXT, TreeConflict LONG, ContentsHash TEXT, "
            "ContentsConflicts TEXT, PRIMARY KEY(UnitID))")
        for document, container, containment in (
                (module, None, ""),
                (domain, module["$ID"], "DomainModel"),
                (other_module, None, ""),
                (other_domain, other_module["$ID"], "DomainModel")):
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


def read_domain():
    document, _ = storage.read_unit(MPR, DOMAIN_ID)
    return document


def add_one(**extra):
    return apply_operations(
        MPR, "MyModule",
        [{"op": "add_attribute", "entity": "MyEntity", "name": "MyAttribute",
          "type": "String", "length": 50}], **extra)


# -- the dry run ---------------------------------------------------------------

def rehearses_without_writing():
    fresh_app()
    before = storage.read_blob(storage.unit_path(MPR, DOMAIN_ID))
    result = add_one()
    assert result["success"] is True, result
    assert result["applied"] is False, result
    assert len(result["changes"]) == 2, result["changes"]
    assert result["state"] == {DOMAIN_ID: storage.content_hash(before)}, result
    assert storage.read_blob(storage.unit_path(MPR, DOMAIN_ID)) == before, \
        "the dry run touched the blob"


case("a dry run reports the change and leaves the unit alone",
     rehearses_without_writing)


def applies():
    fresh_app()
    plan = add_one()
    written = add_one(dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written
    assert written["applied"] is True, written
    names = [a["Name"] for a in
             objects(dm.find_entity(read_domain(), "MyEntity")["Attributes"])]
    assert names == ["Existing", "MyAttribute"], names


case("passing the state back applies it", applies)


def the_mpr_agrees_afterwards():
    fresh_app()
    plan = add_one()
    add_one(dry_run=False, expect_state=plan["state"])
    # read_unit refuses a blob whose hash the .mpr does not carry, so this
    # passing is the assertion that the row was updated with the blob
    storage.read_unit(MPR, DOMAIN_ID)


case("the blob and the .mpr row are still in step after the write",
     the_mpr_agrees_afterwards)


def propagation_reaches_disk():
    fresh_app()
    plan = add_one()
    add_one(dry_run=False, expect_state=plan["state"])
    entity = dm.find_entity(read_domain(), "MyEntity")
    granted = [a for r in objects(entity["AccessRules"])
               for a in objects(r["MemberAccesses"])
               if a.get("Attribute") == "MyModule.MyEntity.MyAttribute"]
    assert len(granted) == 2, f"expected one per rule, got {len(granted)}"
    assert [a["AccessRights"] for a in granted] == ["ReadWrite", "ReadOnly"]


case("the access rules reach disk with the attribute, not after it",
     propagation_reaches_disk)


# -- the state check -----------------------------------------------------------

def refuses_without_state():
    fresh_app()
    result = add_one(dry_run=False)
    assert result["success"] is False, result
    assert "expect_state" in result["error"], result


case("a write with no state behind it is refused", refuses_without_state)


def refuses_a_stale_plan():
    fresh_app()
    plan = add_one()
    # somebody else writes to the same unit in between
    other, _ = storage.read_unit(MPR, DOMAIN_ID)
    changed, _ = dm.add_attribute(other, "MyModule", "MyEntity",
                                  "SomebodyElse", dm.a_integer())
    storage.write_unit(MPR, DOMAIN_ID, changed)

    result = add_one(dry_run=False, expect_state=plan["state"])
    assert result["success"] is False, result
    assert "changed since the plan was made" in result["error"], result
    names = [a["Name"] for a in
             objects(dm.find_entity(read_domain(), "MyEntity")["Attributes"])]
    assert "MyAttribute" not in names, "the stale plan was applied anyway"


case("a plan made against a state that has moved is refused",
     refuses_a_stale_plan)


# -- moving an association's end -----------------------------------------------

def moves_an_end():
    fresh_app()
    before = dm.find_entity(read_domain(), "MyEntity")
    guid = objects(read_domain()["Associations"])[0]["GUID"]

    plan = apply_operations(MPR, "MyModule", [
        {"op": "move_association_end",
         "association": "MyEntity_MyOtherEntity",
         "new_parent": "MyThirdEntity"}])
    assert plan["success"] is True, plan
    applied = apply_operations(
        MPR, "MyModule",
        [{"op": "move_association_end",
          "association": "MyEntity_MyOtherEntity",
          "new_parent": "MyThirdEntity"}],
        dry_run=False, expect_state=plan["state"])
    assert applied["applied"] is True, applied

    after = read_domain()
    link = objects(after["Associations"])[0]
    third = dm.find_entity(after, "MyThirdEntity")
    assert link["ParentPointer"] == third["$ID"], "the end did not move"
    assert link["GUID"] != guid, "the GUID was kept - a duplicate catalogue key"
    left = [a for r in objects(before["AccessRules"])
            for a in objects(r["MemberAccesses"])]
    assert len(left) == 1, "the fixture should start with one MemberAccess"
    moved = [a for r in objects(third["AccessRules"])
             for a in objects(r["MemberAccesses"])
             if a.get("Association") == "MyModule.MyEntity_MyOtherEntity"]
    assert len(moved) == 1, moved


case("an association's end moves, with its GUID and its access rules",
     moves_an_end)


def refuses_an_end_outside_this_model():
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "move_association_end",
         "association": "MyEntity_MyOtherEntity",
         "new_parent": "AnEntityInAnotherModule"}])
    assert result["success"] is False, result
    assert "CrossAssociation" in result["error"], result


case("an end in another module is refused, naming what that would be",
     refuses_an_end_outside_this_model)


# -- an heir in another module -------------------------------------------------
#
# The refusal the first real run bought. An inherited member appears in the
# specialisation's access rules too, so adding one to a generalisation is an
# edit to every descendant - and a descendant in another module is a second
# unit, which one call cannot write atomically. Doing only this module's half
# leaves the app answering CE0066 and the tool reporting success.

def refuses_a_generalisation_with_an_heir_elsewhere():
    fresh_app()
    before = storage.read_blob(storage.unit_path(MPR, DOMAIN_ID))
    result = apply_operations(MPR, "MyModule", [
        {"op": "add_attribute", "entity": "MyInheritedEntity",
         "name": "MyAttribute", "type": "String"}])
    assert result["success"] is False, result
    assert "OtherModule.ForeignHeir" in result["error"], result
    assert "CE0066" in result["error"], result
    assert storage.read_blob(storage.unit_path(MPR, DOMAIN_ID)) == before


case("an attribute on an entity with an heir in another module is refused",
     refuses_a_generalisation_with_an_heir_elsewhere)


def an_entity_with_no_heirs_is_unaffected():
    fresh_app()
    result = add_one()
    assert result["success"] is True, result


case("and the refusal does not spread to entities that have none",
     an_entity_with_no_heirs_is_unaffected)


def refuses_moving_an_end_onto_one():
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "move_association_end",
         "association": "MyEntity_MyOtherEntity",
         "new_parent": "MyInheritedEntity"}])
    assert result["success"] is False, result
    assert "OtherModule.ForeignHeir" in result["error"], result


case("moving an association onto such an entity is refused too",
     refuses_moving_an_end_onto_one)


# -- ops in one call ------------------------------------------------------------

def two_ops_one_write():
    fresh_app()
    operations = [
        {"op": "add_attribute", "entity": "MyEntity", "name": "First",
         "type": "String"},
        {"op": "add_attribute", "entity": "MyOtherEntity", "name": "Second",
         "type": "Integer"},
    ]
    plan = apply_operations(MPR, "MyModule", operations)
    assert len(plan["changes"]) == 4, plan["changes"]
    assert plan["changes"][0].startswith("1."), plan["changes"]
    assert plan["changes"][2].startswith("2."), plan["changes"]
    written = apply_operations(MPR, "MyModule", operations, dry_run=False,
                               expect_state=plan["state"])
    assert written["applied"] is True, written
    after = read_domain()
    assert "First" in [a["Name"] for a in
                       objects(dm.find_entity(after, "MyEntity")["Attributes"])]
    assert "Second" in [a["Name"] for a in
                        objects(dm.find_entity(after,
                                               "MyOtherEntity")["Attributes"])]


case("two ops in one call are one write to one unit", two_ops_one_write)


def a_refused_op_writes_nothing():
    fresh_app()
    before = storage.read_blob(storage.unit_path(MPR, DOMAIN_ID))
    result = apply_operations(MPR, "MyModule", [
        {"op": "add_attribute", "entity": "MyEntity", "name": "First",
         "type": "String"},
        {"op": "add_attribute", "entity": "NoSuchEntity", "name": "Second",
         "type": "String"},
    ], dry_run=False, expect_state={DOMAIN_ID: storage.content_hash(before)})
    assert result["success"] is False, result
    assert storage.read_blob(storage.unit_path(MPR, DOMAIN_ID)) == before, \
        "the first op reached disk although the second was refused"


case("a batch whose second op is refused writes none of it",
     a_refused_op_writes_nothing)


# -- what the ops are --------------------------------------------------------

def planned_but_not_built():
    result = apply_operations(MPR, "MyModule",
                              [{"op": "create_entity", "name": "X"}])
    assert "not built yet" in result["error"], result


case("an op on the roadmap is told apart from one that does not exist",
     planned_but_not_built)


def missing_arguments():
    result = apply_operations(MPR, "MyModule",
                              [{"op": "add_attribute", "entity": "MyEntity"}])
    assert result["success"] is False, result
    # both, in one refusal - not the first one and then the next on retry
    assert "'name'" in result["error"] and "'type'" in result["error"], result


case("an op missing arguments names all of them at once", missing_arguments)


def not_an_object():
    result = apply_operations(MPR, "MyModule", ["add_attribute"])
    assert result["success"] is False, result


case("an operation that is not an object is refused", not_an_object)


if WORKSPACE:
    shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
