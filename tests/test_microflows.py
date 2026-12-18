"""Assembling a microflow, and the two halves of an error handler.

Run it directly:

    python tests/test_microflows.py

The case that earns the module is the error handler. The flow is the half
everybody writes; the half that is easy to leave out is the activity, whose
action has to stop rolling back - and leaving it out draws the right picture
over the wrong behaviour.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import microflows as mf               # noqa: E402
from engine import storage, verify                # noqa: E402
from engine.documents import objects              # noqa: E402
from engine.shapes import t_boolean, t_object     # noqa: E402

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


def straight_line():
    """start -> retrieve -> end, the smallest sound microflow."""
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    activity = flow.activity(
        mf.retrieve_db("MyModule.MyEntity", "MyList"), 0, 200)
    end = flow.end()
    flow.chain(start, activity, end)
    return flow


# -- the graph ----------------------------------------------------------------

def a_sound_microflow_has_no_problems():
    problems = verify.check_microflow(straight_line().build())
    assert not problems, problems


case("a straight-line microflow passes the graph check",
     a_sound_microflow_has_no_problems)


def flows_are_flat():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    loop, body = flow.loop("MyList", "MyItem", 200, 200)
    inner = flow.activity(mf.commit_action("MyItem"), 0, 0, into=body)
    end = flow.end()
    flow.chain(start, loop, end)
    flow.connect(inner, inner)      # a self-loop is still a root-level flow
    document = flow.build()
    assert len(objects(document["Flows"])) == 3, "a flow left the root"
    collection = objects(document["ObjectCollection"]["Objects"])
    nested = [n for n in collection
              if n["$Type"] == "Microflows$LoopedActivity"][0]
    assert len(objects(nested["ObjectCollection"]["Objects"])) == 1


case("a flow joining a node inside a loop still lives on the root",
     flows_are_flat)


def the_body_is_live():
    flow = mf.Microflow("MyMicroflow")
    _, body = flow.loop("MyList", "MyItem", 0, 0)
    flow.activity(mf.commit_action("MyItem"), 0, 0, into=body)
    document = flow.build()
    nested = objects(document["ObjectCollection"]["Objects"])[0]
    assert len(objects(nested["ObjectCollection"]["Objects"])) == 1, (
        "the body handed back was a copy, so the node was dropped")


case("the loop body is the live list, not a snapshot of it", the_body_is_live)


def an_annotation_is_not_a_route():
    document = straight_line().build()
    nodes = objects(document["ObjectCollection"]["Objects"])
    annotation = {"$ID": os.urandom(16), "$Type": "Microflows$Annotation",
                  "Caption": "a note"}
    document["ObjectCollection"]["Objects"].append(annotation)
    document["Flows"].append({
        "$ID": os.urandom(16), "$Type": "Microflows$AnnotationFlow",
        "OriginPointer": annotation["$ID"],
        "DestinationPointer": nodes[1]["$ID"],
    })
    problems = verify.check_microflow(document)
    assert not problems, problems


case("a commented microflow is not a broken one",
     an_annotation_is_not_a_route)


# -- the error handler --------------------------------------------------------

def handler_changes_both_halves():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    activity = flow.activity(mf.commit_action("MyObject"), 0, 200)
    end = flow.end()
    failed = flow.error()
    flow.chain(start, activity, end)
    flow.on_error(activity, failed)

    assert activity["Action"]["ErrorHandlingType"] == "CustomWithoutRollBack", \
        activity["Action"]["ErrorHandlingType"]
    handler = flow.flows[-1]
    assert handler["IsErrorHandler"] is True
    assert (handler["OriginConnectionIndex"],
            handler["DestinationConnectionIndex"]) == (2, 0)
    assert not verify.check_microflow(flow.build())


case("an error handler sets the flow and stops the action rolling back",
     handler_changes_both_halves)


def with_rollback():
    flow = mf.Microflow("MyMicroflow")
    activity = flow.activity(mf.commit_action("MyObject"), 0, 200)
    flow.on_error(activity, flow.error(), rollback=True)
    assert activity["Action"]["ErrorHandlingType"] == "Custom"


case("asking for rollback gives the other custom kind", with_rollback)


def a_split_cannot_raise():
    flow = mf.Microflow("MyMicroflow")
    split = flow.split("Is it?", "true", 0, 0)
    flow.on_error(split, flow.error())


case("a node with no action cannot be the origin of a handler",
     a_split_cannot_raise, True)


# -- the names that are not what they look like -------------------------------

def create_is_a_change():
    action = mf.create_object("MyModule.MyEntity", "MyObject")
    assert action["$Type"] == "Microflows$CreateChangeAction", action["$Type"]
    assert "VariableName" in action
    assert mf.change_object("X", [])["ChangeVariableName"] == "X"
    assert mf.retrieve_db("E", "L")["ResultVariableName"] == "L"
    assert mf.call_microflow("M.F", {}, "R")["ResultVariableName"] == "R"


case("creating an object is a CreateChangeAction, and four keys name the "
     "variable", create_is_a_change)


def a_parameter_is_named_through_its_owner():
    action = mf.call_microflow("MyModule.MyMicroflow", {"MyParameter": "$x"})
    mapping = objects(action["MicroflowCall"]["ParameterMappings"])[0]
    assert mapping["Parameter"] == "MyModule.MyMicroflow.MyParameter", mapping
    assert mapping["Argument"] == "$x"


case("a call names the callee's parameter by its three-part name",
     a_parameter_is_named_through_its_owner)


# -- the document -------------------------------------------------------------

def the_built_document():
    flow = mf.Microflow("MyMicroflow", return_type=t_boolean(),
                        roles=["MyModule.User"], language="pt_BR")
    flow.parameter("MyParameter", t_object("MyModule.MyEntity"))
    start, end = flow.start(), flow.end("true")
    flow.chain(start, end)
    document = flow.build()

    assert storage.decode(storage.encode(document)) == document
    storage.assert_unique_identities(document)
    assert objects(document["ConcurrenyErrorMessage"]["Items"])[0] \
        ["LanguageCode"] == "pt_BR", "the language was not carried through"
    assert objects(document["AllowedModuleRoles"]) == [] or \
        document["AllowedModuleRoles"][1:] == ["MyModule.User"]


case("the built microflow round-trips and carries what it was told",
     the_built_document)


def pinned_root_identity():
    identity = os.urandom(16)
    document = straight_line().build(_id=identity)
    assert document["$ID"] == identity
    storage.assert_root_identity(identity, document)


case("a microflow can be built under the identity it will be stored as",
     pinned_root_identity)


# -- the three shapes a capture paid for --------------------------------------

def a_list_operation_answers_with_its_operation():
    """The 212-of-263 case, the same trap `AggregateAction` taught.

    Every list operation is one `$Type`, and naming the type would make
    `{"step": "..."}` match a `Head` where a `Find` was meant. Measured over
    one real app: 263 of them, `Head` 110 and `Find` 51.
    """
    builder = mf.Microflow("SUB_Thing")
    found = builder.activity(
        mf.list_find("Things", "My.Thing.Code", "'wanted'", "Found"), 0, 0)
    assert mf.step_word(found) == "find", mf.step_word(found)

    head = builder.activity(
        {"$Type": "Microflows$ListOperationsAction",
         "NewOperation": {"$Type": "Microflows$Head"}}, 0, 0)
    assert mf.step_word(head) == "head", \
        "a head must not answer to the word a find answers to"
    assert mf.variable_of(found) == "Found", mf.variable_of(found)


def a_log_node_keeps_its_quotes():
    """`Node` is an expression. Quoting here is what a caller cannot get wrong."""
    bare = mf.log_message("Warning", "MyAudit", "Something happened.")
    assert bare["Node"] == "'MyAudit'", bare["Node"]
    already = mf.log_message("Warning", "'MyAudit'", "Something happened.")
    assert already["Node"] == "'MyAudit'", "a quoted node was quoted twice"
    assert bare["MessageTemplate"]["Parameters"] == [2], bare["MessageTemplate"]


def a_log_level_that_is_not_one():
    mf.log_message("Loud", "MyAudit", "Something happened.")


def an_association_retrieve_holds_associationid():
    """The key a reader renders as `association` and the model stores as this."""
    action = mf.retrieve_association("Thing", "My.Thing_Line", "Lines")
    source = action["RetrieveSource"]
    assert source["$Type"] == "Microflows$AssociationRetrieveSource", source
    assert source["AssociationId"] == "My.Thing_Line", source
    assert "Association" not in source, "the rendered spelling was written"
    assert action["ResultVariableName"] == "Lines", action


def a_type_is_written_one_way():
    assert mf.data_type({"type": "String"})["$Type"] == "DataTypes$StringType"
    assert mf.data_type({"entity": "My.Thing"})["Entity"] == "My.Thing"
    assert mf.data_type({"list": "My.Thing"})["$Type"] == "DataTypes$ListType"
    assert mf.data_type(None)["$Type"] == "DataTypes$VoidType"


def a_type_that_names_two_things():
    mf.data_type({"type": "String", "entity": "My.Thing"})


case("a list operation answers with its operation, not its type",
     a_list_operation_answers_with_its_operation)
case("a log message's node is stored as an expression", a_log_node_keeps_its_quotes)
case("a log level that is not one is refused", a_log_level_that_is_not_one,
     expect_error=True)
case("an association retrieve holds AssociationId",
     an_association_retrieve_holds_associationid)
case("a type is written one way for all three uses", a_type_is_written_one_way)
case("a type naming two things is refused", a_type_that_names_two_things,
     expect_error=True)


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
