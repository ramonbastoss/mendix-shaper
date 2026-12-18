# Committing an object commits what it references

A commit is not confined to the object it names. When the object being
committed holds a reference to an object that has never been committed, the
runtime commits that one too, so the reference it writes points at a row that
exists. This is the **auto-commit**, and it is the reason "the explicit commit
is the only way this reaches the database" is a guess rather than a rule.

The second half is the one that costs something: **an auto-commit fires no
events.** The before-commit and after-commit handlers declared on the
auto-committed entity do not run. The object lands in the database with none
of the work those handlers do — no derived value, no validation, no audit
entry, no notification.

⚠️ **Source, so it is not read as measured here.** This was reported by a
Mendix practitioner, not established by a controlled run in this repository.
The controlled version is small and worth doing: two entities, an association,
a before-commit handler on the far one that writes a marker attribute, and one
commit of the near one.

## What it changes for a write made from outside the IDE

Two shapes of edit this server performs are built on an assumption this
finding contradicts.

🔴 **A guard placed on the commit is not a guard on persistence.** Inserting a
"refuse unless X" split in front of the microflow that commits an object is
the natural way to stop that object from being stored. It holds only while
nothing else commits something that points at it. If an earlier step — a
JavaScript action saving an upload, a sub-microflow committing a child —
commits an object carrying an association to the one being guarded, the guarded
object is already in the database when the guard runs, and refusing the commit
refuses nothing.

🔑 The guard still works when the thing that would auto-commit it is the very
thing the guard requires. A guard reading "refuse unless the related object
exists" cannot be bypassed by that related object's commit, because the path
where the auto-commit happens is the path the guard lets through. That is a
property of the particular condition, not of guards.

🔴 **A retrieve from the database may find an object no explicit commit
created.** `retrieve db` against an object the flow believes is still in memory
can return it, with the id assigned at creation. Writing a check that depends
on absence — "not yet committed, so not yet retrievable" — is writing a check
against the wrong fact.

🔴 **Event handlers are not a complete record of what reached an entity.** An
entity whose history, audit trail or derived state is maintained by a
commit event handler is missing every row that arrived by auto-commit. Nothing
reports the gap: the row is correct, the side effect simply never happened.

## Where the two halves meet

The combination is what makes this worth a note rather than a footnote. The
auto-commit makes the object *present* and the missing event makes it present
*without the bookkeeping that every other path gives it*. A reader of the
database sees a normal row; a reader of the audit sees nothing; neither of them
disagrees with the other loudly enough to be noticed.

🔑 **The question to ask before placing a guard or reading a trail:** does any
object that references this one get committed earlier in the flow? If the
answer is yes, this object is already stored, and it was stored quietly.
