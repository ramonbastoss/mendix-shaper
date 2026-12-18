"""`Texts$` - the multilingual string that looks like prose and is a document.

A caption is not a caption. What an enumeration value, a button or a form
holds is a `Texts$Text`, and that holds one `Texts$Translation` per language
the app speaks. Writing the visible string means writing *into* one of those,
so a builder that takes "the caption" and returns a string would be building
the wrong shape for every app that has more than one language - which is most
of them, because the marketplace modules bring their own.

Measured over 1,358 enumeration values of two real apps: every `Caption` is a
`Texts$Text` with `$ID`, `$Type` and `Items`; every item is a
`Texts$Translation` with `$ID`, `$Type`, `LanguageCode` and `Text`. 2,071
translations, no fifth key anywhere, and `Items` always carrying the marker
`3`.

⚠️ **A text with no translations at all exists.** Five of those 1,358 carry an
empty `Items`, so reading one has to cope with the empty list rather than
assume a first element. What it looks like on screen is the value's own name.

Nothing here writes, and nothing here knows what holds the text.
"""

from engine.shapes import M_FLOWS, doc, lst

TEXT_TYPE = "Texts$Text"
TRANSLATION_TYPE = "Texts$Translation"


def translation(language, value, _id=None):
    """One `Texts$Translation`: the string in one language."""
    return doc(TRANSLATION_TYPE, _id=_id, LanguageCode=language, Text=value)


def text(by_language, _id=None):
    """A `Texts$Text` from `{language: string}`.

    The order of `by_language` is the order the translations are written in,
    because a dict is ordered and the encoder keeps what it is given. Nothing
    reads that order, but two builds of one caption producing two byte
    sequences would make every comparison against Studio Pro's output noise.
    """
    return doc(TEXT_TYPE, _id=_id,
               Items=lst(M_FLOWS, [translation(language, value)
                                   for language, value in by_language.items()]))


def translations_of(text_doc):
    """`{language: string}` for a `Texts$Text`, empty for one with none."""
    if not isinstance(text_doc, dict):
        return {}
    return {item.get("LanguageCode"): item.get("Text")
            for item in (text_doc.get("Items") or [])[1:]
            if isinstance(item, dict)}


def languages_of(text_doc):
    """The languages a text carries, sorted, as a tuple so it can be a key."""
    return tuple(sorted(language for language in translations_of(text_doc)
                        if language))


def set_translations(text_doc, by_language):
    """Write `{language: string}` into an existing text, in place.

    The one op in the engine that does not copy first, because it is not an
    op: it is reached from `enumerations.set_caption`, which has already
    copied the document this text is part of. Copying here would hand back a
    text detached from the value holding it.

    **Into the translations that are already there, and that is the point.**
    A language the text already carries
    keeps its `Texts$Translation` - same `$ID`, same position - and only its
    `Text` changes; a language it does not carry is appended. Rebuilding the
    text instead would mint new identities for strings that did not change,
    which turns a one-word edit into a diff nobody can read and loses the
    key order of a text written by something other than today's Studio Pro.

    A language already there and *not* named in `by_language` is left alone:
    this is an edit of the languages given, not a replacement of the set.
    Removing a translation is a different operation and is not one of these.

    Returns `(text_doc, changes)`; the document is the same object, mutated.
    """
    changes = []
    items = text_doc.setdefault("Items", lst(M_FLOWS))
    existing = {item.get("LanguageCode"): item
                for item in items[1:] if isinstance(item, dict)}
    for language, value in by_language.items():
        if language in existing:
            before = existing[language].get("Text")
            if before == value:
                continue
            existing[language]["Text"] = value
            changes.append(f"{language}: {before!r} -> {value!r}")
        else:
            items.append(translation(language, value))
            changes.append(f"{language}: added, {value!r}")
    return text_doc, changes
