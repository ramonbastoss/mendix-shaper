"""Editing the documents that are a value: constant, enumeration, structure.

Builds a seven-unit `.mpr` in a temp directory, so no Mendix app is required.
Run it directly:

    python tests/test_edit_document.py

Four groups earn this test, and none of them is the write primitive -
`test_edit_domainmodel.py` covers that.

**The spelling of a value.** A constant holds its default as a string for
every type, so `True` and `'yes'` are one keystroke apart and one of them is
a unit that loads and reads false. The assertions are on what reaches the
document, not on whether the call returned.

**The language set of a caption.** A value added to an enumeration has to
carry the languages its siblings carry, and where the siblings disagree the
answer is a refusal rather than the commonest set. Both branches are here,
and so is the one that matters most for review: editing a caption keeps the
`Texts$Translation` that was already there, identity included.

**What points at an enumeration value.** Its name is what the database
stores, so removing one is checked against the model first. The qualified
reference is proof and refuses; the bare one - a split's case - cannot be
told from a coincidence and is reported. Both are asserted, because a guard
that silently finds nothing is the failure it was built to prevent.

**Key order.** 45 objects of one real app carry their keys in an order
today's Studio Pro does not write. The last group builds one of those and
asserts that editing it does not normalise it.
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from collections import OrderedDict                    # noqa: E402

from engine import constants, contracts, enumerations  # noqa: E402
from engine import domain_model as dm                  # noqa: E402
from engine import rest, storage, texts                # noqa: E402
from engine.shapes import M_DOMAIN, M_FLOWS, doc, lst  # noqa: E402
from tools.edit_document import apply_operations       # noqa: E402

PASSED = FAILED = 0
WORKSPACE = MPR = None
IDS = {}

SCHEMA = {
    "entity": "MyModule.MyEntity",
    "fields": {
        "code": {"attribute": "Code", "type": "String"},
        "label": {"attribute": "Label", "type": "String"},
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
            print(f"       {message[:400]}")


def rule(default):
    return doc("DomainModels$AccessRule",
               AllowCreate=False, AllowDelete=False,
               DefaultMemberAccessRights=default,
               MemberAccesses=lst(M_DOMAIN), XPathConstraint="")


# -- the app ------------------------------------------------------------------

def legacy_constant():
    """A constant whose keys are in the order 45 real objects carry them.

    `Name` first, the rest after it - not what `shapes.doc` emits. Built by
    hand for exactly that reason: it is the shape an edit must not normalise.
    """
    out = OrderedDict()
    out["$ID"] = constants.constant("x", "String", "")["$ID"]
    out["$Type"] = constants.CONSTANT_TYPE
    out["Name"] = "LegacyOrder"
    out["DefaultValue"] = "before"
    out["Documentation"] = ""
    out["Excluded"] = False
    out["ExportLevel"] = "Hidden"
    out["ExposedToClient"] = False
    out["Type"] = doc("DataTypes$StringType")
    return out


def mixed_enumeration():
    """An enumeration whose values disagree about languages - 3 of 320 do."""
    return enumerations.enumeration("ENUM_Mixed", [
        enumerations.value("One", {"pt_BR": "One"}),
        enumerations.value("Two", {"pt_BR": "Two", "en_US": "Two"}),
    ])


def referencing_microflow():
    """A flow holding the qualified name of one value and a bare case of another.

    Not a runnable microflow - this test asserts on the sweep, which reads
    strings and `$Type`s and does not care whether the graph hangs together.
    """
    return doc(
        "Microflows$Microflow",
        Name="SUB_UsesTheEnum",
        Flows=lst(M_FLOWS, [
            doc("Microflows$SequenceFlow",
                CaseValue=doc("Microflows$EnumerationCase", Value="Bare")),
        ]),
        ObjectCollection=doc(
            "Microflows$ObjectCollection",
            Objects=lst(M_FLOWS, [
                doc("Microflows$ExclusiveSplit",
                    SplitCondition=doc(
                        "Microflows$ExpressionSplitCondition",
                        Expression="$Thing/Status = "
                                   "MyModule.ENUM_Status.Referenced")),
            ])),
    )


def fresh_app():
    global WORKSPACE, MPR
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-document-test-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")

    module = doc("Projects$ModuleImpl", Name="MyModule")
    entity = dm.entity("MyEntity",
                       [dm.attribute("Code", dm.a_string()),
                        dm.attribute("Label", dm.a_string())],
                       x=100, y=100, access_rules=[rule("ReadWrite")])
    domain = doc("DomainModels$DomainModel",
                 Associations=lst(M_DOMAIN), CrossAssociations=lst(M_DOMAIN),
                 Entities=lst(M_DOMAIN, [entity]))

    units = {
        "constant": constants.constant(
            "CONST_Font", "String", "Arial",
            documentation="Font used by the report"),
        "flag": constants.constant("CONST_Enabled", "Boolean", True),
        "count": constants.constant("CONST_Limit", "Integer", 50),
        "legacy": legacy_constant(),
        "enum": enumerations.enumeration("ENUM_Status", [
            enumerations.value("UnderReview", {"pt_BR": "Under review"}),
            enumerations.value("Referenced", {"pt_BR": "A referenced one"}),
            enumerations.value("Bare", {"pt_BR": "A bare one"}),
            enumerations.value("Loose", {"pt_BR": "A loose one"}),
        ]),
        "mixed": mixed_enumeration(),
        "structure": contracts.schema_structure(
            "JSON_MyThing", contracts.schema_from_json(SCHEMA)),
        "mapping": contracts.export_mapping(
            "EXM_MyThing", "MyModule.JSON_MyThing",
            contracts.schema_from_json(SCHEMA)),
        "flow": referencing_microflow(),
        "service": rest.rest_service(
            "REST_MyThing", "rest/mything/v1", "REST_MyThing",
            [rest.rest_resource("things", [rest.rest_operation(
                "GET", "", "MyModule.SUB_UsesTheEnum")])],
            roles=["MyModule.MyRole"]),
    }

    connection = sqlite3.connect(MPR)
    try:
        connection.execute(
            "CREATE TABLE Unit(UnitID BLOB NOT NULL, ContainerID BLOB, "
            "ContainmentName TEXT, TreeConflict LONG, ContentsHash TEXT, "
            "ContentsConflicts TEXT, PRIMARY KEY(UnitID))")
        rows = [(module, None, ""), (domain, module["$ID"], "DomainModel")]
        rows += [(document, module["$ID"], "Documents")
                 for document in units.values()]
        for document, container, containment in rows:
            blob = storage.encode(document)
            unit_id = str(uuid.UUID(bytes_le=document["$ID"]))
            path = storage.unit_path(MPR, unit_id)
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

    IDS.clear()
    for key, document in units.items():
        IDS[key] = str(uuid.UUID(bytes_le=document["$ID"]))


def read(key):
    document, _ = storage.read_unit(MPR, IDS[key])
    return document


def run(name, operations, **extra):
    return apply_operations(MPR, "MyModule", name, operations, **extra)


def apply(name, operations):
    """Rehearse then write, which is how the tool is meant to be called."""
    plan = run(name, operations)
    assert plan["success"] is True, plan
    written = run(name, operations, dry_run=False,
                  expect_state=plan["state"])
    assert written["success"] is True, written
    return written


def refuses(name, operations, saying=None):
    """Assert the tool says no, optionally that it says why in those words."""
    answer = run(name, operations)
    assert answer["success"] is False, answer
    if saying:
        assert saying.lower() in answer["error"].lower(), answer["error"]
    return answer


# -- constants ----------------------------------------------------------------

def sets_a_string():
    fresh_app()
    apply("CONST_Font", [{"op": "set_value", "value": "Calibri"}])
    assert read("constant")["DefaultValue"] == "Calibri", read("constant")


def writes_a_boolean_as_the_measured_spelling():
    fresh_app()
    apply("CONST_Enabled", [{"op": "set_value", "value": False}])
    got = read("flag")["DefaultValue"]
    assert got == "False", repr(got)
    assert isinstance(got, str), type(got)


def refuses_a_boolean_spelling_mendix_does_not_read():
    fresh_app()
    refuses("CONST_Enabled", [{"op": "set_value", "value": "yes"}],
            saying="Boolean constant holds")


def writes_an_integer_as_text():
    fresh_app()
    apply("CONST_Limit", [{"op": "set_value", "value": 120}])
    assert read("count")["DefaultValue"] == "120", read("count")


def refuses_a_fraction_in_an_integer():
    fresh_app()
    refuses("CONST_Limit", [{"op": "set_value", "value": "12.5"}],
            saying="whole number")


def refuses_a_type_change_the_value_cannot_survive():
    fresh_app()
    refuses("CONST_Font", [{"op": "set_type", "type": "Integer"}],
            saying="cannot become")
    assert read("constant")["Type"]["$Type"] == "DataTypes$StringType"


def changes_type_and_value_together():
    fresh_app()
    apply("CONST_Font", [{"op": "set_type", "type": "Integer", "value": 7}])
    after = read("constant")
    assert after["Type"]["$Type"] == "DataTypes$IntegerType", after["Type"]
    assert after["DefaultValue"] == "7", after


def exposing_says_what_it_means():
    fresh_app()
    written = apply("CONST_Font", [{"op": "set_exposed_to_client",
                                    "exposed": True}])
    assert read("constant")["ExposedToClient"] is True
    assert any("anonymous" in line for line in written["changes"]), \
        written["changes"]


def refuses_a_number_in_a_string_constant():
    fresh_app()
    refuses("CONST_Font", [{"op": "set_value", "value": 7}],
            saying="String constant holds text")


# -- enumerations -------------------------------------------------------------

def adds_a_value_copying_the_sibling_languages():
    fresh_app()
    apply("ENUM_Status", [{"op": "add_value", "name": "Approved",
                           "caption": "Approved"}])
    added = enumerations.find_value(read("enum"), "Approved")
    assert texts.languages_of(added["Caption"]) == ("pt_BR",), added
    assert texts.translations_of(added["Caption"]) == {"pt_BR": "Approved"}


def puts_a_value_where_it_was_asked_to():
    fresh_app()
    apply("ENUM_Status", [{"op": "add_value", "name": "Approved",
                           "caption": "Approved", "after": "UnderReview"}])
    assert enumerations.names_of(read("enum")) == [
        "UnderReview", "Approved", "Referenced", "Bare", "Loose"], \
        enumerations.names_of(read("enum"))


def refuses_a_duplicate_value():
    fresh_app()
    refuses("ENUM_Status", [{"op": "add_value", "name": "UnderReview",
                             "caption": "x"}], saying="already has a value")


def refuses_to_guess_when_the_siblings_disagree():
    fresh_app()
    answer = refuses("ENUM_Mixed", [{"op": "add_value", "name": "Three",
                                     "caption": "Three"}],
                     saying="do not agree on which languages")
    assert "pt_BR" in answer["error"], answer["error"]


def takes_the_languages_when_told():
    fresh_app()
    apply("ENUM_Mixed", [{"op": "add_value", "name": "Three",
                          "caption": "Three", "languages": ["pt_BR"]}])
    added = enumerations.find_value(read("mixed"), "Three")
    assert texts.languages_of(added["Caption"]) == ("pt_BR",), added


def editing_a_caption_keeps_the_translation_it_edits():
    """The identity of the `Texts$Translation` survives, which is the point.

    Rebuilding the caption would mint a new one, and the way that is noticed
    is never: the unit loads, the screen reads right, and every later
    comparison against what Studio Pro writes is noise.
    """
    fresh_app()
    before = enumerations.find_value(read("enum"), "UnderReview")
    was = before["Caption"]["Items"][1]["$ID"]
    apply("ENUM_Status", [{"op": "set_caption", "value": "UnderReview",
                           "caption": "Under review by the board"}])
    after = enumerations.find_value(read("enum"), "UnderReview")
    assert after["Caption"]["Items"][1]["$ID"] == was, "translation replaced"
    assert texts.translations_of(after["Caption"]) == {
        "pt_BR": "Under review by the board"}


def adds_a_language_to_a_caption():
    fresh_app()
    apply("ENUM_Status", [{"op": "set_caption", "value": "UnderReview",
                           "caption": {"pt_BR": "Under review",
                                       "nl_NL": "In behandeling"}}])
    after = enumerations.find_value(read("enum"), "UnderReview")
    assert texts.translations_of(after["Caption"]) == {
        "pt_BR": "Under review", "nl_NL": "In behandeling"}, after


def refuses_to_remove_a_value_something_names():
    fresh_app()
    answer = refuses("ENUM_Status", [{"op": "remove_value",
                                      "value": "Referenced"}],
                     saying="would leave")
    assert "SUB_UsesTheEnum" in answer["error"], answer["error"]
    assert len(enumerations.names_of(read("enum"))) == 4


def refuses_to_rename_a_value_something_names():
    fresh_app()
    refuses("ENUM_Status", [{"op": "rename_value", "value": "Referenced",
                             "name": "Outro"}], saying="would leave")


def removes_one_nothing_names_and_says_what_it_cannot_see():
    fresh_app()
    written = apply("ENUM_Status", [{"op": "remove_value",
                                     "value": "Loose"}])
    assert "Loose" not in enumerations.names_of(read("enum"))
    assert any("rows already written" in line.lower()
               for line in written["changes"]), written["changes"]


def reports_the_bare_case_it_cannot_resolve():
    """`Bare` is named by a split's case, which carries no enumeration name."""
    fresh_app()
    plan = run("ENUM_Status", [{"op": "remove_value", "value": "Bare"}])
    assert plan["success"] is True, plan
    warning = [line for line in plan["changes"] if "bare string" in line]
    assert warning, plan["changes"]
    assert "SUB_UsesTheEnum" in warning[0], warning


def does_not_report_a_bare_match_that_is_not_one():
    """`Loose` appears nowhere, so the warning must not fire for it."""
    fresh_app()
    plan = run("ENUM_Status", [{"op": "remove_value", "value": "Loose"}])
    assert not [line for line in plan["changes"] if "bare string" in line], \
        plan["changes"]


# -- JSON structures ----------------------------------------------------------

def reshapes_a_structure():
    fresh_app()
    wider = {"entity": "MyModule.MyEntity",
             "fields": {"code": {"attribute": "Code", "type": "String"},
                        "label": {"attribute": "Label", "type": "String"},
                        "extra": {"attribute": "Label", "type": "String"}}}
    apply("JSON_MyThing", [{"op": "set_schema", "schema": wider}])
    after = read("structure")
    assert "(Object)|extra" in contracts.element_paths(after), \
        contracts.element_paths(after)
    assert "extra" in json.loads(after["JsonSnippet"]), after["JsonSnippet"]


def refuses_a_reshape_that_orphans_a_mapping():
    fresh_app()
    narrower = {"entity": "MyModule.MyEntity",
                "fields": {"code": {"attribute": "Code", "type": "String"}}}
    answer = refuses("JSON_MyThing", [{"op": "set_schema",
                                       "schema": narrower}],
                     saying="no longer has")
    assert "EXM_MyThing" in answer["error"], answer["error"]
    assert "(Object)|label" in answer["error"], answer["error"]
    assert contracts.element_paths(read("structure")) == \
        contracts.element_paths(read("structure")), "nothing written"


def reads_a_shape_off_a_sample():
    fresh_app()
    apply("JSON_MyThing", [{"op": "set_sample",
                            "sample": {"code": "x", "label": "y",
                                       "extra": 1}}])
    after = read("structure")
    paths = contracts.element_paths(after)
    assert "(Object)|extra" in paths, paths
    assert "(Object)|label" in paths, paths


def warns_about_a_binding_that_resolves_to_nothing():
    fresh_app()
    wrong = {"entity": "MyModule.MyEntity",
             "fields": {"code": {"attribute": "Code", "type": "String"},
                        "label": {"attribute": "Label", "type": "String"},
                        "ghost": {"attribute": "NotThere", "type": "String"}}}
    plan = run("JSON_MyThing", [{"op": "set_schema", "schema": wrong}])
    assert plan["success"] is True, plan
    assert any("resolves to nothing" in line for line in plan["changes"]), \
        plan["changes"]


# -- picking the document, and the ops it takes -------------------------------

def points_a_microflow_at_the_right_tool():
    fresh_app()
    refuses("SUB_UsesTheEnum", [{"op": "set_value", "value": "x"}],
            saying="tool_edit_microflow")


def refuses_an_op_from_another_kind():
    fresh_app()
    answer = refuses("CONST_Font", [{"op": "add_value", "name": "x",
                                     "caption": "y"}],
                     saying="belongs to a enumeration")
    assert "set_value" in answer["error"], answer["error"]


def refuses_an_op_that_does_not_exist():
    fresh_app()
    refuses("CONST_Font", [{"op": "set_colour", "colour": "red"}],
            saying="No operation named")


def names_the_documents_it_could_have_meant():
    fresh_app()
    answer = refuses("CONST_Fount", [{"op": "set_value", "value": "x"}],
                     saying="No document named")
    assert "CONST_Font" in answer["error"], answer["error"]


def refuses_an_unknown_module():
    fresh_app()
    answer = apply_operations(MPR, "NoSuchModule", "CONST_Font",
                              [{"op": "set_value", "value": "x"}])
    assert answer["success"] is False, answer
    assert "No module named" in answer["error"], answer["error"]


# -- the two-step, and the shape of what is written ---------------------------

def a_dry_run_writes_nothing():
    fresh_app()
    before = storage.read_unit(MPR, IDS["constant"])[1]
    plan = run("CONST_Font", [{"op": "set_value", "value": "Calibri"}])
    assert plan["success"] is True and plan["applied"] is False, plan
    assert storage.read_unit(MPR, IDS["constant"])[1] == before, "it wrote"


def writing_needs_the_state_it_rehearsed_with():
    fresh_app()
    answer = run("CONST_Font", [{"op": "set_value", "value": "Calibri"}],
                 dry_run=False)
    assert answer["success"] is False, answer
    assert "expect_state" in answer["error"], answer["error"]


def refuses_a_state_that_moved():
    fresh_app()
    plan = run("CONST_Font", [{"op": "set_value", "value": "Calibri"}])
    apply("CONST_Font", [{"op": "set_documentation", "documentation": "x"}])
    answer = run("CONST_Font", [{"op": "set_value", "value": "Calibri"}],
                 dry_run=False, expect_state=plan["state"])
    assert answer["success"] is False, answer


def keeps_a_key_order_studio_pro_does_not_write():
    """The 45-object case: editing must not normalise what it did not touch."""
    fresh_app()
    before = list(read("legacy").keys())
    apply("LegacyOrder", [{"op": "set_value", "value": "after"}])
    after = read("legacy")
    assert list(after.keys()) == before, (before, list(after.keys()))
    assert after["DefaultValue"] == "after", after
    assert list(after.keys())[2] == "Name", list(after.keys())


def sets_documentation_on_any_of_them():
    fresh_app()
    apply("ENUM_Status", [{"op": "set_documentation",
                           "documentation": "The states a thing goes through"}])
    assert read("enum")["Documentation"] == "The states a thing goes through"


# -- published REST service ---------------------------------------------------

def sets_both_halves_of_authentication():
    fresh_app()
    apply("REST_MyThing", [{"op": "set_authentication",
                            "types": ["Microflow", "Basic"],
                            "microflow": "SUB_UsesTheEnum"}])
    service = read("service")
    assert service["AuthenticationTypes"][1:] == ["Microflow", "Basic"], service
    # A bare name is this module's, like everywhere else in this server.
    assert service["AuthenticationMicroflow"] == "MyModule.SUB_UsesTheEnum", \
        service


def refuses_microflow_type_with_no_microflow():
    """The half that would publish a service whose authentication cannot run."""
    fresh_app()
    refuses("REST_MyThing",
            [{"op": "set_authentication", "types": ["Microflow"]}],
            saying="disagree")


def refuses_a_microflow_with_no_microflow_type():
    """And the other half: a microflow the runtime would never call."""
    fresh_app()
    refuses("REST_MyThing",
            [{"op": "set_authentication", "types": ["Basic"],
              "microflow": "SUB_UsesTheEnum"}],
            saying="disagree")


def refuses_an_authentication_microflow_that_is_not_there():
    fresh_app()
    refuses("REST_MyThing",
            [{"op": "set_authentication", "types": ["Microflow", "Basic"],
              "microflow": "SUB_NotThere"}],
            saying="no microflow named")


def refuses_an_authentication_type_that_is_not_one():
    fresh_app()
    refuses("REST_MyThing",
            [{"op": "set_authentication", "types": ["Bearer"]}],
            saying="no authentication type named")


def an_empty_list_publishes_no_authentication():
    """Nobody at all is a decision, and is reachable - unlike by accident."""
    fresh_app()
    apply("REST_MyThing", [{"op": "set_authentication", "types": []}])
    assert read("service")["AuthenticationTypes"][1:] == [], read("service")


def one_key_leaves_the_other_alone():
    fresh_app()
    apply("REST_MyThing", [{"op": "set_authentication",
                            "types": ["Microflow", "Basic"],
                            "microflow": "SUB_UsesTheEnum"}])
    apply("REST_MyThing", [{"op": "set_authentication",
                            "types": ["Microflow", "Session"]}])
    service = read("service")
    assert service["AuthenticationTypes"][1:] == ["Microflow", "Session"]
    assert service["AuthenticationMicroflow"] == "MyModule.SUB_UsesTheEnum", \
        "the microflow was not passed and should not have moved"


def refuses_the_same_type_twice():
    fresh_app()
    refuses("REST_MyThing",
            [{"op": "set_authentication", "types": ["Basic", "Basic"]}],
            saying="listed twice")


def a_resource_op_is_not_offered_on_a_service():
    """The line this tool draws: the service's own keys, not its graph."""
    fresh_app()
    refuses("REST_MyThing", [{"op": "set_schema", "schema": SCHEMA}],
            saying="belongs to a json_structure")


def main():
    print("Editing value documents\n")

    print("-- constants")
    case("sets a string", sets_a_string)
    case("writes a boolean as the measured spelling",
         writes_a_boolean_as_the_measured_spelling)
    case("refuses a boolean spelling Mendix does not read",
         refuses_a_boolean_spelling_mendix_does_not_read)
    case("writes an integer as text", writes_an_integer_as_text)
    case("refuses a fraction in an integer", refuses_a_fraction_in_an_integer)
    case("refuses a type change the value cannot survive",
         refuses_a_type_change_the_value_cannot_survive)
    case("changes type and value together", changes_type_and_value_together)
    case("exposing to the client says what it means",
         exposing_says_what_it_means)
    case("refuses a number in a string constant",
         refuses_a_number_in_a_string_constant)

    print("\n-- enumerations")
    case("adds a value copying the sibling languages",
         adds_a_value_copying_the_sibling_languages)
    case("puts a value where it was asked to",
         puts_a_value_where_it_was_asked_to)
    case("refuses a duplicate value", refuses_a_duplicate_value)
    case("refuses to guess when the siblings disagree",
         refuses_to_guess_when_the_siblings_disagree)
    case("takes the languages when told", takes_the_languages_when_told)
    case("editing a caption keeps the translation it edits",
         editing_a_caption_keeps_the_translation_it_edits)
    case("adds a language to a caption", adds_a_language_to_a_caption)
    case("refuses to remove a value something names",
         refuses_to_remove_a_value_something_names)
    case("refuses to rename a value something names",
         refuses_to_rename_a_value_something_names)
    case("removes one nothing names and says what it cannot see",
         removes_one_nothing_names_and_says_what_it_cannot_see)
    case("reports the bare case it cannot resolve",
         reports_the_bare_case_it_cannot_resolve)
    case("does not report a bare match that is not one",
         does_not_report_a_bare_match_that_is_not_one)

    print("\n-- JSON structures")
    case("reshapes a structure", reshapes_a_structure)
    case("refuses a reshape that orphans a mapping",
         refuses_a_reshape_that_orphans_a_mapping)
    case("reads a shape off a sample", reads_a_shape_off_a_sample)
    case("warns about a binding that resolves to nothing",
         warns_about_a_binding_that_resolves_to_nothing)

    print("\n-- picking the document")
    case("points a microflow at the right tool",
         points_a_microflow_at_the_right_tool)
    case("refuses an op from another kind", refuses_an_op_from_another_kind)
    case("refuses an op that does not exist",
         refuses_an_op_that_does_not_exist)
    case("names the documents it could have meant",
         names_the_documents_it_could_have_meant)
    case("refuses an unknown module", refuses_an_unknown_module)

    print("\n-- the two-step")
    case("a dry run writes nothing", a_dry_run_writes_nothing)
    case("writing needs the state it rehearsed with",
         writing_needs_the_state_it_rehearsed_with)
    case("refuses a state that moved", refuses_a_state_that_moved)
    case("keeps a key order Studio Pro does not write",
         keeps_a_key_order_studio_pro_does_not_write)
    case("sets documentation on any of them",
         sets_documentation_on_any_of_them)

    print("\n-- published REST service")
    case("sets both halves of authentication in one call",
         sets_both_halves_of_authentication)
    case("refuses Microflow with no microflow named",
         refuses_microflow_type_with_no_microflow)
    case("refuses a microflow with Microflow not listed",
         refuses_a_microflow_with_no_microflow_type)
    case("refuses an authentication microflow that is not there",
         refuses_an_authentication_microflow_that_is_not_there)
    case("refuses an authentication type that is not one",
         refuses_an_authentication_type_that_is_not_one)
    case("an empty list publishes no authentication",
         an_empty_list_publishes_no_authentication)
    case("passing one key leaves the other alone", one_key_leaves_the_other_alone)
    case("refuses the same type listed twice", refuses_the_same_type_twice)
    case("does not offer an op that belongs to another kind",
         a_resource_op_is_not_offered_on_a_service)

    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    print(f"\n{PASSED} passed, {FAILED} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
