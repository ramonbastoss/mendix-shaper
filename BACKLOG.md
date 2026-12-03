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
| `tool_edit_page`, `tool_edit_microflow` (later) | one unit | free |
| `tool_rename_model_element` | N units | needs the dry pass over the whole plan |
| `tool_move_unit` | one `.mpr` row | free |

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
registered gives a surface of **seven**, which is the intended steady state.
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
| 8 | op `set_access_rules` | op | **nothing yet. Needs a capture first.** |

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
`check_language`) and `engine/branch_lines.py`
(`create_branch_line`, `check_download_path`). No tool is registered for either.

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
- [ ] **No `tests/test_branch_lines.py`.** `check_download_path` and
      `_ps_string` are pure and cover the interesting cases — path budget,
      non-ASCII, reserved characters, quote escaping — and need no IDE.
      `_sequence` can at least be parse-checked: feeding the generated script to
      `[System.Management.Automation.Language.Parser]::ParseFile` catches a
      syntax error that would otherwise only surface mid-dialog. Both were run by
      hand on 2026-11-24 and passed; neither is committed as a test.
- [ ] **Every selector is an English control name and nothing can be done about
      it.** No control in these dialogs carries an `AutomationId`.
      `check_language` turns the resulting "element not found" into a diagnosis,
      which is mitigation, not a fix. If Studio Pro ever exposes ids, replace the
      name matching; until then this is a known ceiling, not a bug to chase.
- [ ] **Decide whether any of this becomes a tool.** It is engine-only today,
      deliberately — the same freeze that applies to editing applies here, and
      the surface question is harder for an operation that reaches a server than
      for one that writes a file. A tool that creates a branch line is a tool
      that writes to the Team Server on a caller's initiative.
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
