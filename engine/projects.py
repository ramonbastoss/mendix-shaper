"""The documents that organise a module rather than live inside it.

Named after the `Projects$` namespace it builds, which is the rule the rest of
the building half follows too: `microflows` builds `Microflows$`, `rest` builds
`Rest$`, `domain_model` builds `DomainModels$`.

There is one of them so far. A folder is the emptiest document in the model -
a name, and nothing else - because **where it sits is not in the document**.
Containment lives only in the `.mpr`, so a folder is a blob plus a row, and
`storage.create_unit` is what makes it exist: the document alone is not a
unit, and the row names both the container and which of the container's
collections it joins (`Folders` for a folder, `Documents` for a document).
"""

from engine.shapes import doc


def folder(name, _id=None):
    """A `Projects$Folder`."""
    return doc("Projects$Folder", _id=_id, Name=name)
