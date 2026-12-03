"""Structures and the mappings over them, which have to agree leaf for leaf.

Run it directly:

    python tests/test_contracts.py

The case that earns the module is the first one. A mapping whose `JsonPath` is
one character off its structure's `Path` is not an error Mendix reports - it
is a leaf that exports nothing - so the agreement is asserted here rather than
discovered in a payload.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import contracts, storage             # noqa: E402
from engine.documents import objects, walk        # noqa: E402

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


SCHEMA = contracts.Obj("MyModule.MyEntity", {
    "name": contracts.Attr("MyModule.MyEntity.Name", "String", "a name"),
    "count": contracts.Attr("MyModule.MyEntity.Count", "Integer", 0),
    "lines": contracts.ListOf(
        contracts.Obj("MyModule.MyLine", {
            "label": contracts.Attr("MyModule.MyLine.Label", "String", "x"),
        }, association="MyModule.MyLine_MyEntity")),
})


def paths(document, key):
    return {value for path, value in walk(document)
            if path.rsplit(".", 1)[-1].split("[")[0] == key}


# -- the agreement ------------------------------------------------------------

def agree_leaf_for_leaf():
    for as_array in (False, True):
        structure = contracts.schema_structure("S", SCHEMA, as_array=as_array)
        known = paths(structure, "Path")
        for kind, mapping in (
                ("export", contracts.export_mapping("E", "M.S", SCHEMA,
                                                    as_array=as_array)),
                ("import", contracts.import_mapping("I", "M.S", SCHEMA,
                                                    as_array=as_array))):
            missing = sorted(p for p in paths(mapping, "JsonPath")
                             if p and p not in known)
            assert not missing, (
                f"{kind} mapping (as_array={as_array}) points at "
                f"{missing}, which the structure does not have")


case("every mapping path exists in the structure, both kinds, both shapes",
     agree_leaf_for_leaf)


def exposed_names_agree():
    structure = contracts.schema_structure("S", SCHEMA)
    mapping = contracts.export_mapping("E", "M.S", SCHEMA)
    by_path = {}
    for element in _elements(structure):
        by_path[element.get("Path")] = element.get("ExposedName")
    for element in _elements(mapping):
        path = element.get("JsonPath")
        if path in by_path:
            assert by_path[path] == element.get("ExposedName"), (
                f"{path}: structure says {by_path[path]!r}, mapping says "
                f"{element.get('ExposedName')!r}")


def _elements(document):
    found = []

    def walk_nodes(node):
        if isinstance(node, dict):
            if "ExposedName" in node:
                found.append(node)
            for value in node.values():
                walk_nodes(value)
        elif isinstance(node, list):
            for value in node:
                walk_nodes(value)

    walk_nodes(document)
    return found


case("an exposed name is the same on both sides of the contract",
     exposed_names_agree)


# -- where the two kinds disagree, on purpose ---------------------------------

def export_wraps_an_array():
    export = contracts.export_mapping("E", "M.S", SCHEMA)
    kinds = {e.get("JsonPath"): e.get("ElementType") for e in _elements(export)}
    assert kinds.get("(Object)|lines") == "Array", kinds
    assert "(Object)|lines|(Object)" in kinds, "the object below it is missing"


case("an export mapping gives a JSON array an element of its own",
     export_wraps_an_array)


def import_does_not():
    mapping = contracts.import_mapping("I", "M.S", SCHEMA)
    kinds = {e.get("JsonPath"): e.get("ElementType")
             for e in _elements(mapping)}
    assert kinds.get("(Object)|lines") != "Array", (
        "an import mapping has no array element - measured, not reasoned")
    assert kinds.get("(Object)|lines|(Object)") == "Object", kinds


case("an import mapping puts its object straight at the array's path",
     import_does_not)


def root_shapes_differ_on_a_list():
    export = contracts.export_mapping("E", "M.S", SCHEMA, as_array=True)
    imported = contracts.import_mapping("I", "M.S", SCHEMA, as_array=True)
    assert objects(export["Elements"])[0]["JsonPath"] == "(Array)"
    assert objects(imported["Elements"])[0]["JsonPath"] == "(Array)|(Object)"


case("over a list payload the two kinds have different roots",
     root_shapes_differ_on_a_list)


# -- keys turn a POST into an upsert ------------------------------------------

def keys_mark_and_find():
    plain = contracts.import_mapping("I", "M.S", SCHEMA)
    keyed = contracts.import_mapping("I", "M.S", SCHEMA, keys=("name",))
    assert objects(plain["Elements"])[0]["ObjectHandling"] == "Create"
    root = objects(keyed["Elements"])[0]
    assert root["ObjectHandling"] == "Find", root["ObjectHandling"]
    assert root["ObjectHandlingBackup"] == "Create"
    marked = [e.get("ExposedName") for e in _elements(keyed)
              if e.get("IsKey")]
    assert marked == ["Name"], marked


case("naming a key makes the root Find with Create behind it - an upsert",
     keys_mark_and_find)


# -- structures from a sample --------------------------------------------------

def from_a_sample():
    structure = contracts.json_structure(
        "S", {"name": "x", "count": 1, "ok": True, "lines": [{"label": "y"}]})
    kinds = {e.get("Path"): e.get("PrimitiveType") for e in _elements(structure)}
    assert kinds["(Object)|name"] == "String", kinds
    assert kinds["(Object)|count"] == "Integer", kinds
    assert kinds["(Object)|ok"] == "Boolean", kinds
    assert kinds["(Object)|lines|(Object)|label"] == "String", kinds


case("a structure from a sample reads the primitive off the value",
     from_a_sample)


def a_date_needs_telling():
    sample = {"when": "2026-12-03"}
    guessed = contracts.json_structure("S", sample)
    told = contracts.json_structure("S", sample,
                                    primitives={"(Object)|when": "DateTime"})
    kinds = {e.get("Path"): e.get("PrimitiveType") for e in _elements(guessed)}
    assert kinds["(Object)|when"] == "String", "a date is a string in JSON"
    kinds = {e.get("Path"): e.get("PrimitiveType") for e in _elements(told)}
    assert kinds["(Object)|when"] == "DateTime", kinds


case("a date arrives as a string, and the override is the way to say so",
     a_date_needs_telling)


# -- the form -----------------------------------------------------------------

def everything_round_trips():
    for document in (contracts.schema_structure("S", SCHEMA),
                     contracts.schema_structure("S", SCHEMA, as_array=True),
                     contracts.export_mapping("E", "M.S", SCHEMA),
                     contracts.import_mapping("I", "M.S", SCHEMA,
                                              keys=("name",))):
        assert storage.decode(storage.encode(document)) == document
        storage.assert_unique_identities(document)


case("every document built here round-trips and has unique identities",
     everything_round_trips)


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
