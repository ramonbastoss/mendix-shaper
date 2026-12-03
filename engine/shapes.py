"""The form a `.mxunit` object takes, with no idea what it means.

The bottom of the building half of the engine. `storage` turns bytes into a
tree and back; this builds the trees. Nothing here knows what an entity or a
microflow is - the modules above do - and nothing here touches disk, which is
what keeps a build a dry run until somebody hands it to `storage.write_unit`.

Two facts about the form carry everything else, and both are measured rather
than reasoned:

**Key order is alphabetical, case-insensitively, after `$ID` and `$Type`.**
BSON preserves insertion order, so an object built with its keys in a
different order encodes to different bytes with identical content: it passes a
structural comparison and fails a byte-for-byte one against what Studio Pro
writes. Measured over 600 units of a 200 MB app, 24 unit types, 147,965 nested
objects: plain ASCII ordering is wrong for 21,515 of them (14.5%),
case-insensitive ordering for none. `$` sorts before every letter, so the two
dollar keys fall at the front on their own.

**Every list starts with an integer that is not an element.** It is a marker
Mendix puts at the head of the list, a property of the list and not a count of
what follows - it does not change when the list grows. The constants below were
read off units Studio Pro wrote; see `docs/moving-an-association-end.md`.
"""

import uuid
from collections import OrderedDict

# List markers, by the lists that carry them. A new list built with the wrong
# marker is not a crash: it is a unit that loads and behaves oddly, so these
# are copied from a unit Studio Pro wrote rather than guessed.
M_DOMAIN = 3        # Entities, Attributes, AccessRules, Associations, ...
M_ROLES = 1         # AllowedModuleRoles, AllowedRoles, AuthenticationTypes
M_MAPPING = 2       # Elements / Children of a structure or a mapping
M_FLOWS = 3         # Microflow.Flows, ObjectCollection.Objects, Texts.Items
M_PARAMS = 2        # ParameterMappings, ChangeAction.Items, CaseValues
M_RESOURCES = 3     # Rest service Resources / Parameters
M_OPERATIONS = 2    # Rest resource Operations


def new_id():
    """A fresh 16-byte identity, in the byte order the `.mxunit` uses.

    `bytes_le`, not `bytes`: Mendix stores a GUID in little-endian mixed-endian
    form, the same one Windows uses. Writing `uuid4().bytes` produces an id
    that round-trips through this module and reads as a different GUID
    everywhere else, including in the `.mpr` row of the unit it names.
    """
    return uuid.uuid4().bytes_le


def as_bytes(value):
    """An identity as the 16 bytes a document holds, from bytes or a string."""
    if isinstance(value, bytes):
        return value
    return uuid.UUID(str(value)).bytes_le


def as_str(value):
    """An identity as the string a person reads, from bytes or a string."""
    if isinstance(value, bytes):
        return str(uuid.UUID(bytes_le=value))
    return str(value)


def doc(type_name, _id=None, **fields):
    """An object with `$ID` and `$Type` first and everything else in order.

    `_id` is for an object whose identity is already decided - the root of a
    unit being created under an id the caller minted, or an activity taking
    over the `$ID` of the one it replaces so that every flow stays attached.
    Left out, the object gets a fresh identity.
    """
    out = OrderedDict()
    out["$ID"] = as_bytes(_id) if _id else new_id()
    out["$Type"] = type_name
    for key in sorted(fields, key=str.lower):
        out[key] = fields[key]
    return out


def lst(marker, items=()):
    """A list with its marker at the head.

    Returns a new list: callers that keep a reference to `items` and append to
    it afterwards are appending to something the document no longer holds. The
    one place that matters is a loop body, which is why `microflows.loop`
    hands back the list this returns instead of the one it was given.
    """
    return [marker] + list(items)


def point(x, y):
    """A coordinate, which a `.mxunit` stores as `'<x>;<y>'` - semicolon."""
    return f"{x};{y}"


# --------------------------------------------------------------------------
# Data types
#
# `DataTypes$*` is the type of a *value* - a variable, a parameter, a return
# type. It is not the type of an attribute, which is `DomainModels$*` and lives
# in `domain_model`. The two vocabularies look interchangeable and are not: a
# `DataTypes$StringType` in an attribute is a unit that loads and shows an
# attribute with no type.
# --------------------------------------------------------------------------

def t_string():
    return doc("DataTypes$StringType")


def t_boolean():
    return doc("DataTypes$BooleanType")


def t_integer():
    return doc("DataTypes$IntegerType")


def t_datetime():
    return doc("DataTypes$DateTimeType")


def t_void():
    return doc("DataTypes$VoidType")


def t_unknown():
    return doc("DataTypes$UnknownType")


def t_object(entity):
    return doc("DataTypes$ObjectType", Entity=entity)


def t_list(entity):
    return doc("DataTypes$ListType", Entity=entity)


DATA_TYPE = {
    "String": t_string,
    "Boolean": t_boolean,
    "Integer": t_integer,
    "DateTime": t_datetime,
}
