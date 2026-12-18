# Editing a constant, an enumeration and a JSON structure

Measured on Mendix Studio Pro 10.24.13 (a custom build), over two unrelated
apps: 95 constants, 320 enumerations carrying 1,358 values and 2,071
translations, 97 JSON structures and 99 mappings over them. Everything below
is read off units Studio Pro wrote, unless it says otherwise.

These three are grouped because of their *form*, not their place in the
metamodel. The whole of what each one says fits in the arguments of a call:
there is no node inside to point at, so none of the operations needs the kind
of selector a microflow node or an access rule needs. That is the line
`tool_edit_document` is drawn on, and the other side of it is
`tool_edit_microflow` and `tool_edit_domainmodel`.

## The shape, in one table

All three carry exactly these keys on every unit of both apps - no key on
some and not others, no extra key anywhere.

| | keys | |
|---|---|---|
| `Constants$Constant` | `DefaultValue`, `Documentation`, `Excluded`, `ExportLevel`, `ExposedToClient`, `Name`, `Type` | 95 units |
| `Enumerations$Enumeration` | `Documentation`, `Excluded`, `ExportLevel`, `Name`, `RemoteSource`, `Values` | 320 units |
| `JsonStructures$JsonStructure` | `Documentation`, `Elements`, `Excluded`, `ExportLevel`, `JsonSnippet`, `Name` | 97 units |

`RemoteSource` is `null` on all 320. `ExportLevel` is `"Hidden"` on all 512.
`Values` carries the list marker `3`.

## A constant holds its default as a string, whatever its type

A Boolean constant holds `"True"`. Not `True`, not `"true"` - the string with
a capital T, on all 16 booleans of both apps, with no other spelling anywhere.
An Integer holds `"50"`, a decimal string, on all 21.

```
{"$Type": "Constants$Constant",
 "DefaultValue": "True",                     <- a string, for every type
 "ExposedToClient": false,
 "Name": "MyFlag",
 "Type": {"$Type": "DataTypes$BooleanType"}} <- $ID and $Type, nothing else
```

This is the cheap mistake in the whole document. Writing a real `True` puts a
BSON boolean under a key Mendix reads as text; writing `"yes"` or `"sim"`
puts a string it does not recognise. **Neither is an `mx check` error**, and
neither fails where it is written - the constant simply reads as false
wherever something uses it. So `tool_edit_document` converts a real boolean
or integer to the measured spelling and refuses anything it cannot convert,
which is the only moment the mistake is visible.

### Three types measured, and Mendix has more

Every constant of both apps is `String`, `Boolean` or `Integer` - 58, 16 and
21. A `DateTime` and a `Decimal` constant exist in the product, and no unit
carrying one has been read back here. The `DataTypes$` document for either is
the same two-key object measured in a microflow's return type, so building
one would very probably be right; "very probably" is the thing this server
does not do. It is in `BACKLOG.md`.

## A caption is not a string

What an enumeration value holds is a `Texts$Text`, and that holds one
`Texts$Translation` per language the app speaks.

```
{"$Type": "Enumerations$EnumerationValue",
 "Caption": {"$Type": "Texts$Text",
             "Items": [3, {"$Type": "Texts$Translation",
                           "LanguageCode": "pt_BR",
                           "Text": "Under review"}]},
 "Image": "",                                <- empty on 1,328 of 1,358
 "Name": "UnderReview",                      <- what the database stores
 "RemoteValue": null}                        <- null on all 1,358
```

**Which languages depends on the enumeration, not on the app.** Measured sets
in use across the two apps: one language alone, two together, and three
longer sets that arrive with marketplace modules. Nothing in the model
records an app's language list anywhere this server can read it.

### So a new value copies its siblings - and 3 of 320 say it cannot

Within one enumeration, every value carries the same set of languages in
**317 of 320**. That is what makes the sibling a correct thing to copy from,
the same answer `add_access_rule` gets from a sibling rule.

The other three are mixed - one value with two languages beside one with one
- and they are the reason the set is *read and checked* rather than assumed.
Where the siblings disagree, `tool_edit_document` refuses and lists the sets.
Picking the commonest one would write a caption that is present on one screen
and missing on another, which nothing reports.

⚠️ Five captions of one app carry **no translation at all** - an empty
`Items`. Reading one has to cope with the empty list rather than assume a
first element; what shows on screen in that case is the value's own name.

### The name of a value is what the database stores

A column whose attribute is this enumeration holds that string, row by row.
Renaming a value therefore does not rename data: it leaves every existing row
holding a string the enumeration no longer has. No `mx check` error, no
runtime error at write time - a blank or a wrong label on a screen somebody
opens later.

What the model says about a value can be looked up, and splits into two
halves that are not equally knowable:

| | |
|---|---|
| **qualified** - `MyModule.MyEnum.MyValue` inside a string | names the enumeration, so a match is **proof**. Measured: 556 occurrences across 64 values in one app, under the keys `Argument`, `Value`, `Expression`, `DynamicClasses`, `ReturnValue`, `Node` and `Caption` |
| **bare** - the value's name with nothing in front of it | `Microflows$EnumerationCase.Value` (1,293 in one app) and `Enumerations$Condition.AttributeValue` (790). Neither carries the enumeration's name, so resolving one needs the type of the expression or the attribute above it. A match cannot be told from a coincidence |

`tool_edit_document` refuses on the first and reports the second as a warning
to check by hand. 🔑 The bare search is keyed on the **object's `$Type`**, not
on the key name: `Value` is a key 3,436 objects of one app carry, almost none
of them an enumeration case, so keying off the name alone would report a
reference in half the model.

And neither half is the database. Nothing in this server reads one.

## A structure and the mappings over it agree, path for path

Every `JsonPath` of every export and import mapping is a `Path` its structure
has: **99 of 99 mappings**, two apps, no exception.

That is what makes reshaping a structure worth refusing on. A mapping whose
`JsonPath` is not in its structure is not an error Mendix reports - it is a
leaf that silently carries nothing, so the payload loses a field and the
model stays green. Rebuilding a structure from a narrower schema is the
ordinary way to produce one.

`tool_edit_document` compares the paths the structure offers before and
after, looks up every mapping declared over it, and refuses when a path a
mapping uses would stop existing. ⚠️ Only paths that resolve **today**: a
model already carrying drift is somebody else's mistake, and the moment
somebody reshapes a structure for an unrelated reason is not when they should
be made to answer for it. None of the 99 measured carries any.

## 45 objects do not have the key order Studio Pro writes

Key order is alphabetical, case-insensitively, after `$ID` and `$Type` - the
rule `shapes.doc` applies and `shapes.py` documents. Over the 5,299 objects
of these three document types, 5,254 follow it.

The 45 that do not are all in one app and all have **`Name` first**: 33 JSON
structures, 11 enumeration values and 1 enumeration. Whatever wrote them was
not today's Studio Pro.

🔑 **So an edit assigns into the keys that are there and never rebuilds the
document.** A rebuild would normalise those 45 silently. BSON preserves
insertion order, so that is every byte of the unit changing under a one-word
edit, in a format where `git diff` says `Bin 16361 -> 16307 bytes` and stops -
the change is tracked and nobody can review it.

The same reasoning one level down: editing a caption writes into the
`Texts$Translation` that is already there, keeping its `$ID`, rather than
building a new one. A new identity for a string that did not change is a
difference against Studio Pro's output that every later comparison has to
explain away.

## What was exercised, and what was not

Written to a real app and checked: an enumeration value added by this server
has the same key order, the same list marker, the same caption shape and the
same `Image`/`RemoteValue` as the value Studio Pro wrote beside it, the unit
round-trips through the encoder, and `mx check` reports **0 errors**. The
working copy was reverted with `git checkout` afterwards and `git status` was
clean.

⚠️ **What that does not prove.** `mx check` passing means the unit decodes
and loads. Nobody has captured the diff Studio Pro produces when *it* adds an
enumeration value, so if the IDE also touches something outside the unit -
an index, a project-level list of unused translations - this would not know.
The same gap applies to reshaping a structure. The comparison against a
neighbouring value is the closest thing to a capture there is here, and it is
a comparison of the result rather than of the operation.
