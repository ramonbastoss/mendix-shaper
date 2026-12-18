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

**A nanoflow is this same document under another `$Type`.** Same root keys bar
nine the microflow has to itself, same actions inside, and the return type
under the same `MicroflowReturnType` - so the editing half below works on both
and says `flow` where it means either. One thing is not shared and it is not
visible: the `ErrorHandlingType` every action carries is decided by the kind of
flow, `Rollback` against `Abort`, with no overlap at all in a real app. See
`ERROR_HANDLING`.

The second half of the module - *Editing one that already exists* - works the
other way round, on a microflow decoded off disk rather than assembled here. It
shares this one's shapes on purpose: a step spliced into a live microflow is
built by the same builders that built the six that are in production, so there
is one place where each action's form is written down and one place to correct
if it is ever found wrong.
"""

import copy

from engine.documents import objects
from engine.shapes import (DATA_TYPE, M_FLOWS, M_OPERATIONS, M_PARAMS,
                           M_RESOURCES, M_ROLES, as_str, doc, lst, new_id,
                           point, t_boolean, t_list, t_object, t_void)

# The language a built-in text is written under when nobody says otherwise.
# ⚠️ It has to be the **app's** default language, not a sensible one:
# `model.Model.default_language()` reads it off `Settings$ProjectSettings`.
# A text under a language the app does not have is a text nobody is shown.
DEFAULT_LANGUAGE = "en_US"

# The levels a log message is written at, in the order Mendix orders them.
# Measured over the 187 `LogMessageAction`s of one real app, which uses all
# six: Error 89, Info 54, Debug 30, Warning 11, Critical 2, Trace 1. Kept as a
# tuple rather than a set because the order is the severity and an error
# message that lists them is easier to read ranked than sorted.
LOG_LEVELS = ("Critical", "Error", "Warning", "Info", "Debug", "Trace")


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


def retrieve_association(start_variable, association, variable):
    """Retrieve over an association, from a variable already in hand.

    The other half of `retrieve_db`, and a different source document rather
    than a flag on the same one: there is no range, no sorting and no
    constraint here, because the association *is* the query.

    🔴 **The association is stored under `AssociationId`, and the name is the
    only thing in it.** A reader that renders the model calls the same key
    `association`, so a writer copying the rendered spelling produces a
    retrieve with an `Association` key nothing reads and no `AssociationId` -
    which loads, draws as an unfinished activity, and is not an `mx check`
    error. Captured off `System.HttpHeaders` in a unit Studio Pro wrote.

    🔑 Reverse navigation needs no different call: `System.HttpHeader` is the
    owner of `System.HttpHeaders` and the retrieve above starts from the
    `HttpRequest` on the other end, so a `*-1` read from the one side is this
    same shape with the association named as it is declared.
    """
    return doc(
        "Microflows$RetrieveAction",
        ErrorHandlingType="Rollback",
        ResultVariableName=variable,
        RetrieveSource=doc(
            "Microflows$AssociationRetrieveSource",
            AssociationId=association,
            StartVariableName=start_variable,
        ),
    )


def list_find(list_variable, attribute, expression, variable):
    """Find the first object in a list whose attribute matches.

    🔴 **The action is `ListOperationsAction` - plural - and the operation
    hangs off `NewOperation`.** A reader that renders the model prints the
    singular `ListOperationAction` and calls the inner key `operation`, and
    both spellings are wrong on disk. The list is named by `ListName`, not by
    the `...VariableName` every neighbouring action uses. Four names in one
    small action and three of them are not the ones a careful guess produces,
    which is why this one waited for a capture.

    `Association` is present and empty: the same `Find` finds by association
    instead of by attribute, and the two are one shape with one of them blank.

    ⚠️ Finding nothing is not an error - the variable comes back empty - so
    the caller still has to say what that means. In the authorization flow
    this builds, a missing header and a wrong token are deliberately one
    branch.
    """
    return doc(
        "Microflows$ListOperationsAction",
        ErrorHandlingType="Rollback",
        NewOperation=doc(
            "Microflows$Find",
            Association="",
            Attribute=attribute,
            Expression=expression,
            ListName=list_variable,
        ),
        ResultVariableName=variable,
    )


def log_message(level, node, text, include_stack=False):
    """Write a line to the application log.

    🔑 **`Node` is an expression, not a name.** It is stored with its quotes -
    `'ODataAuth'` - because the field takes any string expression. Writing the
    bare word produces a microflow that fails to parse it as a variable, and
    the quoting is easy to lose in a round trip through a reader that strips
    it for display. Passed in here without quotes and quoted on the way out,
    so a caller cannot get it wrong, and an expression that is already quoted
    is left alone.

    `Parameters` on the template is an empty marker-2 list: a message with
    arguments is `{1}` in the text plus one entry here, and that half has not
    been read back from a unit, so this builds the literal form only.
    """
    expression = node if node.startswith("'") else f"'{node}'"
    if level not in LOG_LEVELS:
        raise ValueError(
            f"No log level named {level!r}. Mendix writes: "
            f"{', '.join(LOG_LEVELS)}."
        )
    return doc(
        "Microflows$LogMessageAction",
        ErrorHandlingType="Rollback",
        IncludeLatestStackTrace=bool(include_stack),
        Level=level,
        MessageTemplate=doc(
            "Microflows$StringTemplate",
            Parameters=lst(M_PARAMS),
            Text=text,
        ),
        Node=expression,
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


def call_javascript(qualified_name, arguments, variable="Variable"):
    """Call a JavaScript action. The same idea as `call_java`, spelled apart.

    🔴 **Three keys differ from the Java one, and none of them is the one that
    looks different.** The call itself is `JavaScriptAction`, as `JavaAction`
    is next door; what diverges underneath is:

    | Java action | JavaScript action |
    |---|---|
    | `ResultVariableName` | **`OutputVariableName`** |
    | mapping holds `Value` | mapping holds **`ParameterValue`** |
    | `Microflows$JavaActionParameterMapping` | `Microflows$JavaScriptActionParameterMapping` |

    The innermost object is the same `BasicCodeActionParameterValue` in both.
    Writing the Java spelling here produces a unit that decodes, round-trips
    and loads, with a call whose arguments Studio Pro does not show.

    🔑 **`UseReturnVariable` is true even when nobody reads the result.**
    Measured over the 394 JavaScript calls of a real app: 385 carry it true,
    and the editor's own placeholder name `Variable` accounts for 228 of them.
    `NanoflowCommons.RefreshObject` - the one this was built for - is 48 calls,
    every one of them `UseReturnVariable` true with `ErrorHandlingType`
    `Abort`. So the default here is the IDE's default and not `False`, which
    is what a reading of the Java builder would have suggested.

    ⚠️ Measured in the same app: **all 394 are in nanoflows, none in a
    microflow.** A JavaScript action is a client-side action, so this is a
    nanoflow step in practice - see `ERROR_HANDLING` below.
    """
    mappings = [
        doc("Microflows$JavaScriptActionParameterMapping",
            Parameter=f"{qualified_name}.{parameter}",
            ParameterValue=doc("Microflows$BasicCodeActionParameterValue",
                               Argument=argument))
        for parameter, argument in arguments.items()
    ]
    return doc(
        "Microflows$JavaScriptActionCallAction",
        ErrorHandlingType="Rollback",
        JavaScriptAction=qualified_name,
        OutputVariableName=variable or "ReturnValueName",
        ParameterMappings=lst(M_PARAMS, mappings),
        UseReturnVariable=bool(variable),
    )


def change_variable(variable, value):
    """Give a variable that already exists a new value.

    The other half of `create_variable`, and the half that was missing: that
    one *introduces* a name, so using it to update one produces a second
    variable of the same name in the same flow, which is a consistency error
    and not a quiet one. Three keys and nothing else, measured over 1,061 of
    them in a real app.
    """
    return doc(
        "Microflows$ChangeVariableAction",
        ChangeVariableName=variable,
        ErrorHandlingType="Rollback",
        Value=value,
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

# A microflow and a nanoflow are the same document with two `$Type`s: the same
# keys on the root, the same actions inside, the same `MicroflowReturnType` -
# the nanoflow spells that key `Microflow` too. So everything in this module
# works on both, and the two constants below are the whole of the difference
# that has been measured.
MICROFLOW_TYPE = "Microflows$Microflow"
NANOFLOW_TYPE = "Microflows$Nanoflow"
FLOW_TYPES = (MICROFLOW_TYPE, NANOFLOW_TYPE)

# 🔴🔴 **A nanoflow never rolls back, and a microflow never aborts.** Every
# action carries an `ErrorHandlingType`, and the value is decided by the kind
# of flow it sits in, not by the action. Measured over one real app: 17,098
# microflow actions say `Rollback` and **not one** says `Abort`; 1,567
# nanoflow actions say `Abort` and **not one** says `Rollback`. The split is
# total across all 22 action types that appear in both.
#
# It matters here because every builder above was written for microflows and
# says `Rollback`. Splicing one of them into a nanoflow unchanged writes a
# value that app has never written - a unit that decodes, loads and differs
# from what the IDE produces, which is the failure shape this server exists to
# prevent. `Microflow._stamp` is where it is corrected, on the one path every
# node takes.
ERROR_HANDLING = {MICROFLOW_TYPE: "Rollback", NANOFLOW_TYPE: "Abort"}

# The two values an error handler leaves on the activity it hangs off. Both
# appear in both kinds of flow - 885 and 73 - except `Custom`, which is
# `CustomWithoutRollBack`'s rolling-back twin and appears 40 times in
# microflows and **never** in a nanoflow. A nanoflow has no transaction to
# roll back, so there is nothing for it to mean.
HANDLED = "CustomWithoutRollBack"
HANDLED_WITH_ROLLBACK = "Custom"


def flow_kind(document):
    """`Microflows$Microflow` or `Microflows$Nanoflow`, refusing anything else."""
    kind = document.get("$Type")
    if kind not in ERROR_HANDLING:
        raise ValueError(
            f"This is a {kind!r}, and the operations here apply to a "
            f"microflow or a nanoflow."
        )
    return kind


class Microflow:
    """A microflow assembled node by node.

    Sequence flows live in one flat list on the microflow even when they join
    nodes nested inside a loop, which is why `connect` never asks where a node
    sits. Geometry is cosmetic - a bad layout reads badly in Studio Pro and
    breaks nothing - so the positions here are only kept readable.
    """

    def __init__(self, name, return_type=None, roles=(), documentation="",
                 language=DEFAULT_LANGUAGE, kind=MICROFLOW_TYPE):
        self.name = name
        self.return_type = return_type or t_void()
        self.roles = list(roles)
        self.documentation = documentation
        self.language = language
        self.kind = kind
        self.objects = []
        self.flows = []
        self.return_variable = ""

    @property
    def error_handling(self):
        return ERROR_HANDLING[self.kind]

    def _stamp(self, node):
        """Give a node, and the action in it, this flow's error handling.

        The one path every node takes, which is why the correction lives here
        rather than in nine builders: a builder that forgot it would be a
        nanoflow step carrying `Rollback`, and nothing downstream reads that
        key closely enough to notice. See `ERROR_HANDLING`.
        """
        for target in (node, node.get("Action")):
            if isinstance(target, dict) and "ErrorHandlingType" in target:
                target["ErrorHandlingType"] = self.error_handling
        return node

    def _add(self, node, into=None):
        self._stamp(node)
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
        if rollback and self.kind == NANOFLOW_TYPE:
            raise ValueError(
                "A nanoflow has no transaction to roll back, so an error "
                "handler that rolls back has nothing to mean. Measured: "
                "`Custom` appears 40 times in the microflows of a real app "
                "and never once in a nanoflow."
            )
        action["ErrorHandlingType"] = HANDLED_WITH_ROLLBACK if rollback \
            else HANDLED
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
        """The whole document, for a microflow being created from nothing.

        ⚠️ **Microflow only.** A nanoflow's root carries twelve keys where a
        microflow's carries twenty-one - no `AllowConcurrentExecution`, no
        `ApplyEntityAccess`, no `StableId`, no `Url` - and no unit has been
        read back from Studio Pro for a nanoflow *created* from nothing. The
        splice path never calls this, so the refusal costs nothing and keeps
        the one shape this builds a measured one.
        """
        if self.kind != MICROFLOW_TYPE:
            raise ValueError(
                f"Building a whole {self.kind.split('$')[-1]} from nothing is "
                f"not measured - its root has a different set of keys and no "
                f"capture of one Studio Pro created has been read back. "
                f"Editing one that exists is what this module does."
            )
        return doc(
            MICROFLOW_TYPE,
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


def data_type(spec):
    """A `DataTypes$...` from the way a caller writes a type.

    One spelling for a parameter, a return type and a variable, because they
    are the same three documents underneath and three vocabularies for one
    idea is how a caller ends up writing the one the tool does not read.

      {"type": "String"}        a primitive - String, Boolean, Integer, DateTime
      {"entity": "My.Entity"}   one object
      {"list": "My.Entity"}     a list of them
      None or {}                nothing, which is what a void microflow returns
    """
    if not spec:
        return t_void()
    if isinstance(spec, str):
        spec = {"type": spec}
    named = [key for key in ("type", "entity", "list") if spec.get(key)]
    if len(named) != 1:
        raise ValueError(
            f"A type is written as one of 'type' - a primitive -, 'entity' or "
            f"'list', and this one names {named or 'none of them'}: {spec}."
        )
    if spec.get("entity"):
        return t_object(spec["entity"])
    if spec.get("list"):
        return t_list(spec["list"])
    name = spec["type"]
    if name == "void":
        return t_void()
    if name not in DATA_TYPE:
        raise ValueError(
            f"No primitive type named {name!r}. Built here: "
            f"{', '.join(sorted(DATA_TYPE))}. An entity is 'entity' and a "
            f"list of them is 'list'."
        )
    return DATA_TYPE[name]()


def build_flow(name, body, parameters=(), returns=None, roles=(),
               documentation="", language=DEFAULT_LANGUAGE, _id=None):
    """A whole microflow: its parameters, a start event and a compiled body.

    The body is the same vocabulary `insert_steps` splices, which is the point
    of putting this here rather than in a tool: a step is built by one builder
    whether it is being spliced into a live microflow or laid down in a new
    one, so there is one place where each action's shape is written.

    🔑 **Branching is what a created microflow can do that a spliced body
    cannot.** `insert_steps` refuses a body with two exits, because splicing
    has to rejoin the flow it cut into and there is only one place to rejoin.
    Nothing is being cut into here, so a `split` whose branches each end in
    their own `end` is the normal shape - and it is the shape an
    authorization microflow has.

    🔴 **Every branch of a microflow that returns something has to say what it
    returns, so a leftover exit is refused rather than ended for you.** A void
    one gets a single end event covering whatever is left, because there is
    nothing to guess. Guessing `empty` for an object return would be a
    microflow that compiles, runs, and answers nothing on a path the author
    never looked at.
    """
    return_type = data_type(returns)
    builder = Microflow(name, return_type, roles, documentation, language)

    for index, parameter in enumerate(parameters or ()):
        if not isinstance(parameter, dict) or not parameter.get("name"):
            raise ValueError(
                f"Parameter {index + 1} is written as "
                f"{{'name': 'MyParameter', 'entity': 'My.Entity'}}, and this "
                f"one is {parameter!r}."
            )
        builder.parameter(parameter["name"], data_type(parameter),
                          y=20 + index * 40,
                          required=parameter.get("required", True))

    start = builder.start()
    entry, exits = _compile(builder, body, 0, 200, None)
    builder.connect(start, entry)

    if exits:
        if return_type.get("$Type") != "DataTypes$VoidType":
            raise ValueError(
                f"{len(exits)} branch(es) of {name!r} do not end, and it "
                f"returns a "
                f"{return_type.get('$Type', '?').split('$')[-1]}. Finish each "
                f"one with its own 'end' step saying what that path returns - "
                f"an end added here would have to invent a return value."
            )
        closing = builder.end("", (len(body) + 1) * STEP_GAP, 200)
        for origin, case in exits:
            builder.connect(origin, closing, case)

    return builder.build(_id=_id)


# --------------------------------------------------------------------------
# Editing one that already exists
#
# **A microflow node has no name.** That is the whole difficulty, and it is why
# editing one needs machinery that editing a domain model does not.
# `tool_edit_domainmodel` says `entity: "MyEntity"` and is readable at a
# permission prompt because an entity carries the name a person uses for it. A
# `RetrieveAction` carries a `$ID` of sixteen raw bytes and a `Caption` that
# Studio Pro generates and nobody edits.
#
# So a node is named here by a **selector**: what kind of step it is, plus
# whatever distinguishes it from the others - `{"step": "retrieve",
# "variable": "Account"}`. It is resolved against the document and refused when
# it matches none or several, naming the candidates either way. The two
# readier answers were both rejected, and for the same reason in opposite
# directions:
#
# - **the step number the mapper prints** is the nicest thing to say, and
#   taking it would mean reproducing `read_microflow`'s walk here exactly -
#   its branch ordering, its merge markers, its `goto` numbering. Two
#   implementations of a numbering drift, and the drift does not fail: it
#   edits a different node and reports success. That is the failure shape this
#   server exists to prevent, bought for a nicer argument.
# - **the `$ID`** is exact and unreadable, and the mapper deliberately drops it
#   from its output, so a caller cannot obtain one without falling back to the
#   raw unit.
#
# `{"id": "<uuid>"}` is accepted all the same. It is the escape hatch for the
# node that no description picks out on its own - two commits of the same
# variable, say - and it is the one selector that cannot go stale between a
# dry run and the write it authorises.
# --------------------------------------------------------------------------

# What a selector calls each node. Keyed on the `$Type` of the **action**
# inside an activity, and on the node's own `$Type` for everything that is not
# one, because "retrieve" is what a person calls that box - `ActionActivity`
# is the frame it is drawn in and is the same word for every step in the
# model.
STEP_WORDS = {
    "Microflows$RetrieveAction": "retrieve",
    "Microflows$CreateChangeAction": "create",
    "Microflows$ChangeAction": "change",
    "Microflows$CommitAction": "commit",
    "Microflows$DeleteAction": "delete",
    "Microflows$MicroflowCallAction": "call",
    "Microflows$JavaActionCallAction": "call_java",
    "Microflows$CreateVariableAction": "variable",
    "Microflows$ChangeVariableAction": "change_variable",
    "Microflows$ExclusiveSplit": "split",
    "Microflows$InheritanceSplit": "inheritance_split",
    "Microflows$ExclusiveMerge": "merge",
    "Microflows$LoopedActivity": "loop",
    # Named so a selector can reach them, not because they can be built. A
    # real app holds sixty kinds of action and this server builds nine;
    # measured over 2,487 microflows, these are what the other 51 mostly are.
    # Naming one costs nothing and is what lets this tool be pointed at a
    # step it cannot author - which is most of the model.
    "Microflows$NanoflowCallAction": "call_nanoflow",
    "Microflows$JavaScriptActionCallAction": "call_javascript",
    "Microflows$RestCallAction": "rest_call",
    "Microflows$ValidationFeedbackAction": "validation",
    "Microflows$ShowFormAction": "show_page",
    "Microflows$CloseFormAction": "close_page",
    "Microflows$ShowMessageAction": "show_message",
    "Microflows$LogMessageAction": "log",
    "Microflows$CreateListAction": "create_list",
    "Microflows$ChangeListAction": "change_list",
    "Microflows$ListOperationsAction": "list_operation",
    "Microflows$CastAction": "cast",
    "Microflows$RollbackAction": "rollback",
    "Microflows$DownloadFileAction": "download",
    "Microflows$ImportXmlAction": "import_xml",
    "Microflows$ExportXmlAction": "export_xml",
    "Microflows$StartEvent": "start",
    "Microflows$EndEvent": "end",
    "Microflows$ErrorEvent": "error",
    "Microflows$ContinueEvent": "continue",
    "Microflows$BreakEvent": "break",
    "Microflows$MicroflowParameter": "parameter",
    "Microflows$Annotation": "annotation",
}

# What a call node holds its captured result under, and where the callee's
# declared return type is read from. Four call types, **three** spellings, and
# the split is not the one the names suggest: it is not Java against
# JavaScript, it is *server* against *client*.
#
# Measured over one real app, every node of every flow:
#
# | call | n | the variable key | the callee's return type |
# |---|---|---|---|
# | `MicroflowCallAction` | 2,331 | `ResultVariableName` | `MicroflowReturnType` |
# | `JavaActionCallAction` | 2,603 | `ResultVariableName` | `JavaReturnType` |
# | `NanoflowCallAction` | 73 | **`OutputVariableName`** | `MicroflowReturnType` |
# | `JavaScriptActionCallAction` | 396 | **`OutputVariableName`** | `JavaReturnType` |
#
# 🔑 **A nanoflow's return type key is `MicroflowReturnType` and a JavaScript
# action's is `JavaReturnType`.** Neither document spells its own name into
# the key, and a sweep looking for the obvious spelling finds nothing - which
# reads as "declares no return type" rather than as "looked in the wrong
# place". Both were read off the units: 370 nanoflows and 92 JavaScript
# actions, every one of them.
CALL_ACTIONS = {
    "Microflows$MicroflowCallAction": {
        "variable": "ResultVariableName", "holder": "MicroflowCall",
        "callee": "Microflow", "returns": "MicroflowReturnType",
        "word": "microflow",
    },
    "Microflows$NanoflowCallAction": {
        "variable": "OutputVariableName", "holder": "NanoflowCall",
        "callee": "Nanoflow", "returns": "MicroflowReturnType",
        "word": "nanoflow",
    },
    "Microflows$JavaActionCallAction": {
        "variable": "ResultVariableName", "holder": None,
        "callee": "JavaAction", "returns": "JavaReturnType",
        "word": "Java action",
    },
    "Microflows$JavaScriptActionCallAction": {
        "variable": "OutputVariableName", "holder": None,
        "callee": "JavaScriptAction", "returns": "JavaReturnType",
        "word": "JavaScript action",
    },
}

# The variable a step names, under whichever of the six keys holds it.
#
# 🔑 This is the trap table's "four keys, one idea", counted properly: there
# are six. The order matters for exactly one action - `AggregateAction` holds
# **both** the list it reads (`AggregateVariableName`) and the variable it
# writes (`VariableName`) - and a selector saying `variable` means the one the
# step produces, which is the one a later step refers to. So `VariableName`
# has to be consulted before `AggregateVariableName`, or counting a list is
# the one step in the model that answers with its input.
VARIABLE_KEYS = ("ResultVariableName", "VariableName", "ChangeVariableName",
                 "CommitVariableName", "DeleteVariableName",
                 "AggregateVariableName")


def variable_of(node):
    """The variable a node names, or `""`."""
    action = node.get("Action") if isinstance(node.get("Action"), dict) else node
    for key in VARIABLE_KEYS:
        value = action.get(key)
        if value:
            return value
    return ""


def step_word(node):
    """The word a selector uses for this node.

    Falls back to the short `$Type` of whatever it holds rather than to a
    placeholder: this server has builders for nine actions and a real app has
    sixty, and a selector that cannot name `ShowMessageAction` is a tool that
    cannot be pointed at most of the model. Naming it is free; only *building*
    one needs a capture.

    🔑 **An aggregate answers with its function, not with its type.** Every
    aggregate is a `Microflows$AggregateAction` whether it counts a list or
    sums one, so mapping the type to a single word makes `{"step": "count"}`
    match a sum. Measured over 2,487 microflows: 292 aggregates, of which 249
    are `Count` - so the one-word mapping would have mislabelled 43 nodes, and
    the selector that caught the wrong one would have reported success.
    `AggregateFunction` carries the answer and was present on all 292.

    🔑 **A list operation is the same trap, and worse.** Every one is a
    `Microflows$ListOperationsAction` whatever it does, and the operation
    sits in `NewOperation` as its own `$Type`. Measured over the same app:
    263 of them, of which `Head` is 110, `Find` 51, `Sort` 38, `Subtract` 32,
    `Filter` 16, `Intersect` 7, `Contains` 6 and `Union` 3. One word for the
    type would have named 212 of the 263 wrongly - four in five - so this
    answers `find`, `head`, `sort` and the rest, and the entry left in
    `STEP_WORDS` is only the fallback for one with no operation in it.
    """
    action = node.get("Action")
    if isinstance(action, dict):
        if action.get("$Type") == "Microflows$AggregateAction":
            return (action.get("AggregateFunction") or "aggregate").lower()
        if action.get("$Type") == "Microflows$ListOperationsAction":
            operation = action.get("NewOperation")
            if isinstance(operation, dict) and operation.get("$Type"):
                return operation["$Type"].split("$")[-1].lower()
    kind = action.get("$Type") if isinstance(action, dict) else node.get("$Type")
    return STEP_WORDS.get(kind, (kind or "?").split("$")[-1])


def entity_of(node):
    """The entity a retrieve or a create names, or `""`."""
    action = node.get("Action") if isinstance(node.get("Action"), dict) else node
    source = action.get("RetrieveSource")
    if isinstance(source, dict) and source.get("Entity"):
        return source["Entity"]
    return action.get("Entity") or ""


def callee_of(node):
    """What a call of any of the four kinds names, or `""`.

    🔴 All four, and the two that were missing are the ones a real edit ran
    into. A **nanoflow** call holds its callee in `NanoflowCall.Nanoflow` and a
    **JavaScript** call in `JavaScriptAction`, so reading only the microflow
    and Java spellings answered `""` for both - which does not fail, it makes
    `{"microflow": "..."}` match nothing and `describe` print the generated
    caption instead of the name. A node that cannot be named is a node this
    tool cannot be pointed at except by id, and the mapper does not print ids.

    Widening it can only turn a match into a refusal, never into a different
    node: a selector that now reaches two calls of one name is refused with
    both listed.
    """
    action = node.get("Action") if isinstance(node.get("Action"), dict) else node
    spec = CALL_ACTIONS.get(action.get("$Type"))
    if spec:
        holder = action.get(spec["holder"]) if spec["holder"] else action
        if isinstance(holder, dict) and holder.get(spec["callee"]):
            return holder[spec["callee"]]
    return ""


def nodes(document):
    """`[(node, container)]` for every node, descending into loop bodies.

    `container` is the live list the node sits in, which is what an insertion
    needs: a node spliced in beside one inside a loop belongs in that loop's
    `ObjectCollection`, while the flow joining them belongs on the root. Both
    halves of that are the measured oddity at the top of this module.
    """
    found = []

    def walk(items):
        for node in objects(items):
            found.append((node, items))
            if node.get("$Type") == "Microflows$LoopedActivity":
                walk(node["ObjectCollection"]["Objects"])

    walk(document["ObjectCollection"]["Objects"])
    return found


def describe(node):
    """One readable line for a node, for a refusal that lists candidates."""
    word = step_word(node)
    for label, value in (("", entity_of(node)), ("", callee_of(node)),
                         ("-> ", variable_of(node)),
                         ('"', node.get("Caption") or "")):
        if value:
            closing = '"' if label == '"' else ""
            return f"{word} {label}{value}{closing}"
    return word


def _id_text(value):
    """A node's `$ID` as the string a person would paste back in."""
    return as_str(value)


SELECTOR_KEYS = ("step", "id", "variable", "entity", "microflow", "caption",
                 "after")


def _reached_from(document, origin):
    """The ids of every node a sequence flow leaving `origin` arrives at."""
    return {flow["DestinationPointer"]
            for flow in objects(document.get("Flows", []))
            if flow.get("$Type") == SEQUENCE_FLOW
            and flow.get("OriginPointer") == origin["$ID"]}


def select(document, where):
    """`(node, container)` for the one node a selector names.

    Refuses on none and on several, listing what is there either way. That is
    not politeness: picking the first of several matches would make an edit
    whose target depends on list order, and list order is the one thing about
    a microflow that no reviewer sees.

    🔑 **`after` is a selector inside a selector, and it exists because some
    nodes have nothing of their own to be named by.** Every other key here
    describes the node itself - its variable, its entity, its caption - and a
    **merge has none of them**: four keys, two of which are its id and its
    type, and the other two its position and size. So `{"step": "merge"}`
    matches every merge in the flow and the only way through was the id, which
    the mapper does not print.

    Measured over one real app: 13,033 nodes are not told apart by the keys
    that describe a node, and naming what a node is *reached from* separates
    9,903 of them - 76%. On merges, which is what it was added for, it is
    1,108 of 1,128 - **98%**. It also answers the case this module's own note
    named as needing the id: two commits of one variable, which differ by what
    precedes them and by nothing else.
    """
    if not isinstance(where, dict) or not where:
        raise ValueError(
            "A node is named by a selector object - for instance "
            "{\"step\": \"retrieve\", \"variable\": \"MyList\"} or "
            "{\"id\": \"<uuid>\"}. Keys: "
            f"{', '.join(SELECTOR_KEYS)}."
        )
    unknown = sorted(set(where) - set(SELECTOR_KEYS))
    if unknown:
        raise ValueError(
            f"A selector does not take {', '.join(repr(k) for k in unknown)}. "
            f"It takes: {', '.join(SELECTOR_KEYS)}."
        )

    reachable = None
    if where.get("after") is not None:
        try:
            preceding, _ = select(document, where["after"])
        except ValueError as refusal:
            raise ValueError(
                f"The 'after' part of {where!r} does not name one node, so "
                f"the node it precedes cannot be found either. {refusal}"
            ) from None
        reachable = _reached_from(document, preceding)

    candidates = []
    for node, container in nodes(document):
        if reachable is not None and node["$ID"] not in reachable:
            continue
        if where.get("id") and _id_text(node["$ID"]).lower() != \
                str(where["id"]).lower():
            continue
        if where.get("step") and step_word(node) != where["step"]:
            continue
        if where.get("variable") and variable_of(node) != where["variable"]:
            continue
        if where.get("entity") and entity_of(node) != where["entity"]:
            continue
        if where.get("microflow") and callee_of(node) != where["microflow"]:
            continue
        if where.get("caption") and (node.get("Caption") or "") != \
                where["caption"]:
            continue
        candidates.append((node, container))

    if len(candidates) == 1:
        return candidates[0]

    listing = "; ".join(
        f"{describe(node)} [{_id_text(node['$ID'])}]"
        for node, _ in (candidates or nodes(document))
    )
    if not candidates:
        raise ValueError(
            f"No node of this microflow matches {where!r}. It holds: {listing}"
        )
    raise ValueError(
        f"{len(candidates)} nodes match {where!r}, and an edit applies to one. "
        f"Add something that tells them apart, or name one by id - the id of "
        f"each is in brackets. Matched: {listing}"
    )


# --------------------------------------------------------------------------
# Value edits
#
# Changing a string that is already in the document. No object is created, no
# reference is minted, and the only thing that can go wrong is the expression
# itself - which `mx check` reads and this server does not. That is the group
# `BACKLOG.md` says to start with, and these are the whole of it.
# --------------------------------------------------------------------------

def _action_of(node, word):
    action = node.get("Action")
    if not isinstance(action, dict):
        raise ValueError(
            f"{describe(node)} is not an activity, so it has no {word}."
        )
    return action


def set_expression(document, where, expression):
    """The condition of a split, or the initial value of a variable."""
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    word = step_word(node)

    if word == "split":
        condition = node.get("SplitCondition")
        if not isinstance(condition, dict) or \
                condition.get("$Type") != "Microflows$ExpressionSplitCondition":
            raise ValueError(
                f"Split {node.get('Caption')!r} does not branch on an "
                f"expression - it carries a "
                f"{(condition or {}).get('$Type', 'missing condition')}. A "
                f"rule split calls a rule and an inheritance split tests a "
                f"type; neither has an expression to set."
            )
        before = condition.get("Expression", "")
        condition["Expression"] = expression
    elif word == "variable":
        action = _action_of(node, "expression")
        before = action.get("InitialValue", "")
        action["InitialValue"] = expression
    else:
        raise ValueError(
            f"{describe(node)} has no expression to set. set_expression "
            f"applies to a split's condition and to a variable's initial "
            f"value."
        )

    return document, [f"Expression on {describe(node)}: "
                      f"{before!r} -> {expression!r}"]


def set_xpath(document, where, xpath):
    """The constraint on a retrieve from the database.

    ⚠️ Stored under `XpathConstraint` - lower-case `p` - while a page and an
    access rule spell the same idea `XPathConstraint`. The key is read off the
    document rather than written as a literal here, so this cannot be the
    place that invents a third spelling.
    """
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    action = _action_of(node, "constraint")
    source = action.get("RetrieveSource")
    if not isinstance(source, dict):
        raise ValueError(f"{describe(node)} is not a retrieve.")
    if source.get("$Type") != "Microflows$DatabaseRetrieveSource":
        raise ValueError(
            f"{describe(node)} retrieves over an association "
            f"({source.get('$Type')}), and only a database retrieve carries "
            f"an XPath constraint. Changing which objects it returns means "
            f"changing the association it follows, which is not a value edit."
        )
    before = source.get("XpathConstraint", "")
    source["XpathConstraint"] = xpath
    return document, [f"XPath on {describe(node)}: {before!r} -> {xpath!r}"]


def call_of(node):
    """`(action, spec, callee)` for a call node, refusing anything else.

    Separated from the op below so the tool layer can ask what a node calls
    *before* the edit runs - only the tool holds the `Model`, and whether the
    callee returns anything is a question about another unit. The same
    separation `set_allowed_roles` uses for role names, for the same reason.
    """
    action = node.get("Action")
    spec = CALL_ACTIONS.get(action.get("$Type")) if isinstance(action, dict) \
        else None
    if spec is None:
        raise ValueError(
            f"{describe(node)} is not a call, so it has no result to capture. "
            f"A result variable belongs to a call of a microflow, a nanoflow, "
            f"a Java action or a JavaScript action."
        )
    holder = action.get(spec["holder"]) if spec["holder"] else action
    callee = holder.get(spec["callee"]) if isinstance(holder, dict) else ""
    return action, spec, callee or ""


def variables_in(document, except_node=None):
    """Every name already taken in this flow: variables and parameters.

    🔴 **A variable's scope is the whole flow, not the branch it was created
    in.** Two steps on opposite branches of a split producing one name is
    `CE0111`, which `mx check` finds and nothing in this module would -
    `verify.check_microflow` asks about the graph and never about names.
    """
    taken = {}
    for node, _ in nodes(document):
        if except_node is not None and node["$ID"] == except_node["$ID"]:
            continue
        name = node.get("Name") if node.get("$Type") == \
            "Microflows$MicroflowParameter" else variable_of(node)
        if name:
            taken.setdefault(name, node)
    return taken


def set_result_variable(document, where, variable):
    """Capture - or stop capturing - what a call already in the flow returns.

    This is a **value edit**: two keys already on an action, no object built,
    no id minted. It is the op that makes `set_return_type` worth anything on
    its own. Turning a void sub-flow into one that answers `true` or `false`
    only helps if the caller can read the answer, and the caller already has
    its call node - so inserting a second one would call the thing twice,
    which is the wrong edit whenever the first call did something.

    `variable` empty is the reverse edit: the name is cleared and
    `UseReturnVariable` goes false. Measured as a real state rather than
    assumed - 130 microflow calls and 2,193 Java calls of one app are in it.

    ⚠️ **The flag and the name disagree in a real app, in both directions.**
    Of 2,331 microflow calls, 747 carry `UseReturnVariable` true with no name
    and 166 carry a name with the flag false. So neither key implies the
    other, and this writes **both** rather than trusting the one it was given.
    """
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    action, spec, callee = call_of(node)

    variable = "" if variable is None else str(variable)
    if variable:
        taken = variables_in(document, except_node=node)
        if variable in taken:
            raise ValueError(
                f"{variable!r} is already produced by {describe(taken[variable])} "
                f"in this flow. A variable's scope is the whole flow and not "
                f"the branch it sits in, so a second one of that name is "
                f"CE0111 - which mx check reports and the graph check here "
                f"does not."
            )

    before_name = action.get(spec["variable"], "")
    before_flag = action.get("UseReturnVariable")
    action[spec["variable"]] = variable
    action["UseReturnVariable"] = bool(variable)

    return document, [
        f"Result of the {spec['word']} call "
        f"{callee or '<unnamed>'}: {before_name or '<nothing>'} "
        f"(UseReturnVariable={before_flag!r}) -> "
        f"{variable or '<nothing>'} (UseReturnVariable={bool(variable)!r})"
    ]


def set_return(document, where, value):
    """What an end event answers with."""
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    if step_word(node) != "end":
        raise ValueError(
            f"{describe(node)} is not an end event, and a return value "
            f"belongs to one. To stop a microflow with an error instead, that "
            f"is an error event."
        )
    before = node.get("ReturnValue", "")
    node["ReturnValue"] = value
    return document, [f"Return of {describe(node)}: {before!r} -> {value!r}"]


# --------------------------------------------------------------------------
# Edits to the flow itself
#
# Not to a node: these two change what the document declares about itself, and
# both are a single key on the root. They are grouped apart from the value
# edits above because neither takes a selector - there is nothing to pick out -
# and because `set_return_type` is the one edit in this module whose effect is
# felt **outside** the unit it writes.
# --------------------------------------------------------------------------

def set_allowed_roles(document, roles, mode="replace"):
    """Which module roles may run this flow.

    `AllowedModuleRoles` is a flat list of **qualified role names** -
    `MyModule.MyRole` - with the list marker all role lists carry. There is no
    object per role and no id: a role is named by the same string an access
    rule names it by, which is why a module role being renamed is a sweep over
    microflows as well as over the domain model.

    🔑 **An empty list is not "everybody".** Measured over a real app: 909 of
    2,433 microflows allow no role at all, which is what a sub-microflow
    nobody calls from a page looks like, and 23 of 370 nanoflows do - which is
    much rarer, because a nanoflow is normally reached from a widget.

    🔴 **The failure this op exists for is quiet.** A page may declare a role
    that the nanoflow its widget calls does not, and nothing reports it: the
    page opens, the widget draws, and the handler simply does not run for that
    user. No `mx check` error, no runtime error, no line in a log.

    `mode` is `replace`, `add` or `remove`. Order is preserved and a repeat is
    dropped rather than refused, because a list naming one role twice is not a
    thing Studio Pro writes.
    """
    document = copy.deepcopy(document)
    flow_kind(document)
    if isinstance(roles, str):
        roles = [roles]
    roles = list(roles)
    if mode not in ("replace", "add", "remove"):
        raise ValueError(
            f"mode is 'replace', 'add' or 'remove', and this one is "
            f"{mode!r}."
        )
    for role in roles:
        if not isinstance(role, str) or role.count(".") != 1:
            raise ValueError(
                f"A module role is named {('MyModule.MyRole')!r} - module, "
                f"dot, role - and this one is {role!r}. A role of another "
                f"module is written out in full, which is how a page in one "
                f"module lets a role of another through."
            )

    current = [r for r in (document.get("AllowedModuleRoles") or [])
               if isinstance(r, str)]
    if mode == "replace":
        after = []
        for role in roles:
            if role not in after:
                after.append(role)
    elif mode == "add":
        after = list(current)
        for role in roles:
            if role not in after:
                after.append(role)
    else:
        after = [role for role in current if role not in roles]

    document["AllowedModuleRoles"] = lst(M_ROLES, after)
    added = [r for r in after if r not in current]
    gone = [r for r in current if r not in after]
    name = document.get("Name") or "?"
    return document, [
        f"Allowed roles of {name}: {current or ['<none>']} -> "
        f"{after or ['<none>']}"
        f"{f' (added {added})' if added else ''}"
        f"{f' (removed {gone})' if gone else ''}"
    ]


def set_return_type(document, type_doc):
    """What this flow is declared to return - the signature, not the value.

    `set_return` next door changes what one end event answers with;
    this changes what the callers are promised, and the two are not the same
    edit. A `void` sub-flow whose caller needs to branch on whether it
    succeeded needs **both**: every end event given a value, and then the
    signature changed - which is why this refuses rather than inventing the
    values.

    🔑 **The invariant is measured, and in the direction that matters it has
    no exception.** Over all 2,803 microflows and nanoflows of a real app:
    1,140 declare something other than `void` and **every one of them** has a
    value on **every** end event - no partial case at all. The other 1,663
    declare `void`, and 1,644 of those have no end carrying a value while 19
    are mixed, so a value left behind under a `void` signature is survivable
    and is not refused. A non-void signature over an empty end is a shape
    that app does not contain, and this refuses it, naming each empty end
    with its id so
    that `set_return` can be pointed at it in the same call - the ops of one
    call are applied in order, so the two land in one write.

    ⚠️ **The reach is outside this unit, and this cannot see it.** A caller of
    a flow whose signature changed is not edited here: a `call` that captured
    nothing still captures nothing, and one that captured a value of the old
    type now captures a value of the new one. `mx check` is the oracle for
    that - this op's answer names the change so the next step is obvious, and
    the tool reports the callers it can see.
    """
    document = copy.deepcopy(document)
    flow_kind(document)
    before = (document.get("MicroflowReturnType") or {}).get("$Type", "?")
    after = type_doc.get("$Type", "?")

    if after != "DataTypes$VoidType":
        empty = [node for node, _ in nodes(document)
                 if step_word(node) == "end"
                 and not (node.get("ReturnValue") or "").strip()]
        if empty:
            listing = "; ".join(f"end [{_id_text(n['$ID'])}]" for n in empty)
            raise ValueError(
                f"{len(empty)} end event(s) of this flow answer with nothing, "
                f"and a flow declared to return "
                f"{after.split('$')[-1].replace('Type', '')} answers with a "
                f"value on every one of them. Give each a value with "
                f"set_return in the same call - ops are applied in order, so "
                f"both land in one write. The ends with nothing in them: "
                f"{listing}"
            )
    document["MicroflowReturnType"] = type_doc
    name = document.get("Name") or "?"
    return document, [
        f"Return type of {name}: {before.split('$')[-1]} -> "
        f"{after.split('$')[-1]}"
        f"{f' ({type_doc['Entity']})' if type_doc.get('Entity') else ''}"
        f"{f' ({type_doc['Enumeration']})' if type_doc.get('Enumeration') else ''}"
    ]


# --------------------------------------------------------------------------
# Taking one assignment out of a change
#
# This is the only op here that **removes an object**, and `delete_step` right
# below is refused for exactly that. The difference is not a judgement call;
# it is four measurements over two real apps:
#
# 1. **Nothing points at an item's `$ID`.** Swept every leaf of every unit of
#    both apps for the id of any `ChangeActionItem`: zero hits outside the
#    item's own `$ID` key. A step is the opposite - three sequence flows name
#    it - which is why removing one leaves pointers with nothing to compare
#    against and removing an item leaves none at all.
# 2. **No sequence flow moves.** The graph is untouched, so
#    `verify.check_microflow` still proves it whole afterwards. That is the
#    axis `move_step`'s note calls the one that matters.
# 3. **The shape is uniform and small enough to hand back.** All 6,293 items
#    of one app and all 6,203 of the other carry the same six keys, so the
#    item removed fits whole into the answer. `delete_step`'s objection -
#    *after a delete there is nothing left to compare against* - does not
#    apply when the thing removed is returned verbatim.
# 4. **A change with no items is a shape the IDE itself writes**: 44 of one
#    app's `ChangeAction`s and 51 of the other's hold zero. So removing the
#    last member is not a state this server would be inventing, and it is
#    reported rather than refused.
#
# 🔑 **An item is named by its member, and a member is one of two keys.**
# Measured: not one item of either app fills both `Attribute` and
# `Association`, and not one fills neither - so "which assignment" has a
# single answer, and it does not need to be told which key to look in.
# Both are stored qualified, always (4,628 attributes and 1,665 associations
# in one app, with no bare name in either), while the mapper prints them bare,
# so a bare name is accepted and matched on its last segment.
#
# ⚠️ **Removing an item is not an item whose `Type` is `"Remove"`.** Those are
# different things that read the same in English: `Type` says what the
# assignment *does* to a list-valued association - `Set`, `Add` or `Remove`,
# measured 6,178 / 61 / 54 - and an item with `Type: "Remove"` is an
# instruction to take an object out of an association at runtime. This op
# takes the instruction itself out of the model, whatever its `Type` says.
# --------------------------------------------------------------------------

CHANGE_HOSTS = ("Microflows$ChangeAction", "Microflows$CreateChangeAction")


def _member_of(item):
    """The member one assignment writes to - an attribute or an association.

    Exactly one of the two keys is filled in every real item, so this does not
    have to decide between them.
    """
    return item.get("Attribute", "") or item.get("Association", "")


def remove_change_member(document, where, member):
    """Stop a change or a create from assigning one member.

    The op the card 135246 shape needs: a change that writes two members where
    only one of them is still wanted. The alternative - rebuild the item list -
    is what this server refuses everywhere else, because re-authoring an
    assignment to keep it is how one word of it silently changes.

    `member` is the attribute or association the assignment writes to, bare or
    qualified. It is resolved against the items of the one change `where`
    names, and **refused on none and on several**, listing what is there, for
    the reason `select` gives: one member really can appear twice in one change
    (12 of 3,062 changes in each of two apps, usually an `Add` repeated), and
    picking the first would make the target depend on list order.
    """
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    action = _action_of(node, "members")
    if action.get("$Type") not in CHANGE_HOSTS:
        raise ValueError(
            f"{describe(node)} is not a change or a create, so it assigns no "
            f"members. remove_change_member applies to the two actions that "
            f"carry an item list: a change object and a create object."
        )

    items = objects(action.get("Items", []))
    wanted = str(member)
    matched = [item for item in items
               if _member_of(item) == wanted
               or _member_of(item).rpartition(".")[2] == wanted]

    if len(matched) != 1:
        listing = ", ".join(
            f"{_member_of(item) or '<no member>'} "
            f"({item.get('Type')} {item.get('Value')!r})"
            for item in items) or "<nothing: it assigns no members>"
        if not matched:
            raise ValueError(
                f"{describe(node)} does not assign {member!r}. It assigns: "
                f"{listing}"
            )
        raise ValueError(
            f"{describe(node)} assigns {member!r} {len(matched)} times, and "
            f"this removes one. Name it in full to tell them apart if they "
            f"differ by module, or remove the whole change with another op if "
            f"all of them should go. It assigns: {listing}"
        )

    gone = matched[0]
    action["Items"] = [part for part in action["Items"]
                       if part is not gone]

    left = objects(action["Items"])
    note = (f"Removed {_member_of(gone)} "
            f"({gone.get('Type')} {gone.get('Value')!r}) from "
            f"{describe(node)}. ")
    if left:
        note += (f"It still assigns {len(left)}: "
                 f"{', '.join(_member_of(item) for item in left)}.")
    else:
        note += (
            f"It now assigns nothing. That is a shape a real app holds - 44 "
            f"and 51 empty changes across two of them - but read what is left "
            f"of this one: with Commit={action.get('Commit')!r} it is now a "
            f"commit and nothing else, and if that is not wanted the step "
            f"itself should go."
        )
    return document, [note]


# --------------------------------------------------------------------------
# Splicing steps in
#
# The structural half, and the one with the longest reach. Three facts decide
# how it is written, and all three are already measured above:
#
# 1. an activity can take over the `$ID` of another, which is why **nothing
#    here rebuilds the anchor** - the flow that arrives at it is redirected
#    instead, so every other pointer in the unit stays attached;
# 2. sequence flows are flat on the root even when they join nodes inside a
#    loop, so splicing into a loop body appends nodes to the body and flows to
#    the root;
# 3. two activities at one point draw on top of each other, so everything
#    downstream of the anchor **in its own container** is pushed along.
#
# The geometry rule is deliberately blunt - *every node to the right of the
# anchor moves right* - rather than a traversal of what is genuinely
# downstream. A layout is cosmetic (`Microflow` says so and it is true: a bad
# one reads badly and breaks nothing), and a blunt rule that is stated is
# easier to live with than a clever one that is approximately right.
# --------------------------------------------------------------------------

STEP_GAP = 220          # horizontal room one spliced step takes
BRANCH_DROP = 160       # vertical room one branch of a split takes


def _qualify(name, entity, step):
    """`Attribute` in a `set` map, as the qualified name the model stores."""
    if "." in name:
        return name
    if not entity:
        raise ValueError(
            f"A {step!r} step sets {name!r}, which the model stores as a "
            f"qualified name - MyModule.MyEntity.MyAttribute. This step does "
            f"not name an entity to qualify it with, so write it out in full."
        )
    return f"{entity}.{name}"


def _items(step, entity):
    """The assignments inside a create or a change."""
    items = []
    for name, value in (step.get("set") or {}).items():
        items.append(set_attr(_qualify(name, entity, step.get("step")), value))
    for name, value in (step.get("set_association") or {}).items():
        items.append(set_assoc(name, value))
    return items


def _need(step, *keys):
    missing = [key for key in keys if step.get(key) in (None, "")]
    if missing:
        raise ValueError(
            f"A {step.get('step')!r} step needs "
            f"{', '.join(repr(k) for k in missing)}. It was given: "
            f"{sorted(k for k in step if k != 'step')}"
        )
    return [step[key] for key in keys]


def _a_retrieve(step):
    """Both retrieves, told apart by which source the step names.

    One step word for two source documents, because `step_word` cannot tell
    them apart either: both are a `Microflows$RetrieveAction` and a selector
    saying `{"step": "retrieve"}` reaches both. Splitting the word here and
    not there would mean a body that writes a step the selector cannot name.
    """
    variable, = _need(step, "variable")
    over_association = step.get("association")
    if over_association and step.get("entity"):
        raise ValueError(
            "A 'retrieve' step names either 'entity' - from the database - or "
            "'association' with the 'from' variable to walk it from. This one "
            f"names both: entity {step['entity']!r} and association "
            f"{over_association!r}. They are different source documents, not "
            f"two halves of one."
        )
    if over_association:
        start, = _need(step, "from")
        for unused in ("xpath", "single"):
            if step.get(unused):
                raise ValueError(
                    f"A retrieve over an association has no {unused!r}: the "
                    f"association is the query. Constrain it afterwards, or "
                    f"retrieve from the database instead."
                )
        return retrieve_association(start, over_association, variable)
    entity, = _need(step, "entity")
    return retrieve_db(entity, variable, step.get("xpath", ""),
                       bool(step.get("single")))


def _a_find(step):
    list_variable, attribute, expression, variable = _need(
        step, "list", "attribute", "expression", "variable")
    return list_find(list_variable, attribute, expression, variable)


def _a_log(step):
    level, node, text = _need(step, "level", "node", "text")
    return log_message(level, node, text,
                       include_stack=bool(step.get("stack_trace")))


def _a_create(step):
    entity, variable = _need(step, "entity", "variable")
    return create_object(entity, variable, _items(step, entity),
                         commit="Yes" if step.get("commit") else "No")


def _a_change(step):
    variable, = _need(step, "variable")
    return change_object(variable, _items(step, step.get("entity")),
                         commit="Yes" if step.get("commit") else "No",
                         refresh=bool(step.get("refresh")))


def _a_commit(step):
    variable, = _need(step, "variable")
    return commit_action(variable, with_events=step.get("events", True),
                         refresh=bool(step.get("refresh")))


def _a_delete(step):
    variable, = _need(step, "variable")
    return delete_object(variable, refresh=bool(step.get("refresh")))


def _a_call(step):
    microflow, = _need(step, "microflow")
    return call_microflow(microflow, step.get("arguments") or {},
                          step.get("variable"))


def _a_call_java(step):
    java_action, = _need(step, "java_action")
    return call_java(java_action, step.get("arguments") or {},
                     step.get("variable"))


def _a_call_javascript(step):
    javascript_action, = _need(step, "javascript_action")
    return call_javascript(javascript_action, step.get("arguments") or {},
                           step.get("variable", "Variable"))


def _a_change_variable(step):
    variable, = _need(step, "variable")
    if "value" not in step:
        raise ValueError(
            "A 'change_variable' step needs 'value' - the expression the "
            "variable takes. It is read rather than required so that an empty "
            "string stays a legal value; leaving the key out is the mistake."
        )
    return change_variable(variable, step["value"])


def _a_count(step):
    list_variable, variable = _need(step, "list", "variable")
    return count_list(list_variable, variable)


def _a_variable(step):
    variable, kind, expression = _need(step, "variable", "type", "expression")
    if kind not in DATA_TYPE:
        raise ValueError(
            f"A variable of type {kind!r} is not built here. Built: "
            f"{', '.join(sorted(DATA_TYPE))}. An object or a list variable "
            f"comes out of a retrieve or a call, not out of an expression."
        )
    return create_variable(variable, DATA_TYPE[kind](), expression)


ACTIONS = {
    "retrieve": _a_retrieve,
    "create": _a_create,
    "change": _a_change,
    "commit": _a_commit,
    "delete": _a_delete,
    "call": _a_call,
    "call_java": _a_call_java,
    "call_javascript": _a_call_javascript,
    "count": _a_count,
    "variable": _a_variable,
    "change_variable": _a_change_variable,
    "find": _a_find,
    "log": _a_log,
}

# Steps that only make sense in one kind of flow, and the reason. Checked
# where a body is compiled rather than where the action is built, because the
# builder does not know what it is being spliced into.
#
# `call_javascript` is measured and not reasoned: all 394 JavaScript calls of
# a real app sit in nanoflows and none in a microflow. A JavaScript action
# runs in the browser, and a microflow runs on the server.
ONLY_IN = {"call_javascript": NANOFLOW_TYPE}

# Steps that are nodes in their own right rather than an action in an
# activity. `loop` is deliberately absent and is not an oversight: splicing
# one needs its body's geometry to be relative to the loop frame, which has
# not been measured, and the flows of a nested body are flat on the root while
# its nodes are not - the two halves disagreeing is the kind of mistake that
# loads fine and draws wrong.
CONTROL = ("split", "end", "error")


def _compile(builder, steps, x, y, into):
    """Build `steps` as nodes on `builder`; return `(entry, exits)`.

    An exit is `(node, case)` - the node a following step should be joined to,
    and the branch label to put on that join, which is `None` everywhere
    except on a split whose branch is empty. A body that ends in an end event
    or an error event has **no** exits, and that is how "this branch stops
    here" is said.
    """
    entry, exits, position = None, [], x

    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(
                f"Step {index + 1} is a {type(step).__name__}, and a step is "
                f"an object with a 'step' key."
            )
        word = step.get("step")
        if word in ONLY_IN and builder.kind != ONLY_IN[word]:
            raise ValueError(
                f"A {word!r} step belongs in a "
                f"{ONLY_IN[word].split('$')[-1].lower()}, and this is a "
                f"{builder.kind.split('$')[-1].lower()}. Measured over a real "
                f"app, every one of its 394 JavaScript calls is in a nanoflow "
                f"and none is in a microflow."
            )
        if word in ACTIONS:
            node = builder.activity(ACTIONS[word](step), position, y, into=into)
        elif word == "end":
            node = builder.end(step.get("value", ""), position, y, into=into)
        elif word == "error":
            node = builder.error(position, y, into=into)
        elif word == "split":
            node = _split_node(builder, step, position, y, into)
        else:
            raise ValueError(
                f"No step named {word!r}. Steps that are built: "
                f"{', '.join(sorted(ACTIONS) + list(CONTROL))}."
            )

        if entry is None:
            entry = node
        for origin, case in exits:
            builder.connect(origin, node, case)

        if word == "split":
            exits = _split_branches(builder, step, node, position, y, into)
        elif word in ("end", "error"):
            exits = []
        else:
            exits = [(node, None)]

        position += STEP_GAP

    if entry is None:
        raise ValueError("A body with no steps in it inserts nothing.")
    return entry, exits


def _split_node(builder, step, x, y, into):
    expression, = _need(step, "expression")
    return builder.split(step.get("caption", ""), expression, x, y, into=into)


def _branches(step):
    """`{case: body}` for a split, from `true`/`false` or from `cases`.

    `cases` is the enumeration form. Writing the two as one key would make a
    boolean split look like it could have three branches, which is the thing
    `verify._check_split` reports and the author would rather be stopped from
    writing.
    """
    if "cases" in step:
        found = dict(step["cases"] or {})
    else:
        found = {case: step[case] for case in ("true", "false") if case in step}
    if not found:
        raise ValueError(
            "A split step needs its branches: 'true' and 'false' for a "
            "yes/no condition, or 'cases' mapping each enumeration value to "
            "its steps. A branch that stops there is an empty list."
        )
    return found


def _split_branches(builder, step, node, x, y, into):
    """Compile every branch of a split; return the exits of all of them."""
    exits = []
    for offset, (case, body) in enumerate(sorted(_branches(step).items())):
        drop = y + (offset - 0.5) * 2 * BRANCH_DROP
        if not body:
            exits.append((node, case))
            continue
        entry, branch_exits = _compile(builder, body, x + STEP_GAP, int(drop),
                                       into)
        builder.connect(node, entry, case)
        exits.extend(branch_exits)
    return exits


def _outgoing(document, node, error_handlers=False):
    """The sequence flows leaving a node, annotation connectors excluded."""
    return [flow for flow in objects(document.get("Flows", []))
            if flow.get("$Type") == SEQUENCE_FLOW
            and flow.get("OriginPointer") == node["$ID"]
            and bool(flow.get("IsErrorHandler")) == error_handlers]


def _case_values(flow):
    return [case.get("Value") for case in objects(flow.get("CaseValues", []))]


def _shift_right(container, from_x, by):
    """Push every node in this container that sits right of `from_x`."""
    moved = 0
    for node in objects(container):
        position = node.get("RelativeMiddlePoint")
        if not isinstance(position, str) or ";" not in position:
            continue
        x, _, rest = position.partition(";")
        try:
            value = int(x)
        except ValueError:
            continue
        if value > from_x:
            node["RelativeMiddlePoint"] = point(value + by, rest)
            moved += 1
    return moved


def _node_by_id(document, node_id):
    """The node an `$ID` names, or `None` - for naming one in a refusal."""
    for node, _ in nodes(document):
        if node["$ID"] == node_id:
            return node
    return None


def _describe_id(document, node_id):
    """`describe` for an id, surviving one that names nothing.

    A pointer into no node is a real state - it is what `verify` reports as
    "names no node of this microflow" - and a refusal that crashes while
    explaining it is worse than the state it was explaining.
    """
    node = _node_by_id(document, node_id)
    return describe(node) if node is not None else \
        f"<no node {_id_text(node_id)}>"


def _position(node):
    """`(x, y)` of a node, falling back to the origin for an unreadable one."""
    x, _, y = str(node.get("RelativeMiddlePoint", "0;0")).partition(";")
    try:
        return int(x), int(y)
    except ValueError:
        return 0, 0


def _pick_branch(document, anchor, branch):
    """The one sequence flow leaving `anchor`, or the branch `branch` names.

    Shared by the two ops that attach something to a node, so that asking for
    a branch that is not there is one refusal with one wording rather than
    two that drift.
    """
    leaving = _outgoing(document, anchor)
    if not leaving:
        raise ValueError(
            f"{describe(anchor)} has no sequence flow leaving it, so there is "
            f"nothing to attach to. An end event, an error event and the "
            f"last step of a loop body all stop there by design - a step "
            f"after one of those is a different edit."
        )
    if len(leaving) > 1:
        labelled = {}
        for flow in leaving:
            for case in _case_values(flow) or [None]:
                labelled[case] = flow
        if branch is None or branch not in labelled:
            raise ValueError(
                f"{describe(anchor)} goes {len(leaving)} ways, so this needs "
                f"'branch' to say which. Branches: "
                f"{', '.join(repr(c) for c in sorted(map(str, labelled)))}"
            )
        return labelled[branch]
    flow = leaving[0]
    if branch is not None and branch not in (_case_values(flow) or [None]):
        raise ValueError(
            f"{describe(anchor)} has one way out, labelled "
            f"{_case_values(flow) or ['nothing']}, and 'branch' asked for "
            f"{branch!r}."
        )
    return flow


def insert_steps(document, after, body, branch=None):
    """Splice `body` onto the flow leaving the node `after` names.

    The anchor is not rebuilt and not moved: the flow that left it is pointed
    at the new body instead, and the body's exits are joined to where that
    flow used to arrive. So an edit to the middle of a microflow leaves every
    `$ID` in it - and therefore every other flow, and anything outside the
    unit referring to it - exactly where it was.

    `branch` names which way out of a split to splice into, and is required
    only when the anchor has more than one. Getting it wrong is a refusal that
    lists the branches there are.

    A body that ends in an end or an error event has nowhere to go, so the
    flow's old destination keeps whatever else arrives at it - and keeps
    nothing, if this was the only one. That is left to `verify.check_microflow`
    to report as unreachable rather than guessed at here: a branch that now
    returns early is a legitimate edit, and an orphaned tail is not, and only
    the whole graph can tell the two apart.
    """
    document = copy.deepcopy(document)
    anchor, container = select(document, after)

    flow = _pick_branch(document, anchor, branch)
    destination = flow["DestinationPointer"]
    anchor_x, anchor_y = _position(anchor)

    # The splice takes the host's kind, so every action it builds carries the
    # error handling that kind uses - `Rollback` in a microflow, `Abort` in a
    # nanoflow. See `ERROR_HANDLING`: the two never mix in a real app, and a
    # builder that is told nothing writes the microflow one.
    builder = Microflow("<splice>", kind=flow_kind(document))
    entry, exits = _compile(builder, body, anchor_x + STEP_GAP, anchor_y,
                            into=None)

    # 🔴 **A body that comes out of more than one place needs a merge.** Only
    # an `ExclusiveMerge` accepts more than one sequence flow arriving - see
    # the note above `merge_branches` for the counts - so joining every exit
    # straight onto the anchor's old destination writes `CE0709`, which
    # `mx check` reports after the unit is on disk. That is not hypothetical:
    # it is what this function did, and the working pattern people learned in
    # response was to shape every body so it had exactly one open exit.
    joined = None
    if len(exits) > 1:
        tail = max(_position(node)[0] for node in builder.objects) + STEP_GAP
        joined = builder.merge(tail, anchor_y)
        for origin, case in exits:
            builder.connect(origin, joined, case)
        exits = [(joined, None)]

    width = max(STEP_GAP, len(builder.objects) * STEP_GAP)
    moved = _shift_right(container, anchor_x, width)

    container.extend(builder.objects)
    flow["DestinationPointer"] = entry["$ID"]
    for origin, case in exits:
        builder.connect(origin, {"$ID": destination}, case)
    document.setdefault("Flows", lst(M_FLOWS)).extend(builder.flows)

    spliced = [node for node in builder.objects if node is not joined]
    changes = [f"Inserted after {describe(anchor)}"
               f"{f' on branch {branch!r}' if branch else ''}: "
               f"{len(spliced)} step(s) - "
               f"{', '.join(describe(n) for n in spliced)}"]
    if joined is not None:
        changes.append(
            f"The body comes out of more than one place, so its ends were "
            f"brought together at a merge before carrying on to "
            f"{_describe_id(document, destination)}. Pointing them all "
            f"straight at it would be CE0709 - only a merge takes more than "
            f"one flow arriving.")
    if not exits:
        changes.append(
            "The last step of the body stops the flow, so what followed "
            "the anchor is now reached only by whatever else arrives at it.")
    if moved:
        changes.append(f"{moved} node(s) to the right of the anchor moved "
                       f"{width}px right to make room.")
    return document, changes


# --------------------------------------------------------------------------
# Bringing branches back together
#
# The node that had to exist before any of this could be written correctly,
# and the one thing in a microflow that cannot be stood in for.
#
# 🔴 **Only an `ExclusiveMerge` accepts more than one sequence flow arriving.**
# Measured over two real working copies, every node of every flow: 1,354 and
# 1,330 merges take two or more, and the only other node in either app that
# does is a single `ContinueEvent`. No activity, no split, no end event, not
# once. Two paths that come back together need a merge to come back together
# *at*; pointing both flows straight at the next step is `CE0709`, which
# `mx check` reports **after** the unit is written.
#
# What a merge is, read off 1,444 and 1,404 of them: **four keys** - `$ID`,
# `$Type`, `RelativeMiddlePoint`, `Size` - and nothing else. No caption, no
# documentation, no error handling. That is also why one cannot be named by
# anything it carries, and why the selector grew an `after` key.
#
# | measured | |
# |---|---|
# | flows leaving a merge | exactly one, 1,436 of 1,444 (the other 8 are inside a loop, where running out of flow is how a pass ends) |
# | index on that flow | `(1, 3)` in 1,220 of 1,436 - which is what `connect` already writes |
# | `Size` | `40;40` is the plurality in both apps; it is cosmetic |
# | drawn right of what arrives at it | 2,645 of 3,025 |
#
# ⚠️ The theory this repository held before measuring was that two flows
# arriving collide on one `DestinationConnectionIndex`. It does not hold: 7
# and 8 real merges take two flows at the *same* index in apps that pass
# `mx check`. The index is not what a destination refuses. The node type is.
# --------------------------------------------------------------------------

def _single_exit(document, node):
    """The one sequence flow leaving a node, refusing zero or several."""
    leaving = _outgoing(document, node)
    if len(leaving) != 1:
        raise ValueError(
            f"{describe(node)} has {len(leaving)} sequence flow(s) leaving "
            f"it, and joining branches redirects the one way out of each. A "
            f"split goes several ways and an end event goes nowhere; neither "
            f"is a branch end."
        )
    return leaving[0]


def merge_branches(document, ends):
    """Put a merge where several flows arrive at a node that is not one.

    The repair for `CE0709`, and the precondition for building anything after
    a point where paths come together. `ends` names two or more nodes whose
    single outgoing flow goes to **the same** destination; a merge is created,
    all of them are pointed at it, and it carries on to that destination.

    The destinations have to agree, and that is the whole of the argument's
    validation: flows that go to different places are not branches coming
    together, and there is no single answer for where the merge would go.

    Nothing else is touched. The destination keeps its identity and every
    other flow arriving at it, and the steps being joined are not rebuilt -
    only the pointer on each of their outgoing flows moves.

    To put a step **after** the new merge, add an `insert_steps` op to the
    same call and anchor it with `{"step": "merge", "after": {...}}`. That is
    why the selector takes `after`: a merge carries nothing to be named by.
    """
    document = copy.deepcopy(document)
    if not isinstance(ends, list) or len(ends) < 2:
        raise ValueError(
            f"'ends' is a list of two or more selectors, one per branch being "
            f"joined, and this one is "
            f"{type(ends).__name__ if not isinstance(ends, list) else f'a list of {len(ends)}'}"
            f". Joining one branch to itself is not an edit."
        )

    nodes_and_flows, seen = [], set()
    for selector in ends:
        node, container = select(document, selector)
        if node["$ID"] in seen:
            raise ValueError(
                f"{describe(node)} is named twice in 'ends'. Each selector "
                f"has to reach a different branch."
            )
        seen.add(node["$ID"])
        nodes_and_flows.append((node, container, _single_exit(document, node)))

    destinations = {flow["DestinationPointer"]
                    for _, _, flow in nodes_and_flows}
    if len(destinations) > 1:
        where = "; ".join(
            f"{describe(node)} -> "
            f"{_describe_id(document, flow['DestinationPointer'])}"
            for node, _, flow in nodes_and_flows)
        raise ValueError(
            f"These branches go to {len(destinations)} different places, so "
            f"there is no single step for a merge to carry on to. Joining "
            f"branches means they already arrive at one node and need a merge "
            f"to arrive at. {where}"
        )

    destination = destinations.pop()
    target = _node_by_id(document, destination)
    if target is not None and target.get("$Type") == "Microflows$ExclusiveMerge":
        raise ValueError(
            f"These branches already come together at a merge, which is the "
            f"state this op produces. To put a step after it, use insert_steps "
            f"anchored on that merge - {{\"step\": \"merge\", \"after\": "
            f"{{...}}}} names it."
        )

    containers = {id(container) for _, container, _ in nodes_and_flows}
    if len(containers) > 1:
        raise ValueError(
            "These branches are not all in one container - at least one is "
            "inside a loop body and another is not. The nodes of a loop body "
            "are nested while the flows joining them stay flat on the root, "
            "and where a merge between the two belongs has not been measured."
        )

    container = nodes_and_flows[0][1]
    x = max(_position(node)[0] for node, _, _ in nodes_and_flows) + STEP_GAP
    y = _position(_node_by_id(document, destination)
                  or nodes_and_flows[0][0])[1]

    builder = Microflow("<merge>", kind=flow_kind(document))
    merge = builder.merge(x, y)
    for _, _, flow in nodes_and_flows:
        flow["DestinationPointer"] = merge["$ID"]
    builder.connect(merge, {"$ID": destination})

    moved = _shift_right(container, x - 1, STEP_GAP)
    container.append(merge)
    document.setdefault("Flows", lst(M_FLOWS)).extend(builder.flows)

    changes = [
        f"Joined {len(nodes_and_flows)} branches at a new merge: "
        f"{', '.join(describe(node) for node, _, _ in nodes_and_flows)} now "
        f"arrive at it, and it carries on to "
        f"{_describe_id(document, destination)}.",
        "Only the pointer on each branch's outgoing flow moved; nothing was "
        "rebuilt and the destination keeps every other flow arriving at it.",
    ]
    if moved:
        changes.append(f"{moved} node(s) moved {STEP_GAP}px right to make "
                       f"room for the merge.")
    return document, changes


# --------------------------------------------------------------------------
# Moving one that is already there
#
# **A move builds nothing and destroys nothing.** Three sequence flows change
# where they point and every object in the unit keeps its `$ID` - the node, its
# action, the three flows. That is not tidiness; it is what makes this op
# usable at all, and it is the argument for building it rather than building
# `delete_step` and reaching the same place with `insert_steps`:
#
# Rebuilding a step means **re-authoring its action**, and this server can
# author 13 kinds. Measured over one real app, its flows hold **29 distinct
# action types** - so delete-then-insert cannot restore 16 of them at all, and
# for the 13 it can it asks the caller to retype an action they only wanted to
# move. A `ChangeAction` with two association items is a short paragraph of
# argument; getting one word of it wrong is a different edit that reports
# success.
#
# It is also the safer half of the pair on the one axis that matters. After a
# move the node is still in the flow, so `verify.check_microflow` proves the
# graph is whole; after a delete it is gone, and anything else that pointed at
# it - an annotation connector, an error handler - dangles with nothing to
# compare against. `delete_step` therefore stays unbuilt, which is where
# `BACKLOG.md` already had it.
# --------------------------------------------------------------------------

def move_step(document, what, after, branch=None):
    """Take one node out of the chain and put it back after another.

    The node must sit on a plain stretch of flow - exactly one sequence flow
    arriving and exactly one leaving - because that is the condition under
    which healing the gap it leaves has one answer. A split, a merge, a start,
    an end and an activity carrying an error handler all fail it, and the
    refusal says which of the two counts was wrong.

    `after` names the new anchor and `branch` picks which way out of it, in
    the same words `insert_steps` uses, so the two ops read the same.

    ⚠️ **Order is not checked, and cannot honestly be.** Moving a step above
    the one that produces a variable it reads is a model that no longer
    compiles, and finding that out means parsing expressions, which this
    module does not do. `mx check` is the oracle, and the answer below names
    the variables involved so there is something to check against.
    """
    document = copy.deepcopy(document)
    node, container = select(document, what)
    anchor, anchor_container = select(document, after)

    if node["$ID"] == anchor["$ID"]:
        raise ValueError(
            f"{describe(node)} is both the step being moved and the step it "
            f"would be moved after."
        )
    if container is not anchor_container:
        raise ValueError(
            f"{describe(node)} and {describe(anchor)} are not in the same "
            f"container - one of them is inside a loop body and the other is "
            f"not. Moving a step across a loop frame is a geometry nobody has "
            f"measured, and the nodes of a loop body are nested while the "
            f"flows joining them stay flat on the root, so the two halves can "
            f"disagree without anything saying so."
        )

    arriving = [flow for flow in objects(document.get("Flows", []))
                if flow.get("$Type") == SEQUENCE_FLOW
                and flow.get("DestinationPointer") == node["$ID"]]
    leaving = _outgoing(document, node) + \
        _outgoing(document, node, error_handlers=True)
    if len(arriving) != 1 or len(leaving) != 1:
        raise ValueError(
            f"{describe(node)} has {len(arriving)} flow(s) arriving and "
            f"{len(leaving)} leaving, and a step can only be moved off a "
            f"plain stretch of flow - one in, one out. That is the condition "
            f"under which closing the gap behind it has a single answer. A "
            f"split, a merge, a start, an end and an activity carrying an "
            f"error handler are all outside it."
        )
    in_flow, out_flow = arriving[0], leaving[0]

    anchor_flow = _pick_branch(document, anchor, branch)
    if anchor_flow["DestinationPointer"] == node["$ID"]:
        raise ValueError(
            f"{describe(node)} already follows {describe(anchor)}"
            f"{f' on branch {branch!r}' if branch else ''}, so this would "
            f"move nothing."
        )

    # Every index is read before any of them is written: each of the three
    # flows is about to take a value from one of the others, and doing it in
    # place without reading first makes the result depend on the order.
    receives_at = in_flow.get("DestinationConnectionIndex")
    old_destination = out_flow["DestinationPointer"]
    old_destination_at = out_flow.get("DestinationConnectionIndex")
    new_destination = anchor_flow["DestinationPointer"]
    new_destination_at = anchor_flow.get("DestinationConnectionIndex")

    # Close the gap: what arrived at the node now carries on to what followed
    # it, arriving the way the node's own outgoing flow used to arrive - so
    # the node that follows keeps the index it already accepted.
    in_flow["DestinationPointer"] = old_destination
    in_flow["DestinationConnectionIndex"] = old_destination_at
    # Hang the node off the anchor, keeping the index it already received at.
    anchor_flow["DestinationPointer"] = node["$ID"]
    anchor_flow["DestinationConnectionIndex"] = receives_at
    # And the node's own outgoing flow now goes where the anchor's went.
    out_flow["DestinationPointer"] = new_destination
    out_flow["DestinationConnectionIndex"] = new_destination_at

    anchor_x, anchor_y = _position(anchor)
    moved = _shift_right(container, anchor_x, STEP_GAP)
    node["RelativeMiddlePoint"] = point(anchor_x + STEP_GAP, anchor_y)

    reads = sorted({name for name in (variable_of(node),) if name})
    changes = [
        f"Moved {describe(node)} to sit after {describe(anchor)}"
        f"{f' on branch {branch!r}' if branch else ''}. "
        f"Nothing was created or deleted: three sequence flows changed where "
        f"they point and every $ID in the unit is unchanged.",
        f"What followed it is now reached directly from what preceded it.",
    ]
    if reads:
        changes.append(
            f"It produces {', '.join(repr(r) for r in reads)}. Whether every "
            f"step that reads that still runs after it - and whether this one "
            f"still runs after whatever it reads - is what mx check answers; "
            f"no check here parses an expression."
        )
    if moved:
        changes.append(f"{moved} node(s) to the right of the anchor moved "
                       f"{STEP_GAP}px right to make room.")
    return document, changes
