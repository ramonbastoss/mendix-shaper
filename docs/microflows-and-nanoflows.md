# A nanoflow is the same document, except where it is not

A microflow and a nanoflow are one document type with two `$Type`s. Editing
one is editing the other - same keys on the root, same actions inside, same
selectors - and the whole of the difference is two things, one of which is
invisible and would never surface as an error.

Measured on Studio Pro 10.24.13, against two working copies of one app:
2,433 microflows and 370 nanoflows in the first, 2,487 and 375 in the second.

## The root: twelve keys against twenty-one

Every key a nanoflow has, a microflow has. The nine a microflow has to itself
are the ones that only mean something on the server:

| key | nanoflow |
|---|---|
| `AllowedModuleRoles`, `Documentation`, `Excluded`, `ExportLevel`, `Flows`, `MarkAsUsed`, `MicroflowReturnType`, `Name`, `ObjectCollection`, `ReturnVariableName` | yes - all twelve keys, counting `$ID` and `$Type` |
| `AllowConcurrentExecution`, `ApplyEntityAccess`, `ConcurrencyErrorMicroflow`, `ConcurrenyErrorMessage`, `MicroflowActionInfo`, `StableId`, `Url`, `UrlSearchParameters`, `WorkflowActionInfo` | **absent** |

🔑 **The return type is `MicroflowReturnType` in a nanoflow too.** Not
`NanoflowReturnType`. A sweep that looks for the second spelling finds nothing
and reads as a nanoflow that declares no return type, which is a different
claim from the truth.

## 🔴🔴 The invisible half: `ErrorHandlingType`

Every action carries one, and **the value is decided by the kind of flow, not
by the action**:

| | `Rollback` | `Abort` | `CustomWithoutRollBack` | `Custom` |
|---|---|---|---|---|
| microflow actions | 17,098 | **0** | 885 | 40 |
| nanoflow actions | **0** | 1,567 | 73 | **0** |

There is no overlap in either direction, across all 22 action types that
appear in both. A nanoflow runs in the browser and has no transaction, so
`Rollback` has nothing to mean there and `Custom` - the rolling-back twin of
`CustomWithoutRollBack` - never appears either.

**Why this is the finding and not a footnote.** Nothing reports it. A step
built for a microflow and spliced into a nanoflow decodes, round-trips, loads
in Studio Pro and passes `mx check`; it simply carries a value that app has
never written. It is the exact failure shape this server exists to prevent -
a write that is wrong and reports success - and it is reached by doing the
obvious thing, which is reusing the builders.

`engine/microflows.Microflow._stamp` is where it is corrected, on the one path
every node takes, rather than in each builder: a builder that forgot it would
fail this way and nothing would say so.

## A JavaScript call is a nanoflow step, in practice

All 394 `Microflows$JavaScriptActionCallAction` of one app are in nanoflows
and none is in a microflow. A JavaScript action runs in the browser; a
microflow runs on the server. `insert_steps` refuses to build one into a
microflow for that reason, and says so.

Its shape is **not** the Java action's with one word changed. Three keys
differ, and the one that looks different - `JavaScriptAction` against
`JavaAction` - is the one that is obvious:

| Java action | JavaScript action |
|---|---|
| `ResultVariableName` | **`OutputVariableName`** |
| mapping holds `Value` | mapping holds **`ParameterValue`** |
| `Microflows$JavaActionParameterMapping` | `Microflows$JavaScriptActionParameterMapping` |

The innermost object is the same `Microflows$BasicCodeActionParameterValue`
with an `Argument` in both. Writing the Java spelling produces a unit that
decodes, round-trips and loads, with a call whose arguments the IDE does not
show.

🔑 **`UseReturnVariable` is true even when nobody reads the result.** 385 of
the 394 carry it true, and the editor's own placeholder name `Variable`
accounts for 228. So the measured default is the IDE's, not the `False` a
reading of the Java builder would suggest.

## Three actions whose keys are not the ones a reader shows

These came out of building an authorization microflow - walk the request's
headers, find the one called `Authorization`, compare it, log the refusal.
Three actions, and in each one at least one key is not what a tool that
*renders* the model calls it. The rendered name is the plausible one, which is
why each of these cost a capture rather than a guess.

**Retrieve over an association.** A different source document from the
database retrieve, not a flag on the same one - no range, no sorting, no
constraint, because the association is the query:

```
Microflows$RetrieveAction
  ResultVariableName  "HttpHeaderList"
  RetrieveSource      Microflows$AssociationRetrieveSource
      AssociationId     "System.HttpHeaders"     <- not `Association`
      StartVariableName "HttpRequest"
```

**Find the first match in a list.** Four names, three of them not the obvious
one:

```
Microflows$ListOperationsAction            <- plural: ListOperations
  ResultVariableName  "HttpHeader_Auth"
  NewOperation        Microflows$Find      <- not `operation`
      ListName    "HttpHeaderList"         <- not `...VariableName`
      Attribute   "System.HttpHeader.Key"
      Expression  "'Authorization'"
      Association ""
```

`Association` is present and empty: the same `Find` finds by association
instead of by attribute, and the two are one shape with one of them blank.

🔴 **A list operation names its operation, not its type - the aggregate trap
again and bigger.** Every one of these is a `ListOperationsAction` whatever it
does. Measured over one app: **263** of them, of which `Head` is 110, `Find`
51, `Sort` 38, `Subtract` 32, `Filter` 16, `Intersect` 7, `Contains` 6 and
`Union` 3. A selector mapping the type to one word would have named **212 of
the 263 wrongly** - four in five - and the call that reached the wrong node
would have reported success. `AggregateAction` taught this at 43 nodes in 292;
this is the same lesson at four times the rate.

**Log a message.**

```
Microflows$LogMessageAction
  Level                   "Warning"
  Node                    "'MyAudit'"     <- an EXPRESSION, quotes and all
  IncludeLatestStackTrace false
  MessageTemplate         Microflows$StringTemplate
      Text        "Something was refused."
      Parameters  [2]                     <- empty marker-2 list
```

🔑 **`Node` is a string expression, not a name.** It is stored with its
quotes, because the field takes any expression. The bare word is a microflow
that tries to read a variable that is not there, and the quoting is exactly
what a round trip through a reader that strips it for display loses.

Levels, measured over the 187 log messages of one app, which uses all six:
`Error` 89, `Info` 54, `Debug` 30, `Warning` 11, `Critical` 2, `Trace` 1.

## 🔴🔴 Only a merge takes more than one flow arriving

Measured over two working copies of one app, every node of every flow -
27,794 and 27,331 sequence flows:

| node type | takes 2+ flows arriving |
|---|---|
| `Microflows$ExclusiveMerge` | 1,354 and 1,330 |
| `Microflows$ContinueEvent` | **1**, in one of the two apps |
| everything else - activity, split, end event, error event | **0**, in both |

Two paths that come back together need a merge to come back together *at*.
Pointing both flows straight at the next step produces **`CE0709` "Flow is not
accepted by origin or destination"** - and the unit decodes, round-trips and
loads first, so this is found by `mx check` after the write.

⚠️ **The theory that was believed before this was measured does not hold.**
It was that the two flows collide on one `DestinationConnectionIndex`, because
Studio Pro was seen writing distinct indexes per branch. The counts refute it:
**7 and 8** real merges take two flows at the *same* destination index, in apps
that pass `mx check`. The index is not what a destination refuses. The node
type is. Indexes are drawing - which way the line leaves and arrives.

A merge carries **four keys and nothing else** - `$ID`, `$Type`,
`RelativeMiddlePoint`, `Size` - across all 1,444 and 1,404 of them. No caption,
no documentation, no `ErrorHandlingType`. That is also why a merge cannot be
named by anything it carries, and why the node selector grew an `after` key:
every other key describes the node, and there is nothing there to describe.

| the rest of the shape | measured |
|---|---|
| flows leaving a merge | exactly one, 1,436 of 1,444 - the other 8 are inside a loop, where running out of flow is how a pass ends |
| the index on that flow | `(origin 1, destination 3)` in 1,220 of 1,436, which is what the builder already writes |
| `Size` | `40;40` is the plurality in both apps, and it is cosmetic |
| drawn right of what arrives at it | 2,645 of 3,025 |

`verify.check_microflow` reports the violation before anything is written, and
`insert_steps` no longer produces it: a body whose branches both carry on gets
a merge built for it rather than two flows aimed at one node.

## A call captures its result under three different keys

Four kinds of call, and the spelling splits **server against client** rather
than Java against JavaScript, which is not what the names suggest:

| call | n | the variable | the callee's return type |
|---|---|---|---|
| `MicroflowCallAction` | 2,331 | `ResultVariableName` | `MicroflowReturnType` |
| `JavaActionCallAction` | 2,603 | `ResultVariableName` | `JavaReturnType` |
| `NanoflowCallAction` | 73 | **`OutputVariableName`** | `MicroflowReturnType` |
| `JavaScriptActionCallAction` | 396 | **`OutputVariableName`** | `JavaReturnType` |

🔑 **Neither document spells its own name into its return-type key.** A
nanoflow says `MicroflowReturnType` and a JavaScript action says
`JavaReturnType`. A sweep looking for the obvious spelling finds nothing,
which reads as "declares no return type" rather than as "looked in the wrong
place".

⚠️ **The name and the flag disagree in a real app, in both directions.** Of
2,331 microflow calls, 747 carry `UseReturnVariable` true with no name and 166
carry a name with the flag false. So neither key implies the other and both
have to be written.

### Capturing from a callee that returns nothing

| call | callee declares void, and it captures anyway |
|---|---|
| `MicroflowCallAction` | 37 and 31 |
| `JavaActionCallAction` | 31 and 23 |
| `NanoflowCallAction` | **0 and 0**, of 51 and 50 |
| `JavaScriptActionCallAction` | **249 of 251**, and 239 of 241 |

`mx check` reports none of them. The first three are rare and wrong - a
variable that is never assigned - so `set_result_variable` refuses them and
says to give the callee a return type first. **The JavaScript one is the
normal state of a real app** and is not refused: the IDE writes
`UseReturnVariable` true with its own placeholder name whatever the action
returns.

## The return type and the end events

Over all 2,803 flows of one app:

| declared | end events | count |
|---|---|---|
| anything but `void` | **every one carries a value** | 1,140 |
| `void` | no end carries a value | 1,644 |
| `void` | some do, some do not | 19 |

In the direction that matters there is no exception: a non-void signature over
an end event that answers with nothing does not occur. So `set_return_type`
refuses that and names the empty ends; the reverse - a value left behind under
`void` - is survivable and is not refused, because 19 flows of a working app
are in exactly that state.

⚠️ **Changing a signature reaches outside the unit.** A caller is not edited
by it: one that captured nothing still captures nothing, and one that captured
a value of the old type now captures one of the new. `mx check` is the oracle
for that. `Model.callers_of` finds the documents to go and look at - measured
by taking every qualified flow name and finding every string equal to one:
6,494 sit under a `Microflow` key and 793 under a `Nanoflow` key, and the only
other matches in the whole app are the project's own
`AuthenticationMicroflow`, `AfterStartupMicroflow` and
`BeforeShutdownMicroflow`, one each.

## Allowed roles are a list of strings, and an empty one is not "everybody"

`AllowedModuleRoles` carries the list marker role lists use and then plain
**qualified role names** - `MyModule.MyRole`. No object per role, no id. The
same string an access rule names a role by, which is why renaming a module
role is a sweep over flows as well as over the domain model.

Measured in one app: 909 of 2,433 microflows allow no role at all, which is
what a sub-microflow nobody calls from a page looks like, and 23 of 370
nanoflows do, which is rarer because a nanoflow is normally reached from a
widget.

🔴 **The failure this is worth knowing for is silent.** A page may declare a
role that the nanoflow behind one of its widgets does not. The page opens, the
widget draws, and the handler never runs for that user. No `mx check` error,
no runtime error, nothing in a log. The only way to find it is to compare the
two lists.

### 🔴🔴 In a nanoflow the check reaches NESTED calls too

The role list of a **sub-nanoflow** is enforced when another nanoflow calls it,
not only when a widget triggers it. So the comparison above is not "page against
the nanoflow its button names" - it is the whole chain:

```
page  roles [Administrator, RoleA, RoleB]
  └─ button -> ACT_Save          roles [Administrator, RoleA, RoleB]   ok
       └─ call-nano SUB_Attach   roles [Administrator, RoleB]          <-- RoleA stops here
```

`RoleA` opens the page, presses the button, and `ACT_Save` runs - but the call
to `SUB_Attach` does not. Execution carries on at the next step as if the
sub-nanoflow had completed, so whatever it was supposed to produce is simply
absent, and every step after it runs against that absence.

**Why this earns its own heading.** A sub-flow nobody triggers directly reads
as internal, and an internal flow's role list reads as housekeeping - so the
natural edit is to leave it alone. That is exactly where the gap hides: the
only two lists anyone thinks to compare are the page's and the entry
nanoflow's, and both can agree while the one underneath them does not.

🔑 **The invariant to hold: a sub-nanoflow must allow every role its callers
allow.** It is cheap to check, it is the only thing that catches this, and
`set_allowed_roles` with `"mode": "add"` is the whole fix.

⚠️ **Source, so it is not read as measured here.** This was reported by a
Mendix practitioner, not established by a controlled run in this repository.
What was observed alongside it is one app where a sub-nanoflow carried two of
the four roles its calling nanoflow carried, in a screen with a standing defect
report whose symptom - the attached document never arriving, the save going
through regardless - is what that gap would produce. Consistent, not proof. The
controlled version is still worth doing: two roles, one sub-nanoflow, one run
each.

⚠️ And a role name that resolves to nothing is equally quiet: one app carries
two citations of a module role that no `Security$ModuleSecurity` declares, and
it passes `mx check`.

**Where the roles themselves live.** Not in the flow: a
`Security$ModuleSecurity` unit per module, carrying `Security$ModuleRole`
objects with a `Name` and a `Description` and nothing else. The flow names
them; it does not hold them.

⚠️ Measured on a second working copy of the same product, every one of its
2,862 microflows and nanoflows has an **empty** `AllowedModuleRoles`. So
"this app does not use them" is a state a real app is in, and reading a single
app would have answered the question wrong in either direction.

## Taking one assignment out of a change

A change and a create carry their assignments in `Items`, as
`Microflows$ChangeActionItem` objects. Across two working copies of one app -
**6,293 and 6,203 items** in 3,062 and 2,995 change/create actions - the shape
does not vary at all:

| | measured |
|---|---|
| key set | `$ID`, `$Type`, `Association`, `Attribute`, `Type`, `Value` - **every item, both apps** |
| items filling BOTH `Attribute` and `Association` | **0** |
| items filling **neither** | **0** |
| spelling of the member | **always qualified**: 4,628 attributes and 1,665 associations in one app, no bare name either time |
| `Type` | `Set` 6,178, `Add` 61, `Remove` 54 |
| where an item lives | only under `Items` of a change or a create - nowhere else in either app |

So *which assignment* has a single answer from the member alone, and the member
does not have to be told which of the two keys it is in. An attribute is
qualified in three parts (`MyModule.MyEntity.Code`) and an association in two
(`MyModule.MyEntity_Other`), which is the rest of the model's convention, not
this action's.

### 🔑 Why this one op removes an object where `delete_step` does not

`delete_step` stays unbuilt because after a delete there is nothing left to
compare against. Removing an item is the case where that objection does not
land, and the difference is measured rather than argued:

| | a step | an item |
|---|---|---|
| things pointing at its `$ID` | three sequence flows | **zero**, swept over every leaf of every unit of both apps |
| graph after the removal | has a gap that has to be healed | **unchanged** - `check_microflow` still proves it whole |
| what it takes to rebuild it | re-authoring the action, 29 types against the 13 this server writes | six scalar keys |
| what is left to compare against | nothing | **the item itself**, handed back whole in the answer |

The last row is the one that matters. An answer that carries
`Removed MyModule.MyEntity.Code (Set "'X'")` is a reviewable record of the
edit and an instruction for undoing it; a deleted step cannot be reported that
way, which is why one is built and the other is not.

### A change that assigns nothing is a shape the IDE writes

**44 of one app's `ChangeAction`s and 51 of the other's carry zero items**, so
removing the last member is reported rather than refused. What the report has
to say is what is left of the step: of those, **41 and 48 have `Commit="No"`**
and do nothing at all, while **3 and 3 have `Commit="Yes"`** - and a change
that assigns nothing and commits *is a commit*, drawn as a change. If that is
not what was wanted, the step itself should go, which is an edit this server
does not make.

### ⚠️ Removing an item is not an item whose `Type` is `"Remove"`

They read the same in English and are unrelated. `Type` says what the
assignment does to a list-valued association **at runtime** - `Set` replaces,
`Add` appends, `Remove` takes an object out - and all three are ordinary
model content. `remove_change_member` takes the assignment **out of the model**,
whatever its `Type` says, including a `Type: "Remove"` one.

### What it cannot check

Whether the member still ought to be written. The edit this was built for
removes an assignment because the user running the flow has no write access to
that member - and entity access is applied at runtime, by the user's roles,
while a microflow with `applyEntityAccess=false` writes members its caller
could never write. `mx check` reports nothing either way. The oracle is the
screen.

One member really can appear twice in one change: **12 of 3,062 changes** in
each app, usually a repeated `Add`. Naming the member therefore refuses on
several the same way the node selector does, and lists the values that tell
them apart.
