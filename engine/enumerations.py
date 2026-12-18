"""`Enumerations$` - a short list of named values, and the one place a name
in this model is also a row of data.

An enumeration looks like the other value documents: eight keys, a list,
nothing nested except a caption. It is not one of them, and the difference
decides every op here.

🔴🔴 **The `Name` of an enumeration value is what the database stores.** A
column of an entity whose attribute is this enumeration holds that string,
row by row. Renaming a value therefore does not rename data - it leaves every
existing row holding a string the enumeration no longer has, which is not an
`mx check` error, not a runtime error at write time, and shows up as a blank
or a wrong label on a screen somebody opens later. Deleting one is the same
failure with the rows already written. So those two ops look up what the
*model* says before they will run, and say plainly in their answer that the
model is the half they can see: nothing in this server reads a database.

🔑 **A caption carries one translation per language, and which languages
depends on the enumeration.** Measured over 320 enumerations of two real
apps: 317 of them have every value carrying the same set of languages, so a
value added to one has a correct set to copy from its siblings - the same
shape of answer `add_access_rule` gets from a sibling rule. The other 3 are
mixed, which is why the set is read and checked rather than assumed: where
the siblings disagree, this refuses and lists the sets instead of picking the
most common one.

Language sets measured in use: `pt_BR` alone, `en_US` alone, the two
together, and three longer sets that come in with marketplace modules. An
app's set is not a constant and is not stored anywhere this server can read,
which is the other half of why it is copied rather than computed.
"""

import copy

from engine.documents import objects
from engine.shapes import M_VALUES, doc, lst
from engine import texts

ENUMERATION_TYPE = "Enumerations$Enumeration"
VALUE_TYPE = "Enumerations$EnumerationValue"


def values_of(document):
    """The `Enumerations$EnumerationValue`s, without the list's marker."""
    return objects(document.get("Values") or [])


def names_of(document):
    return [value.get("Name") for value in values_of(document)]


def find_value(document, name):
    """One value by name, or a refusal naming the ones that are there.

    Unlike a node of a microflow, a value *has* a name - so this is a lookup
    and not a selector, and the only way it can be ambiguous is an
    enumeration that already holds two values of one name, which Studio Pro
    does not let anybody make.
    """
    for value in values_of(document):
        if value.get("Name") == name:
            return value
    here = names_of(document)
    raise ValueError(
        f"{document.get('Name')!r} has no value named {name!r}. It has "
        f"{len(here)}: {', '.join(repr(n) for n in here) or '<none>'}"
    )


def language_set(document, given=None):
    """Which languages a new or edited caption should carry.

    `given` wins when it is passed - a caller naming the languages is making
    a statement, not asking. With nothing given the set comes from the values
    already there, and the three outcomes are the three measured cases: one
    set, no values at all, or siblings that disagree.
    """
    if given:
        return tuple(given)
    sets = {texts.languages_of(value.get("Caption"))
            for value in values_of(document)}
    sets.discard(())
    if len(sets) == 1:
        return next(iter(sets))
    if not sets:
        raise ValueError(
            f"{document.get('Name')!r} has no value carrying a caption, so "
            f"there is no sibling to read the languages off. Pass "
            f"'languages' - the language codes this app writes captions in, "
            f"like ['pt_BR'] - or give the caption as an object keyed by "
            f"language. Nothing in the model records an app's language list "
            f"where this server can read it."
        )
    raise ValueError(
        f"The values of {document.get('Name')!r} do not agree on which "
        f"languages a caption carries: "
        f"{'; '.join(repr(list(s)) for s in sorted(sets))}. Measured across "
        f"two real apps this happens in 3 enumerations of 320, and picking "
        f"the commonest set would write a caption that is missing on one "
        f"screen and present on another. Pass 'languages' to say which."
    )


def _caption_doc(caption, languages, where):
    """A `Texts$Text` from either a string or `{language: string}`."""
    if isinstance(caption, dict):
        if not caption:
            raise ValueError(f"{where}: the caption object is empty.")
        return texts.text(caption)
    if not isinstance(caption, str):
        raise ValueError(
            f"{where}: a caption is a string - the same text in every "
            f"language this enumeration uses - or an object keyed by "
            f"language code, and this is a {type(caption).__name__}."
        )
    if not languages:
        raise ValueError(
            f"{where}: the caption is one string and there is no language to "
            f"write it in. Pass 'languages', or give the caption as an "
            f"object keyed by language code.")
    return texts.text({language: caption for language in languages})


def value(name, caption, languages=(), image="", _id=None):
    """One whole `Enumerations$EnumerationValue`.

    `RemoteValue` is `None` on all 1,358 measured and `Image` is empty on
    1,328 of them; the 30 that carry one name an image document of a
    marketplace module. Both are written rather than left out, because a key
    a document is measured carrying is part of its shape.
    """
    return doc(
        VALUE_TYPE,
        _id=_id,
        Caption=_caption_doc(caption, languages, f"value {name!r}"),
        Image=image or "",
        Name=name,
        RemoteValue=None,
    )


def enumeration(name, values, documentation="", _id=None):
    """A whole `Enumerations$Enumeration`, for a document being created."""
    return doc(
        ENUMERATION_TYPE,
        _id=_id,
        Documentation=documentation,
        Excluded=False,
        ExportLevel="Hidden",
        Name=name,
        RemoteSource=None,
        Values=lst(M_VALUES, values),
    )


# --------------------------------------------------------------------------
# Editing one that is already there
#
# Each copies first and returns the copy - the convention every editing op in
# this engine follows, so that the caller keeps the document as it is on disk
# and `verify.Write` can tell a reference this edit broke from one that was
# already dead. Inside the copy they assign into the keys that are there
# rather than rebuilding, because 45 objects of one real app carry their keys
# in an order today's Studio Pro does not write and a rebuild would normalise
# those silently.
# --------------------------------------------------------------------------

def add_value(document, name, caption, languages=None, image="", after=None):
    """Append a value, or put it after the one named by `after`.

    Position is offered because it is what a person sees: a drop-down lists
    the values in this order, so a new one appended to the end of a list that
    reads as a sequence is visibly wrong even though nothing is broken. It is
    not offered as an index, for the same reason a microflow node is not
    selected by its number.
    """
    if not name or not isinstance(name, str):
        raise ValueError(
            f"A value needs a name, and this is {name!r}. The name is what "
            f"the database stores for every row using it.")
    if name in names_of(document):
        raise ValueError(
            f"{document.get('Name')!r} already has a value named {name!r}.")

    document = copy.deepcopy(document)
    built = value(name, caption, language_set(document, languages), image)
    values = document.setdefault("Values", lst(M_VALUES))
    if after is None:
        values.append(built)
        where = "at the end"
    else:
        sibling = find_value(document, after)
        values.insert(values.index(sibling) + 1, built)
        where = f"after {after!r}"
    shown = texts.translations_of(built["Caption"])
    return document, [
        f"added value {name!r} {where}, caption "
        f"{', '.join(f'{lang}={text!r}' for lang, text in shown.items())}"
    ]


def set_caption(document, value_name, caption, languages=None):
    """Rewrite what a value shows, leaving what the database stores alone.

    The safe half of editing an enumeration, and the common one: a label is
    wrong on a screen and the value behind it is in use. Nothing outside this
    document reads a caption, so this changes no reference anywhere.
    """
    find_value(document, value_name)                     # refuse before copying
    document = copy.deepcopy(document)
    target = find_value(document, value_name)
    existing = texts.translations_of(target.get("Caption"))
    if isinstance(caption, dict):
        wanted = caption
    else:
        languages = languages or tuple(existing) or language_set(
            document, languages)
        wanted = {language: caption for language in languages}
        if not wanted:
            raise ValueError(
                f"{value_name!r} carries no caption yet and no language was "
                f"named, so there is nothing to write the text into. Pass "
                f"'languages', or give the caption keyed by language.")
    if not isinstance(target.get("Caption"), dict):
        target["Caption"] = texts.text({})
    _, changed = texts.set_translations(target["Caption"], wanted)
    if not changed:
        return document, [f"{value_name!r}: the caption already says that"]
    return document, [f"{value_name!r} caption {line}" for line in changed]


def remove_value(document, value_name):
    """Take a value out of the enumeration.

    🔴 The caller is responsible for what this leaves behind, and the tool
    layer is where that is checked: this function removes the value and
    reports it. The two things it cannot see are named in the module
    docstring - rows already written, and whatever the model says about this
    value, which needs the whole model and not this document.
    """
    find_value(document, value_name)
    document = copy.deepcopy(document)
    target = find_value(document, value_name)
    document["Values"].remove(target)
    shown = texts.translations_of(target.get("Caption"))
    return document, [
        f"removed value {value_name!r} (was captioned "
        f"{', '.join(repr(t) for t in shown.values()) or '<no caption>'}); "
        f"{len(names_of(document))} left"
    ]


def rename_value(document, value_name, new_name):
    """Change the string the database stores for this value.

    Kept apart from `set_caption` by name as well as by behaviour, because
    the two are the same gesture on screen and opposite in consequence: one
    changes what people read, the other changes what is written in every row.
    """
    if not new_name or not isinstance(new_name, str):
        raise ValueError(f"A value needs a name, and this is {new_name!r}.")
    if new_name in names_of(document):
        raise ValueError(
            f"{document.get('Name')!r} already has a value named "
            f"{new_name!r}.")
    find_value(document, value_name)
    document = copy.deepcopy(document)
    target = find_value(document, value_name)
    target["Name"] = new_name
    return document, [
        f"renamed value {value_name!r} -> {new_name!r}. Rows already holding "
        f"{value_name!r} are not changed by this and no longer match any "
        f"value of this enumeration."
    ]
