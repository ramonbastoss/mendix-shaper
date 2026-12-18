"""Editing a microflow that exists: naming a node, and splicing into it.

Builds a three-unit `.mpr` in a temp directory - a module, its domain model and
one microflow - so no Mendix app is required. Run it directly:

    python tests/test_edit_microflow.py

Two groups earn this test, and neither is about the write primitive, which
`test_edit_domainmodel.py` already covers.

**The selector.** A microflow node has no name, so every op here points at one
by description. The case that matters is the ambiguous one: two commits of the
same variable must be a refusal and not a coin toss, because picking the first
match makes the target depend on list order and list order is the one thing
about a microflow no reviewer sees.

**The splice.** Inserting between two activities is three edits that have to
agree - redirect the flow that was there, add the flows the body needs, and
leave every `$ID` alone - and the way it goes wrong is a graph that still
loads. So the assertions are on the graph: the anchor keeps its identity, the
old destination is still reached, and `verify.check_microflow` is clean.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import domain_model as dm                  # noqa: E402
from engine import microflows as mf                    # noqa: E402
from engine import storage, verify                     # noqa: E402
from engine.documents import objects                   # noqa: E402
from engine.shapes import (M_DOMAIN, doc, lst, t_object,  # noqa: E402
                           t_string)
from tools.edit_microflow import apply_operations      # noqa: E402

PASSED = FAILED = 0
WORKSPACE = MPR = FLOW_ID = NANO_ID = None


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


def sample_microflow():
    """start -> retrieve -> split(found?) -> end | raise error.

    Shaped like the published-REST microflows this engine has actually
    written, because those are the ones somebody will point this tool at.
    """
    flow = mf.Microflow("PRS_MyThing_Get", return_type=t_object("MyModule.MyEntity"))
    flow.parameter("Code", t_string())
    start = flow.start()
    retrieve = flow.activity(
        mf.retrieve_db("MyModule.MyEntity", "Thing", "[Code = $Code]",
                       single=True), 0, 200)
    split = flow.split("Found?", "$Thing != empty", 220, 200)
    found = flow.end("$Thing", 480, 120)
    missing = flow.error(480, 320)
    flow.chain(start, retrieve, split)
    flow.connect(split, found, "true")
    flow.connect(split, missing, "false")
    return flow.build()


def as_nanoflow(document, name):
    """The same flow under the nanoflow `$Type`, with a nanoflow's root keys.

    A nanoflow's root carries twelve keys where a microflow's carries
    twenty-one, so this drops the nine the microflow has to itself rather
    than relabelling and leaving them - a fixture that is not shaped like the
    thing it stands for tests the wrong document. The list is the one
    measured off 375 nanoflows of a real app.
    """
    keep = ("$ID", "$Type", "AllowedModuleRoles", "Documentation", "Excluded",
            "ExportLevel", "Flows", "MarkAsUsed", "MicroflowReturnType",
            "Name", "ObjectCollection", "ReturnVariableName")
    nanoflow = doc(mf.NANOFLOW_TYPE,
                   **{key: value for key, value in document.items()
                      if key in keep and not key.startswith("$")})
    nanoflow["Name"] = name
    for node, _ in mf.nodes(nanoflow):
        for target in (node, node.get("Action")):
            if isinstance(target, dict) and "ErrorHandlingType" in target:
                target["ErrorHandlingType"] = "Abort"
    return nanoflow


def module_security():
    """The unit the role names live in. A flow's roles are not in the flow."""
    return doc("Security$ModuleSecurity",
               ModuleRoles=lst(M_DOMAIN, [
                   doc("Security$ModuleRole", Description="",
                       Name="Administrator"),
                   doc("Security$ModuleRole", Description="",
                       Name="Reviewer"),
               ]))


def sample_nanoflow():
    """start -> change -> end. A void handler, which is what an OCH_ is."""
    flow = mf.Microflow("OCH_MyThing_Clear", kind=mf.NANOFLOW_TYPE)
    flow.parameter("Thing", t_object("MyModule.MyEntity"))
    start = flow.start()
    change = flow.activity(
        mf.change_object("Thing", [mf.set_attr("MyModule.MyEntity.Code", "''")]),
        0, 200)
    done = flow.end("", 300, 200)
    flow.chain(start, change, done)
    # `build` is microflow-only on purpose, so the root is assembled from the
    # microflow one and narrowed by `as_nanoflow`.
    flow.kind = mf.MICROFLOW_TYPE
    built = flow.build()
    flow.kind = mf.NANOFLOW_TYPE
    return built


def fresh_app():
    """A temp app: a module, a domain model, a microflow and a nanoflow."""
    global WORKSPACE, MPR, FLOW_ID, NANO_ID
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-microflow-test-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")

    module = doc("Projects$ModuleImpl", Name="MyModule")
    entity = dm.entity("MyEntity",
                       [dm.attribute("Code", dm.a_string())],
                       x=100, y=100, access_rules=[rule("ReadWrite")])
    domain = doc("DomainModels$DomainModel",
                 Associations=lst(M_DOMAIN), CrossAssociations=lst(M_DOMAIN),
                 Entities=lst(M_DOMAIN, [entity]))
    microflow = sample_microflow()
    FLOW_ID = str(uuid.UUID(bytes_le=microflow["$ID"]))
    nanoflow = as_nanoflow(sample_nanoflow(), "OCH_MyThing_Clear")
    NANO_ID = str(uuid.UUID(bytes_le=nanoflow["$ID"]))
    security = module_security()
    # 🔑 The key is `JavaReturnType` on a **JavaScript** action too - neither
    # kind of code action spells its own name into it. Void because that is
    # what 37 of the 92 JavaScript actions of a real app declare, and because
    # it is what makes the measured exemption testable: a JavaScript call
    # captures a result from a void action in 249 of 251 real cases.
    javascript = doc("JavaScriptActions$JavaScriptAction",
                     JavaReturnType=doc("DataTypes$VoidType"),
                     Name="RefreshObject",
                     Parameters=lst(M_DOMAIN, [
                         doc("CodeActions$CodeActionParameter",
                             Name="ObjectToRefresh")]))

    connection = sqlite3.connect(MPR)
    try:
        connection.execute(
            "CREATE TABLE Unit(UnitID BLOB NOT NULL, ContainerID BLOB, "
            "ContainmentName TEXT, TreeConflict LONG, ContentsHash TEXT, "
            "ContentsConflicts TEXT, PRIMARY KEY(UnitID))")
        for document, container, containment in (
                (module, None, ""),
                (domain, module["$ID"], "DomainModel"),
                (security, module["$ID"], "ModuleSecurity"),
                (javascript, module["$ID"], "Documents"),
                (nanoflow, module["$ID"], "Documents"),
                (microflow, module["$ID"], "Documents")):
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


def read_flow():
    document, _ = storage.read_unit(MPR, FLOW_ID)
    return document


def run(operations, **extra):
    return apply_operations(MPR, "MyModule", "PRS_MyThing_Get", operations,
                            **extra)


def apply(operations):
    """Rehearse then write, which is how the tool is meant to be called."""
    plan = run(operations)
    assert plan["success"] is True, plan
    written = run(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written
    return written


def node_ids(document):
    return {mf._id_text(n["$ID"]) for n, _ in mf.nodes(document)}


# -- naming a node -------------------------------------------------------------

def finds_by_description():
    fresh_app()
    node, _ = mf.select(read_flow(), {"step": "retrieve",
                                      "variable": "Thing"})
    assert mf.step_word(node) == "retrieve", mf.describe(node)
    assert mf.entity_of(node) == "MyModule.MyEntity", mf.describe(node)


case("a node is found by what it is and what it names",
     finds_by_description)


def finds_by_id():
    fresh_app()
    document = read_flow()
    wanted, _ = mf.select(document, {"step": "split"})
    again, _ = mf.select(document, {"id": mf._id_text(wanted["$ID"])})
    assert again["$ID"] == wanted["$ID"]


case("and by its id, which is the escape hatch", finds_by_id)


def refuses_an_ambiguous_selector():
    fresh_app()
    result = run([{"op": "set_return", "where": {"step": "commit"},
                   "value": "x"}])
    assert result["success"] is False, result
    assert "No node" in result["error"], result


case("a selector that matches nothing is refused, listing what is there",
     refuses_an_ambiguous_selector)


def refuses_two_matches():
    """The case the whole selector design exists for."""
    fresh_app()
    document = read_flow()
    # two commits of one variable: nothing but an id tells them apart
    for x in (700, 900):
        document["ObjectCollection"]["Objects"].append(
            doc("Microflows$ActionActivity", Action=mf.commit_action("Thing"),
                AutoGenerateCaption=True, BackgroundColor="Default",
                Caption="Activity", Disabled=False, Documentation="",
                RelativeMiddlePoint=f"{x};200", Size="160;60"))
    try:
        mf.select(document, {"step": "commit"})
    except ValueError as e:
        assert "2 nodes match" in str(e), str(e)
        assert str(e).count("[") == 2, "the ids of both were not offered"
        return
    raise AssertionError("two matching nodes were not refused")


case("two nodes one selector cannot tell apart is a refusal, not the first one",
     refuses_two_matches)


# -- value edits ---------------------------------------------------------------

def sets_an_xpath():
    fresh_app()
    written = apply([{"op": "set_xpath",
                      "where": {"step": "retrieve", "variable": "Thing"},
                      "xpath": "[Code = $Code and Active = true()]"}])
    assert written["applied"] is True, written
    node, _ = mf.select(read_flow(), {"step": "retrieve"})
    source = node["Action"]["RetrieveSource"]
    assert source["XpathConstraint"] == "[Code = $Code and Active = true()]"
    # the lower-case p is the one that is read; a second spelling would mean
    # the constraint was written where nothing reads it
    assert "XPathConstraint" not in source, "a second spelling was invented"


case("an XPath constraint is set under the key the model actually reads",
     sets_an_xpath)


def sets_a_split_condition():
    fresh_app()
    apply([{"op": "set_expression", "where": {"step": "split"},
            "expression": "$Thing != empty and $Thing/Code != ''"}])
    node, _ = mf.select(read_flow(), {"step": "split"})
    assert node["SplitCondition"]["Expression"].endswith("Code != ''")


case("a split's condition is a value edit", sets_a_split_condition)


def sets_a_return_value():
    fresh_app()
    apply([{"op": "set_return", "where": {"step": "end"},
            "value": "$Thing"}])
    node, _ = mf.select(read_flow(), {"step": "end"})
    assert node["ReturnValue"] == "$Thing", node


case("an end event's return value is a value edit", sets_a_return_value)


def refuses_an_xpath_on_the_wrong_step():
    fresh_app()
    result = run([{"op": "set_xpath", "where": {"step": "split"},
                   "xpath": "[X = 1]"}])
    assert result["success"] is False, result
    # the refusal says what the node *is*, so the next call can be right
    assert 'split "Found?"' in result["error"], result
    assert "not an activity" in result["error"], result


case("asking for an XPath on a split is refused, saying what it is",
     refuses_an_xpath_on_the_wrong_step)


def refuses_an_xpath_on_an_association_retrieve():
    """The one that would otherwise be written where nothing reads it.

    A retrieve over an association carries no constraint at all - it follows
    the association and that is the whole of it. Setting `XpathConstraint` on
    one would add a key Studio Pro does not read: no error anywhere, and a
    filter that silently does not apply.
    """
    fresh_app()
    document = read_flow()
    node, _ = mf.select(document, {"step": "retrieve"})
    node["Action"]["RetrieveSource"] = doc(
        "Microflows$AssociationRetrieveSource",
        AssociationId="MyModule.MyEntity_Other", StartVariableName="$Other")
    storage.write_unit(MPR, FLOW_ID, document)

    result = run([{"op": "set_xpath", "where": {"step": "retrieve"},
                   "xpath": "[X = 1]"}])
    assert result["success"] is False, result
    assert "association" in result["error"], result


case("an XPath on a retrieve that follows an association is refused",
     refuses_an_xpath_on_an_association_retrieve)


# -- splicing ------------------------------------------------------------------

LOG_A_LINE = {"step": "variable", "variable": "Note", "type": "String",
              "expression": "'looked up ' + $Code"}


def inserts_between_two_nodes():
    fresh_app()
    before = read_flow()
    anchor_id = mf._id_text(
        mf.select(before, {"step": "retrieve"})[0]["$ID"])
    old_ids = node_ids(before)

    apply([{"op": "insert_steps",
            "after": {"step": "retrieve", "variable": "Thing"},
            "body": [LOG_A_LINE]}])

    after = read_flow()
    assert old_ids <= node_ids(after), "an existing node lost its identity"
    assert anchor_id in node_ids(after), "the anchor was rebuilt"
    assert not verify.check_microflow(after), verify.check_microflow(after)

    inserted, _ = mf.select(after, {"step": "variable"})
    out = mf._outgoing(after, inserted)
    assert len(out) == 1, out
    split, _ = mf.select(after, {"step": "split"})
    assert out[0]["DestinationPointer"] == split["$ID"], \
        "the body was not joined to where the old flow arrived"


case("a step spliced in keeps every identity and rejoins the old destination",
     inserts_between_two_nodes)


def inserts_on_one_branch_of_a_split():
    fresh_app()
    apply([{"op": "insert_steps", "after": {"step": "split"},
            "branch": "false",
            "body": [{"step": "create", "entity": "MyModule.MyEntity",
                      "variable": "Fallback",
                      "set": {"Code": "$Code"}, "commit": True}]}])
    after = read_flow()
    assert not verify.check_microflow(after), verify.check_microflow(after)
    created, _ = mf.select(after, {"step": "create"})
    assert created["Action"]["Commit"] == "Yes", created["Action"]
    item = objects(created["Action"]["Items"])[0]
    assert item["Attribute"] == "MyModule.MyEntity.Code", item
    # the branch label stayed on the flow leaving the split
    split, _ = mf.select(after, {"step": "split"})
    to_new = [f for f in mf._outgoing(after, split)
              if f["DestinationPointer"] == created["$ID"]]
    assert mf._case_values(to_new[0]) == ["false"], to_new


case("a branch of a split takes the insert, and keeps its case label",
     inserts_on_one_branch_of_a_split)


def refuses_an_unnamed_branch():
    fresh_app()
    result = run([{"op": "insert_steps", "after": {"step": "split"},
                   "body": [LOG_A_LINE]}])
    assert result["success"] is False, result
    assert "goes 2 ways" in result["error"], result
    assert "'false'" in result["error"] and "'true'" in result["error"], result


case("inserting after a split without saying which branch is refused",
     refuses_an_unnamed_branch)


def refuses_after_a_terminal():
    fresh_app()
    result = run([{"op": "insert_steps", "after": {"step": "end"},
                   "body": [LOG_A_LINE]}])
    assert result["success"] is False, result
    assert "no sequence flow leaving it" in result["error"], result


case("there is nothing to insert after an end event",
     refuses_after_a_terminal)


def a_nested_body_builds_its_branches():
    fresh_app()
    apply([{"op": "insert_steps",
            "after": {"step": "retrieve", "variable": "Thing"},
            "body": [
                {"step": "split", "caption": "Has code?",
                 "expression": "$Code != ''",
                 "true": [LOG_A_LINE],
                 "false": [{"step": "error"}]},
            ]}])
    after = read_flow()
    assert not verify.check_microflow(after), verify.check_microflow(after)
    inner, _ = mf.select(after, {"step": "split", "caption": "Has code?"})
    branches = mf._outgoing(after, inner)
    assert sorted(c for f in branches for c in mf._case_values(f)) == \
        ["false", "true"], branches


case("a nested body builds a split with both of its branches",
     a_nested_body_builds_its_branches)


def the_graph_check_refuses_a_broken_result():
    """A body that ends in an error orphans what followed the anchor."""
    fresh_app()
    result = run([{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "error"}]}])
    assert result["success"] is False, result
    assert any("unreachable" in p for p in result["problems"]), result
    assert result["applied"] is False, result


case("a splice that orphans the rest of the microflow is refused as a graph",
     the_graph_check_refuses_a_broken_result)


def geometry_makes_room():
    fresh_app()
    apply([{"op": "insert_steps",
            "after": {"step": "retrieve", "variable": "Thing"},
            "body": [LOG_A_LINE]}])
    after = read_flow()
    split, _ = mf.select(after, {"step": "split"})
    assert int(split["RelativeMiddlePoint"].split(";")[0]) > 220, \
        "the downstream node was not pushed right and now draws on the new one"


case("nodes to the right of the anchor are pushed right", geometry_makes_room)


# -- the two-step ---------------------------------------------------------------

def rehearses_without_writing():
    fresh_app()
    before = storage.read_blob(storage.unit_path(MPR, FLOW_ID))
    plan = run([{"op": "set_return", "where": {"step": "end"},
                 "value": "$Thing"}])
    assert plan["success"] is True and plan["applied"] is False, plan
    assert plan["state"] == {FLOW_ID: storage.content_hash(before)}, plan
    assert storage.read_blob(storage.unit_path(MPR, FLOW_ID)) == before, \
        "the dry run touched the blob"


case("a dry run reports the change and leaves the unit alone",
     rehearses_without_writing)


def refuses_a_stale_plan():
    fresh_app()
    operations = [{"op": "set_return", "where": {"step": "end"},
                   "value": "$Thing"}]
    plan = run(operations)
    # somebody else writes to the same unit in between
    other, _ = storage.read_unit(MPR, FLOW_ID)
    other["Documentation"] = "touched by somebody else"
    storage.write_unit(MPR, FLOW_ID, other)

    result = run(operations, dry_run=False, expect_state=plan["state"])
    assert result["success"] is False, result
    assert "changed since the plan was made" in result["error"], result


case("a plan made against a state that has moved is refused",
     refuses_a_stale_plan)


def a_refused_op_writes_nothing():
    fresh_app()
    before = storage.read_blob(storage.unit_path(MPR, FLOW_ID))
    result = run([
        {"op": "set_return", "where": {"step": "end"}, "value": "$Thing"},
        {"op": "set_xpath", "where": {"step": "nonesuch"}, "xpath": "[X]"},
    ], dry_run=False, expect_state={FLOW_ID: storage.content_hash(before)})
    assert result["success"] is False, result
    assert storage.read_blob(storage.unit_path(MPR, FLOW_ID)) == before, \
        "the first op reached disk although the second was refused"


case("a batch whose second op is refused writes none of it",
     a_refused_op_writes_nothing)


# -- what the ops are ----------------------------------------------------------

def planned_but_not_built():
    fresh_app()
    result = run([{"op": "delete_step", "where": {"step": "end"}}])
    assert "not built yet" in result["error"], result


case("an op on the roadmap is told apart from one that does not exist",
     planned_but_not_built)


def unknown_microflow_names_what_is_there():
    fresh_app()
    result = apply_operations(MPR, "MyModule", "PRS_MyThing_Gett", [
        {"op": "set_return", "where": {"step": "end"}, "value": "x"}])
    assert result["success"] is False, result
    assert "PRS_MyThing_Get" in result["error"], result


case("a misspelled microflow name is refused with the near miss",
     unknown_microflow_names_what_is_there)


def a_step_missing_arguments():
    fresh_app()
    result = run([{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "retrieve", "entity": "MyModule.MyEntity"}]}])
    assert result["success"] is False, result
    assert "'variable'" in result["error"], result


case("a step missing an argument names it", a_step_missing_arguments)


def a_reference_that_resolves_to_nothing():
    fresh_app()
    result = run([{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "retrieve", "entity": "MyModule.NoSuch",
                             "variable": "Nothing"}]}])
    assert result["success"] is False, result
    assert any("resolves to nothing" in p for p in result["problems"]), result


case("a spliced step naming an entity that does not exist is refused "
     "before the write, not by CE1613 after it",
     a_reference_that_resolves_to_nothing)


# -- a nanoflow is the same tool ----------------------------------------------

def run_nano(operations, **extra):
    return apply_operations(MPR, "MyModule", "OCH_MyThing_Clear", operations,
                            **extra)


def read_nano():
    document, _ = storage.read_unit(MPR, NANO_ID)
    return document


def finds_a_nanoflow_by_name():
    fresh_app()
    result = run_nano([{"op": "set_allowed_roles",
                        "roles": ["MyModule.Reviewer"], "mode": "add"}])
    assert result["success"] is True, result
    assert result["kind"] == "nanoflow", result


case("the same tool reaches a nanoflow, and says which it found",
     finds_a_nanoflow_by_name)


def a_kind_that_does_not_match():
    fresh_app()
    result = run_nano([{"op": "set_return", "where": {"step": "end"},
                        "value": ""}], kind="microflow")
    assert result["success"] is False, result
    assert "No microflow or nanoflow named" in result["error"], result


case("asking for the wrong kind finds nothing rather than the other one",
     a_kind_that_does_not_match)


def splices_with_the_hosts_error_handling():
    """The difference between the two kinds that nothing else would catch."""
    fresh_app()
    plan = run_nano([{"op": "insert_steps",
                      "after": {"step": "change", "variable": "Thing"},
                      "body": [{"step": "change_variable",
                                "variable": "Thing", "value": "empty"}]}])
    assert plan["success"] is True, plan
    written = run_nano([{"op": "insert_steps",
                         "after": {"step": "change", "variable": "Thing"},
                         "body": [{"step": "change_variable",
                                   "variable": "Thing", "value": "empty"}]}],
                       dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    handling = {node["Action"]["ErrorHandlingType"]
                for node, _ in mf.nodes(read_nano())
                if isinstance(node.get("Action"), dict)}
    assert handling == {"Abort"}, handling


case("a step spliced into a nanoflow carries Abort, never Rollback",
     splices_with_the_hosts_error_handling)


def microflow_keeps_rollback():
    fresh_app()
    apply([{"op": "insert_steps",
            "after": {"step": "retrieve", "variable": "Thing"},
            "body": [{"step": "change_variable", "variable": "Thing",
                      "value": "empty"}]}])
    handling = {node["Action"]["ErrorHandlingType"]
                for node, _ in mf.nodes(read_flow())
                if isinstance(node.get("Action"), dict)}
    assert handling == {"Rollback"}, handling


case("and one spliced into a microflow carries Rollback", microflow_keeps_rollback)


# -- call_javascript -----------------------------------------------------------

def splices_a_javascript_call():
    fresh_app()
    plan = run_nano([{"op": "insert_steps",
                      "after": {"step": "change", "variable": "Thing"},
                      "body": [{"step": "call_javascript",
                                "javascript_action": "MyModule.RefreshObject",
                                "arguments": {"ObjectToRefresh": "$Thing"}}]}])
    assert plan["success"] is True, plan
    written = run_nano([{"op": "insert_steps",
                         "after": {"step": "change", "variable": "Thing"},
                         "body": [{"step": "call_javascript",
                                   "javascript_action": "MyModule.RefreshObject",
                                   "arguments": {"ObjectToRefresh": "$Thing"}}]}],
                       dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    call = [n["Action"] for n, _ in mf.nodes(read_nano())
            if isinstance(n.get("Action"), dict)
            and n["Action"]["$Type"] == "Microflows$JavaScriptActionCallAction"]
    assert len(call) == 1, call
    action = call[0]
    # the three keys that differ from the Java action's, each measured
    assert action["OutputVariableName"] == "Variable", action
    assert action["UseReturnVariable"] is True, action
    mapping = objects(action["ParameterMappings"])[0]
    assert mapping["$Type"] == "Microflows$JavaScriptActionParameterMapping"
    assert mapping["Parameter"] == "MyModule.RefreshObject.ObjectToRefresh"
    assert mapping["ParameterValue"]["Argument"] == "$Thing", mapping


case("a JavaScript call is spliced with OutputVariableName and ParameterValue, "
     "not the Java action's spelling", splices_a_javascript_call)


def javascript_in_a_microflow():
    fresh_app()
    result = run([{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "call_javascript",
                             "javascript_action": "MyModule.RefreshObject",
                             "arguments": {}}]}])
    assert result["success"] is False, result
    assert "nanoflow" in result["error"], result


case("a JavaScript call in a microflow is refused - it runs in the browser",
     javascript_in_a_microflow)


def javascript_action_that_does_not_exist():
    fresh_app()
    result = run_nano([{"op": "insert_steps",
                        "after": {"step": "change", "variable": "Thing"},
                        "body": [{"step": "call_javascript",
                                  "javascript_action": "MyModule.NoSuch",
                                  "arguments": {}}]}])
    assert result["success"] is False, result
    assert any("resolves to nothing" in p for p in result["problems"]), result


case("a JavaScript action that does not exist is caught before the write",
     javascript_action_that_does_not_exist)


# -- change_variable -----------------------------------------------------------

def change_variable_is_not_create():
    fresh_app()
    apply([{"op": "insert_steps",
            "after": {"step": "retrieve", "variable": "Thing"},
            "body": [{"step": "change_variable", "variable": "Thing",
                      "value": "empty"}]}])
    kinds = [n["Action"]["$Type"] for n, _ in mf.nodes(read_flow())
             if isinstance(n.get("Action"), dict)]
    assert "Microflows$ChangeVariableAction" in kinds, kinds
    assert "Microflows$CreateVariableAction" not in kinds, kinds


case("change_variable writes a ChangeVariableAction, not a second variable",
     change_variable_is_not_create)


def change_variable_needs_a_value():
    fresh_app()
    result = run([{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "change_variable", "variable": "Thing"}]}])
    assert result["success"] is False, result
    assert "'value'" in result["error"], result


case("and refuses without one, while keeping the empty string legal",
     change_variable_needs_a_value)


def change_variable_takes_an_empty_value():
    fresh_app()
    plan = run([{"op": "insert_steps",
                 "after": {"step": "retrieve", "variable": "Thing"},
                 "body": [{"step": "change_variable", "variable": "Thing",
                           "value": ""}]}])
    assert plan["success"] is True, plan


case("an empty value is a value, not a missing argument",
     change_variable_takes_an_empty_value)


# -- set_allowed_roles ---------------------------------------------------------

def sets_roles():
    fresh_app()
    apply([{"op": "set_allowed_roles",
            "roles": ["MyModule.Administrator", "MyModule.Reviewer"]}])
    roles = [r for r in read_flow()["AllowedModuleRoles"]
             if isinstance(r, str)]
    assert roles == ["MyModule.Administrator", "MyModule.Reviewer"], roles
    assert read_flow()["AllowedModuleRoles"][0] == 1, "the list marker"


case("allowed roles are written as qualified names behind the list marker",
     sets_roles)


def adds_a_role_without_losing_the_others():
    fresh_app()
    apply([{"op": "set_allowed_roles", "roles": ["MyModule.Administrator"]}])
    apply([{"op": "set_allowed_roles", "roles": ["MyModule.Reviewer"],
            "mode": "add"}])
    roles = [r for r in read_flow()["AllowedModuleRoles"]
             if isinstance(r, str)]
    assert roles == ["MyModule.Administrator", "MyModule.Reviewer"], roles


case("'add' keeps what was there - the cascade bug was a missing role, "
     "not a wrong list", adds_a_role_without_losing_the_others)


def removes_a_role():
    fresh_app()
    apply([{"op": "set_allowed_roles",
            "roles": ["MyModule.Administrator", "MyModule.Reviewer"]}])
    apply([{"op": "set_allowed_roles", "roles": ["MyModule.Administrator"],
            "mode": "remove"}])
    roles = [r for r in read_flow()["AllowedModuleRoles"]
             if isinstance(r, str)]
    assert roles == ["MyModule.Reviewer"], roles


case("and 'remove' takes one out", removes_a_role)


def refuses_a_role_that_does_not_exist():
    """The failure this op exists for: silent, and nothing else reports it."""
    fresh_app()
    result = run([{"op": "set_allowed_roles",
                   "roles": ["MyModule.NoSuchRole"]}])
    assert result["success"] is False, result
    assert "not a module role" in result["error"], result
    # and it says what there is instead
    assert "MyModule.Reviewer" in result["error"], result


case("a role this app does not declare is refused, listing the module's own",
     refuses_a_role_that_does_not_exist)


def refuses_an_unqualified_role():
    fresh_app()
    result = run([{"op": "set_allowed_roles", "roles": ["Reviewer"]}])
    assert result["success"] is False, result


case("a role without its module is refused", refuses_an_unqualified_role)


# -- set_return_type -----------------------------------------------------------

def changes_the_signature():
    fresh_app()
    apply([{"op": "set_return", "where": {"step": "end"}, "value": "true"},
           {"op": "set_return_type", "type": "Boolean"}])
    assert read_flow()["MicroflowReturnType"]["$Type"] == \
        "DataTypes$BooleanType", read_flow()["MicroflowReturnType"]


case("set_return on every end then set_return_type is one write",
     changes_the_signature)


def refuses_a_signature_the_ends_do_not_answer():
    """The invariant: 1,140 of 1,140 non-void flows answer on every end."""
    fresh_app()
    result = run_nano([{"op": "set_return_type", "type": "Boolean"}])
    assert result["success"] is False, result
    assert "answer with nothing" in result["error"], result
    # it names the end so that set_return can be pointed at it
    assert "end [" in result["error"], result


case("a non-void signature over an end that answers with nothing is refused, "
     "naming that end", refuses_a_signature_the_ends_do_not_answer)


def void_tolerates_a_leftover_value():
    fresh_app()
    plan = run([{"op": "set_return_type", "type": "Void"}])
    assert plan["success"] is True, plan


case("going back to void is not refused over a value left behind - measured, "
     "19 flows of a real app are in that state", void_tolerates_a_leftover_value)


def an_object_type_needs_its_entity():
    fresh_app()
    result = run([{"op": "set_return_type", "type": "Object"}])
    assert result["success"] is False, result
    assert "entity" in result["error"], result


case("an Object return type without an entity is refused",
     an_object_type_needs_its_entity)


def reports_the_callers_it_can_see():
    """The reach this op has outside the unit it writes, and cannot follow."""
    fresh_app()
    # nothing calls the microflow yet, so the answer claims nothing
    quiet = run([{"op": "set_return_type", "type": "Void"}])
    assert quiet["success"] is True, quiet
    assert not any("caller" in line for line in quiet["changes"]), quiet

    # give it a caller: the nanoflow calls it
    apply_call = run_nano([{"op": "insert_steps",
                            "after": {"step": "change", "variable": "Thing"},
                            "body": [{"step": "call",
                                      "microflow": "MyModule.PRS_MyThing_Get",
                                      "arguments": {"Code": "'x'"}}]}])
    assert apply_call["success"] is True, apply_call
    written = run_nano([{"op": "insert_steps",
                         "after": {"step": "change", "variable": "Thing"},
                         "body": [{"step": "call",
                                   "microflow": "MyModule.PRS_MyThing_Get",
                                   "arguments": {"Code": "'x'"}}]}],
                       dry_run=False, expect_state=apply_call["state"])
    assert written["success"] is True, written

    result = run([{"op": "set_return_type", "type": "Void"}])
    assert result["success"] is True, result
    reach = [line for line in result["changes"] if "caller" in line]
    assert reach, result["changes"]
    assert "MyModule.OCH_MyThing_Clear" in reach[0], reach


case("the answer names the callers this edit does NOT touch",
     reports_the_callers_it_can_see)


def an_unknown_type():
    fresh_app()
    result = run([{"op": "set_return_type", "type": "Blob"}])
    assert result["success"] is False, result
    assert "No measured shape" in result["error"], result


case("a type with no measured shape is refused rather than guessed",
     an_unknown_type)


# -- capturing what a call returns ---------------------------------------------
#
# The op that makes `set_return_type` worth anything on its own. What is
# asserted is the pair of keys and the refusal, because the way this goes
# wrong is a call that looks edited and assigns nothing.

def give_the_nanoflow_a_call(variable=None):
    """Put a call to the microflow in the nanoflow, capturing or not."""
    step = {"step": "call", "microflow": "MyModule.PRS_MyThing_Get",
            "arguments": {"Code": "'x'"}}
    if variable:
        step["variable"] = variable
    operations = [{"op": "insert_steps",
                   "after": {"step": "change", "variable": "Thing"},
                   "body": [step]}]
    plan = run_nano(operations)
    assert plan["success"] is True, plan
    written = run_nano(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written


def call_node(document=None):
    node, _ = mf.select(document or read_nano(), {"step": "call"})
    return node["Action"]


def captures_a_result():
    fresh_app()
    give_the_nanoflow_a_call()
    action = call_node()
    assert action["ResultVariableName"] == "", action
    assert action["UseReturnVariable"] is False, action

    operations = [{"op": "set_result_variable",
                   "where": {"step": "call",
                             "microflow": "MyModule.PRS_MyThing_Get"},
                   "variable": "Found"}]
    plan = run_nano(operations)
    assert plan["success"] is True, plan
    written = run_nano(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    action = call_node()
    assert action["ResultVariableName"] == "Found", action
    assert action["UseReturnVariable"] is True, action


case("a call that captured nothing captures a result, and both keys are "
     "written", captures_a_result)


def clearing_a_capture():
    """The reverse edit. 130 microflow calls of a real app are in that state."""
    fresh_app()
    give_the_nanoflow_a_call("Found")
    assert call_node()["ResultVariableName"] == "Found", call_node()

    operations = [{"op": "set_result_variable",
                   "where": {"step": "call"}, "variable": ""}]
    plan = run_nano(operations)
    assert plan["success"] is True, plan
    written = run_nano(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    action = call_node()
    assert action["ResultVariableName"] == "", action
    assert action["UseReturnVariable"] is False, action


case("an empty variable removes the capture and clears the flag",
     clearing_a_capture)


def refuses_a_void_callee():
    """The whole point of the refusal: mx check reports none of these."""
    fresh_app()
    give_the_nanoflow_a_call()
    void = run([{"op": "set_return_type", "type": "Void"}])
    assert void["success"] is True, void
    applied = run([{"op": "set_return_type", "type": "Void"}],
                  dry_run=False, expect_state=void["state"])
    assert applied["success"] is True, applied

    result = run_nano([{"op": "set_result_variable",
                        "where": {"step": "call"}, "variable": "Found"}])
    assert result["success"] is False, result
    assert "returns nothing" in result["error"], result
    assert "set_return_type" in result["error"], result


case("capturing from a callee declared void is refused, and says to give it a "
     "return type first", refuses_a_void_callee)


def a_javascript_call_is_exempt_and_spells_it_differently():
    """Two measured facts in one case: OutputVariableName, and the exemption.

    The JavaScript action in the fixture declares `Void`, which would be a
    refusal for any other call. It is not one here, because 249 of the 251
    void-callee JavaScript calls of a real app do capture - the IDE writes a
    placeholder name whatever the action returns.
    """
    fresh_app()
    operations = [{"op": "insert_steps",
                   "after": {"step": "change", "variable": "Thing"},
                   "body": [{"step": "call_javascript",
                             "javascript_action": "MyModule.RefreshObject",
                             "arguments": {"ObjectToRefresh": "$Thing"},
                             "variable": "Variable"}]}]
    plan = run_nano(operations)
    assert plan["success"] is True, plan
    written = run_nano(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    rename = [{"op": "set_result_variable",
               "where": {"step": "call_javascript"}, "variable": "Refreshed"}]
    second = run_nano(rename)
    assert second["success"] is True, second
    applied = run_nano(rename, dry_run=False, expect_state=second["state"])
    assert applied["success"] is True, applied

    node, _ = mf.select(read_nano(), {"step": "call_javascript"})
    action = node["Action"]
    assert action["OutputVariableName"] == "Refreshed", action
    assert "ResultVariableName" not in action, action


case("a JavaScript call holds its result in OutputVariableName, and a void "
     "JavaScript action is not refused",
     a_javascript_call_is_exempt_and_spells_it_differently)


def refuses_a_name_another_step_produces():
    """CE0111: a variable's scope is the whole flow, not the branch."""
    fresh_app()
    give_the_nanoflow_a_call()
    result = run_nano([{"op": "set_result_variable",
                        "where": {"step": "call"}, "variable": "Thing"}])
    assert result["success"] is False, result
    assert "CE0111" in result["error"], result


case("a result variable whose name is already taken in the flow is refused",
     refuses_a_name_another_step_produces)


def every_kind_of_call_can_be_named():
    """🔴 Two of the four were invisible to the selector until measured.

    `callee_of` read `MicroflowCall.Microflow` and `JavaAction` only, so a
    nanoflow call and a JavaScript call both answered `""` - which does not
    fail, it makes `{"microflow": "..."}` match nothing and leaves the node
    reachable by id alone. The mapper does not print ids.
    """
    fresh_app()
    operations = [{"op": "insert_steps",
                   "after": {"step": "change", "variable": "Thing"},
                   "body": [{"step": "call_javascript",
                             "javascript_action": "MyModule.RefreshObject",
                             "arguments": {"ObjectToRefresh": "$Thing"}}]}]
    plan = run_nano(operations)
    assert plan["success"] is True, plan
    written = run_nano(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    node, _ = mf.select(read_nano(), {"step": "call_javascript",
                                      "microflow": "MyModule.RefreshObject"})
    assert mf.callee_of(node) == "MyModule.RefreshObject", mf.describe(node)

    # A nanoflow call holds its callee two levels in, under its own key. No
    # builder writes one, so the shape is stated here rather than spliced.
    nanoflow_call = doc(
        "Microflows$ActionActivity",
        Action=doc("Microflows$NanoflowCallAction",
                   NanoflowCall=doc("Microflows$NanoflowCall",
                                    Nanoflow="MyModule.SUB_Other"),
                   OutputVariableName="", UseReturnVariable=False))
    assert mf.callee_of(nanoflow_call) == "MyModule.SUB_Other", nanoflow_call
    assert "MyModule.SUB_Other" in mf.describe(nanoflow_call), nanoflow_call


case("a nanoflow call and a JavaScript call are named by their callee, like "
     "the other two", every_kind_of_call_can_be_named)


def refuses_a_node_that_is_not_a_call():
    fresh_app()
    result = run([{"op": "set_result_variable",
                   "where": {"step": "retrieve"}, "variable": "X"}])
    assert result["success"] is False, result
    assert "not a call" in result["error"], result


case("a result variable on something that is not a call is refused",
     refuses_a_node_that_is_not_a_call)


# -- moving a step that is already there ---------------------------------------
#
# The assertions are on identity as much as on the graph: a move that rebuilt
# anything would pass a graph check and lose whatever pointed at the old node.

def moves_a_step_without_building_anything():
    """start -> change -> commit -> end becomes start -> commit -> change -> end.

    The shape of the real card: an association is set after the commit and has
    to happen before it.
    """
    fresh_app()
    seed = [{"op": "insert_steps",
             "after": {"step": "change", "variable": "Thing"},
             "body": [{"step": "commit", "variable": "Thing"}]}]
    plan = run_nano(seed)
    assert plan["success"] is True, plan
    written = run_nano(seed, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    before = read_nano()
    ids_before = node_ids(before)
    flows_before = len(objects(before["Flows"]))

    operations = [{"op": "move_step",
                   "what": {"step": "change", "variable": "Thing"},
                   "after": {"step": "commit", "variable": "Thing"}}]
    rehearsal = run_nano(operations)
    assert rehearsal["success"] is True, rehearsal
    applied = run_nano(operations, dry_run=False,
                       expect_state=rehearsal["state"])
    assert applied["success"] is True, applied

    after = read_nano()
    assert node_ids(after) == ids_before, "a move minted or lost a node"
    assert len(objects(after["Flows"])) == flows_before, \
        "a move added or removed a sequence flow"
    assert not verify.check_microflow(after), verify.check_microflow(after)

    order = {}
    for node, _ in mf.nodes(after):
        order[mf._id_text(node["$ID"])] = mf.step_word(node)
    links = {}
    for flow in objects(after["Flows"]):
        if flow["$Type"] == mf.SEQUENCE_FLOW:
            links[order[mf._id_text(flow["OriginPointer"])]] = \
                order[mf._id_text(flow["DestinationPointer"])]
    assert links["start"] == "commit", links
    assert links["commit"] == "change", links
    assert links["change"] == "end", links


case("a step moves after another, and nothing is created or deleted",
     moves_a_step_without_building_anything)


def refuses_a_step_that_is_not_on_a_plain_stretch():
    fresh_app()
    result = run([{"op": "move_step",
                   "what": {"step": "split", "caption": "Found?"},
                   "after": {"step": "retrieve", "variable": "Thing"}}])
    assert result["success"] is False, result
    assert "plain stretch" in result["error"], result


case("moving a split is refused: two flows leave it and closing the gap has "
     "no single answer", refuses_a_step_that_is_not_on_a_plain_stretch)


def refuses_moving_a_step_after_itself():
    fresh_app()
    result = run([{"op": "move_step",
                   "what": {"step": "retrieve", "variable": "Thing"},
                   "after": {"step": "retrieve", "variable": "Thing"}}])
    assert result["success"] is False, result
    assert "both the step being moved" in result["error"], result


case("a step cannot be moved after itself", refuses_moving_a_step_after_itself)


def refuses_a_move_that_changes_nothing():
    fresh_app()
    result = run_nano([{"op": "move_step",
                        "what": {"step": "change", "variable": "Thing"},
                        "after": {"step": "start"}}])
    assert result["success"] is False, result
    assert "already follows" in result["error"], result


case("moving a step to where it already is is refused rather than reported as "
     "a change", refuses_a_move_that_changes_nothing)


def a_move_needs_a_branch_on_a_split():
    fresh_app()
    seed = [{"op": "insert_steps", "after": {"step": "split"},
             "branch": "true",
             "body": [{"step": "commit", "variable": "Thing"}]}]
    plan = run(seed)
    assert plan["success"] is True, plan
    written = run(seed, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    result = run([{"op": "move_step",
                   "what": {"step": "commit", "variable": "Thing"},
                   "after": {"step": "split", "caption": "Found?"}}])
    assert result["success"] is False, result
    assert "goes 2 ways" in result["error"], result


case("moving a step after a split needs 'branch', in the same words "
     "insert_steps uses", a_move_needs_a_branch_on_a_split)


# -- naming a node by what precedes it -----------------------------------------
#
# The key that exists because a merge carries nothing of its own: four keys,
# two of them its id and its type. Every other selector key describes the node,
# and there is nothing there to describe.

def merges_are_told_apart_by_what_precedes_them():
    """Two merges in one flow, identical to every other selector key."""
    flow = mf.Microflow("SUB_TwoJoins")
    start = flow.start()
    first = flow.split("First?", "$a", 200, 200)
    join_one = flow.merge(440, 200)
    second = flow.split("Second?", "$b", 660, 200)
    join_two = flow.merge(900, 200)
    done = flow.end("", 1120, 200)
    flow.chain(start, first)
    flow.connect(first, join_one, "true")
    flow.connect(first, join_one, "false")
    flow.connect(join_one, second)
    flow.connect(second, join_two, "true")
    flow.connect(second, join_two, "false")
    flow.connect(join_two, done)
    document = flow.build()
    assert not verify.check_microflow(document), verify.check_microflow(document)

    try:
        mf.select(document, {"step": "merge"})
        raise AssertionError("two merges should not resolve to one")
    except ValueError as refusal:
        assert "2 nodes match" in str(refusal), refusal

    node, _ = mf.select(document, {"step": "merge",
                                   "after": {"step": "split",
                                             "caption": "Second?"}})
    assert mf._id_text(node["$ID"]) == mf._id_text(join_two["$ID"]), \
        "'after' reached the wrong merge"


case("two merges that no other key tells apart are separated by what precedes "
     "them", merges_are_told_apart_by_what_precedes_them)


def an_ambiguous_after_says_which_half_failed():
    """Two refusals read alike, and which one fired decides what to fix."""
    fresh_app()
    seed = [{"op": "insert_steps", "after": {"step": "split"},
             "branch": "true",
             "body": [{"step": "commit", "variable": "Thing"}]},
            {"op": "insert_steps", "after": {"step": "retrieve"},
             "body": [{"step": "commit", "variable": "Thing"}]}]
    plan = run(seed)
    assert plan["success"] is True, plan
    written = run(seed, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    result = run([{"op": "set_return",
                   "where": {"step": "end",
                             "after": {"step": "commit",
                                       "variable": "Thing"}},
                   "value": "$Thing"}])
    assert result["success"] is False, result
    assert "'after' part" in result["error"], result
    assert "2 nodes match" in result["error"], result


case("an ambiguous 'after' says it was the inner selector that failed, not "
     "the outer one", an_ambiguous_after_says_which_half_failed)


def after_separates_two_identical_steps():
    """The case this module's own note named as reachable only by id."""
    fresh_app()
    seed = [{"op": "insert_steps", "after": {"step": "split"},
             "branch": "true",
             "body": [{"step": "commit", "variable": "Thing"}]},
            {"op": "insert_steps", "after": {"step": "retrieve"},
             "body": [{"step": "commit", "variable": "Thing"}]}]
    plan = run(seed)
    assert plan["success"] is True, plan
    written = run(seed, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    try:
        mf.select(read_flow(), {"step": "commit", "variable": "Thing"})
        raise AssertionError("two commits of one variable should not resolve")
    except ValueError as refusal:
        assert "2 nodes match" in str(refusal), refusal

    node, _ = mf.select(read_flow(),
                        {"step": "commit", "variable": "Thing",
                         "after": {"step": "retrieve", "variable": "Thing"}})
    assert mf.step_word(node) == "commit", mf.describe(node)


case("two commits of one variable are separated by what precedes them, "
     "without reaching for the id", after_separates_two_identical_steps)


# -- putting a merge where there is none ---------------------------------------

def merge_branches_repairs_a_ce0709():
    """Build the broken graph, then let the op repair it."""
    flow = mf.Microflow("SUB_Broken")
    start = flow.start()
    split = flow.split("Is it?", "$a", 200, 200)
    left = flow.activity(mf.commit_action("Left"), 420, 120)
    right = flow.activity(mf.commit_action("Right"), 420, 320)
    done = flow.end("", 700, 200)
    flow.chain(start, split)
    flow.connect(split, left, "true")
    flow.connect(split, right, "false")
    flow.connect(left, done)
    flow.connect(right, done)
    broken = flow.build()
    assert any("CE0709" in p for p in verify.check_microflow(broken)), \
        verify.check_microflow(broken)

    fixed, changes = mf.merge_branches(
        broken, [{"step": "commit", "variable": "Left"},
                 {"step": "commit", "variable": "Right"}])
    assert not verify.check_microflow(fixed), verify.check_microflow(fixed)
    assert "Joined 2 branches" in changes[0], changes

    merges = [n for n, _ in mf.nodes(fixed) if mf.step_word(n) == "merge"]
    assert len(merges) == 1, [mf.describe(n) for n, _ in mf.nodes(fixed)]
    # four keys and nothing else, which is what 1,444 real merges carry
    assert set(merges[0]) == {"$ID", "$Type", "RelativeMiddlePoint", "Size"}, \
        merges[0]
    # every node that was there is still there, by identity
    assert node_ids(broken) < node_ids(fixed), "a node was lost"
    assert len(node_ids(fixed) - node_ids(broken)) == 1, "more than the merge"


case("merge_branches puts a merge where two branches arrived at one end "
     "event, and the graph check goes clean", merge_branches_repairs_a_ce0709)


def merge_branches_refuses_disagreeing_destinations():
    fresh_app()
    result = run([{"op": "merge_branches",
                   "ends": [{"step": "retrieve", "variable": "Thing"},
                            {"step": "split", "caption": "Found?"}]}])
    assert result["success"] is False, result
    # the split goes two ways, so it is not a branch end at all
    assert "sequence flow(s) leaving" in result["error"], result


case("a split is not a branch end: merge_branches refuses it by its count of "
     "ways out", merge_branches_refuses_disagreeing_destinations)


def merge_branches_refuses_branches_going_elsewhere():
    flow = mf.Microflow("SUB_Apart")
    start = flow.start()
    split = flow.split("Is it?", "$a", 200, 200)
    left = flow.activity(mf.commit_action("Left"), 420, 120)
    right = flow.activity(mf.commit_action("Right"), 420, 320)
    flow.chain(start, split)
    flow.connect(split, left, "true")
    flow.connect(split, right, "false")
    flow.connect(left, flow.end("", 700, 120))
    flow.connect(right, flow.end("", 700, 320))
    document = flow.build()

    try:
        mf.merge_branches(document, [{"step": "commit", "variable": "Left"},
                                     {"step": "commit", "variable": "Right"}])
        raise AssertionError("branches going to two places should refuse")
    except ValueError as refusal:
        assert "2 different places" in str(refusal), refusal


case("branches that do not already arrive at one node are refused - there is "
     "no single step for the merge to carry on to",
     merge_branches_refuses_branches_going_elsewhere)


def merge_branches_refuses_an_existing_merge():
    flow = mf.Microflow("SUB_Joined")
    start = flow.start()
    split = flow.split("Is it?", "$a", 200, 200)
    left = flow.activity(mf.commit_action("Left"), 420, 120)
    right = flow.activity(mf.commit_action("Right"), 420, 320)
    merge = flow.merge(640, 200)
    flow.chain(start, split)
    flow.connect(split, left, "true")
    flow.connect(split, right, "false")
    flow.connect(left, merge)
    flow.connect(right, merge)
    flow.connect(merge, flow.end("", 860, 200))
    document = flow.build()

    try:
        mf.merge_branches(document, [{"step": "commit", "variable": "Left"},
                                     {"step": "commit", "variable": "Right"}])
        raise AssertionError("an existing merge should refuse")
    except ValueError as refusal:
        assert "already come together at a merge" in str(refusal), refusal
        assert "insert_steps" in str(refusal), refusal


case("branches that already meet at a merge are refused, pointing at "
     "insert_steps instead", merge_branches_refuses_an_existing_merge)


def joining_then_inserting_is_one_call():
    """The composition the two features were built for, in one write."""
    flow = mf.Microflow("SUB_Broken")
    start = flow.start()
    split = flow.split("Is it?", "$a", 200, 200)
    left = flow.activity(mf.commit_action("Left"), 420, 120)
    right = flow.activity(mf.commit_action("Right"), 420, 320)
    done = flow.end("", 700, 200)
    flow.chain(start, split)
    flow.connect(split, left, "true")
    flow.connect(split, right, "false")
    flow.connect(left, done)
    flow.connect(right, done)

    document, _ = mf.merge_branches(
        flow.build(), [{"step": "commit", "variable": "Left"},
                       {"step": "commit", "variable": "Right"}])
    document, changes = mf.insert_steps(
        document,
        {"step": "merge", "after": {"step": "commit", "variable": "Left"}},
        [{"step": "commit", "variable": "Both"}])
    assert not verify.check_microflow(document), verify.check_microflow(document)
    assert "Inserted after merge" in changes[0], changes


case("merge_branches then insert_steps anchored on the new merge, named by "
     "what precedes it", joining_then_inserting_is_one_call)


def a_body_with_two_exits_builds_its_own_merge():
    """🔴 What used to be written as CE0709 and only mx check would say so."""
    fresh_app()
    operations = [{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "split", "caption": "Which?",
                             "expression": "$Thing/Code = ''",
                             "true": [{"step": "commit", "variable": "Thing"}],
                             "false": [{"step": "delete",
                                        "variable": "Thing"}]}]}]
    plan = run(operations)
    assert plan["success"] is True, plan
    assert any("brought together at a merge" in line
               for line in plan["changes"]), plan["changes"]
    written = run(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written

    document = read_flow()
    assert not verify.check_microflow(document), verify.check_microflow(document)
    merges = [n for n, _ in mf.nodes(document) if mf.step_word(n) == "merge"]
    assert len(merges) == 1, [mf.describe(n) for n, _ in mf.nodes(document)]


case("a body whose branches both carry on gets a merge instead of two flows "
     "arriving at one node", a_body_with_two_exits_builds_its_own_merge)


def one_open_exit_still_needs_no_merge():
    """The pattern people learned under the old restriction keeps working."""
    fresh_app()
    operations = [{"op": "insert_steps",
                   "after": {"step": "retrieve", "variable": "Thing"},
                   "body": [{"step": "split", "caption": "Which?",
                             "expression": "$Thing = empty",
                             "true": [{"step": "error"}],
                             "false": []}]}]
    plan = run(operations)
    assert plan["success"] is True, plan
    assert not any("merge" in line for line in plan["changes"]), plan["changes"]
    written = run(operations, dry_run=False, expect_state=plan["state"])
    assert written["success"] is True, written
    assert not verify.check_microflow(read_flow()), \
        verify.check_microflow(read_flow())


case("a body with one open exit is spliced without a merge, as before",
     one_open_exit_still_needs_no_merge)


# -- the join invariant --------------------------------------------------------

def two_flows_at_an_end_event_are_refused():
    """CE0709, caught before the write instead of by mx check after it."""
    fresh_app()
    document = read_flow()
    assert not verify.check_microflow(document), document
    end, _ = mf.select(document, {"step": "end"})
    error, _ = mf.select(document, {"step": "error"})
    for flow in objects(document["Flows"]):
        if flow.get("DestinationPointer") == error["$ID"]:
            flow["DestinationPointer"] = end["$ID"]
    problems = verify.check_microflow(document)
    assert any("CE0709" in p for p in problems), problems


case("two flows arriving at an end event is reported as CE0709 before "
     "anything is written", two_flows_at_an_end_event_are_refused)


def two_flows_at_a_merge_are_fine():
    """The same graph with a merge standing where the end event stood."""
    flow = mf.Microflow("SUB_Joined")
    start = flow.start()
    split = flow.split("Found?", "true", 220, 200)
    merge = flow.merge(440, 200)
    done = flow.end("", 660, 200)
    flow.chain(start, split)
    flow.connect(split, merge, "true")
    flow.connect(split, merge, "false")
    flow.connect(merge, done)
    assert not verify.check_microflow(flow.build()), \
        verify.check_microflow(flow.build())


case("a merge takes both branches and is not reported - 1,354 of them in one "
     "real app", two_flows_at_a_merge_are_fine)


# -- taking one assignment out of a change -------------------------------------
#
# The group that earns its own tests is the one claim that lets this op exist
# where `delete_step` does not: removing an item costs the graph nothing. So
# the assertions are on what did NOT move - every node id, every sequence
# flow, and the `$ID` of every item that stayed.

def a_change_with_two_members():
    """change $Thing: Code='X', MyAssoc=$Other. Both as the model stores them."""
    flow = mf.Microflow("SUB_WritesTwo")
    flow.parameter("Thing", t_object("MyModule.MyEntity"))
    start = flow.start()
    change = flow.activity(
        mf.change_object("Thing", [
            mf.set_attr("MyModule.MyEntity.Code", "'X'"),
            mf.set_assoc("MyModule.MyEntity_Other", "$Other"),
        ], commit="Yes"), 0, 200)
    done = flow.end("", 300, 200)
    flow.chain(start, change, done)
    return flow.build()


def item_ids(document):
    return {mf._id_text(item["$ID"])
            for node, _ in mf.nodes(document)
            for item in objects((node.get("Action") or {}).get("Items", []))}


def flow_pointers(document):
    """Every sequence flow as (origin, destination), to prove none moved."""
    return sorted(
        (mf._id_text(f["Origin"]), mf._id_text(f["Destination"]))
        for f in objects(document.get("Flows", []))
        if "Origin" in f and "Destination" in f)


def removes_one_member_and_moves_no_flow():
    before = a_change_with_two_members()
    after, changes = mf.remove_change_member(
        before, {"step": "change", "variable": "Thing"},
        "MyModule.MyEntity.Code")

    action = [n for n, _ in mf.nodes(after)
              if mf.step_word(n) == "change"][0]["Action"]
    left = objects(action["Items"])
    assert len(left) == 1, left
    assert left[0]["Association"] == "MyModule.MyEntity_Other", left[0]

    # the graph is untouched - the claim that separates this from delete_step
    assert node_ids(after) == node_ids(before), "a node moved"
    assert flow_pointers(after) == flow_pointers(before), "a flow moved"
    assert not verify.check_microflow(after), verify.check_microflow(after)
    # the surviving item keeps its identity: nothing was re-authored
    assert item_ids(after) < item_ids(before), item_ids(after)
    assert len(item_ids(before) - item_ids(after)) == 1, "more than one went"
    # the list marker a .mxunit list carries is still the first element
    assert isinstance(action["Items"][0], int), action["Items"][:1]
    assert "MyModule.MyEntity.Code" in changes[0], changes
    assert "'X'" in changes[0], "the answer does not hand back what it removed"


case("one assignment leaves a change, every node and every sequence flow "
     "stays put, and the surviving item keeps its $ID",
     removes_one_member_and_moves_no_flow)


def a_bare_member_matches_on_its_last_segment():
    before = a_change_with_two_members()
    after, _ = mf.remove_change_member(
        before, {"step": "change", "variable": "Thing"}, "Code")
    action = [n for n, _ in mf.nodes(after)
              if mf.step_word(n) == "change"][0]["Action"]
    assert len(objects(action["Items"])) == 1


case("a bare member name matches the qualified one the model stores, which "
     "is what the mapper prints", a_bare_member_matches_on_its_last_segment)


def an_association_is_named_the_same_way():
    before = a_change_with_two_members()
    after, changes = mf.remove_change_member(
        before, {"step": "change", "variable": "Thing"},
        "MyModule.MyEntity_Other")
    action = [n for n, _ in mf.nodes(after)
              if mf.step_word(n) == "change"][0]["Action"]
    left = objects(action["Items"])
    assert len(left) == 1 and left[0]["Attribute"] == "MyModule.MyEntity.Code"
    assert "MyModule.MyEntity_Other" in changes[0], changes


case("an association member is named exactly like an attribute one - no item "
     "of either real app fills both keys", an_association_is_named_the_same_way)


def refuses_a_member_the_change_does_not_assign():
    before = a_change_with_two_members()
    try:
        mf.remove_change_member(before, {"step": "change",
                                         "variable": "Thing"}, "Label")
    except ValueError as refusal:
        assert "does not assign" in str(refusal), refusal
        assert "MyModule.MyEntity.Code" in str(refusal), \
            "the refusal does not list what IS assigned"
        return
    raise AssertionError("a member that is not there was removed")


case("a member the change does not assign is refused, listing the ones it "
     "does", refuses_a_member_the_change_does_not_assign)


def refuses_the_same_member_twice():
    """12 of 3,062 changes in each of two real apps assign one member twice."""
    flow = mf.Microflow("SUB_AddsTwice")
    flow.parameter("Thing", t_object("MyModule.MyEntity"))
    start = flow.start()
    change = flow.activity(
        mf.change_object("Thing", [
            doc("Microflows$ChangeActionItem", Association="MyModule.Bars",
                Attribute="", Type="Add", Value="$One"),
            doc("Microflows$ChangeActionItem", Association="MyModule.Bars",
                Attribute="", Type="Add", Value="$Two"),
        ]), 0, 200)
    done = flow.end("", 300, 200)
    flow.chain(start, change, done)
    document = flow.build()
    try:
        mf.remove_change_member(document, {"step": "change",
                                           "variable": "Thing"},
                                "MyModule.Bars")
    except ValueError as refusal:
        assert "2 times" in str(refusal), refusal
        assert "$One" in str(refusal) and "$Two" in str(refusal), \
            "the refusal does not show what tells them apart"
        return
    raise AssertionError("an ambiguous member was removed by list order")


case("a member assigned twice is refused rather than resolved by list order, "
     "showing the values that tell them apart", refuses_the_same_member_twice)


def removing_the_last_member_is_reported_not_refused():
    """44 and 51 real ChangeActions of two apps assign nothing at all."""
    before = a_change_with_two_members()
    after, _ = mf.remove_change_member(
        before, {"step": "change", "variable": "Thing"}, "Code")
    empty, note = mf.remove_change_member(
        after, {"step": "change", "variable": "Thing"},
        "MyModule.MyEntity_Other")
    action = [n for n, _ in mf.nodes(empty)
              if mf.step_word(n) == "change"][0]["Action"]
    assert objects(action["Items"]) == [], action["Items"]
    assert isinstance(action["Items"][0], int), "the list marker went with it"
    assert "assigns nothing" in note[0], note
    assert "Commit='Yes'" in note[0], \
        "an empty change that still commits does not say so"
    assert not verify.check_microflow(empty), verify.check_microflow(empty)


case("removing the last member empties the change and says what is left of "
     "it, because an empty change is a shape the IDE writes",
     removing_the_last_member_is_reported_not_refused)


def refuses_a_step_that_assigns_nothing():
    fresh_app()
    result = run([{"op": "remove_change_member",
                   "where": {"step": "retrieve", "variable": "Thing"},
                   "member": "Code"}])
    assert result["success"] is False, result
    assert "not a change or a create" in result["error"], result["error"]


case("a member cannot be removed from a retrieve", refuses_a_step_that_assigns_nothing)


def removes_through_the_tool_and_writes_it():
    """End to end on the nanoflow fixture, whose change assigns one member."""
    fresh_app()
    written = run_nano([{"op": "remove_change_member",
                         "where": {"step": "change", "variable": "Thing"},
                         "member": "MyModule.MyEntity.Code"}],
                       dry_run=True)
    assert written["success"] is True, written
    assert written["kind"] == "nanoflow", written
    applied = run_nano([{"op": "remove_change_member",
                         "where": {"step": "change", "variable": "Thing"},
                         "member": "MyModule.MyEntity.Code"}],
                       dry_run=False, expect_state=written["state"])
    assert applied["success"] is True, applied
    document, _ = storage.read_unit(MPR, NANO_ID)
    action = [n for n, _ in mf.nodes(document)
              if mf.step_word(n) == "change"][0]["Action"]
    assert objects(action["Items"]) == [], action["Items"]
    # a nanoflow's actions carry Abort, and removing an item must not have
    # relabelled the one left behind
    assert action["ErrorHandlingType"] == "Abort", action["ErrorHandlingType"]


case("the op goes through the tool, into a nanoflow, and onto disk",
     removes_through_the_tool_and_writes_it)


def needs_both_arguments():
    fresh_app()
    result = run([{"op": "remove_change_member",
                   "where": {"step": "change", "variable": "Thing"}}])
    assert result["success"] is False, result
    assert "'member'" in result["error"], result["error"]


case("the op names the argument that is missing", needs_both_arguments)


if WORKSPACE:
    shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
