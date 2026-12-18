"""Editing a form: naming a widget, and repointing what an event calls.

Builds a five-unit `.mpr` in a temp directory, so no Mendix app is required.
Run it directly:

    python tests/test_edit_page.py

Three groups earn this test, and the first two are about *addressing*, which
is where this tool's whole risk lives.

**Naming the widget.** `select` refuses on none and on several rather than
taking the first, because the first of several is a target chosen by list
order and list order is the one thing about a screen no reviewer sees. Both
refusals are asserted, and so is the composition that resolves them.

**Naming the event inside the widget.** A pluggable widget's event has no
name in the unit, so the address is the call already there. The measurement
behind that is in `engine.pages.repoint_action`; what is asserted here is the
behaviour it implies - that an unset event (`Forms$NoAction`) is **not** a
candidate, that the right property out of many is the one that moves, and
that a `from` nobody calls is a refusal listing what is actually called.
A tool that silently repointed the wrong event would still pass `mx check`,
which is exactly why these are tests and not a comment.

**What survives the edit.** The action node keeps its `$ID` and its other
keys, and every sibling property is untouched. A repoint that rebuilt the
node would read as a one-word change in `git diff` and be a new node in the
model.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import pages, storage                       # noqa: E402
from engine import domain_model as dm                   # noqa: E402
from engine.shapes import M_DOMAIN, M_PARAMS, M_WIDGETS, doc, lst  # noqa: E402
from tools.edit_page import apply_operations            # noqa: E402

PASSED = FAILED = 0
WORKSPACE = MPR = None
IDS = {}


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


# --------------------------------------------------------------------------
# The shapes, copied field for field from a unit Studio Pro wrote
# (a combo box on a real app's edit page, 2026-12-16).
# --------------------------------------------------------------------------

def no_action():
    """What an event left unset holds. 58,263 of these in one real app."""
    return doc("Forms$NoAction")


def nanoflow_action(nanoflow):
    return doc("Forms$CallNanoflowClientAction",
               ConfirmationInfo=None,
               DisabledDuringExecution=True,
               Nanoflow=nanoflow,
               ParameterMappings=lst(M_PARAMS),
               ProgressBar="None",
               ProgressMessage=None)


def widget_property(action):
    return doc("CustomWidgets$WidgetProperty",
               TypePointer=uuid.uuid4().bytes_le,
               Value=doc("CustomWidgets$WidgetValue",
                         Action=action,
                         AttributeRef=None, DataSource=None, EntityRef=None,
                         Expression="", Form="", Icon=None, Image="",
                         Microflow="", Nanoflow="", Objects=lst(M_WIDGETS),
                         PrimitiveValue="", Selection="None",
                         SourceVariable=None, TextTemplate=None,
                         TranslatableValue=None,
                         TypePointer=uuid.uuid4().bytes_le,
                         Widgets=lst(M_WIDGETS), XPathConstraint=""))


def combobox(name, properties):
    return doc("CustomWidgets$CustomWidget",
               Name=name,
               Appearance=doc("Forms$Appearance", Class="combobox-global"),
               ConditionalVisibilitySettings=None,
               Object=doc("CustomWidgets$WidgetObject",
                          Properties=lst(M_WIDGETS, properties)))


def a_page(name, widgets):
    return doc("Forms$Page", Name=name, Parameters=lst(M_WIDGETS),
               Widgets=lst(M_WIDGETS, widgets))


def a_nanoflow(name):
    return doc("Microflows$Nanoflow", Name=name,
               ObjectCollection=doc("Microflows$ObjectCollection",
                                    Objects=lst(M_WIDGETS)),
               Flows=lst(M_WIDGETS))


def fresh_app():
    global WORKSPACE, MPR
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-page-test-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")

    module = doc("Projects$ModuleImpl", Name="MyModule")
    domain = doc("DomainModels$DomainModel",
                 Associations=lst(M_DOMAIN), CrossAssociations=lst(M_DOMAIN),
                 Entities=lst(M_DOMAIN, [dm.entity(
                     "MyEntity", [dm.attribute("Code", dm.a_string())],
                     x=100, y=100)]))

    # The grade combobox: many unset events, one real call - the measured
    # shape. The axis combobox shares that call, which is the defect the
    # whole exercise is about.
    grade = combobox("comboGrade", [
        widget_property(no_action()),
        widget_property(nanoflow_action("MyModule.OCH_ChangeGrade")),
        widget_property(no_action()),
    ])
    axis = combobox("comboAxis", [
        widget_property(no_action()),
        widget_property(no_action()),
        widget_property(nanoflow_action("MyModule.OCH_ChangeGrade")),
        widget_property(no_action()),
    ])
    quiet = combobox("comboQuiet", [widget_property(no_action())])

    units = {
        "form": a_page("MyPage", [grade, axis, quiet]),
        "changegrade": a_nanoflow("OCH_ChangeGrade"),
        "changeaxis": a_nanoflow("OCH_ChangeAxis"),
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


def read(key="form"):
    document, _ = storage.read_unit(MPR, IDS[key])
    return document


def run(operations, name="MyPage", **extra):
    return apply_operations(MPR, "MyModule", name, operations, **extra)


def apply(operations, name="MyPage"):
    plan = run(operations, name)
    assert plan["success"] is True, plan
    written = run(operations, name, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written
    return written


def refuses(operations, saying=None, name="MyPage"):
    answer = run(operations, name)
    assert answer["success"] is False, answer
    if saying:
        assert saying.lower() in answer["error"].lower(), answer["error"]
    return answer


def calls_of(document, widget_name):
    """Every target called by the named widget, in property order."""
    node, _ = pages.select(document, {"name": widget_name})
    return [target for _, _, target in pages._calls_in(node) if target]


# -- addressing the widget ----------------------------------------------------

def names_a_widget_by_name():
    apply([{"op": "repoint_action", "where": {"name": "comboAxis"},
            "from": "MyModule.OCH_ChangeGrade",
            "to": "MyModule.OCH_ChangeAxis"}])
    assert calls_of(read(), "comboAxis") == ["MyModule.OCH_ChangeAxis"]


def leaves_the_other_widget_alone():
    """The defect's whole point: the two shared a call, and only one moves."""
    apply([{"op": "repoint_action", "where": {"name": "comboAxis"},
            "from": "MyModule.OCH_ChangeGrade",
            "to": "MyModule.OCH_ChangeAxis"}])
    assert calls_of(read(), "comboGrade") == ["MyModule.OCH_ChangeGrade"]


def refuses_a_selector_matching_several():
    refuses([{"op": "repoint_action", "where": {"widget": "CustomWidget"},
              "from": "MyModule.OCH_ChangeGrade",
              "to": "MyModule.OCH_ChangeAxis"}],
            saying="widgets match")


def refuses_a_selector_matching_none():
    refuses([{"op": "repoint_action", "where": {"name": "nope"},
              "from": "MyModule.OCH_ChangeGrade",
              "to": "MyModule.OCH_ChangeAxis"}],
            saying="no widget matches")


def refuses_an_unknown_selector_key():
    refuses([{"op": "repoint_action", "where": {"caption": "Axis"},
              "from": "MyModule.OCH_ChangeGrade",
              "to": "MyModule.OCH_ChangeAxis"}],
            saying="unknown selector key")


# -- addressing the event inside the widget -----------------------------------

def refuses_a_from_nobody_calls():
    answer = refuses([{"op": "repoint_action", "where": {"name": "comboAxis"},
                       "from": "MyModule.OCH_Absent",
                       "to": "MyModule.OCH_ChangeAxis"}],
                     saying="no action calling")
    # The refusal has to say what IS called, or the caller is guessing.
    assert "OCH_ChangeGrade" in answer["error"], answer["error"]


def an_unset_event_is_not_a_candidate():
    """`Forms$NoAction` is 99.5% of the actions in a real app."""
    answer = refuses([{"op": "repoint_action", "where": {"name": "comboQuiet"},
                       "from": "MyModule.OCH_ChangeGrade",
                       "to": "MyModule.OCH_ChangeAxis"}])
    assert "calls nothing at all" in answer["error"], answer["error"]


def refuses_a_target_that_resolves_to_nothing():
    refuses([{"op": "repoint_action", "where": {"name": "comboAxis"},
              "from": "MyModule.OCH_ChangeGrade",
              "to": "MyModule.OCH_Typo"}],
            saying="nothing in this app is named")


def qualifies_a_bare_target_with_the_module():
    apply([{"op": "repoint_action", "where": {"name": "comboAxis"},
            "from": "MyModule.OCH_ChangeGrade", "to": "OCH_ChangeAxis"}])
    assert calls_of(read(), "comboAxis") == ["MyModule.OCH_ChangeAxis"]


# -- what survives ------------------------------------------------------------

def keeps_the_action_node_and_its_keys():
    before, _ = pages.select(read(), {"name": "comboAxis"})
    was = [a for a, _, t in pages._calls_in(before) if t][0]
    apply([{"op": "repoint_action", "where": {"name": "comboAxis"},
            "from": "MyModule.OCH_ChangeGrade",
            "to": "MyModule.OCH_ChangeAxis"}])
    after, _ = pages.select(read(), {"name": "comboAxis"})
    now = [a for a, _, t in pages._calls_in(after) if t][0]
    assert now["$ID"] == was["$ID"], "the action node was rebuilt"
    assert now["$Type"] == "Forms$CallNanoflowClientAction"
    assert now["DisabledDuringExecution"] is True
    assert list(now) == list(was), "key order changed"


def keeps_every_sibling_property():
    before = len(pages.select(read(), {"name": "comboAxis"})[0]
                 ["Object"]["Properties"])
    apply([{"op": "repoint_action", "where": {"name": "comboAxis"},
            "from": "MyModule.OCH_ChangeGrade",
            "to": "MyModule.OCH_ChangeAxis"}])
    after = len(pages.select(read(), {"name": "comboAxis"})[0]
                ["Object"]["Properties"])
    assert before == after, f"{before} properties became {after}"


def a_dry_run_writes_nothing():
    plan = run([{"op": "repoint_action", "where": {"name": "comboAxis"},
                 "from": "MyModule.OCH_ChangeGrade",
                 "to": "MyModule.OCH_ChangeAxis"}])
    assert plan["applied"] is False, plan
    assert calls_of(read(), "comboAxis") == ["MyModule.OCH_ChangeGrade"]


def writing_needs_expect_state():
    answer = run([{"op": "repoint_action", "where": {"name": "comboAxis"},
                   "from": "MyModule.OCH_ChangeGrade",
                   "to": "MyModule.OCH_ChangeAxis"}], dry_run=False)
    assert answer["success"] is False, answer
    assert "expect_state" in answer["error"], answer["error"]


def refuses_a_microflow_by_name():
    refuses([{"op": "repoint_action", "where": {"name": "comboAxis"},
              "from": "a", "to": "b"}],
            saying="tool_edit_microflow", name="OCH_ChangeGrade")


def refuses_an_unknown_op():
    refuses([{"op": "set_caption", "where": {"name": "comboAxis"},
              "caption": "Axis"}],
            saying="not built yet")


CASES = [
    ("names a widget by name", names_a_widget_by_name, False),
    ("leaves the other widget alone", leaves_the_other_widget_alone, False),
    ("refuses a selector matching several",
     refuses_a_selector_matching_several, False),
    ("refuses a selector matching none",
     refuses_a_selector_matching_none, False),
    ("refuses an unknown selector key",
     refuses_an_unknown_selector_key, False),
    ("refuses a 'from' nobody calls", refuses_a_from_nobody_calls, False),
    ("an unset event is not a candidate",
     an_unset_event_is_not_a_candidate, False),
    ("refuses a target that resolves to nothing",
     refuses_a_target_that_resolves_to_nothing, False),
    ("qualifies a bare target with the module",
     qualifies_a_bare_target_with_the_module, False),
    ("keeps the action node, its keys and their order",
     keeps_the_action_node_and_its_keys, False),
    ("keeps every sibling property", keeps_every_sibling_property, False),
    ("a dry run writes nothing", a_dry_run_writes_nothing, False),
    ("writing needs expect_state", writing_needs_expect_state, False),
    ("refuses a microflow by name", refuses_a_microflow_by_name, False),
    ("refuses an op that is not built", refuses_an_unknown_op, False),
]


def main():
    print("Editing a form\n" + "=" * 60)
    for title, fn, expect_error in CASES:
        fresh_app()
        case(title, fn, expect_error)
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    print("=" * 60)
    print(f"{PASSED} passed, {FAILED} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
