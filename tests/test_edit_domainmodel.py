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


def rule(default, roles=("MyModule.Administrator",), xpath=""):
    return doc("DomainModels$AccessRule",
               AllowCreate=False, AllowDelete=False,
               AllowedModuleRoles=lst(1, list(roles)),
               DefaultMemberAccessRights=default,
               Documentation="",
               MemberAccesses=lst(M_DOMAIN), XPathConstraint=xpath,
               XPathConstraintCaption="")


def module_security(*names):
    """Where role names live. A rule names them; it does not hold them."""
    return doc("Security$ModuleSecurity",
               ModuleRoles=lst(M_DOMAIN, [
                   doc("Security$ModuleRole", Description="", Name=name)
                   for name in names]))


def fresh_app():
    """A temp app: one module, one domain model, two entities."""
    global WORKSPACE, MPR, MODULE_ID, DOMAIN_ID
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-tool-test-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")

    module = doc("Projects$ModuleImpl", Name="MyModule")
    # Two rules, and the second names BOTH roles - which is the shape the
    # access-rule ops exist to split: one rule shared by a role that should
    # see everything and a role that should see its own rows only.
    parent = dm.entity(
        "MyEntity", [dm.attribute("Existing", dm.a_string())],
        x=100, y=100,
        access_rules=[rule("ReadWrite"),
                      rule("ReadOnly", roles=("MyModule.Administrator",
                                              "MyModule.Reviewer"))])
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
        security = module_security("Administrator", "Reviewer")
        for document, container, containment in (
                (module, None, ""),
                (domain, module["$ID"], "DomainModel"),
                (security, module["$ID"], "ModuleSecurity"),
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


# -- access rules --------------------------------------------------------------
#
# The op exists for one shape: a rule shared by a role that should see
# everything and a role that should see its own rows only, which gives the
# narrow role the wide one's reach and reports nothing anywhere. Splitting it
# is two ops in one call - narrow the old rule, add a new one for the role
# that was taken out - and the half that is easy to get wrong is the member
# list, which is why it is copied rather than computed.


def read_entity(name):
    document, _ = storage.read_unit(MPR, DOMAIN_ID)
    return dm.find_entity(document, name)


def splits_a_shared_rule():
    fresh_app()
    plan = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"role": "MyModule.Reviewer"},
         "roles": ["MyModule.Administrator"]},
        # by index, NOT by role: the op before it just took Reviewer out, and
        # the ops of one call are applied in order against the result of the
        # one before - so a selector naming that role would now match nothing
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 1},
         "xpath": "[Owner = '[%CurrentUser%]']", "allow_delete": True},
    ])
    assert plan["success"] is True, plan
    written = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"role": "MyModule.Reviewer"},
         "roles": ["MyModule.Administrator"]},
        # by index, NOT by role: the op before it just took Reviewer out, and
        # the ops of one call are applied in order against the result of the
        # one before - so a selector naming that role would now match nothing
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 1},
         "xpath": "[Owner = '[%CurrentUser%]']", "allow_delete": True},
    ], dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    rules = objects(read_entity("MyEntity")["AccessRules"])
    assert len(rules) == 3, len(rules)
    narrow = [r for r in rules if dm.rule_roles(r) == ["MyModule.Reviewer"]]
    assert len(narrow) == 1, [dm.rule_roles(r) for r in rules]
    assert narrow[0]["XPathConstraint"] == "[Owner = '[%CurrentUser%]']"
    assert narrow[0]["AllowDelete"] is True, narrow[0]
    # the ops are applied in order, so the second selector sees the first's
    # result: the rule it copies from is the one that still had Reviewer
    assert all("MyModule.Reviewer" not in dm.rule_roles(r)
               for r in rules if r is not narrow[0]), \
        [dm.rule_roles(r) for r in rules]


case("a shared rule is split into a wide one and a narrow one, in one write",
     splits_a_shared_rule)


def copies_the_member_list():
    """1,140 of 1,140 entities: every rule lists the same members."""
    fresh_app()
    # rule #0 is the one carrying a member: the fixture appends to
    # AccessRules[1], and AccessRules[0] is the list marker
    source = objects(read_entity("MyEntity")["AccessRules"])[0]
    expected = [(m.get("Attribute"), m.get("Association"),
                 m.get("AccessRights"))
                for m in objects(source["MemberAccesses"])]
    assert expected, "the fixture's second rule carries a member"

    plan = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0}}])
    assert plan["success"] is True, plan
    written = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0}}],
        dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    added = objects(read_entity("MyEntity")["AccessRules"])[-1]
    got = [(m.get("Attribute"), m.get("Association"), m.get("AccessRights"))
           for m in objects(added["MemberAccesses"])]
    assert got == expected, (got, expected)


case("the new rule carries the member list of the sibling it names, rights "
     "and order included", copies_the_member_list)


def overrides_the_rights():
    fresh_app()
    plan = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0},
         "rights": "None"}])
    assert plan["success"] is True, plan
    written = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0},
         "rights": "None"}], dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written
    added = objects(read_entity("MyEntity")["AccessRules"])[-1]
    rights = {m.get("AccessRights") for m in objects(added["MemberAccesses"])}
    assert rights == {"None"}, rights


case("'rights' sets every copied member at once", overrides_the_rights)


def refuses_an_ambiguous_rule():
    """One role in several rules of one entity is the normal case."""
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"role": "MyModule.Administrator"}, "xpath": "[x]"}])
    assert result["success"] is False, result
    assert "2 access rules" in result["error"], result
    assert "index" in result["error"], result


case("a role that sits in two rules of one entity is an ambiguous selector, "
     "and the refusal says how to break the tie", refuses_an_ambiguous_rule)


def refuses_a_selector_that_matches_nothing():
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"role": "MyModule.NoSuchRole"}, "xpath": "[x]"}])
    assert result["success"] is False, result
    assert "No access rule" in result["error"], result


case("a selector that matches no rule lists the ones there are",
     refuses_a_selector_that_matches_nothing)


def refuses_an_entity_with_no_rule():
    """No sibling means no measured member list, and no guessing at one."""
    fresh_app()
    document, _ = storage.read_unit(MPR, DOMAIN_ID)
    entity = dm.find_entity(document, "MyThirdEntity")
    entity["AccessRules"] = lst(M_DOMAIN)
    storage.write_unit(MPR, DOMAIN_ID, document)

    result = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyThirdEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0}}])
    assert result["success"] is False, result
    assert "no access rule to take a member list from" in result["error"], \
        result


case("an entity with no rule at all is refused rather than given an empty one",
     refuses_an_entity_with_no_rule)


def refuses_a_role_that_does_not_exist():
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.NoSuchRole"], "members_from": {"index": 0}}])
    assert result["success"] is False, result
    assert "not a module role" in result["error"], result


case("a rule for a role this app does not declare is refused",
     refuses_a_role_that_does_not_exist)


def refuses_a_rule_with_no_role():
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"index": 0}, "roles": []}])
    assert result["success"] is False, result


case("emptying a rule's roles is refused - that is a deletion, not a rule",
     refuses_a_rule_with_no_role)


def an_empty_xpath_removes_the_constraint():
    fresh_app()
    plan = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"index": 0}, "xpath": "[a]"}])
    assert plan["success"] is True, plan
    assert "'' -> '[a]'" in " ".join(plan["changes"]), plan["changes"]

    cleared = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity",
         "where": {"index": 0}, "xpath": ""}])
    assert cleared["success"] is True, cleared


case("an empty xpath is a value - removing the constraint - and not a "
     "missing argument", an_empty_xpath_removes_the_constraint)


def an_edit_that_changes_nothing():
    fresh_app()
    result = apply_operations(MPR, "MyModule", [
        {"op": "edit_access_rule", "entity": "MyEntity", "where": {"index": 0}}])
    assert result["success"] is False, result
    assert "changes nothing" in result["error"], result


case("an edit with no field named is refused rather than reported as done",
     an_edit_that_changes_nothing)


def adding_a_rule_keeps_the_member_count_consistent():
    """Adding a rule adds no member, so it cannot create the CE0066 state."""
    fresh_app()
    before = [len(objects(r["MemberAccesses"]))
              for r in objects(read_entity("MyEntity")["AccessRules"])]
    plan = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0}}])
    assert plan["success"] is True, plan
    written = apply_operations(MPR, "MyModule", [
        {"op": "add_access_rule", "entity": "MyEntity",
         "roles": ["MyModule.Reviewer"], "members_from": {"index": 0}}],
        dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written
    after = [len(objects(r["MemberAccesses"]))
             for r in objects(read_entity("MyEntity")["AccessRules"])]
    assert after == before + [before[0]], (before, after)


case("every rule of the entity still lists the same members afterwards",
     adding_a_rule_keeps_the_member_count_consistent)


if WORKSPACE:
    shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
