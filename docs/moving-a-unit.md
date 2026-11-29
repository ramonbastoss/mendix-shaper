# Moving a unit between folders, and across modules

Measured on 2026-11-28, Studio Pro 10.24.13.86719, against an app of 5,904
units, by reorganising 25 documents into a folder structure three levels deep
and checking the result with `mx check`.

## Containment is in the `.mpr` and nowhere else

A `.mxunit` blob does not record who holds it. The tree lives entirely in two
columns of the `Unit` table:

| column | what it holds |
|---|---|
| `ContainerID` | the folder or module this unit appears under |
| `ContainmentName` | which collection of that container it joins |

So moving a document is an `UPDATE` of one row, and **the blob is not read and
not written**. Measured: a document moved between two folders is byte-identical
afterwards.

That has a consequence worth stating, because getting it wrong is invisible.
`ContentsHash` covers the blob, and the blob did not change, so a move must
leave the hash alone. Recomputing it writes the same value and costs nothing at
runtime - but it marks the row as touched in a way that reads, in every later
diff, like a content edit that nobody made.

`ContainmentName` is not free text. Measured distribution across the app:
`Documents` for a document inside a module or folder (4,408 rows), `Folders`
for a folder (1,070), and the rest are the one-per-module fixtures -
`Modules`, `ModuleSettings`, `ModuleSecurity`, `DomainModel`. Every row has a
container; none is `NULL`.

## A folder is the smallest unit in the model

`Projects$Folder` has exactly three keys, and no others appear on any folder in
the app:

```python
{"$ID": uuid.uuid4().bytes_le, "$Type": "Projects$Folder", "Name": "MyFolder"}
```

Nesting is not expressed in the document. A folder inside a folder is a folder
whose row names the other folder as its container, which is why building a tree
is `create_unit(..., containment_name="Folders")` repeated, with no ordering
requirement beyond the parent existing first.

## Crossing a module boundary is also a rename

A document's qualified name is `<module>.<Name>`, and the module is not stored
on the document - it is read by climbing the containment chain to the nearest
`Projects$ModuleImpl`. Move the document and its qualified name changes, while
every reference to it elsewhere still spells the old one. Those references
become `CE1613`.

Measured on the reorganisation above: moving 19 documents from one module to
another left 36 leaves across 10 units naming the old module. `move_unit` does
not touch them, by design - rewriting references is `engine.rename`'s job, and
the two have to happen in the same batch.

### The trap: the references that must change look like the ones that must not

Both kinds share the module prefix, and only one of them moves.

| leaf | after moving the page to `OtherModule` |
|---|---|
| `MyModule.MyPage` — the page itself | becomes `OtherModule.MyPage` |
| `MyModule.MyEntity.MyAttribute` — a column on that page | **stays** `MyModule.MyEntity.MyAttribute` |

The entity did not move. A sweep that replaces the prefix `MyModule.` rewrites
both and silently repoints every data source at a module that does not hold the
entity. Matching the **whole leaf value** against a map of old to new qualified
names separates them; matching a prefix cannot. This is the same boundary
problem `renaming-across-the-model.md` records for `MyThing` against
`MyThingDetail`, reached from a different direction.

A page that moves also leaves its allowed roles behind, since those name module
roles of the module it came from. In the reorganisation above the pages had no
allowed roles at all, which `mx check` reported as `CE0557`; granting a role in
the new module cleared those and immediately produced `CE2729` on an entity
whose access rules nobody had written yet. The second error was not caused by
the move - it was being masked by the first, because a page no role can reach
is never checked for what it may read.

## Two shapes of damage this cannot verify

Both guards below refuse rather than repair, and **neither failure mode was
measured** - they are reasoned from how the tree is stored, and the cost of
confirming them on a real app is a model that may not open.

- **A containment cycle.** Pointing a folder at one of its own descendants
  detaches the whole subtree from the root while leaving every row in place:
  listed and unreachable at the same time. `mx check` walks the tree it can
  reach, so it would report nothing either way.
- **Deleting a non-empty container.** The same end state approached from the
  other side - rows whose `ContainerID` names a unit that is gone.

Deleting reverses the order `create_unit` uses, for the reason that one gives:
the row goes first, so an interrupted delete leaves a blob with no row, which
Mendix ignores and git shows as a stray file, rather than a row pointing at a
file that is not there.
