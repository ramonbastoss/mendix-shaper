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


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
