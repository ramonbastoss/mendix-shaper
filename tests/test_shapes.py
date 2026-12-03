"""The form an object takes: key order, list markers, identities.

Run it directly:

    python tests/test_shapes.py

The first case is the one that earns the module. Key order is
case-insensitive, and the wrong rule is invisible on a domain model - domain
models happen to hold no keys that collide on case - so a check against the
documents nearest to hand confirms it. The pair below is taken from a page,
which is where it shows.
"""

import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import shapes, storage  # noqa: E402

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


# -- key order ----------------------------------------------------------------

def collides_on_case():
    built = shapes.doc("Forms$Page", AllowedTypes="", Caption="",
                       AllowNonPersistableEntities=False, _Key="")
    order = [k for k in built if not k.startswith("$")]
    # `_` lower-cases to itself and sorts before every letter, which is why
    # `_Key` leads - measured first on 8,057 objects that carry it, every one
    # of them with `_Key` in front.
    assert order == ["_Key", "AllowedTypes", "AllowNonPersistableEntities",
                     "Caption"], order
    # the rule that would pass a domain-model-only check and fail here
    assert order != sorted(order), "ASCII order would give the same answer"


case("keys sort case-insensitively, not by ASCII", collides_on_case)


def dollar_first():
    built = shapes.doc("Any$Thing", Alpha=1, zeta=2)
    assert list(built)[:2] == ["$ID", "$Type"], list(built)


case("$ID and $Type come first on their own", dollar_first)


def encodes():
    built = shapes.doc("Any$Thing", Beta="b", alpha="a")
    assert storage.decode(storage.encode(built)) == built


case("what is built round-trips through the encoder", encodes)


# -- identities ---------------------------------------------------------------

def identity_is_little_endian():
    identity = shapes.new_id()
    assert isinstance(identity, bytes) and len(identity) == 16
    # the same value read back the way the .mpr reads it
    text = shapes.as_str(identity)
    assert shapes.as_bytes(text) == identity, "as_str/as_bytes disagree"
    # and not the big-endian spelling of the same uuid
    assert uuid.UUID(text).bytes != identity, "bytes, not bytes_le, was used"


case("an identity is 16 little-endian bytes, both ways round",
     identity_is_little_endian)


def fresh_each_time():
    assert shapes.new_id() != shapes.new_id()


case("every call mints a different identity", fresh_each_time)


def pinned_identity():
    pinned = shapes.new_id()
    assert shapes.doc("Any$Thing", _id=pinned)["$ID"] == pinned
    assert shapes.doc("Any$Thing", _id=shapes.as_str(pinned))["$ID"] == pinned


case("_id pins the identity, from bytes or from a string", pinned_identity)


# -- lists --------------------------------------------------------------------

def marker_leads():
    built = shapes.lst(shapes.M_DOMAIN, [{"a": 1}, {"b": 2}])
    assert built[0] == shapes.M_DOMAIN, built[0]
    assert len(built) == 3, "the marker is not an element, and is not a count"


case("a list carries its marker at the head", marker_leads)


def marker_is_not_a_count():
    short = shapes.lst(shapes.M_FLOWS, [{"a": 1}])
    long = shapes.lst(shapes.M_FLOWS, [{"a": 1}] * 9)
    assert short[0] == long[0], "the marker changed with the length"


case("the marker does not move when the list grows", marker_is_not_a_count)


def lst_copies():
    items = [{"a": 1}]
    built = shapes.lst(shapes.M_FLOWS, items)
    items.append({"b": 2})
    assert len(built) == 2, "appending to the source changed the document"


case("lst copies, so a later append does not reach the document", lst_copies)


# -- coordinates --------------------------------------------------------------

def semicolon():
    assert shapes.point(350, 360) == "350;360", shapes.point(350, 360)


case("a point is x;y with a semicolon", semicolon)


# -- data types ---------------------------------------------------------------

def value_types_are_datatypes():
    for name, builder in shapes.DATA_TYPE.items():
        kind = builder()["$Type"]
        assert kind.startswith("DataTypes$"), (name, kind)
        assert "AttributeType" not in kind, (
            f"{name} built an attribute type, which belongs to domain_model")


case("the value types are DataTypes$, never DomainModels$",
     value_types_are_datatypes)


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
