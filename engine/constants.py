"""`Constants$` - the one document in the model that is purely a value.

A constant is nine keys and no structure: a name, a type, a default value, a
flag saying whether the client may read it, and the four every document
carries. There is nothing inside it to point at, which is why editing one
needs no selector and why this module is the shortest in the engine.

**The one thing worth measuring here, and it is not obvious: `DefaultValue`
is a string for every type.** A Boolean constant holds `'True'`, not `True`;
an Integer holds `'50'`, not `50`. Measured over 95 constants of two real
apps - 58 String, 21 Integer, 16 Boolean - with no exception and no other
spelling of a boolean. So a caller handing in a real `True` is handing in
something the encoder would write as a BSON boolean under a key Mendix reads
as text, and a caller handing in `'true'` is writing a string Mendix does not
recognise. Both are accepted here and both are *converted*, because refusing
`True` would be pedantry and writing it unchanged would be a unit that loads
and reads false.

⚠️ **Three types, and Mendix has more.** Every constant of both apps is
String, Boolean or Integer; a `DateTime` and a `Decimal` constant exist in the
product and nothing here has read one back from a unit Studio Pro wrote. The
`DataTypes$` document for either is the same two-key object measured in a
microflow's return type, so building one would very probably be right - and
"very probably" is the thing this server does not do. See `BACKLOG.md`.
"""

import copy

from engine.shapes import doc, t_boolean, t_integer, t_string

CONSTANT_TYPE = "Constants$Constant"

# The types a constant has been measured carrying, and the `DataTypes$`
# document each one is. Two keys, `$ID` and `$Type`, on all 95.
TYPES = {
    "String": t_string,
    "Boolean": t_boolean,
    "Integer": t_integer,
}

# What a boolean looks like on disk. Measured on all 16: these two spellings
# and no other.
TRUE, FALSE = "True", "False"


def type_name_of(document):
    """`'String'`, `'Boolean'`, `'Integer'` - or the raw `$Type` if it is none.

    The raw name rather than a refusal, because the caller that needs this is
    building a sentence about a constant it cannot edit, and `'Unknown'` would
    hide which type it actually is.
    """
    kind = (document.get("Type") or {}).get("$Type", "")
    short = kind.split("$")[-1]
    short = short[:-4] if short.endswith("Type") else short
    return short if short in TYPES else (kind or "<no type>")


def normalise_value(type_name, value):
    """The string a constant of this type stores, from what a caller wrote.

    Refuses rather than coerces where coercing would be a guess: `'yes'` is
    not a boolean Mendix reads, and `'12.5'` in an Integer constant is a value
    that loads and means nothing. The point of the refusal is that neither of
    those is an `mx check` error.
    """
    if type_name == "Boolean":
        if isinstance(value, bool):
            return TRUE if value else FALSE
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return TRUE if value.strip().lower() == "true" else FALSE
        raise ValueError(
            f"A Boolean constant holds {TRUE!r} or {FALSE!r} - measured on "
            f"every one of two real apps - and this is {value!r}. Pass a real "
            f"boolean or one of those two spellings; anything else is a "
            f"string Mendix does not recognise, which is not an mx check "
            f"error and reads as false at runtime."
        )
    if type_name == "Integer":
        if isinstance(value, bool):
            raise ValueError(
                f"An Integer constant was given the boolean {value!r}. That "
                f"would be written as {int(value)}, which is a value nobody "
                f"meant.")
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str):
            try:
                return str(int(value.strip()))
            except ValueError:
                raise ValueError(
                    f"An Integer constant holds a whole number written as "
                    f"text, and this is {value!r}."
                ) from None
        raise ValueError(
            f"An Integer constant holds a whole number, and this is a "
            f"{type(value).__name__}.")
    if type_name == "String":
        if isinstance(value, str):
            return value
        raise ValueError(
            f"A String constant holds text, and this is a "
            f"{type(value).__name__}. A number or a boolean written into one "
            f"is a unit that loads: nothing downstream reports it."
        )
    raise ValueError(
        f"No constant type named {type_name!r}. Measured in two real apps: "
        f"{', '.join(sorted(TYPES))}."
    )


def constant(name, type_name, value, exposed_to_client=False,
             documentation="", _id=None):
    """A whole `Constants$Constant`, for a document being created."""
    if type_name not in TYPES:
        raise ValueError(
            f"No constant type named {type_name!r}. Built here: "
            f"{', '.join(sorted(TYPES))}. A DateTime or a Decimal constant "
            f"exists in Mendix and has not been read back from a unit Studio "
            f"Pro wrote, so this server does not build one."
        )
    return doc(
        CONSTANT_TYPE,
        _id=_id,
        DefaultValue=normalise_value(type_name, value),
        Documentation=documentation,
        Excluded=False,
        ExportLevel="Hidden",
        ExposedToClient=bool(exposed_to_client),
        Name=name,
        Type=TYPES[type_name](),
    )


# --------------------------------------------------------------------------
# Editing one that is already there
#
# Each of these copies first and returns the copy, which is the convention
# every editing op in this engine follows: the caller keeps the document as
# it is on disk, which is what `verify.Write` needs to tell a reference this
# edit broke from one that was already dead.
#
# What they do *not* do is rebuild. Every one assigns into the keys that are
# already there, because a document on disk has a key order and 45 objects of
# one real app do not have the order today's Studio Pro writes - `Name` first
# rather than alphabetical. BSON keeps insertion order, so rebuilding would
# normalise those silently: every byte of the unit changing under a one-word
# edit, in a format where `git diff` says `Bin 16361 -> 16307 bytes`.
# --------------------------------------------------------------------------

def set_value(document, value):
    """`DefaultValue`, checked against the type the constant already has."""
    document = copy.deepcopy(document)
    type_name = type_name_of(document)
    if type_name not in TYPES:
        raise ValueError(
            f"{document.get('Name')!r} is a {type_name} constant, and this "
            f"server has only measured {', '.join(sorted(TYPES))}. Its value "
            f"is left alone rather than written in a spelling nothing has "
            f"read back from Studio Pro."
        )
    new = normalise_value(type_name, value)
    before = document.get("DefaultValue")
    document["DefaultValue"] = new
    if before == new:
        return document, [f"DefaultValue is already {new!r}"]
    return document, [f"DefaultValue {before!r} -> {new!r} ({type_name})"]


def set_type(document, type_name, value=None):
    """The constant's type, and the value that has to survive the change.

    **The value is re-checked, never carried over blindly.** A String constant
    holding `'Arial'` turned into an Integer is a constant whose default is
    not a number, which Mendix does not report and which fails where it is
    read. So a change of type either comes with a value that fits the new one
    or keeps the old value *because it still fits*; anything else is refused
    here, where the sentence can say which value is in the way.
    """
    if type_name not in TYPES:
        raise ValueError(
            f"No constant type named {type_name!r}. Built here: "
            f"{', '.join(sorted(TYPES))}."
        )
    document = copy.deepcopy(document)
    was = type_name_of(document)
    carried = document.get("DefaultValue") if value is None else value
    try:
        new_value = normalise_value(type_name, carried)
    except ValueError as error:
        raise ValueError(
            f"{document.get('Name')!r} cannot become a {type_name} constant "
            f"while its default is {document.get('DefaultValue')!r}: {error} "
            f"Give the op a 'value' as well, and the two change together."
        ) from None
    before = document.get("DefaultValue")
    document["Type"] = TYPES[type_name]()
    document["DefaultValue"] = new_value
    changes = [f"Type {was} -> {type_name}"]
    if new_value != before:
        changes.append(f"DefaultValue {before!r} -> {new_value!r}")
    else:
        changes.append(f"DefaultValue {new_value!r} survives the change")
    return document, changes


def set_exposed_to_client(document, exposed):
    """Whether the browser may read this constant.

    ⚠️ Not a formatting flag. A constant exposed to the client is sent to
    every browser that loads the app, signed in or not, which is how a URL or
    a key meant for the server ends up readable in a page's network tab. 7 of
    87 constants of one real app carry it; it is off by default for a reason.
    """
    if not isinstance(exposed, bool):
        raise ValueError(
            f"'exposed' is true or false, and this is {exposed!r}.")
    document = copy.deepcopy(document)
    before = bool(document.get("ExposedToClient"))
    document["ExposedToClient"] = exposed
    if before == exposed:
        return document, [f"ExposedToClient is already {exposed}"]
    if exposed:
        return document, [
            f"ExposedToClient {before} -> {exposed}. This value is now sent "
            f"to every browser that loads the app, including anonymous ones."
        ]
    return document, [f"ExposedToClient {before} -> {exposed}"]
