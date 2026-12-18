# Notes on the model

What Studio Pro does that this server has to reproduce, and what Mendix
notices when it does not.

A server that writes `.mxunit` files directly has no metamodel behind it. The
Model SDK knows that creating an attribute is also an access-rule change;
`bson.encode` does not, and never will. So every rule this server respects is
a rule somebody measured once and wrote down. That is what this folder is for.

| | |
|---|---|
| [risk-profile.md](risk-profile.md) | **start here** — what Mendix checks and what it lets through, which mutations are exposed, and where a failure can still report success |
| [adding-an-attribute.md](adding-an-attribute.md) | an attribute is also an access-rule change, and what happens when you skip that half |
| [duplicate-identities.md](duplicate-identities.md) | `$ID` and `GUID` are unique within a unit — how a shallow copy breaks that, and why only the IDE's *save* ever says so |
| [unit-identity.md](unit-identity.md) | a unit's file name *is* its root `$ID` — nothing checks it, the IDE repairs it silently, and the unit's diff is what breaks |
| [changing-an-attribute.md](changing-an-attribute.md) | renaming and retyping one: four citation forms and only one is qualified, and why `mx check` is the oracle a sweep cannot replace |
| [access-rules.md](access-rules.md) | the one part of a domain model with no name: a role sits in several rules of one entity as a matter of course, every rule of an entity lists the same members in 1,140 of 1,140, and a rule shared by a wide role and a narrow one gives the narrow one the wide one's reach with nothing reporting it |
| [microflows-and-nanoflows.md](microflows-and-nanoflows.md) | one document type under two `$Type`s — and the whole of the difference, which is nine root keys and an `ErrorHandlingType` that splits `Rollback` against `Abort` with no overlap in either direction and no error when it is written wrong |
| [editing-value-documents.md](editing-value-documents.md) | the three documents whose whole content fits in a call — a constant holds its default as a string whatever its type, a caption is one translation per language and which languages depends on the enumeration, the name of an enumeration value is what the database stores, and 45 objects carry their keys in an order today's Studio Pro does not write |
| [authenticating-a-published-service.md](authenticating-a-published-service.md) | who a published REST or OData service lets in: two keys that are one decision, where each without the other is a service that answers wrongly with nothing reporting it — and the `AllowedRoles` this repository documented as user roles and are module roles |
| [committing-objects.md](committing-objects.md) | a commit reaches the objects the committed one references, so a guard on the commit is not a guard on persistence — and the auto-commit that does it fires no events, which leaves a row in the database that every handler on its entity missed |
| [editing-alongside-studio-pro.md](editing-alongside-studio-pro.md) | getting a write made outside the IDE into an IDE that is already open |
| [controlling-studio-pro.md](controlling-studio-pro.md) | closing the IDE and opening it again: what it costs, how to tell which working copy an instance holds, and the two modals that stop it |
| [driving-studio-pro.md](driving-studio-pro.md) | operating the IDE once it is open: why a commit from outside it does not count, why no supported API exists, and the four measurements that shape every selector |
| [running-the-app-locally.md](running-the-app-locally.md) | the one operation whose result is not on the screen: the IDE builds and hands off to a separate JVM, two menu items carry the whole state and the third reading of them means two different things, both ports answer 200 so the content type is what tells the app from the admin socket — and two of the windows a run puts up are nobody's question |
| [creating-a-branch-line.md](creating-a-branch-line.md) | the other half plain git may do, because a branch ref writes no commit — and the push that creates a branch quietly *moves* one when the name is taken, forwards only, which is the direction a reused name actually takes |
| [downloading-a-working-copy.md](downloading-a-working-copy.md) | the half of version control that plain git may do, because a checkout writes no commit — and the three steps in it that are fixes: the line-ending rewrite that only appears when the config is corrected, the `origin/HEAD` the clone inherits and the IDE reads as its main line, and the shared object store |
| [renaming-across-the-model.md](renaming-across-the-model.md) | references are qualified name strings, so a rename is a rewrite — what the IDE propagates, what it leaves, and the three traps |
| [moving-a-unit.md](moving-a-unit.md) | containment lives in the `.mpr` and not in the blob, so a move leaves the bytes alone — and crossing a module boundary renames the document, where the references that must follow look exactly like the ones that must not |
| [moving-an-association-end.md](moving-an-association-end.md) | re-parenting is one leaf and a long tail: every crossing path gains a hop, a data source takes more than one, reverse navigation stops being an edit — and renaming the far entity looks exactly like a relocation without being one |
| [replacing-an-association-with-a-path.md](replacing-an-association-with-a-path.md) | deleting one association in favour of a longer route: XPath will not walk a long path from a variable, and the replacing member carries its rule's default rather than the rights the old one was granted |
| [domain-model-layout.md](domain-model-layout.md) | the canvas: the model stores a corner and a percentage and nothing else — the line's anchor is frozen against moves, a third of associations have none, and box height has to be measured with a ruler |
| [string-literals-in-expressions.md](string-literals-in-expressions.md) | a string literal may span lines, so embedded data needs no concatenation — and the guess that said otherwise was one `mx check` away from being measured |

## What belongs here

Findings, and only findings. What is *not built yet* belongs in `BACKLOG.md`;
what the server *is* belongs in the top-level `README.md`. A note here answers
"how does the model actually behave", which outlives both.

`risk-profile.md` is the one exception, and it earns it by adding nothing: it
only organises findings already measured in the other notes, by what breaks
rather than by what you were doing. A new measurement goes in its own note
first; the risk profile cites it.

Three conventions make these notes worth trusting later:

- **Say how it was measured, and on what.** Every finding carries the
  observation that produced it and the Studio Pro version it was produced on.
  Behaviour measured on one version is not a promise about the next.
- **Separate a measurement from a guess.** A hypothesis is welcome, labelled as
  one. One of the findings below exists *because* a plausible guess was written
  down as if it were a fact and later turned out to be wrong in the half that
  mattered; keeping the correction visible is cheaper than keeping the
  confidence.
- **Examples are placeholders.** `MyModule.MyEntity`, `MyAttribute`,
  `C:\path\to\...`. Nothing here is copied out of an app that is not ours to
  publish.
