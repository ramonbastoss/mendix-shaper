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
from engine.shapes import (M_DOMAIN, M_ROLES, as_bytes, doc, lst, new_id,
                           point)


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


ACCESS_RIGHTS = ("ReadWrite", "ReadOnly", "None")


def access_rule(roles, xpath="", allow_create=False, allow_delete=False,
                default_rights="ReadWrite", member_accesses=(),
                documentation="", caption=""):
    """One `DomainModels$AccessRule` on an entity.

    Ten keys and no surprises in the shape - what is worth writing down is
    what the values mean together, because three of them are easy to read as
    independent and are not.

    `AllowedModuleRoles` is a flat list of qualified role names, the same
    spelling a microflow's list uses. **A rule with no role in it was not
    found once** in 1,885 rules of a real app: a rule is the permission *of*
    some roles, so an empty one grants nothing to nobody and is not a thing
    the editor produces.

    🔑 **One role may appear in several rules of one entity, and normally
    does.** Measured: 172 entities of one app have a role named by three of
    their rules and 43 by four. So splitting one rule in two and leaving the
    same role in both is an ordinary shape and not a conflict - the rules
    add up, which is exactly how a role gets a wide rule for reading and a
    narrow one for deleting.

    `XPathConstraint` is the row filter, empty for the whole entity.
    ⚠️ Spelled with a **capital P** here, where a microflow's retrieve spells
    the same idea `XpathConstraint`. A sweep for one spelling finds none of
    the other.

    `DefaultMemberAccessRights` is not what the members get - it is what a
    member *added later* will get, and `add_attribute` reads it for exactly
    that. The members' own rights are in `MemberAccesses`, one entry each.
    """
    if default_rights not in ACCESS_RIGHTS:
        raise ValueError(
            f"Default member access is one of {', '.join(ACCESS_RIGHTS)}, and "
            f"this one is {default_rights!r}."
        )
    if not roles:
        raise ValueError(
            "An access rule with no role in it grants nothing to nobody. "
            "Measured over 1,885 rules of a real app: not one is empty."
        )
    return doc(
        "DomainModels$AccessRule",
        AllowCreate=bool(allow_create),
        AllowDelete=bool(allow_delete),
        AllowedModuleRoles=lst(M_ROLES, list(roles)),
        DefaultMemberAccessRights=default_rights,
        Documentation=documentation,
        MemberAccesses=lst(M_DOMAIN, member_accesses),
        XPathConstraint=xpath,
        XPathConstraintCaption=caption,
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


# --------------------------------------------------------------------------
# Access rules
#
# **A rule has no name either.** The same difficulty microflow nodes have, in
# the document type that otherwise names everything: an entity is `MyEntity`
# and an attribute is `MyEntity.MyAttribute`, but a rule is an anonymous entry
# in a list, told apart only by the roles it names and the XPath it carries.
# So it is named the same way a microflow node is - by a selector, resolved
# against the entity and refused on none and on several, listing what is there
# either way. Picking the first of several would make the edit depend on list
# order, which is the one thing about an entity nobody reviews.
# --------------------------------------------------------------------------

RULE_SELECTOR_KEYS = ("role", "roles", "index", "xpath")


def rule_roles(rule):
    """The qualified role names one rule allows."""
    return [r for r in (rule.get("AllowedModuleRoles") or [])
            if isinstance(r, str)]


def describe_rule(rule, position):
    """One readable line for a rule, for a refusal that lists candidates."""
    roles = ", ".join(rule_roles(rule)) or "<no role>"
    rights = []
    if rule.get("AllowCreate"):
        rights.append("create")
    if rule.get("AllowDelete"):
        rights.append("delete")
    xpath = (rule.get("XPathConstraint") or "").strip().replace("\n", " ")
    return (f"#{position} [{roles}] "
            f"{'[' + ', '.join(rights) + '] ' if rights else ''}"
            f"{'xpath ' + xpath[:60] + ('...' if len(xpath) > 60 else '') if xpath else 'no xpath'}"
            f" default={rule.get('DefaultMemberAccessRights')}")


def select_rule(entity, where):
    """`(rule, position)` for the one access rule a selector names."""
    rules = objects(entity.get("AccessRules", []))
    if not isinstance(where, dict) or not where:
        raise ValueError(
            "An access rule is named by a selector object - for instance "
            "{\"role\": \"MyModule.MyRole\"} or {\"index\": 0}. Keys: "
            f"{', '.join(RULE_SELECTOR_KEYS)}."
        )
    unknown = sorted(set(where) - set(RULE_SELECTOR_KEYS))
    if unknown:
        raise ValueError(
            f"A rule selector does not take "
            f"{', '.join(repr(k) for k in unknown)}. It takes: "
            f"{', '.join(RULE_SELECTOR_KEYS)}."
        )

    candidates = []
    for position, rule in enumerate(rules):
        roles = rule_roles(rule)
        if where.get("role") and where["role"] not in roles:
            continue
        if where.get("roles") is not None and \
                sorted(where["roles"]) != sorted(roles):
            continue
        if where.get("index") is not None and where["index"] != position:
            continue
        if where.get("xpath") is not None and \
                (rule.get("XPathConstraint") or "") != where["xpath"]:
            continue
        candidates.append((rule, position))

    if len(candidates) == 1:
        return candidates[0]

    shown = candidates or [(rule, position)
                           for position, rule in enumerate(rules)]
    listing = "; ".join(describe_rule(rule, position)
                        for rule, position in shown)
    if not candidates:
        raise ValueError(
            f"No access rule of {entity.get('Name')!r} matches {where!r}. It "
            f"has {len(rules)}: {listing or '<none>'}"
        )
    raise ValueError(
        f"{len(candidates)} access rules of {entity.get('Name')!r} match "
        f"{where!r}, and an edit applies to one. One role commonly appears in "
        f"several rules of an entity - measured, 172 entities of a real app "
        f"have one in three - so add 'xpath' or name the position with "
        f"'index'. Matched: {listing}"
    )


def _entity_or_refuse(document, entity_name):
    target = find_entity(document, entity_name)
    if target is None:
        raise ValueError(
            f"No entity named {entity_name!r} in this domain model. It holds: "
            f"{', '.join(entity_names(document)) or '<no entities>'}"
        )
    return target


def add_access_rule(document, entity_name, roles, members_from, xpath="",
                    allow_create=False, allow_delete=False,
                    default_rights=None, rights=None, documentation=""):
    """Add an access rule to an entity, with the members of a sibling rule.

    🔑 **The member list is copied, not computed, and that is the whole
    design.** A rule carries one `MemberAccess` per member of the entity *and
    of every ancestor it has* - and an ancestor is usually in another module,
    which is another unit this call cannot read. Measured over two real apps:
    in **1,140 of 1,140** entities that have any rules at all, every rule of
    an entity lists exactly the same set of members. Not one divergence. So a
    sibling rule on the same entity is a complete, correct member list that is
    already in the document being edited - the gabarito, in the app itself -
    and reconstructing the inheritance chain would be a second implementation
    of something already written down here.

    An entity with no rules at all has no sibling to copy, and what Studio Pro
    writes for the first rule on an entity has not been read back. That is a
    refusal rather than a guess at the member list.

    `rights` overrides what each copied member gets - `ReadWrite`, `ReadOnly`
    or `None` for all of them. Left out, each member keeps the rights it has
    in the rule it was copied from, which is what splitting one rule in two
    means. `default_rights` is what a member added *later* will get and
    defaults to the source rule's.

    Returns `(new_document, changes)`. It adds no member and removes none, so
    it cannot put the model into the `CE0066` state that `add_attribute` has
    to work to avoid.
    """
    document = copy.deepcopy(document)
    target = _entity_or_refuse(document, entity_name)
    rules = objects(target.get("AccessRules", []))
    if not rules:
        raise ValueError(
            f"{entity_name} has no access rule to take a member list from, "
            f"and a rule carries one entry per member of the entity and of "
            f"every ancestor - ancestors that are usually in other modules, "
            f"which this call cannot read. Measured: every rule of an entity "
            f"lists the same members, in 1,140 of 1,140 entities that have "
            f"any, so a sibling rule is a complete list and nothing else "
            f"here is. Add the first rule in Studio Pro."
        )

    source, position = select_rule(target, members_from)
    if rights is not None and rights not in ACCESS_RIGHTS:
        raise ValueError(
            f"Member access is one of {', '.join(ACCESS_RIGHTS)}, and this "
            f"one is {rights!r}."
        )

    copied = []
    for member in objects(source.get("MemberAccesses", [])):
        copied.append(member_access(
            rights if rights is not None else member.get("AccessRights"),
            attribute_name=member.get("Attribute", ""),
            association_name=member.get("Association", ""),
        ))

    rule = access_rule(
        roles, xpath=xpath, allow_create=allow_create,
        allow_delete=allow_delete,
        default_rights=(default_rights if default_rights is not None
                        else source.get("DefaultMemberAccessRights",
                                        "ReadWrite")),
        member_accesses=copied, documentation=documentation,
    )
    target.setdefault("AccessRules", lst(M_DOMAIN)).append(rule)

    allows = [word for word, on in (("create", allow_create),
                                    ("delete", allow_delete)) if on]
    return document, [
        f"AccessRule: added to {entity_name} for {', '.join(roles)} "
        f"[{', '.join(allows) or 'read only'}]"
        f"{' with XPath' if xpath else ' with no XPath'}",
        f"MemberAccess: {len(copied)} copied from rule "
        f"{describe_rule(source, position)}"
        f"{f', all set to {rights}' if rights is not None else ', rights kept'}",
    ]


def edit_access_rule(document, entity_name, where, roles=None, xpath=None,
                     allow_create=None, allow_delete=None,
                     default_rights=None, documentation=None):
    """Change one access rule in place. Never touches its members.

    Every argument but `where` is optional and `None` means *leave it alone* -
    which is why `xpath` can be `""` and mean "remove the constraint" without
    that reading as "not given". The members are the entity's members, so
    narrowing a rule is a change to its roles, its XPath and its rights, never
    to the list of what it mentions: taking a member out of one rule is the
    `CE0066` state, not a narrower permission.
    """
    document = copy.deepcopy(document)
    target = _entity_or_refuse(document, entity_name)
    rule, position = select_rule(target, where)

    changes = []
    if roles is not None:
        if not roles:
            raise ValueError(
                "An access rule with no role in it grants nothing to nobody. "
                "To take a rule out of the model, that is a deletion, which "
                "this does not do."
            )
        before = rule_roles(rule)
        rule["AllowedModuleRoles"] = lst(M_ROLES, list(roles))
        changes.append(f"roles {before} -> {list(roles)}")
    for key, value, label in (("XPathConstraint", xpath, "xpath"),
                              ("AllowCreate", allow_create, "create"),
                              ("AllowDelete", allow_delete, "delete"),
                              ("Documentation", documentation, "documentation")):
        if value is None:
            continue
        before = rule.get(key)
        rule[key] = bool(value) if key.startswith("Allow") else value
        changes.append(f"{label} {before!r} -> {rule[key]!r}")
    if default_rights is not None:
        if default_rights not in ACCESS_RIGHTS:
            raise ValueError(
                f"Default member access is one of {', '.join(ACCESS_RIGHTS)}, "
                f"and this one is {default_rights!r}."
            )
        before = rule.get("DefaultMemberAccessRights")
        rule["DefaultMemberAccessRights"] = default_rights
        changes.append(f"default member access {before!r} -> {default_rights!r}")

    if not changes:
        raise ValueError(
            "This operation changes nothing: every field was left out. Name "
            "at least one of roles, xpath, allow_create, allow_delete, "
            "default_rights or documentation."
        )
    return document, [f"AccessRule {describe_rule(rule, position)} on "
                      f"{entity_name}: {'; '.join(changes)}"]


def _member_label(access):
    """The member one `MemberAccess` is about, attribute or association."""
    return access.get("Attribute") or access.get("Association") or ""


def _select_member(rule, entity_name, name):
    """The one `MemberAccess` of a rule that a member name points at.

    A member is named by **qualified name** here - `MyModule.MyEntity.MyAttr`
    for an attribute, `MyModule.MyEntity_MyOther` for an association - and an
    inherited one carries the qualified name of the ancestor that declares it,
    not of this entity. So a caller who had to spell the whole thing would
    have to know the inheritance chain, which is in another unit.

    Matching on the last segment instead lets `IDInterno` find
    `MyModule.MyEntity.IDInterno`, and refuses rather than guesses when two
    members of the chain end the same way - which is the case a bare name
    cannot settle and the caller has to.
    """
    accesses = objects(rule.get("MemberAccesses", []))
    hits = [a for a in accesses
            if _member_label(a) == name
            or _member_label(a).rsplit(".", 1)[-1] == name]
    if len(hits) == 1:
        return hits[0]
    listing = ", ".join(sorted(_member_label(a) for a in accesses))
    if not hits:
        raise ValueError(
            f"No member named {name!r} in this rule of {entity_name!r}. A "
            f"rule lists one entry per member of the entity and of every "
            f"ancestor, and this one lists: {listing or '<none>'}"
        )
    raise ValueError(
        f"{len(hits)} members of {entity_name!r} end in {name!r}, and rights "
        f"are set on one. Spell the qualified name. Matched: "
        f"{', '.join(sorted(_member_label(a) for a in hits))}"
    )


def set_member_rights(document, entity_name, where, members):
    """Change what one rule grants on members it already lists.

    The third thing a rule can say, after its roles and its XPath. It is not
    part of `edit_access_rule` because that one is documented as never
    touching members, and the reason is worth keeping separate: *removing* a
    member from a rule is the `CE0066` state rather than a narrower
    permission. This neither adds an entry nor removes one - the member set
    before and after is the same set, byte for byte - so it cannot reach that
    state. Only the `AccessRights` of entries that are already there move.

    `members` is `{member_name: rights}`, applied to the one rule `where`
    names.
    """
    if not isinstance(members, dict) or not members:
        raise ValueError(
            "Nothing to set: 'members' is an object of member name to "
            "rights, for instance {\"IDInterno\": \"ReadOnly\"}."
        )

    document = copy.deepcopy(document)
    target = _entity_or_refuse(document, entity_name)
    rule, position = select_rule(target, where)

    changes = []
    for name, rights in members.items():
        if rights not in ACCESS_RIGHTS:
            raise ValueError(
                f"Member access is one of {', '.join(ACCESS_RIGHTS)}, and "
                f"{name!r} was given {rights!r}."
            )
        access = _select_member(rule, entity_name, name)
        before = access.get("AccessRights")
        if before == rights:
            raise ValueError(
                f"{_member_label(access)} already grants {rights!r} in this "
                f"rule, so this operation would change nothing. An edit that "
                f"is already true is usually the wrong rule or the wrong "
                f"member - rule {describe_rule(rule, position)}."
            )
        access["AccessRights"] = rights
        changes.append(f"{_member_label(access)} {before!r} -> {rights!r}")

    return document, [f"AccessRule {describe_rule(rule, position)} on "
                      f"{entity_name}: {'; '.join(changes)}"]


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
