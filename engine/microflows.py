"""Building a microflow: the activities, and the graph that joins them.

The shapes here were read off microflows Studio Pro wrote - a retrieve-and-
loop one, a nested-loop one handling a REST reply, and a mail-sending one from
a marketplace module. Each name that is not what it looks like cost a cycle,
and each is written down where it bites rather than in a list at the top:

| what it looks like | what it is |
|---|---|
| `Microflows$CreateObjectAction` | **`Microflows$CreateChangeAction`** |
| one key for the variable a step names | **four**, one per kind of step |
| a flow inside a loop lives in the loop | **every flow is flat on the root** |
| no condition means the key is absent | the key stays, the value is `None` |
| `Flows` is the execution path | 🔴 it also holds **annotation** connectors |
| `ConcurrenyErrorMessage` | not a typo of mine - see below |

That annotation one breaks code rather than models: filtering `Flows` without
checking `$Type == "Microflows$SequenceFlow"` lets an annotation's connector
into the result, and an `assert len(...) == 1` on the way out of an activity
fails on a microflow somebody commented. Measured in a real app: 25,105
sequence flows and 621 annotation flows, sharing the one list.

`ConcurrenyErrorMessage` really is spelled with one `c` short of
"Concurrency", in all 2,487 microflows of that app, while
`ConcurrencyErrorMicroflow` and `AllowConcurrentExecution` next to it are
spelled correctly. It is Mendix's typo; correcting it writes a key Studio Pro
does not read.

Everything here is a builder or a method on `Microflow`, and nothing writes:
`build()` returns a document, and handing it to `storage` is a separate
decision. `verify.check_microflow` answers whether the graph hangs together
before that decision is taken.
"""

from engine.shapes import (M_FLOWS, M_OPERATIONS, M_PARAMS, M_RESOURCES,
                           M_ROLES, doc, lst, new_id, point, t_boolean, t_void)

# The language a built-in text is written under when nobody says otherwise.
# ⚠️ It has to be the **app's** default language, not a sensible one:
# `model.Model.default_language()` reads it off `Settings$ProjectSettings`.
# A text under a language the app does not have is a text nobody is shown.
DEFAULT_LANGUAGE = "en_US"


# --------------------------------------------------------------------------
# Actions
#
# An action is the inside of an activity, not the activity itself:
# `Microflow.activity(action, x, y)` wraps one in the box that gets drawn and
# connected. Keeping them apart is what lets an activity take over the `$ID`
# of the one it replaces, which keeps every flow attached to it.
# --------------------------------------------------------------------------

def set_attr(attribute, value):
    """One assignment inside a create or change: an attribute to a value."""
    return doc("Microflows$ChangeActionItem", Association="",
               Attribute=attribute, Type="Set", Value=value)


def set_assoc(association, value):
    """One assignment inside a create or change: an association to an object."""
    return doc("Microflows$ChangeActionItem", Association=association,
               Attribute="", Type="Set", Value=value)


def retrieve_db(entity, variable, xpath="", single=False):
    """Retrieve from the database.

    ⚠️ The constraint is stored under `XpathConstraint` - lower-case `p` -
    while a page and an access rule spell the same idea `XPathConstraint`. A
    sweep that looks for one spelling finds none of the other and reports a
    clean model.

    ⚠️ It is also stored with the newlines the editor had in it, where a
    reader that renders the model shows a single line. Matching a substring
    against the rendered form finds nothing, in a way that reads like absence.
    """
    return doc(
        "Microflows$RetrieveAction",
        ErrorHandlingType="Rollback",
        ResultVariableName=variable,
        RetrieveSource=doc(
            "Microflows$DatabaseRetrieveSource",
            Entity=entity,
            NewSortings=doc("Microflows$SortingsList", Sortings=lst(M_PARAMS)),
            Range=doc("Microflows$ConstantRange", SingleObject=single),
            XpathConstraint=xpath,
        ),
    )


def call_microflow(qualified_name, arguments, variable=None):
    """Call another microflow.

    `arguments` maps the callee's parameter **name** to the expression passed
    in. The parameter is referred to by a three-part qualified name built from
    the callee's own - so the call resolves to nothing, as `CE1613`, if either
    the microflow or the parameter is misspelled. That is what
    `verify.check_names` catches before anything is written.
    """
    mappings = [
        doc("Microflows$MicroflowCallParameterMapping",
            Argument=argument, Parameter=f"{qualified_name}.{parameter}")
        for parameter, argument in arguments.items()
    ]
    return doc(
        "Microflows$MicroflowCallAction",
        ErrorHandlingType="Rollback",
        MicroflowCall=doc(
            "Microflows$MicroflowCall",
            Microflow=qualified_name,
            ParameterMappings=lst(M_PARAMS, mappings),
            QueueSettings=None,
        ),
        ResultVariableName=variable or "",
        UseReturnVariable=bool(variable),
    )


def call_java(qualified_name, arguments, variable=None):
    """Call a Java action. Same parameter rule as `call_microflow`."""
    mappings = [
        doc("Microflows$JavaActionParameterMapping",
            Parameter=f"{qualified_name}.{parameter}",
            Value=doc("Microflows$BasicCodeActionParameterValue",
                      Argument=argument))
        for parameter, argument in arguments.items()
    ]
    return doc(
        "Microflows$JavaActionCallAction",
        ErrorHandlingType="Rollback",
        JavaAction=qualified_name,
        ParameterMappings=lst(M_PARAMS, mappings),
        QueueSettings=None,
        ResultVariableName=variable or "",
        UseReturnVariable=bool(variable),
    )


def create_object(entity, variable, items=(), commit="No"):
    """Create an object.

    🔑 Its `$Type` is `Microflows$CreateChangeAction`, not the
    `CreateObjectAction` the editor's own label suggests, and the variable it
    names goes in `VariableName` - where a change uses `ChangeVariableName`
    and a retrieve or a call uses `ResultVariableName`. Four keys, one idea.
    """
    return doc(
        "Microflows$CreateChangeAction",
        Commit=commit,
        Entity=entity,
        ErrorHandlingType="Rollback",
        Items=lst(M_PARAMS, items),
        RefreshInClient=False,
        VariableName=variable,
    )


def change_object(variable, items, commit="No", refresh=False):
    """Change an object that a variable already holds."""
    return doc(
        "Microflows$ChangeAction",
        ChangeVariableName=variable,
        Commit=commit,
        ErrorHandlingType="Rollback",
        Items=lst(M_PARAMS, items),
        RefreshInClient=refresh,
    )


def commit_action(variable, with_events=True, refresh=False):
    return doc(
        "Microflows$CommitAction",
        CommitVariableName=variable,
        ErrorHandlingType="Rollback",
        RefreshInClient=refresh,
        WithEvents=with_events,
    )


def delete_object(variable, refresh=False):
    return doc(
        "Microflows$DeleteAction",
        DeleteVariableName=variable,
        ErrorHandlingType="Rollback",
        RefreshInClient=refresh,
    )


def count_list(list_variable, variable):
    """Count a list into a new variable.

    The other aggregate functions share this shape and are not exposed here,
    because only `Count` has been written and checked.
    """
    return doc(
        "Microflows$AggregateAction",
        AggregateFunction="Count",
        AggregateVariableName=list_variable,
        Attribute="",
        ErrorHandlingType="Rollback",
        Expression="",
        ReduceInitialValueExpression="",
        ReduceReturnDataType=t_boolean(),
        UseExpression=False,
        VariableName=variable,
    )


def create_variable(variable, type_doc, expression):
    """A new variable holding the result of an expression.

    🔑 A string literal in that expression **may span lines**: embedded data
    needs no concatenation. See `docs/string-literals-in-expressions.md`.
    """
    return doc(
        "Microflows$CreateVariableAction",
        ErrorHandlingType="Rollback",
        InitialValue=expression,
        VariableName=variable,
        VariableType=type_doc,
    )


# --------------------------------------------------------------------------
# Microflow
# --------------------------------------------------------------------------

SEQUENCE_FLOW = "Microflows$SequenceFlow"


class Microflow:
    """A microflow assembled node by node.

    Sequence flows live in one flat list on the microflow even when they join
    nodes nested inside a loop, which is why `connect` never asks where a node
    sits. Geometry is cosmetic - a bad layout reads badly in Studio Pro and
    breaks nothing - so the positions here are only kept readable.
    """

    def __init__(self, name, return_type=None, roles=(), documentation="",
                 language=DEFAULT_LANGUAGE):
        self.name = name
        self.return_type = return_type or t_void()
        self.roles = list(roles)
        self.documentation = documentation
        self.language = language
        self.objects = []
        self.flows = []
        self.return_variable = ""

    def _add(self, node, into=None):
        (self.objects if into is None else into).append(node)
        return node

    def start(self, x=-260, y=200, into=None):
        return self._add(doc("Microflows$StartEvent",
                             RelativeMiddlePoint=point(x, y),
                             Size=point(20, 20)), into)

    def end(self, value="", x=900, y=200, into=None):
        return self._add(doc("Microflows$EndEvent", Documentation="",
                             RelativeMiddlePoint=point(x, y),
                             ReturnValue=value, Size=point(20, 20)), into)

    def error(self, x=900, y=360, into=None):
        """An error event: raising on purpose.

        Worth having rather than avoiding - it is the route to a real 404 or
        204 from a published REST operation, where returning normally would
        answer 200 with an empty body.
        """
        return self._add(doc("Microflows$ErrorEvent",
                             RelativeMiddlePoint=point(x, y),
                             Size=point(20, 20)), into)

    def activity(self, action, x, y, width=160, into=None, _id=None):
        """The box an action is drawn in.

        `_id` takes over the identity of an activity being replaced, which
        keeps every flow already pointing at it attached. Inserting *between*
        two activities is the other half of that: redirect the existing flow
        to the new node, add a flow from it to the original destination, and
        push the coordinates of everything downstream along - two activities
        at one point draw on top of each other.
        """
        return self._add(doc("Microflows$ActionActivity", _id=_id,
                             Action=action,
                             AutoGenerateCaption=True,
                             BackgroundColor="Default", Caption="Activity",
                             Disabled=False, Documentation="",
                             RelativeMiddlePoint=point(x, y),
                             Size=point(width, 60)), into)

    def split(self, caption, expression, x, y, into=None):
        return self._add(doc(
            "Microflows$ExclusiveSplit", Caption=caption, Documentation="",
            ErrorHandlingType="Rollback", RelativeMiddlePoint=point(x, y),
            Size=point(90, 60),
            SplitCondition=doc("Microflows$ExpressionSplitCondition",
                               Expression=expression)), into)

    def merge(self, x, y, into=None):
        return self._add(doc("Microflows$ExclusiveMerge",
                             RelativeMiddlePoint=point(x, y),
                             Size=point(40, 40)), into)

    def loop(self, list_variable, iterator, x, y, width=760, height=220,
             into=None):
        """A looped activity; returns `(node, body)` - append nodes to `body`.

        `body` is the live `Objects` list, marker already in place, and not a
        snapshot of it: `lst()` copies, so handing back a plain list and
        wrapping it afterwards would silently drop every node added later.

        A nested loop is a `LoopedActivity` inside the outer one's
        `ObjectCollection` - **but the flows stay flat on the microflow**, for
        both levels.
        """
        body = lst(M_FLOWS)
        node = self._add(doc(
            "Microflows$LoopedActivity", Documentation="",
            ErrorHandlingType="Rollback",
            LoopSource=doc("Microflows$IterableList",
                           ListVariableName=list_variable,
                           VariableName=iterator),
            ObjectCollection=doc("Microflows$MicroflowObjectCollection",
                                 Objects=body),
            RelativeMiddlePoint=point(x, y),
            Size=point(width, height)), into)
        return node, body

    def parameter(self, name, type_doc, x=-260, y=20, required=True):
        """An input parameter. It is a node, drawn, and never connected."""
        return self._add(doc(
            "Microflows$MicroflowParameter", DefaultValue="", Documentation="",
            HasVariableNameBeenChanged=False, IsRequired=required, Name=name,
            RelativeMiddlePoint=point(x, y), Size=point(30, 30),
            VariableType=type_doc))

    def connect(self, origin, destination, case=None):
        """A sequence flow from one node to another.

        `case` is the value on the branch of a split - `"true"` or `"false"`
        for a condition, the enumeration value for an enumeration split. A
        split whose branches do not cover its cases is a microflow that stops
        halfway at runtime, which is why `verify` checks the set.
        """
        cases = []
        if case is not None:
            cases.append(doc("Microflows$EnumerationCase", Value=case))
        self.flows.append(doc(
            SEQUENCE_FLOW,
            CaseValues=lst(M_PARAMS, cases),
            DestinationConnectionIndex=3,
            DestinationPointer=destination["$ID"],
            IsErrorHandler=False,
            Line=doc("Microflows$BezierCurve",
                     DestinationControlVector=point(-30, 0),
                     OriginControlVector=point(30, 0)),
            OriginConnectionIndex=1,
            OriginPointer=origin["$ID"],
        ))

    def on_error(self, origin, destination, rollback=False):
        """The flow an activity takes when it raises.

        🔑 **The flow is half of it.** An error handler is a sequence flow
        with `IsErrorHandler` set *and* an activity whose action has stopped
        rolling back - and the second half is the one that is easy to leave
        out, because the line is drawn either way and the microflow looks
        right in the editor while still rolling the transaction back and
        rethrowing.

        Measured over the 909 error-handler flows of a real app: the origin's
        action carries `CustomWithoutRollBack` in 874 of them and `Custom` -
        custom *with* rollback - in the other 35. Not one carried the
        `Rollback` that every other activity in the app carries. The geometry
        agrees as strongly: 865 of the 909 leave at connection index 2 and
        arrive at 0, where an ordinary flow goes 1 to 3.

        `ErrorHandlingType` sits on the **action**, not on the activity that
        draws it, which is why this needs the activity and not just its id.
        """
        action = origin.get("Action")
        if not isinstance(action, dict):
            raise ValueError(
                "An error handler leaves an activity, and this node has no "
                "action to stop rolling back. A split, a merge or an event "
                "cannot be the origin of one."
            )
        action["ErrorHandlingType"] = "Custom" if rollback \
            else "CustomWithoutRollBack"
        self.connect(origin, destination)
        self.flows[-1].update({
            "IsErrorHandler": True,
            "OriginConnectionIndex": 2,
            "DestinationConnectionIndex": 0,
        })

    def chain(self, *nodes):
        """Connect each node to the next. The common case, in one line."""
        for origin, destination in zip(nodes, nodes[1:]):
            self.connect(origin, destination)

    def build(self, _id=None):
        return doc(
            "Microflows$Microflow",
            _id=_id,
            AllowConcurrentExecution=True,
            AllowedModuleRoles=lst(M_ROLES, self.roles),
            ApplyEntityAccess=False,
            ConcurrencyErrorMicroflow="",
            ConcurrenyErrorMessage=doc(
                "Texts$Text",
                Items=lst(M_FLOWS, [doc("Texts$Translation",
                                        LanguageCode=self.language,
                                        Text="")])),
            Documentation=self.documentation,
            Excluded=False,
            ExportLevel="Hidden",
            Flows=lst(M_FLOWS, self.flows),
            MarkAsUsed=False,
            MicroflowActionInfo=None,
            MicroflowReturnType=self.return_type,
            Name=self.name,
            ObjectCollection=doc("Microflows$MicroflowObjectCollection",
                                 Objects=lst(M_FLOWS, self.objects)),
            ReturnVariableName=self.return_variable,
            StableId=new_id(),
            Url="",
            UrlSearchParameters=lst(M_ROLES),
            WorkflowActionInfo=None,
        )
