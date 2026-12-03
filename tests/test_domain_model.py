"""Adding to a domain model: the attribute, and everything that goes with it.

Synthetic domain model, no app required. Run it directly:

    python tests/test_domain_model.py

The case that earns the module is the second one. An attribute appended to
`Attributes[]` and nowhere else is not an attribute: Studio Pro writes one
`MemberAccess` into every access rule of that entity at the same time, and an
app missing them answers `CE0066` at the next check - naming the module, and
neither the entity nor the attribute.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import domain_model as dm            # noqa: E402
from engine import storage                        # noqa: E402
from engine.documents import objects              # noqa: E402
from engine.shapes import M_DOMAIN, lst, new_id   # noqa: E402

PASSED = FAILED = 0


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
            print(f"       {message[:200]}")


def rule(default):
    return {
        "$ID": new_id(),
        "$Type": "DomainModels$AccessRule",
        "DefaultMemberAccessRights": default,
        "MemberAccesses": lst(M_DOMAIN),
        "XPathConstraint": "",
    }


def model(rules=("ReadWrite", "ReadOnly")):
    """A domain model with one entity carrying `rules` access rules."""
    return {
        "$ID": new_id(),
        "$Type": "DomainModels$DomainModel",
        "Associations": lst(M_DOMAIN),
        "CrossAssociations": lst(M_DOMAIN),
        "Entities": lst(M_DOMAIN, [
            dm.entity("MyEntity", [dm.attribute("Existing", dm.a_string())],
                      x=100, y=100, access_rules=[rule(r) for r in rules]),
            dm.entity("MyOtherEntity", [], x=100, y=400),
        ]),
    }


def accesses(document, entity_name):
    entity = dm.find_entity(document, entity_name)
    return [access for r in objects(entity.get("AccessRules", []))
            for access in objects(r.get("MemberAccesses", []))]


# -- the attribute, and its propagation ---------------------------------------

def appends():
    after, changes = dm.add_attribute(model(), "MyModule", "MyEntity",
                                      "MyAttribute", dm.a_integer())
    names = [a["Name"] for a in
             objects(dm.find_entity(after, "MyEntity")["Attributes"])]
    assert names == ["Existing", "MyAttribute"], names
    assert len(changes) == 2, changes


case("the attribute lands at the end of Attributes", appends)


def propagates():
    after, _ = dm.add_attribute(model(), "MyModule", "MyEntity",
                                "MyAttribute", dm.a_integer())
    granted = accesses(after, "MyEntity")
    assert len(granted) == 2, f"expected one per rule, got {len(granted)}"
    assert [a["AccessRights"] for a in granted] == ["ReadWrite", "ReadOnly"], \
        "rights did not come from each rule's own default"
    assert all(a["Attribute"] == "MyModule.MyEntity.MyAttribute"
               for a in granted), "a MemberAccess names its member by name"
    assert all(a["Association"] == "" for a in granted)


case("one MemberAccess per access rule, with that rule's own rights",
     propagates)


def rule_with_no_default():
    after, _ = dm.add_attribute(model(rules=(None,)), "MyModule", "MyEntity",
                                "MyAttribute", dm.a_integer())
    rights = [a["AccessRights"] for a in accesses(after, "MyEntity")]
    assert rights == ["None"], rights


case("a rule with no default gives 'None', not a crash", rule_with_no_default)


def no_rules_at_all():
    after, changes = dm.add_attribute(model(rules=()), "MyModule", "MyEntity",
                                      "MyAttribute", dm.a_integer())
    assert accesses(after, "MyEntity") == []
    assert "no access rules" in changes[-1], changes[-1]


case("an entity with no rules is reported rather than assumed",
     no_rules_at_all)


def leaves_the_original_alone():
    before = model()
    dm.add_attribute(before, "MyModule", "MyEntity", "MyAttribute",
                     dm.a_integer())
    names = [a["Name"] for a in
             objects(dm.find_entity(before, "MyEntity")["Attributes"])]
    assert names == ["Existing"], "the document handed in was mutated"


case("the operation does not touch the document it was given",
     leaves_the_original_alone)


def two_identities():
    after, _ = dm.add_attribute(model(), "MyModule", "MyEntity", "MyAttribute",
                                dm.a_integer())
    new = objects(dm.find_entity(after, "MyEntity")["Attributes"])[-1]
    assert new["$ID"] != new["GUID"], "$ID and GUID must differ"
    storage.assert_unique_identities(after)


case("an attribute carries two different identities", two_identities)


case("a second attribute of the same name is refused",
     lambda: dm.add_attribute(model(), "MyModule", "MyEntity", "Existing",
                              dm.a_string()), True)

case("an entity that is not in this domain model is refused",
     lambda: dm.add_attribute(model(), "MyModule", "NoSuchEntity", "X",
                              dm.a_string()), True)


# -- what inherits it ---------------------------------------------------------
#
# The case the first real run found. A write that satisfied every guard in
# this engine produced CE0066 on a real app, because the entity had three
# specialisations and their access rules were left alone. Measured afterwards
# over that app: 276 of 276 rules on a specialisation carry an entry for every
# attribute of every ancestor, and 1,167 of 1,167 carry every inherited
# association. No exceptions either way.

def with_an_heir(depth=1):
    """The model, plus a chain of entities specialising MyEntity."""
    document = model()
    parent = "MyModule.MyEntity"
    for step in range(depth):
        heir = dm.entity(f"Heir{step}", [], x=400, y=100 + 200 * step,
                         access_rules=[rule("ReadWrite"), rule(None)])
        heir["MaybeGeneralization"] = {
            "$ID": new_id(), "$Type": "DomainModels$Generalization",
            "Generalization": parent,
        }
        document["Entities"].append(heir)
        parent = f"MyModule.Heir{step}"
    return document


def reaches_the_specialisation():
    after, changes = dm.add_attribute(with_an_heir(), "MyModule", "MyEntity",
                                      "MyAttribute", dm.a_integer())
    granted = accesses(after, "Heir0")
    assert len(granted) == 2, f"expected one per rule of the heir, got {granted}"
    assert all(a["Attribute"] == "MyModule.MyEntity.MyAttribute"
               for a in granted), (
        "an inherited entry names the entity that declares the attribute, "
        "not the one that inherits it")
    assert any("inherits it" in line for line in changes), changes


case("an attribute reaches the access rules of what inherits it",
     reaches_the_specialisation)


def reaches_all_the_way_down():
    after, _ = dm.add_attribute(with_an_heir(depth=3), "MyModule", "MyEntity",
                                "MyAttribute", dm.a_integer())
    for step in range(3):
        granted = accesses(after, f"Heir{step}")
        assert len(granted) == 2, (f"Heir{step} got {len(granted)}")


case("and down a chain of them, not only the first", reaches_all_the_way_down)


def the_heir_keeps_its_own_rights():
    after, _ = dm.add_attribute(with_an_heir(), "MyModule", "MyEntity",
                                "MyAttribute", dm.a_integer())
    rights = [a["AccessRights"] for a in accesses(after, "Heir0")]
    assert rights == ["ReadWrite", "None"], (
        f"the heir's rights should come from its own rules: {rights}")


case("the inherited entry takes the heir's own default, not the parent's",
     the_heir_keeps_its_own_rights)


def the_other_way_round_is_not_propagation():
    after, _ = dm.add_attribute(with_an_heir(), "MyModule", "Heir0",
                                "MyAttribute", dm.a_integer())
    granted = [a for a in accesses(after, "MyEntity")
               if a.get("Attribute") == "MyModule.Heir0.MyAttribute"]
    assert not granted, "a generalisation does not inherit from its heir"


case("adding to the heir leaves the generalisation alone",
     the_other_way_round_is_not_propagation)


def descendants_are_found_transitively():
    found = dm.descendants(with_an_heir(depth=2), "MyModule", "MyEntity")
    assert sorted(e["Name"] for e in found) == ["Heir0", "Heir1"], found
    assert dm.descendants(model(), "MyModule", "MyEntity") == []


case("descendants are the whole chain, and empty when there is none",
     descendants_are_found_transitively)


# -- attribute types ----------------------------------------------------------

def string_takes_a_length():
    assert dm.attribute_type("String", 2)["Length"] == 2
    assert dm.attribute_type("String")["Length"] == 200


case("a String attribute takes a length", string_takes_a_length)

case("an unknown type is refused rather than defaulted to String",
     lambda: dm.attribute_type("Decimal"), True)

case("a length on a type that has none is refused",
     lambda: dm.attribute_type("Integer", 10), True)


# -- entities and associations ------------------------------------------------

def adds_an_entity():
    after, _ = dm.add_entity(model(), dm.entity("Third", [], x=0, y=0))
    assert "Third" in dm.entity_names(after)


case("an entity is appended", adds_an_entity)

case("an entity whose name is taken is refused",
     lambda: dm.add_entity(model(), dm.entity("MyEntity", [], x=0, y=0)), True)


def adds_an_association():
    document = model()
    entities = objects(document["Entities"])
    link = dm.association("MyEntity_MyOtherEntity", entities[0]["$ID"],
                          entities[1]["$ID"])
    after, _ = dm.add_association(document, link, "MyModule")
    assert len(objects(after["Associations"])) == 1
    # whatever it produces has to satisfy the storage guard
    storage.assert_storage_identity(document, after)


case("an association between two entities of this model is appended",
     adds_an_association)


def an_association_is_a_member_too():
    document = with_an_heir()
    entities = objects(document["Entities"])
    link = dm.association("MyEntity_MyOtherEntity", entities[0]["$ID"],
                          entities[1]["$ID"])
    after, _ = dm.add_association(document, link, "MyModule")
    on_owner = [a for a in accesses(after, "MyEntity")
                if a.get("Association") == "MyModule.MyEntity_MyOtherEntity"]
    on_heir = [a for a in accesses(after, "Heir0")
               if a.get("Association") == "MyModule.MyEntity_MyOtherEntity"]
    assert len(on_owner) == 2, on_owner
    assert len(on_heir) == 2, "the heir inherits the association too"
    assert all(a.get("Attribute") == "" for a in on_owner + on_heir)


case("a new association reaches the owner's rules and its heirs'",
     an_association_is_a_member_too)


def dangling_end():
    document = model()
    entities = objects(document["Entities"])
    link = dm.association("MyEntity_Elsewhere", entities[0]["$ID"], new_id())
    dm.add_association(document, link, "MyModule")


case("an end that is not an entity of this model is refused - that is a "
     "CrossAssociation", dangling_end, True)


# -- layout -------------------------------------------------------------------

def lands_below():
    x, y = dm.next_free_location(model())
    assert x == 100, x
    # the lowest box is at y=400 with no attributes: 400 + 80 + 40, on the grid
    assert y == 520, y
    assert y % 10 == 0, "a location has to sit on the grid"


case("a new entity is placed below the pile, on the grid", lands_below)


def empty_model_places_at_the_origin():
    assert dm.next_free_location({"Entities": lst(M_DOMAIN)}) == (0, 40)


case("an empty domain model places the first entity near the origin",
     empty_model_places_at_the_origin)


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
