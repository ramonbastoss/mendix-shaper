"""Building the pieces of a domain model, and adding one to a document.

`shapes` below knows the form an object takes; this knows what an entity, an
attribute and an association *are*. `associations` next door moves an end of
one that already exists - the two together are the domain model's half of the
engine, split along the line that already existed when this module arrived.

Everything here is a function from a decoded document to a new one, or a
builder that returns a fresh object. Nothing writes: not calling
`storage.write_unit` is the dry run, and that only stays true while this
module keeps its hands off disk.

**An attribute is never one object.** Studio Pro appends the attribute to the
entity *and* one `MemberAccess` to every access rule on it, carrying that
rule's own `DefaultMemberAccessRights`. Skipping the second half is a loud
failure rather than a quiet one - `mx check` answers `CE0066`, exit 1 - but it
is still a broken app, and it is broken in the module's name rather than the
entity's, so the search is somebody else's afternoon. See
`docs/adding-an-attribute.md`; `add_attribute` below does both halves or
neither.
"""

import copy

from engine.documents import objects
from engine.shapes import M_DOMAIN, as_bytes, doc, lst, new_id, point


# --------------------------------------------------------------------------
# Attribute types
#
# `DomainModels$*AttributeType`, which is not `DataTypes$*` - see the note in
# `shapes`. Only the four below have been written and checked; a type that is
# not here is absent on purpose rather than forgotten.
# --------------------------------------------------------------------------

def a_string(length=200):
    return doc("DomainModels$StringAttributeType", Length=length)


def a_integer():
    return doc("DomainModels$IntegerAttributeType")


def a_boolean():
    return doc("DomainModels$BooleanAttributeType")


def a_datetime(localize=True):
    return doc("DomainModels$DateTimeAttributeType", LocalizeDate=localize)


ATTRIBUTE_TYPE = {
    "String": a_string,
    "Integer": a_integer,
    "Boolean": a_boolean,
    "DateTime": a_datetime,
}


def attribute_type(name, length=None):
    """The type document for a type named as a person names it.

    Raises on an unknown name rather than falling back to String: an attribute
    that silently becomes a string is a column the database creates, fills and
    never complains about.
    """
    if name not in ATTRIBUTE_TYPE:
        raise ValueError(
            f"No measured shape for attribute type {name!r}. Known: "
            f"{', '.join(sorted(ATTRIBUTE_TYPE))}. A type is added here once a "
            f"unit carrying it has been read back from Studio Pro, not before."
        )
    if name == "String" and length is not None:
        return a_string(length)
    if length is not None:
        raise ValueError(f"{name} attributes have no length")
    return ATTRIBUTE_TYPE[name]()


# --------------------------------------------------------------------------
# Builders
# --------------------------------------------------------------------------

def attribute(name, type_doc, default="", documentation=""):
    """One `DomainModels$Attribute`.

    It carries **two** identities, `$ID` and `GUID`, and they hold different
    values. Giving them the same one is not refused by anything and is not
    what Studio Pro writes.
    """
    return doc(
        "DomainModels$Attribute",
        Documentation=documentation,
        ExportLevel="Hidden",
        GUID=new_id(),
        Name=name,
        NewType=type_doc,
        Value=doc("DomainModels$StoredValue", DefaultValue=default),
    )


def member_access(rights, attribute_name="", association_name=""):
    """One member's entry inside one access rule.

    It names its member by **qualified name**, not by id - which is why a
    rename is also a sweep over the access rules, and why creating and
    deleting a member both have to touch them.
    """
    return doc(
        "DomainModels$MemberAccess",
        AccessRights=rights,
        Association=association_name,
        Attribute=attribute_name,
    )


def entity(name, attributes=(), x=0, y=0, persistable=False,
           access_rules=(), documentation="", _id=None):
    """A `DomainModels$EntityImpl`, non-persistable by default.

    `access_rules` is empty by default because the entities this has built were
    response shapes: nothing on a page reads one and every microflow that
    touches one runs with entity access off. A persistable entity that real
    users reach wants rules, and an entity with no rules at all has not been
    measured against `CE0066` - see the open questions in
    `docs/adding-an-attribute.md`.

    🔴 **A generalization is not buildable here.** `MaybeGeneralization` is
    always `NoGeneralization`, because the shape of the other branch has not
    been read off a unit Studio Pro wrote, and because a generalization
    **erases the XPath** of an access rule and behaves in its own way over
    existing data. Set it in the IDE until there is a capture.
    """
    return doc(
        "DomainModels$EntityImpl",
        _id=_id,
        AccessRules=lst(M_DOMAIN, access_rules),
        Attributes=lst(M_DOMAIN, attributes),
        Documentation=documentation,
        Events=lst(M_DOMAIN),
        ExportLevel="Hidden",
        GUID=new_id(),
        Image="",
        ImageData=b"",
        Indexes=lst(M_DOMAIN),
        Location=point(x, y),
        MaybeGeneralization=doc(
            "DomainModels$NoGeneralization",
            HasChangedByAttr=False,
            HasChangedDateAttr=False,
            HasCreatedDateAttr=False,
            HasOwnerAttr=False,
            Persistable=persistable,
        ),
        Name=name,
        Source=None,
        ValidationRules=lst(M_DOMAIN),
    )


def association(name, parent_id, child_id, owner="Default",
                storage_format="Column", documentation=""):
    """A reference from one entity to another: parent *--1 child.

    The names are Mendix's and they read backwards from the sentence. The
    **`ParentPointer` is the entity that holds the reference** - the many side,
    the one that gets the column - and `Child` is the one it points at.
    Measured on an association Studio Pro drew between two entities in a real
    app, by reading which of the two owned the storage.

    The `GUID` is fresh and has to be: it is the primary key of this
    association's row in the database catalogue, so two associations sharing
    one is a failure at database synchronisation, long after `mx check` has
    passed. `storage.assert_storage_identity` refuses a write that reuses one.

    ⚠️ A `1--1` association has runtime behaviour the model does not report:
    Mendix **moves** the reference to the last child that claims it, so a
    batch that gives several parents the same child quietly leaves all but one
    of them unlinked.
    """
    return doc(
        "DomainModels$Association",
        ChildConnection=point(100, 0),
        ChildPointer=as_bytes(child_id),
        DeleteBehavior=doc(
            "DomainModels$DeleteBehavior",
            ChildDeleteBehavior="DeleteMeAndReferences",
            ChildErrorMessage=None,
            ParentDeleteBehavior="DeleteMeButKeepReferences",
            ParentErrorMessage=None,
        ),
        Documentation=documentation,
        ExportLevel="Hidden",
        GUID=new_id(),
        Name=name,
        Owner=owner,
        ParentConnection=point(0, 0),
        ParentPointer=as_bytes(parent_id),
        Source=None,
        StorageFormat=storage_format,
        Type="Reference",
    )


# --------------------------------------------------------------------------
# Reading what is already there
# --------------------------------------------------------------------------

def find_entity(document, name):
    """The entity called `name` in this domain model, or `None`."""
    for candidate in objects(document.get("Entities", [])):
        if candidate.get("Name") == name:
            return candidate
    return None


def entity_names(document):
    return [e.get("Name") for e in objects(document.get("Entities", []))]


def generalization_of(entity):
    """The qualified name of the entity this one specialises, or `None`."""
    return (entity.get("MaybeGeneralization") or {}).get("Generalization")


def descendants(document, module, entity_name):
    """Entities **in this domain model** that inherit from `entity_name`.

    🔑 A specialisation's access rules carry one entry per member of every
    ancestor, named by the ancestor that declares it. So adding a member to
    an entity is an edit to every descendant's rules too, and skipping them
    is `CE0066` - which is how this was found: a real write to an entity with
    three specialisations passed every check this engine had and failed the
    one Mendix runs.

    Only the ones in this document. A descendant in another module lives in
    another unit, which is outside what one write can do atomically, and the
    caller has to refuse rather than do half of it. Measured: 201 of 241
    specialisations in a real app have their parent in another module, so
    that is the common case and not the corner.
    """
    qualified = f"{module}.{entity_name}"
    index = {f"{module}.{e.get('Name')}": e
             for e in objects(document.get("Entities", []))}
    found, frontier = [], [qualified]
    while frontier:
        parent = frontier.pop()
        for name, entity in index.items():
            if name in found or name == qualified:
                continue
            if generalization_of(entity) == parent:
                found.append(name)
                frontier.append(name)
    return [index[name] for name in found]


def next_free_location(document, x=None, gap=40):
    """A spot below everything already drawn, on the grid.

    The canvas stores a `Location` and nothing else - no width, no height - so
    where a box *ends* has to be computed: `80 + 15 * max(0, n - 3)` from the
    attribute count, measured with a ruler in the IDE. The grid step is 10 and
    the increment is 15, so the bottom edge is up to 5 out on an entity with an
    even attribute count from 4 up. `gap` absorbs that.

    See `docs/domain-model-layout.md`. This is a courtesy, not a layout: a new
    entity lands below the pile instead of on top of an existing one, and
    somebody will drag it where it belongs.
    """
    bottom = 0
    left = None
    for candidate in objects(document.get("Entities", [])):
        location = candidate.get("Location") or "0;0"
        try:
            ex, ey = (int(part) for part in location.split(";"))
        except (TypeError, ValueError):
            continue
        rows = len(objects(candidate.get("Attributes", [])))
        bottom = max(bottom, ey + 80 + 15 * max(0, rows - 3))
        left = ex if left is None else min(left, ex)
    y = 10 * -(-(bottom + gap) // 10)          # up to the next grid line
    return (x if x is not None else (left or 0)), y


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------

def add_attribute(document, module, entity_name, name, type_doc, default="",
                  documentation=""):
    """Append an attribute to an entity, and to every access rule on it.

    Returns `(new_document, changes)` and writes nothing, like every operation
    in this engine.

    The second half is the half that is easy to miss and the reason this is an
    operation rather than a builder call: an attribute without its
    `MemberAccess` entries leaves the app answering `CE0066` at the next check,
    naming the *module* and neither the entity nor the attribute. New elements
    go at the end of both lists, which is where Studio Pro puts them.

    🔑 **And the rules of every entity that inherits from this one.** An
    inherited member appears in the specialisation's rules too, named by the
    entity that declares it. This was found the expensive way: a write that
    satisfied every guard here produced `CE0066` on a real app, because the
    entity had three specialisations nobody had thought about. Descendants in
    **another module** are another unit and cannot be reached from here - the
    caller has to refuse rather than do half of it.

    The rights come from each rule's own `DefaultMemberAccessRights`, which is
    what Studio Pro uses. That is a decision this cannot make better: a rule
    whose default is `None` gives the attribute to nobody, and that is the
    IDE's answer too.
    """
    document = copy.deepcopy(document)
    target = find_entity(document, entity_name)
    if target is None:
        raise ValueError(
            f"No entity named {entity_name!r} in this domain model. It holds: "
            f"{', '.join(entity_names(document)) or '<no entities>'}"
        )

    existing = [a.get("Name") for a in objects(target.get("Attributes", []))]
    if name in existing:
        raise ValueError(
            f"{entity_name} already has an attribute named {name!r}. Two "
            f"members of one entity with one name is not a model Studio Pro "
            f"can open."
        )

    changes = []
    attributes = target.setdefault("Attributes", lst(M_DOMAIN))
    attributes.append(attribute(name, type_doc, default, documentation))
    changes.append(f"Attribute: {entity_name}.{name} added "
                   f"({type_doc.get('$Type', '?').split('$')[-1]})")

    qualified = f"{module}.{entity_name}.{name}"
    changes.extend(_grant(target, entity_name, attribute_name=qualified))
    for heir in descendants(document, module, entity_name):
        changes.extend(_grant(heir, heir.get("Name"),
                              attribute_name=qualified, inherited=True))
    return document, changes


def _grant(entity, label, attribute_name="", association_name="",
           inherited=False):
    """One `MemberAccess` in each of an entity's rules, and a line saying so."""
    granted = []
    for rule in objects(entity.get("AccessRules", [])):
        rights = rule.get("DefaultMemberAccessRights") or "None"
        accesses = rule.setdefault("MemberAccesses", lst(M_DOMAIN))
        accesses.append(member_access(rights, attribute_name=attribute_name,
                                      association_name=association_name))
        granted.append(rights)
    if not granted:
        return [f"MemberAccess: none added to {label} - it has no access rules"]
    return [f"MemberAccess: {len(granted)} added to {label}"
            f"{' (which inherits it)' if inherited else ''}"
            f" (from each rule's DefaultMemberAccessRights): "
            f"{', '.join(granted)}"]


def add_entity(document, new_entity):
    """Append an entity to a domain model.

    Returns `(new_document, changes)`. Refuses a duplicate name: the model
    would load and every qualified reference to that name would then resolve
    to whichever one came first.
    """
    document = copy.deepcopy(document)
    name = new_entity.get("Name")
    if name in entity_names(document):
        raise ValueError(
            f"This domain model already has an entity named {name!r}."
        )
    document.setdefault("Entities", lst(M_DOMAIN)).append(new_entity)
    return document, [f"Entity: {name} added at {new_entity.get('Location')}"]


def add_association(document, new_association, module):
    """Append an association to a domain model's own `Associations`.

    Returns `(new_document, changes)`. Both ends have to be entities of *this*
    domain model: an association whose ends live in two modules is a
    `CrossAssociation`, stored differently and in the other module's unit, and
    that is a second document - outside the one-unit scope that makes a write
    atomic for free.

    An association is a **member of the entity that holds it** - the
    `ParentPointer` end, the one that gets the column - so it needs an entry
    in that entity's access rules, and in the rules of everything that
    inherits from it, exactly as an attribute does. Same measurement, same
    `CE0066` if it is skipped.
    """
    document = copy.deepcopy(document)
    name = new_association.get("Name")
    known = {a.get("Name") for bucket in ("Associations", "CrossAssociations")
             for a in objects(document.get(bucket, []))}
    if name in known:
        raise ValueError(
            f"This domain model already has an association named {name!r}."
        )

    ids = {e.get("$ID") for e in objects(document.get("Entities", []))}
    for role, key in (("parent", "ParentPointer"), ("child", "ChildPointer")):
        if new_association.get(key) not in ids:
            raise ValueError(
                f"The {role} end of {name!r} is not an entity of this domain "
                f"model, so it would be a dangling pointer. An association "
                f"that leaves the module is a CrossAssociation, which this "
                f"does not build."
            )

    document.setdefault("Associations", lst(M_DOMAIN)).append(new_association)
    changes = [f"Association: {name} added"]

    owner = next((e for e in objects(document.get("Entities", []))
                  if e.get("$ID") == new_association.get("ParentPointer")),
                 None)
    qualified = f"{module}.{name}"
    changes.extend(_grant(owner, owner.get("Name"),
                          association_name=qualified))
    for heir in descendants(document, module, owner.get("Name")):
        changes.extend(_grant(heir, heir.get("Name"),
                              association_name=qualified, inherited=True))
    return document, changes
