# Backlog

What is not built yet, and what is deliberately not built.

## The editing surface: settled on 2026-12-02

The write primitive works. What sits on top of it was the thing holding this
repo up, and it is decided. The reasoning is kept at length because the shape
of the tools is the shape of the risk, and a tool name does not carry a reason.

This is a question about `tools/`, not about `engine/`. The two are separate
folders so that the engine could be built and proven against what Studio Pro
produces while the surface question stayed open - which is exactly what
happened. Every operation in `engine/` and every note in `docs/` landed while
this entry sat here unanswered, and none of them had to wait on it.

- [x] **Decide between a generic writer and narrow tools.** ~~One
      `tool_set_value(unit, path, value)` would cover everything on day one and
      be impossible to review: the argument that distinguishes a safe edit from
      a model-breaking one is a dotted string nobody can read at the permission
      prompt. Narrow tools (`tool_rename_...`, `tool_set_...`) each carry their
      own validation and each say what they do in their own name, at the cost
      of one tool per kind of edit. The second reads better and is more work.
      Nothing should be registered before this is settled.~~ Settled as narrow,
      but scoped by **document type** and not by kind of edit - a third shape
      the question did not offer. One tool per document type, carrying a typed
      list of **ops**. The three layers and the reasoning are below.
- [x] **Start with value edits, not structure.** ~~Changing a string, a flag or
      a number already present in a document is verifiable and reversible.
      Creating structure means minting GUIDs and wiring references, and a
      reference pointing at nothing takes down the loader with an error that
      names the missing id and not the unit holding it. The first registered
      tool should come from the first group.~~ Kept as a rule, and it now
      selects the first **op** rather than the first tool. Note where the build
      order below bends its letter and keeps its reason: `add_attribute` does
      create structure, and it is first anyway, because the reason for the rule
      was that structure is unmeasured and this is the one piece of structure
      that is not - reproduced byte for byte from the capture, six new objects
      built from the written spec alone.
- [ ] **Author edits from a measured diff, not from the metamodel.** Making the
      change once by hand in Studio Pro and decoding both sides turns "guess
      what the document should look like" into "replay a shape that is known to
      work". The mapper's `git_diff_commits` already produces exactly that
      diff. This is the cheapest way to get structural edits that are not
      guesses. *This is now the gate on every new op: no capture, no op.*
- [ ] **Resolve ids against the model, never generate them.** A reference
      should be looked up - the mapper's dump already has every unit and its
      id - and an edit whose target does not resolve should be refused before
      anything is written, not after. *The lookup now exists:
      `engine/model.Model.names` indexes every qualified name in the app and
      `resolve()` answers for one. What is missing is any tool that calls it.*

### Three layers: tool, op, engine function

| layer | what it is | shared? |
|---|---|---|
| **tool** | what is registered; what the user reads at the permission prompt | - |
| **op** | a named intent inside that tool's argument, in the vocabulary of the model | no - an op belongs to exactly one tool |
| **engine function** | the code that performs it | yes, freely |

An op is not callable on its own. It is a value in a list:

    tool_edit_domain_model(module="MyModule", operations=[
      {op: "create_entity",  name: "MyEntity"},
      {op: "add_attribute",  entity: "MyEntity", name: "MyAttribute", type: "String"},
    ])

One call. Two ops. **One `write_unit`.**

Reuse happens one layer down. The access-rule propagation that
`adding-an-attribute.md` measured is needed by `add_attribute` *and* by
`move_association_end`, because both add a member to an entity - so it is one
engine function called by two ops, not an op shared by two tools.

**If two tools ever need the same op, the boundary between those tools is drawn
wrong.** Worth keeping as a diagnostic.

### The rule that decides the size of an op

> **The argument should be the sentence somebody said.**

"Rename `MyModule.Foo` to `MyModule.Bar`" is an argument. If building the
argument requires the caller to know the BSON structure, the quantum is too
small and the caller is doing the engine's job. If the argument contains a
whole document, the quantum is wrong in the other direction and the caller has
become the author of the model, which is the more expensive of the two
mistakes.

That rule rejects both halves of the original question. It also rejects a
per-element tool list: three elements of one domain model would be three calls,
three arguments built by judgement, and a half-edited document if the second
one is refused.

### Why scope is one document: atomicity stops being a problem

`write_unit` is already the atomic quantum - one blob, one hash update, one
transaction. **A tool scoped to one document performs exactly one `write_unit`,
so it is all-or-nothing by construction.** There is no partial state to design
around, because there is no second file.

That is the whole reason the document is the scope, and it dissolves the batch
item under "Safety work that is missing" for every tool built this way. What
the item still covers is the handful of operations that genuinely span the
model - `rename` above all - which get no atomicity for free and must run every
guard over the whole plan before opening the loop that writes.

So the surface has a fault line, and it is physical rather than taxonomic:

| | scope | atomicity |
|---|---|---|
| `tool_edit_domain_model` | one unit | free |
| `tool_edit_microflow` | one unit | free |
| `tool_edit_page` | one unit | free |
| `tool_rename_model_element` | N units | needs the dry pass over the whole plan |
| `tool_move_unit` | one `.mpr` row | free |

`tool_edit_microflow` is built. It cost one thing the table above did not
predict, and it is worth recording because `tool_edit_page` will pay it again:
**a microflow node has no name.** An entity carries the name a person uses for
it, so `entity: "MyEntity"` is an argument a reviewer can read; a
`RetrieveAction` carries a `$ID` of sixteen raw bytes and a `Caption` Studio
Pro generates. So that tool needed a third thing the domain-model one did not -
a way to say *which node* - and it is a selector resolved against the document
and refused on none or several. The reasoning, including why the step number
the mapper prints was rejected despite being the nicest thing to write, is at
the head of `engine/microflows.py`'s editing half. A page's widget tree has the
same property and will want the same answer.

`tool_edit_page` is built, and **that prediction came half true, which is the
part worth recording.** At the level the table meant, it came out false: a
widget *has* a name, Studio Pro keeps it unique in the form, and all 2,685
custom widgets of one real app carry one - so `{"name": "comboAxis"}` is an
address a reviewer reads, and none of the microflow machinery was needed again.

The nameless node had moved one level down, inside the widget. A pluggable
widget's **event** is an entry in a property list whose meaning lives in the
widget's definition, outside the model, and the three obvious addresses all
fail against measurement: the event has no name in the unit; `TypePointer`
identifies the occurrence and not the kind (58,538 properties, 58,538 distinct
pointers); and "the property with an action" names dozens, because an unset
event still holds a `Forms$NoAction` - 58,263 of them against 275 real calls.
What is unique is **the call already there**: of the 123 widgets calling a
nanoflow, 123 had exactly one property calling any given target. So the op
names an event by what it calls today, and refuses - listing what *is* called -
when the model is not what the caller believed. The reasoning is at
`engine.pages.repoint_action`.

⚠️ Building it also found that `engine/pages.py` could not see a pluggable
widget at all: `widget_word` read only the `Forms$` prefix, so `select` on a
page full of comboboxes answered "the form holds: " with an empty list. The
module had never been wired to a tool, so nothing had exercised it.

### Ops exist only where batching is real

Only the document editors take ops. `rename` is a single intent spread over
hundreds of documents - there is nothing to group. `move_unit` is one row.
`close_app` closes the IDE. A tool whose intent is singular gains nothing from
a vocabulary and should not have one.

### Big tool, small answer

Scope and payload are independent, and conflating them is what makes a wide
tool look expensive. A tool that rewrites hundreds of units can answer in three
lines. What must not happen is the reverse: an answer that grows with the work.

`changes` as one line per leaf is right for twenty and useless for thousands.
Any tool that can touch the model at scale has to aggregate - counts, the
distinct *shapes* of change, collisions, what was deliberately left alone - and
offer the detail only if asked.

### Build order

Four tools and four ops, in the order they should be built. The three tools at
the bottom of the earlier table plus the four environment tools already
registered gives a surface of **seven**, which is the intended steady state for
*editing the model*. `tool_download_branch` and `tool_create_branch` are an
eighth and a ninth and do not count against it: one puts a working copy on disk
and the other writes a ref on a server, and neither writes a unit — which is
the same reason `tool_open_app` and `tool_close_app` could be registered while
this whole section was still an open question.
That is small on purpose: a product whose writes go through Studio Pro can
enumerate the metamodel, because the IDE refuses a malformed call. This one
writes behind the IDE, so it can only enumerate what it has measured.

| # | what | kind | what holds it up |
|---|---|---|---|
| 1 | `tool_edit_domain_model` (the shell: op dispatch, whole-batch dry pass, one write) | tool | the scope argument above |
| 2 | op `add_attribute` | op | `adding-an-attribute.md` - capture reproduced byte for byte, and the error on both sides |
| 3 | op `move_association_end` | op | `moving-an-association-end.md` - engine done, the identity finding measured |
| 4 | `tool_rename_model_element` | tool | `renaming-across-the-model.md`, six real renames, the largest 439 units |
| 5 | op `set_attribute_type` | op | `changing-an-attribute.md` - measured, including what a name rewrite cannot reach |
| 6 | op `create_entity` | op | **nothing yet. Needs a capture first.** |
| 7 | `tool_move_unit` | tool | `moving-a-unit.md`, `storage.move_unit`, 12 tests |
| 8 | ops `add_access_rule` / `edit_access_rule` | op | `access-rules.md` — built 2026-12-10. The capture that unblocked it is the member-set invariant: every rule of an entity lists the same members, 1,140 of 1,140, so a new rule copies a sibling's list instead of walking an inheritance chain that leaves the module |

The order is not value order. 1-3 prove the tool shape on the two ops that
already have both engine and capture; writing a new op before the shape is
proven is how a surface gets locked in by accident. 4 is the single most
valuable item and comes fourth because it carries debt - see the two entries it
depends on below. 7 is cheap but wants 4 to exist first, because a move across
modules is also a rename and the refusal is nicer once the other half exists.

A judgement call worth recording, because it could reasonably go the other way:
`rename` could be first. It is what gets used most, and it is the operation
that today runs as an ad-hoc script with no argument visible at a permission
prompt, which is the thing this server exists to stop. It is fourth because the
shape of the surface is better proven on the operation with the simplest
failure story, and because a half-applied rename is the worst failure in the
list.

`tool_edit_microflow` was then built ahead of items 4-8, on request. Its four
ops are `set_expression`, `set_xpath`, `set_return` and `insert_steps`, and
they are in that order for the reason the table's own first rule gives: the
three value edits change a string already in the document and create nothing,
so they are the group *start with value edits, not structure* selects, applied
within one tool rather than across the surface.

Two more value edits joined them on 2026-12-10 - `set_allowed_roles` and
`set_return_type` - by the same rule: each is one key on the root and neither
creates an object. The same day the tool stopped being microflow-only. **A
nanoflow is the same document under another `$Type`**, so a second tool would
have been the same code twice with the same ops; the name alone picks either,
measured safe because no module of either app holds a microflow and a nanoflow
of one name. What that cost is one thing, and it is invisible: every action
carries an `ErrorHandlingType` decided by the kind of flow, and
`docs/microflows-and-nanoflows.md` has the counts. It is corrected on the one
path every node takes rather than in each builder, because a builder that
forgot it would write a value the app has never written and nothing anywhere
would say so.

Three more joined on 2026-12-16, and the three together are one finding rather
than three features: **a microflow node has no name, and the thing that has
least name of all is the node that matters most.**

`set_result_variable` is a value edit by the same rule as the two above - two
keys on an action, nothing created - and it is what `set_return_type` was
missing. Turning a void sub-flow into one that answers `true` or `false` only
pays off if the caller reads the answer, and the caller already holds its call
node; inserting a second call runs the thing twice, which in the edit this came
from would have uploaded the same file again. It refuses a callee declared
`void`, and `docs/microflows-and-nanoflows.md` carries both halves of why:
rare and silent for three kinds of call, and the normal state for the fourth.

`move_step` was built and **`delete_step` was deliberately not**, which is a
decision worth keeping rather than a gap. Rebuilding a step means re-authoring
its action; this server authors 13 kinds and a real app's flows hold 29, so
delete-then-insert cannot restore 16 of them at all and asks the caller to
retype the other 13. A move writes no object and removes none - three sequence
flows change where they point - so every `$ID` survives and
`verify.check_microflow` can prove the graph is whole afterwards. After a
delete there is nothing left to compare against.

`remove_change_member` is the one op here that **removes an object**, and it
was built without reopening `delete_step` because the objection above is about
what is left to compare against - and for an item there is plenty. Measured
over two real apps: nothing anywhere points at a `ChangeActionItem`'s `$ID`
(zero hits, every leaf of every unit), no sequence flow moves, the item's six
keys are identical in all 6,293 and 6,203 of them, and the item removed comes
back whole in the answer. A change left assigning nothing is a shape the IDE
writes - 44 and 51 of them - so emptying one is reported, not refused. The
measurements are in `docs/microflows-and-nanoflows.md`.
🔨 **Its opposite, `add_change_member`, is not built**, and is not simply the
same code backwards: an assignment that is added has a `Value` nobody has
measured a safe default for, and getting one word of an expression wrong is an
edit that reports success. `insert_steps` already authors a whole change when
a whole change is what is wanted.

`merge_branches` and the selector's `after` key are the pair that came out of
measuring what a junction *is*. Both are below, with the finding that made
them necessary.

- [ ] **`insert_steps` builds from shapes measured for *building*, not from a
      capture of Studio Pro *inserting*.** The distinction is real and the
      honest statement of it is this: every action it splices in -
      `RetrieveAction`, `CreateChangeAction`, `ExclusiveSplit`,
      `SequenceFlow` - is a shape read off microflows Studio Pro wrote, and
      six microflows built from exactly these builders are in production. What
      nobody has captured is the *diff* Studio Pro produces when it inserts a
      step into a microflow that already exists: whether it renumbers
      connection indexes, whether it rewrites the geometry of the whole
      canvas, whether it touches `StableId`. So the gate - *no capture, no
      op* - is met for the parts and not for the operation.
      What stands in for it meanwhile is the graph check:
      `verify.check_microflow` runs over the result before anything is
      written, and a splice
      that leaves a node unreachable or a flow pointing at nothing is refused
      there. That catches a broken graph and would not catch a sound graph
      written in a form the IDE would have written differently. Make the
      insert once by hand and decode both sides, which is what
      `docs/adding-an-attribute.md` did for the op that has the capture.
      *2026-12-16: the gap above produced a real bad write, and it is worth
      recording what the graph check did and did not do. A body spliced in
      with two open exits joined both onto the node that followed the anchor.
      Every node was reachable and every pointer named a node of the flow, so
      the check passed; `mx check` then refused the unit with `CE0709`, after
      the write. The repair is below, and the check now covers it - but the
      lesson stands: a graph check asks whether the graph hangs together, and
      `CE0709` is a graph that hangs together and is still refused.*
- [ ] **The six ops added on 2026-12-10 have the same gate open as
      `insert_steps` does, and for the same reason.** `set_allowed_roles`,
      `set_return_type`, the `call_javascript` and `change_variable` steps,
      and `add_access_rule` / `edit_access_rule` were each built from a shape
      **read off units Studio Pro wrote** - see
      `docs/microflows-and-nanoflows.md` and `docs/access-rules.md`, which
      carry the counts. What nobody has captured is the *diff* the IDE
      produces when it performs those edits: whether adding a role rewrites
      anything else on the flow, whether changing a return type touches
      `StableId`, whether adding an access rule reorders the list. The parts
      are measured; the operations are not. Make each once by hand and decode
      both sides, the way `docs/adding-an-attribute.md` did.
- [ ] **`set_return_type` cannot edit the callers, and says so instead.** It
      is the one op in `tool_edit_microflow` whose reach leaves the unit it
      writes: a caller that captured nothing still captures nothing, and one
      that captured a value of the old type now captures one of the new. The
      answer lists the callers (`Model.callers_of`) and points at `mx check`.
      The version that fixes them is a multi-unit operation, which is the
      same shape as `rename` and wants the same whole-plan dry pass.
      *Narrowed on 2026-12-16 without being lifted: `set_result_variable` is
      now the second half of the edit, so changing a signature and making one
      caller read it is two calls instead of one impossible thing. It is still
      two calls, in a fixed order - the void guard reads the callee from disk,
      so the callee has to be written first - and it is still one caller at a
      time. What stays missing is the operation that does all of them.*
- [x] **A node that nothing distinguishes could only be named by its id.**
      ~~Every selector key describes the node - its variable, its entity, its
      caption - and some nodes carry none of them.~~ Settled on 2026-12-16
      with a key that describes the node's *place* instead: `after`, which is
      a selector inside a selector. It was forced by the merge, which carries
      four keys of which two are its id and its type, so every merge in a flow
      looks the same to every other key; the escape hatch was `{"id": ...}`
      and the mapper deliberately does not print ids. Measured over one real
      app: 13,033 nodes are not told apart by what they are, and `after`
      separates 9,903 - 76%. On merges, 1,108 of 1,128, which is 98%. It also
      answers the case this module's own note had named as needing the id:
      two commits of one variable differ by what precedes them and by nothing
      else.
- [ ] **`merge_branches` repairs `CE0709` and cannot yet produce the merge
      Studio Pro would have drawn.** The shape is measured - four keys, one
      flow leaving at `(1, 3)`, 1,444 and 1,404 of them across two apps, and
      `docs/microflows-and-nanoflows.md` has the table - and the op is built
      against that. What nobody has captured is the *diff* the IDE produces
      when **it** inserts a merge: whether it renumbers the connection
      indexes of the flows it redirects, or only the two it touches. The
      counts say indexes repeat legally at a merge, so writing them unchanged
      is defensible rather than proven. Same gate as every op here: make it
      once by hand and decode both sides.
- [ ] **`merge_branches` refuses branches that do not already arrive at one
      node, and that is a real limit and not only a guard.** Joining two
      branches that run to *different* places has no single answer for where
      the merge carries on to, so the op refuses and names both destinations.
      The edit a person means by that - "make these two do the same thing from
      here" - is a merge plus a decision about which tail survives and what
      happens to the other, and the second half is a modelling decision rather
      than an automation step.
- [ ] **`delete_access_rule` is absent.** Adding a rule and editing one leave
      the member lists alone, so neither can produce the `CE0066` state;
      deleting one is the same, but nothing has measured whether the IDE does
      anything else on the way - and a rule removed is a permission removed,
      which is the direction where being wrong is expensive. `add` and `edit`
      cover splitting and narrowing, which is what was asked for.
- [ ] **`add_access_rule` refuses an entity with no rule at all.** It copies
      the member list from a sibling, because a rule carries one entry per
      member of every ancestor and the ancestors are usually in other
      modules. With no sibling there is nothing to copy and no capture of
      what the IDE writes for an entity's first rule. 57 and 60 entities of
      the two apps measured are in that state, so this is not a corner.
- [ ] **A `DateTime` or a `Decimal` constant cannot be written.** Every
      constant of both apps measured is `String`, `Boolean` or `Integer` - 58,
      16 and 21 - and no unit carrying either of the other two has been read
      back. The `DataTypes$` document for each is the same two-key object
      measured in a microflow's return type, so building one would very
      probably be right, and "very probably" is the gate. `set_type` refuses
      them by name and lists the three.
- [ ] **`tool_create_document` still cannot create an enumeration, and the
      reason is no longer the shape.** It is measured and
      `engine/enumerations.enumeration()` builds a whole one, exercised by
      `tests/test_edit_document.py` on every case. What stops it is the
      second vocabulary: an enumeration created with no values has no sibling
      to read its languages off, so creating one needs `languages` stated -
      the same refusal `add_value` already gives - and a caption per language
      per value is a shape this tool's `documents` list does not speak yet.
      *(The constant half of this item is done: `{"kind": "constant"}` is
      wired, and `{"kind": "microflow"}` with it.)*
- [ ] **`reorder_values` and `set_image` are absent from
      `tool_edit_document`.** Order is what a drop-down shows, so moving a
      value is a visible edit somebody will want; `add_value` takes `after`,
      which covers putting a new one in the right place and not fixing an
      existing order. `Image` is carried by 30 of 1,358 values and always
      names an image document of a marketplace module - no capture of what
      the IDE writes when that is set from nothing.
- [ ] **Nothing has captured what Studio Pro writes when *it* adds an
      enumeration value or reshapes a JSON structure.** The value this server
      writes was compared against the one the IDE wrote beside it - same key
      order, same marker, same caption shape, `mx check` 0 errors - which is
      a comparison of the *result*. If the IDE also touches something outside
      the unit when it does this, that comparison would not show it.
- [ ] **`insert_loop` is absent on purpose.** A loop's body nodes are nested
      in its `ObjectCollection` while the flows joining them stay flat on the
      root - the two halves disagreeing is a model that loads and draws
      wrongly - and the geometry inside the loop frame has not been measured
      at all. Splicing a loop into an existing microflow needs both, so the
      op refuses by name rather than guessing.
- [ ] **An edit to a generalisation is an edit to every heir, and the heirs
      are usually elsewhere.** Found on 2026-12-03 by the first real run: a
      write that satisfied every guard in the engine produced `CE0066` anyway,
      because a specialisation's access rules carry an entry for every member
      of every ancestor and nothing had touched them. Same-module heirs are
      handled - they are in the same unit - and `tool_edit_domainmodel`
      refuses when an heir is in another module, naming it. That refusal is
      honest and it is still a refusal: measured on a real app, 14 of the 32
      entities that are a generalisation of anything have an heir outside
      their module, and 201 of 241 specialisations sit outside their parent's
      module, so cross-module inheritance is the normal way it is used here.
      Lifting it means an operation that writes several domain models, which
      is the same multi-unit shape as `rename` and wants the same whole-plan
      dry pass. See `docs/adding-an-attribute.md`.
- [ ] **`rename.plan()` has no right-hand boundary.** `engine/rename.py` ends in
      `value.replace(old, new)`, so renaming `MyEntity` also rewrites the
      `MyEntity` inside `MyEntitySomething`. In a script the plan is read before
      it is applied and a person catches it; behind a tool it is the module's
      own stated failure mode - *"an over-eager one is a model that compiles
      while meaning something else"*. `assert_storage_identity` catches it on
      `Child` only; `Attribute`, `Expression` and `Entity` pass. **Must land
      before item 4 above**, together with the whole-plan dry pass.
- [ ] **No tool aggregates its own answer yet.** Every operation returns one
      line per change, which was right while the caller was a script reading a
      plan. Needed before item 4, for the same reason: 3,574 lines is not a
      review, it is a flood.

## Safety work that is missing

- [ ] **`assert_writable` is best-effort and says so in a docstring nobody
      reads at call time.** It takes SQLite's write lock, which proves another
      process is not writing; it does not prove Studio Pro has the model open
      in memory, which is the case that actually loses work. Either find a real
      detection or make the refusal louder.
- [x] **A misspelled argument is dropped, not refused.** ~~FastMCP builds each
      tool's schema from the function signature and leaves
      `additionalProperties` unset, so JSON Schema allows extras and anything
      the caller passes under a name the tool does not declare is silently
      discarded.~~ Settled both ways at once rather than by picking one:
      `tools._utils.refuse_unknown_arguments` sets `extra="forbid"` on every
      registered tool's argument model, so pydantic raises on the extra key
      *and* the published schema gains `additionalProperties: false`. Applied
      as a sweep over everything registered, not as a per-tool decorator -
      the tool somebody forgets to decorate is the one that fails this way.
      It raises rather than returning quietly when it cannot reach FastMCP's
      internals, because a no-op here reports success, which is the failure it
      exists to prevent. Verified by stdio handshake, not by import:
      `tool_validate_model(save_as_baselines=true)` came back as an error
      instead of running a check that saved no baseline.
- [x] **No dry run.** ~~`write_unit` either writes or raises.~~ Settled the way
      the split pointed at, rather than with a flag: an operation is a function
      from one decoded document to another, `storage` is the only thing that
      touches disk, so the dry run is simply not calling it.
      `engine/rename.plan()` yields `(unit_id, new_document, changes)` and
      writes nothing; applying it is passing each entry to `write_unit`. Any
      operation added later has to be written the same way - this stops being
      true the moment one of them does its own I/O.
- [ ] **Rollback is documented, not offered.** Reverting is `git checkout` on
      `mprcontents/` and the `.mpr`, and this server does not run it, because
      destroying uncommitted work is not something a tool should do on its own
      initiative. Revisit only if real use makes the manual step the thing that
      goes wrong.
- [ ] **A batch of writes is not atomic, and a guard that fires mid-batch
      leaves the model half edited.** Measured on 2026-11-24: a rename over 103
      units was refused on the fifth, after four had been written - blob and
      `ContentsHash` both. The guard's own "Nothing was written" is true of that
      unit and false of the operation, and the next run counted 99 units
      because four were already renamed. The fix is a habit the code should
      enforce instead of asking for: run every guard over the whole plan in a
      dry loop, and open the writing loop only if all of them pass. Until then,
      check the final state across the whole app rather than across the units
      the script expected to touch.
      *Narrowed on 2026-12-02 without being solved: a tool scoped to one
      document performs one `write_unit` and cannot half-apply, so this now
      covers only the operations that span the model. `rename` is the one that
      has it, and the dry pass is a prerequisite of its tool, not a someday.*
- [ ] **Nothing refuses to write to a dirty working copy.** Editing on top of
      uncommitted changes means `git checkout` can no longer separate this
      server's write from the user's own work, which quietly removes the
      rollback story. A check against `git status` is cheap.

## Driving the IDE's own version-control operations

**The intent, stated once so the rest of this section reads straight:** certain
operations have to be performed *by Studio Pro* rather than next to it, and the
server should be able to perform them. Not because the IDE is nicer, but because
a commit made with plain git does not carry the `refs/notes/mx_metadata` note —
so it shows no change list in history and the build service will not package
that revision. `docs/driving-studio-pro.md` has the measurement. The Extensions
API cannot help: its `IVersionControlService` is three read-only members, with no
`Commit`, `Pull` or `Push` to call. UI Automation is the only route, and
`engine/studio_pro_ui.py` is it.

The line that makes this acceptable, and the whole reason it does not contradict
the section below: **this initiates operations, it does not answer questions.**
Picking a menu item is recoverable — the operation raises its own dialog and
that dialog cancels. Clicking `Yes` on *"Do you want to save the changes to ..."*
is not.

Built so far: `engine/studio_pro_ui.py` (primitives, `resolve_instance`,
`check_language`) and `engine/branch_lines.py` (`create_branch_line`). No tool
is registered for either — and since 2026-12-09 the operation
`create_branch_line` performs has a tool of its own on the git route, so this
module is now a second way to do something already done rather than the only
way to do it.

**The scope of this section narrowed on 2026-12-07, and the narrowing is the
useful part.** The argument above justifies driving the IDE *for operations that
write a commit*. It was being applied to version control as a whole, which is
one step too far: a **checkout writes no commit**, and neither does a branch ref
pointing at a commit that already carries a note. Those two can be done with
plain git — which means exit codes, and a sequence testable against throwaway
repositories rather than a dialog chain whose confirming click has still never
run.

So `engine/working_copies.py` and `tool_download_branch` exist, on the git
route, with `docs/downloading-a-working-copy.md` for the measurements. What
stays here is what genuinely needs the note: `commit` and `pull`.

**The other half of that narrowing was collected on 2026-12-09:**
`engine/team_server.py` and `tool_create_branch` create a branch line with
plain git, with `docs/creating-a-branch-line.md` for the measurements.
`engine/branch_lines.py` is not deleted and not registered — it is the IDE
route to the same operation, and the items below about it still stand, because
one of them is the reason the git route was preferred.

🔑 **The finding that made it worth building rather than scripting:** the
obvious command, `git push origin <sha>:refs/heads/<name>`, **succeeds on a
name that is already taken** — it fast-forwards somebody else's branch line and
exits zero. Checking the name first does not close it, because that is a check
in one process and a write in another. `--force-with-lease=refs/heads/<name>:`
with an empty expected value asserts the ref does not exist, at the server, at
the moment of the write. And the same lease under `--dry-run` makes the
rehearsal exercise the real refusal rather than predict it.

- [x] **Decide whether any of this becomes a tool.** ~~It is engine-only today,
      deliberately.~~ Split by the line above. The checkout half is a tool, and
      so is creating a branch line. The commit half is not, and the surface
      question for it is still open — a tool that commits is a tool that writes
      a revision somebody else pulls.

- [ ] **`tool_create_branch` has never been run against a real Team Server.**
      Every case is exercised against bare repositories this repo built,
      including the note ref and the fast-forward hazard, and the handshake is
      real. What has not happened once is creating a branch line on an actual
      Team Server and opening the Branch Line Manager to see it listed the way
      a branch created by the IDE is. Until that is done, "a branch line is a
      git branch" is this repo's reasoning and not its measurement.
- [ ] **A server-side `update` hook would pass the rehearsal and fail the
      apply.** `git push --dry-run` negotiates and stops before sending, so a
      hook never runs. The tool says so rather than implying the rehearsal
      covers it. Nothing can be done about it from this side; it is a ceiling
      to know about, and the real-server run above is what would reveal one.

- [ ] **The confirming click has never been exercised.** `create_branch_line`
      runs end to end up to `OK` and `dry_run=True` stops there, verified. Every
      line after `Invoke-El $okBtn` is unrun code, because running it means
      creating a branch line on a real server. Create one deliberately, capture
      what Studio Pro puts on screen afterwards, and only then trust that path.
- [ ] **The post-create download flow is unmeasured, and the function says so.**
      `download=True` currently validates the destination, creates the branch,
      and then *reports* whatever dialog appears instead of clicking it — the
      same refusal shape as a blocked close. Finish it from a captured dialog,
      not from a guess. Note that `Download from Version Control Server` is a
      two-screen wizard whose first screen came up with an **empty** app list
      until refreshed, so the prompt after a create is probably a different
      dialog and has to be captured on its own.
- [ ] **No `tests/test_branch_lines.py`.** `check_download_path` moved to
      `engine/working_copies.py` and is covered by `tests/test_working_copies.py`,
      so what is left here is `_ps_string` (quote escaping) and a parse check:
      feeding the generated script to
      `[System.Management.Automation.Language.Parser]::ParseFile` catches a
      syntax error that would otherwise only surface mid-dialog. Both were run by
      hand on 2026-11-24 and passed; neither is committed as a test.
- [ ] **`tool_download_branch` has never been run against a real server.** The
      sequence is exercised end to end against synthetic repositories, and the
      plan half has been run against a real app and remote — but the clone,
      checkout and config replication have only run on repositories this repo
      built. Run it once for real, open the result in Studio Pro, and confirm
      the Branch Line Manager names the server's default branch as the main
      line. Until then the `origin/HEAD` check is proven against git and not
      against the dialog it exists for.
- [ ] **Every selector is an English control name and nothing can be done about
      it.** No control in these dialogs carries an `AutomationId`.
      `check_language` turns the resulting "element not found" into a diagnosis,
      which is mitigation, not a fix. If Studio Pro ever exposes ids, replace the
      name matching; until then this is a known ceiling, not a bug to chase.
- [x] **Decide whether any of this becomes a tool.** ~~It is engine-only today,
      deliberately.~~ Answered on 2026-12-09, and not in this module's favour:
      creating a branch line **is** a tool, and it reaches the server through
      git rather than through this dialog chain. The concern that made the
      question hard — a tool that writes to the Team Server on a caller's
      initiative — is met by the lease and the two-step rehearsal, neither of
      which this route can offer. What stays unregistered here is unregistered
      because nothing needs it, not because the question is still open.
- [ ] **`commit` and `pull` are the operations that motivated this, and neither
      is built.** The chain is measured (`Version Control > Commit` and
      `> Pull`, both `Invoke`-able, with `Push (0 commit(s)).` reporting its own
      count in its name) but a commit dialog has a message box and a file list,
      and a pull can raise a merge conflict. The conflict case is the one place
      in this whole area that is a modelling decision rather than an automation
      step, and it has to stop and ask.

## Deliberately not built: answering Studio Pro's dialogs

`tool_close_app` and `tool_open_app` stop at a modal and report its text. UI
Automation could click the button instead — `read_dialog` already walks the
dialog's tree, and invoking a button from there is a couple of lines. It is
left out, and the reasoning should be read before anyone adds it.

(This is the other side of the section above. Driving a menu was added; clicking
a question was not, and the two were separated on purpose rather than by
accident of what got written first.)

Both modals have an answer that cannot be undone. **Discard** throws away a
model that exists only in Studio Pro's memory, with nothing on disk to restore
from. **Open anyway** puts two IDEs on one model, which Mendix states is not
supported. Neither is a case where being wrong costs a retry.

A capability that exists is a capability something will reach for, and the
caller here is a language model under instruction to finish a task. The
argument that it would only click when told applies equally well to every tool
that has ever been called with the wrong argument. Not offering the option is
a stronger guarantee than documenting when not to use it.

- [ ] **Decide whether an explicit, user-confirmed answer is worth adding.** If
      it ever is, the shape that keeps the guarantee is one that cannot be
      invented by the caller: the exact text of the dialog and the exact button
      label, both echoed back from a previous blocked reply, refused if the
      dialog on screen has changed since. Until then the user clicks.
- [ ] **A dialog during a load is reported only at the timeout.** The loader's
      own progress window is owned and carries a Cancel button, so an owned
      window is not evidence of a question (see
      `docs/controlling-studio-pro.md`), and nothing cheaper than the timeout
      currently separates the two. A real question asked while opening is
      therefore surfaced late rather than immediately.

## Smaller things

- [ ] **`tool_validate_model` cannot be interrupted.** `mx check` runs for
      minutes and blocks the call. A long run that the user wants to abandon -
      because it is competing with their open Studio Pro - has no way out short
      of killing the server.
- [ ] **The baseline is keyed by project, not by branch.** One working copy per
      branch is the convention the config assumes, so this mostly works out,
      but a project entry that gets checked out to a different branch silently
      compares against the wrong baseline.
- [ ] **No `GETTING_STARTED.md`.** The README carries setup today. Split it out
      when the tool list is long enough that setup stops being the second thing
      a reader needs.
