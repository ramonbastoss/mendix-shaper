"""The pre-write check: names that resolve, and microflows that hang together.

Run it directly:

    python tests/test_verify.py

No app required - the check takes a loaded model and documents already in
hand, so a stand-in carrying a name index is enough.

Two cases here guard a refusal that would be worse than the thing it
prevents. A batch has to resolve against the model **as it will be**, or two
microflows created together can never call each other; and a reference that
was already broken before the edit is not this edit's doing, or touching a
document somebody left dead references in becomes impossible.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import microflows as mf               # noqa: E402
from engine import model as model_module          # noqa: E402
from engine import verify                          # noqa: E402
from engine.documents import objects              # noqa: E402
from engine.shapes import t_object                # noqa: E402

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


class StandIn:
    """What `verify` actually needs of a model: an index and a module list."""

    def __init__(self, **names):
        self.names = model_module.empty_index()
        for kind, values in names.items():
            self.names[kind].update(values)
        self.module_names = {"MyModule", "OtherModule"}


MODEL = StandIn(entity=["MyModule.MyEntity"],
                attribute=["MyModule.MyEntity.Name"],
                document=["MyModule.MyMicroflow"],
                microflow=["MyModule.MyMicroflow"],
                parameter=["MyModule.MyMicroflow.MyParameter"])


def calls(target, parameter="MyParameter", name="Caller"):
    """A microflow that calls `target`, and is otherwise sound."""
    flow = mf.Microflow(name)
    start = flow.start()
    activity = flow.activity(mf.call_microflow(target, {parameter: "$x"}),
                             0, 200)
    end = flow.end()
    flow.chain(start, activity, end)
    return flow.build()


# -- names --------------------------------------------------------------------

def a_live_call_passes():
    problems = verify.check(
        MODEL, [verify.Write("MyModule", calls("MyModule.MyMicroflow"))])
    assert not problems, problems


case("a call to something that exists is not a problem", a_live_call_passes)


def a_dead_call_is_reported():
    problems = verify.check(
        MODEL, [verify.Write("MyModule", calls("MyModule.NoSuchMicroflow"))])
    assert len(problems) == 2, problems      # the microflow and its parameter
    assert any("NoSuchMicroflow" in p for p in problems), problems


case("a call to something that does not exist is reported",
     a_dead_call_is_reported)


def a_misspelled_parameter_is_reported():
    problems = verify.check(
        MODEL, [verify.Write("MyModule",
                             calls("MyModule.MyMicroflow", "MyParamater"))])
    assert len(problems) == 1, problems
    assert "MyParamater" in problems[0], problems


case("the microflow resolving does not excuse the parameter",
     a_misspelled_parameter_is_reported)


def a_module_this_app_does_not_have():
    problems = verify.check(
        MODEL, [verify.Write("MyModule", calls("Elsewhere.MyMicroflow"))])
    assert any("does not have" in p for p in problems), problems


case("a reference into a module the app does not have says so",
     a_module_this_app_does_not_have)


def the_runtime_module_is_not_checked():
    flow = mf.Microflow("Caller")
    start = flow.start()
    flow.parameter("Response", t_object("System.HttpResponse"))
    end = flow.end()
    flow.chain(start, end)
    assert not verify.check(MODEL, [verify.Write("MyModule", flow.build())])


case("System is left alone - its contents are not units of this app",
     the_runtime_module_is_not_checked)


# -- the model as it will be --------------------------------------------------

def two_new_microflows_can_call_each_other():
    callee = mf.Microflow("Callee")
    start, end = callee.start(), callee.end()
    callee.parameter("MyParameter", t_object("MyModule.MyEntity"))
    callee.chain(start, end)

    problems = verify.check(MODEL, [
        verify.Write("MyModule", callee.build()),
        verify.Write("MyModule", calls("MyModule.Callee")),
    ])
    assert not problems, problems


case("a batch resolves against what the batch itself adds",
     two_new_microflows_can_call_each_other)


def but_not_against_the_wrong_module():
    callee = mf.Microflow("Callee")
    callee.parameter("MyParameter", t_object("MyModule.MyEntity"))
    callee.chain(callee.start(), callee.end())
    problems = verify.check(MODEL, [
        verify.Write("OtherModule", callee.build()),
        verify.Write("MyModule", calls("MyModule.Callee")),
    ])
    assert problems, "a document created in another module resolved anyway"


case("and it is the module the document is created in that counts",
     but_not_against_the_wrong_module)


# -- what was already broken --------------------------------------------------

def inherited_damage_is_not_this_edit():
    before = calls("MyModule.LongGone")
    after = calls("MyModule.LongGone")
    after["Documentation"] = "an unrelated edit"
    problems = verify.check(
        MODEL, [verify.Write("MyModule", after, before=before)])
    assert not problems, problems


case("a reference that was already dead is not this write's problem",
     inherited_damage_is_not_this_edit)


def a_new_dead_reference_still_is():
    before = calls("MyModule.LongGone")
    after = calls("MyModule.AlsoGone")
    problems = verify.check(
        MODEL, [verify.Write("MyModule", after, before=before)])
    assert any("AlsoGone" in p for p in problems), problems
    assert not any("LongGone" in p for p in problems), problems


case("but a dead reference this write adds is reported",
     a_new_dead_reference_still_is)


# -- the graph ----------------------------------------------------------------

def sound():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    activity = flow.activity(mf.commit_action("MyObject"), 0, 200)
    end = flow.end()
    flow.chain(start, activity, end)
    return flow


def two_starts():
    flow = sound()
    flow.start(x=0, y=0)
    problems = verify.check_microflow(flow.build())
    assert any("start event" in p for p in problems), problems


case("two start events are reported", two_starts)


def unreachable():
    flow = sound()
    flow.activity(mf.commit_action("Orphan"), 400, 400)
    problems = verify.check_microflow(flow.build())
    assert any("unreachable" in p for p in problems), problems


case("a node nothing points at is reported", unreachable)


def goes_nowhere():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    activity = flow.activity(mf.commit_action("MyObject"), 0, 200)
    flow.connect(start, activity)
    problems = verify.check_microflow(flow.build())
    assert any("goes nowhere" in p for p in problems), problems


case("an activity with no way out is reported", goes_nowhere)


def dangling_pointer():
    document = sound().build()
    objects(document["Flows"])[0]["DestinationPointer"] = os.urandom(16)
    problems = verify.check_microflow(document)
    assert any("names no node" in p for p in problems), problems


case("a flow pointing at a node that is not there is reported",
     dangling_pointer)


def half_a_condition():
    flow = sound()
    nodes = flow.objects
    split = flow.split("Is it?", "$x = 1", 200, 200)
    flow.connect(nodes[1], split)
    flow.connect(split, nodes[2], case="true")
    problems = verify.check_microflow(flow.build())
    assert any("both ways" in p for p in problems), problems


case("a yes/no split wired only for yes is reported", half_a_condition)


def an_enumeration_split_is_left_alone():
    """Built whole rather than bolted onto `sound()`.

    The earlier version hung the split off the sound flow and left both the
    activity going two ways and the end event taking two flows arriving. It
    passed because nothing asked about either; the join check added later
    does ask, and reported it - correctly, because that graph is `CE0709`. A
    fixture has to be the shape it stands for.
    """
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    split = flow.split("Which?", "$x/Kind", 200, 200)
    flow.chain(start, split)
    flow.connect(split, flow.end(x=600, y=120), case="First")
    flow.connect(split, flow.end(x=600, y=320), case="Second")
    problems = verify.check_microflow(flow.build())
    assert not problems, problems


case("a split that branches on an enumeration is not a broken yes/no",
     an_enumeration_split_is_left_alone)


def two_flows_at_one_end_event():
    """🔴 CE0709, and the check that was missing when it was first met.

    Measured over two real working copies: 1,354 and 1,330 `ExclusiveMerge`
    take more than one flow arriving, and the only other node in either app
    that does is one `ContinueEvent`. No end event, no activity, no split.
    """
    flow = sound()
    nodes = flow.objects
    split = flow.split("Is it?", "$x = 1", 200, 200)
    flow.connect(split, nodes[2], case="true")
    problems = verify.check_microflow(flow.build())
    assert any("CE0709" in p for p in problems), problems


case("two flows arriving at one end event is reported as CE0709",
     two_flows_at_one_end_event)


def a_merge_takes_both():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    split = flow.split("Is it?", "$x = 1", 200, 200)
    merge = flow.merge(400, 200)
    flow.chain(start, split)
    flow.connect(split, merge, case="true")
    flow.connect(split, merge, case="false")
    flow.connect(merge, flow.end(x=600))
    assert not verify.check_microflow(flow.build()), \
        verify.check_microflow(flow.build())


case("a merge is the one node that takes more than one flow arriving",
     a_merge_takes_both)


def a_loop_body_ends_where_it_likes():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    loop, body = flow.loop("MyList", "MyItem", 200, 200)
    first = flow.activity(mf.commit_action("MyItem"), 0, 0, into=body)
    second = flow.activity(mf.delete_object("MyItem"), 200, 0, into=body)
    flow.connect(first, second)
    end = flow.end()
    flow.chain(start, loop, end)
    assert not verify.check_microflow(flow.build())


case("the last node of a loop body needs no way out",
     a_loop_body_ends_where_it_likes)


def two_ways_into_a_loop():
    flow = mf.Microflow("MyMicroflow")
    start = flow.start()
    loop, body = flow.loop("MyList", "MyItem", 200, 200)
    flow.activity(mf.commit_action("MyItem"), 0, 0, into=body)
    flow.activity(mf.delete_object("MyItem"), 200, 0, into=body)
    end = flow.end()
    flow.chain(start, loop, end)
    problems = verify.check_microflow(flow.build())
    assert any("enters at one" in p for p in problems), problems


case("a loop body with two unconnected nodes is reported", two_ways_into_a_loop)


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
