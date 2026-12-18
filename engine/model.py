"""The whole app, read at once: what exists and what its name is.

The top of the engine. `storage` handles one unit's bytes, `documents` walks
one decoded unit; this reads every unit and answers questions that only make
sense across the model - which module a document lives in, and whether a
qualified name points at anything.

That second question is the one `BACKLOG.md` keeps coming back to: *an edit
whose target does not resolve should be refused before anything is written,
not after*. A reference by qualified name that points at nothing produces a
`CE1613` at check time, which is survivable. A reference that points at the
wrong thing produces nothing at all, which is not. Both need an index of what
exists, and that is what `Model.names` is.

Reading 6,000 units takes a few seconds and a few hundred MB. That is fine for
an operation that spans the model and wasteful for one that touches a single
unit - use `storage` directly for the latter.
"""

import os
import sqlite3
import uuid

from engine import storage
from engine.documents import objects

# The unit type for a module is `Projects$ModuleImpl`, not `Projects$Module`.
# Looking for the latter finds nothing and silently yields a model where every
# document has no module - which looks like a model with no modules rather
# than like a bug.
MODULE_TYPE = "Projects$ModuleImpl"

# Where the app says which language it is written in. Measured on an app of
# ~5,750 units: exactly one unit of this type, carrying exactly one
# `DefaultLanguageCode`. Worth knowing because a `Texts$Text` - a caption, a
# microflow's concurrency message - carries one translation per language, and
# a document built with a language the app does not have is a document whose
# text is simply never shown. The same app held 14 other language codes, all
# of them belonging to marketplace modules that ship their own translations,
# so counting the most frequent code would have answered this wrong.
SETTINGS_TYPE = "Settings$ProjectSettings"
DOMAIN_MODEL_TYPE = "DomainModels$DomainModel"

# The members every entity carries from the platform's own base entity. They
# are not in anybody's `Attributes`, so a check that reads only that list
# calls a reference to one of them dead.
SYSTEM_MEMBERS = ("createdDate", "changedDate", "owner", "changedBy")

# Keys whose value is a qualified name, and what kind of thing it names.
# `member` is `Module.Entity.Member` and resolves differently - see `resolve`.
REFERENCE_KEYS = {
    "Entity": "entity",
    "DestinationEntity": "entity",
    "Attribute": "member",
    "Association": "association",
    "AssociationId": "association",
}


def _only_objects(items):
    """Drop the leading integer marker a `.mxunit` list carries."""
    return objects(items)


# The kinds of qualified name the model defines, and what each one looks like:
#
#   entity        Module.Entity
#   attribute     Module.Entity.Attribute
#   association   Module.Association
#   document      Module.Document        - anything that is a unit with a name
#   microflow     Module.Microflow       - also in `document`, narrowed
#   parameter     Module.Callable.Parameter
#   role          Module.ModuleRole
#
# `microflow` is a subset of `document` on purpose: a reference under a
# `Microflow` key has to name a microflow and not merely a document, and
# resolving it against the wider set would accept a page.
NAME_KINDS = ("entity", "attribute", "association", "document", "microflow",
              "parameter", "role")


def empty_index():
    return {kind: set() for kind in NAME_KINDS}


# Eight kinds of document own parameters, and they keep them in two different
# places. Measured over a real app: a microflow, a nanoflow and a rule hold
# theirs as nodes inside `ObjectCollection` - they are drawn on the canvas -
# while a page, a snippet, a Java action, a JavaScript action and a data set
# hold theirs in a plain `Parameters` list.
#
# ⚠️ Indexing only the first two, which is the obvious reading of "a parameter
# belongs to a microflow", reported **2,421** live references as resolving to
# nothing on an app that passes `mx check`: a page's parameter is named the
# same three-part way as a microflow's, by anything that opens that page.
PARAMETERS_IN_OBJECTS = ("Microflows$Microflow", "Microflows$Nanoflow",
                         "Microflows$Rule")
PARAMETERS_IN_LIST = ("Forms$Page", "Forms$Snippet", "JavaActions$JavaAction",
                      "JavaScriptActions$JavaScriptAction",
                      "DataSets$DataSet")

# A layout has a third arrangement again: its placeholders are named the same
# three-part way by every page that fills one, and they are not in a list of
# their own - they are `Forms$Placeholder` widgets anywhere in the layout's
# widget tree. 632 live references in one app name one.
PLACEHOLDER_TYPE = "Forms$Placeholder"

# A folder is a unit with a name and is **not** part of the qualified
# namespace: a document inside a folder is still `Module.Document`, with no
# folder in between. Indexing folder names makes a dead reference resolve
# whenever a folder happens to share the name of the entity that was deleted,
# which is not a rare coincidence - a module's folder is often named after the
# thing it holds. Measured: 37 references to an entity that no longer exists
# were accepted by a folder of the same name.
FOLDER_TYPE = "Projects$Folder"

# The keys under which one document names a microflow or a nanoflow it calls,
# opens or hands to a widget. Measured - see `Model.callers_of`.
CALLEE_KEYS = ("Microflow", "Nanoflow")


def _placeholders(document):
    """Every placeholder name declared anywhere in a layout."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("$Type") == PLACEHOLDER_TYPE and node.get("Name"):
                found.append(node["Name"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(document)
    return found


def index_names(document, module, index=None):
    """Add every qualified name `document` defines to `index`.

    Shared by the model's own index and by the pre-write check, which has to
    build the index of the model *as it will be* - the current one plus what a
    batch of writes adds. Two implementations of this would drift, and the
    direction they drift in is a new document whose own names the check does
    not know about, so a microflow calling the microflow next to it in the
    same batch is reported as resolving to nothing.
    """
    index = empty_index() if index is None else index
    kind = document.get("$Type", "")
    name = document.get("Name")

    if kind == "DomainModels$DomainModel":
        for entity in objects(document.get("Entities", [])):
            qualified = f"{module}.{entity.get('Name')}"
            index["entity"].add(qualified)
            for attribute in objects(entity.get("Attributes", [])):
                index["attribute"].add(f"{qualified}.{attribute.get('Name')}")
        associations = (document.get("Associations", []) +
                        document.get("CrossAssociations", []))
        for association in objects(associations):
            index["association"].add(f"{module}.{association.get('Name')}")
        return index

    if kind == "Security$ModuleSecurity":
        for role in objects(document.get("ModuleRoles", [])):
            index["role"].add(f"{module}.{role.get('Name')}")
        return index

    if not name or kind == FOLDER_TYPE:
        return index

    index["document"].add(f"{module}.{name}")

    # A rule is called under a `Microflow` key - that is what the model names
    # the thing a split calls - so it belongs in this set or 14 live calls in
    # a real app read as calls to nothing.
    if kind in ("Microflows$Microflow", "Microflows$Rule"):
        index["microflow"].add(f"{module}.{name}")

    if kind == "Forms$Layout":
        for placeholder in _placeholders(document):
            index["parameter"].add(f"{module}.{name}.{placeholder}")

    if kind in PARAMETERS_IN_OBJECTS:
        for node in objects(document["ObjectCollection"]["Objects"]):
            if node.get("$Type") == "Microflows$MicroflowParameter":
                index["parameter"].add(f"{module}.{name}.{node.get('Name')}")
    elif kind in PARAMETERS_IN_LIST:
        for node in objects(document.get("Parameters", [])):
            index["parameter"].add(f"{module}.{name}.{node.get('Name')}")
    return index


class Model:
    """Every unit of one app, decoded, with its containment tree."""

    def __init__(self, mpr_path):
        self.mpr_path = os.path.abspath(mpr_path)
        self.units = {}       # unit id -> decoded document
        self._parent = {}     # unit id -> container unit id (None at the root)
        self._children = {}   # unit id -> the units it contains, directly
        self._module = {}     # unit id -> module name, memoised
        self.names = {}       # kind -> set of qualified names
        self.module_names = set()   # every module this app declares
        self._entities = None       # qualified name -> entity, built on demand

    # ------------------------------------------------------------- reading --

    @classmethod
    def load(cls, mpr_path):
        model = cls(mpr_path)
        model._read_units()
        model._build_name_index()
        return model

    def _read_units(self):
        # Containment lives in the .mpr, not in the blobs: a unit does not
        # record who contains it, so the tree can only be read from here.
        connection = sqlite3.connect(f"file:{self.mpr_path}?mode=ro", uri=True)
        try:
            # `.fetchall()` before the loop below, deliberately. Iterating the
            # cursor keeps a read transaction open for as long as the loop
            # runs, and a write that starts in the meantime fails with
            # `database is locked` **after** its blob is already on disk -
            # leaving new content under the old hash, which Mendix loads
            # without complaint. That cost a unit on 2026-11-29.
            rows = connection.execute(
                "SELECT UnitID, ContainerID FROM Unit"
            ).fetchall()
        except sqlite3.OperationalError as error:
            raise RuntimeError(
                f"Cannot read {os.path.basename(self.mpr_path)}: {error}. "
                f"Opening it read-only is not enough when another process "
                f"holds it - Studio Pro with the app open, an `mx` command "
                f"running, or another write on this same model. Wait for "
                f"that one to finish rather than retrying in a loop."
            ) from error
        finally:
            connection.close()

        for unit_id, container_id in rows:
            uid = str(uuid.UUID(bytes_le=unit_id))
            container = (str(uuid.UUID(bytes_le=container_id))
                         if container_id else None)
            self._parent[uid] = container
            if container:
                self._children.setdefault(container, []).append(uid)
            path = storage.unit_path(self.mpr_path, uid)
            if os.path.exists(path):
                self.units[uid] = storage.decode(storage.read_blob(path))

    # ------------------------------------------------------------ identity --

    def type_of(self, unit_id):
        return self.units.get(unit_id, {}).get("$Type")

    def name_of(self, unit_id):
        return self.units.get(unit_id, {}).get("Name")

    def module_of(self, unit_id):
        """The module a unit lives in, by walking containment upwards.

        A document can sit several folders deep, so this is a climb and not a
        lookup. The `seen` guard is not paranoia about real models - it keeps a
        damaged `.mpr` from turning a wrong answer into a hang.
        """
        if unit_id in self._module:
            return self._module[unit_id]
        seen, current = set(), unit_id
        while current and current not in seen:
            seen.add(current)
            if self.type_of(current) == MODULE_TYPE:
                self._module[unit_id] = self.name_of(current)
                return self._module[unit_id]
            current = self._parent.get(current)
        self._module[unit_id] = None
        return None

    def entity_index(self):
        """`{qualified name: (entity, module, unit id)}` for every entity."""
        if self._entities is None:
            found = {}
            for unit_id, document in self.documents(DOMAIN_MODEL_TYPE):
                module = self.module_of(unit_id)
                if not module:
                    continue
                for entity in objects(document.get("Entities", [])):
                    found[f"{module}.{entity.get('Name')}"] = (
                        entity, module, unit_id)
            self._entities = found
        return self._entities

    def specialisations_of(self, qualified):
        """Every entity that inherits from this one, however far down.

        Needed because **a specialisation's access rules carry an entry for
        every member of every ancestor**, naming it by the ancestor's own
        qualified name. Measured over a real app: 276 of 276 rules on a
        specialisation carry every inherited attribute and 1,167 of 1,167
        carry every inherited association, with no exceptions in either
        direction. So adding a member to an entity is an edit to every
        descendant's rules as well - and a descendant in another module is a
        different unit.

        The shape of that problem, in the same app: 32 of 622 entities are a
        generalisation of anything at all, and 14 of those have a child
        outside their own module.
        """
        index = self.entity_index()
        found = []
        frontier = [qualified]
        while frontier:
            parent = frontier.pop()
            for name, (entity, _, _) in index.items():
                if name in found or name == qualified:
                    continue
                generalization = (entity.get("MaybeGeneralization") or {}
                                  ).get("Generalization")
                if generalization == parent:
                    found.append(name)
                    frontier.append(name)
        return found

    def callers_of(self, qualified):
        """Every unit that names this microflow or nanoflow, as `Module.Name`.

        Two keys and no others. Measured over a real app by taking the 2,803
        qualified flow names and finding every string in every unit equal to
        one of them: 6,494 sit under `Microflow` and 793 under `Nanoflow`,
        and the only other keys that matched are the project's own settings -
        `AuthenticationMicroflow`, `AfterStartupMicroflow` and
        `BeforeShutdownMicroflow`, one each - plus four `Converter` and one
        `DefaultValue` that are coincidences of spelling.

        The answer is the **units**, not the call sites: a page that opens a
        microflow and a microflow that calls one are both callers, and the
        thing a reader needs is the list of documents to go and look at. This
        exists for `set_return_type`, the one edit whose reach leaves the unit
        being written.
        """
        def names_it(node, key=None):
            if isinstance(node, dict):
                return any(names_it(value, this_key)
                           for this_key, value in node.items())
            if isinstance(node, list):
                return any(names_it(value, key) for value in node)
            return key in CALLEE_KEYS and node == qualified

        callers = set()
        for unit_id, document in self.units.items():
            name = document.get("Name")
            if not name or not names_it(document):
                continue
            label = f"{self.module_of(unit_id)}.{name}"
            if label != qualified:
                callers.add(label)
        return callers

    def has_attribute(self, qualified):
        """Whether `Module.Entity.Attribute` really is an attribute of it.

        Stricter than `resolve(..., "member")`, which answers on the entity
        alone. That leniency is right for a reference found **inside a unit**,
        where a member inherited from the platform's own base entity is not
        listed in `Attributes` and checking it would reject a live reference.
        It is wrong for a binding somebody **wrote down**, where the whole
        point is to catch the attribute that does not exist.

        So this walks the inheritance chain, which is where an inherited
        attribute actually is, and lets through only the four members every
        entity carries from `System.$Entity`.
        """
        if "." not in qualified:
            return False
        owner, member = qualified.rsplit(".", 1)
        index = self.entity_index()
        if owner not in index:
            return False
        if member in SYSTEM_MEMBERS:
            return True
        seen = set()
        while owner in index and owner not in seen:
            seen.add(owner)
            entity = index[owner][0]
            for attribute in objects(entity.get("Attributes", [])):
                if attribute.get("Name") == member:
                    return True
            owner = (entity.get("MaybeGeneralization") or {}
                     ).get("Generalization")
            if not owner:
                break
        return False

    def default_language(self):
        """The language this app is written in, as `en_US`, or `None`.

        Anything built with a `Texts$Text` in it needs this: the translation
        goes under a language code, and the right one is the app's, not the
        builder's. Returns `None` rather than guessing when the settings unit
        is missing, so a caller can refuse instead of writing a text nobody
        will ever see.
        """
        for _, document in self.documents(SETTINGS_TYPE):
            code = document.get("DefaultLanguageCode")
            if code:
                return code
        return None

    def children(self, unit_id):
        """The units this one contains, directly."""
        return list(self._children.get(unit_id, ()))

    def module_id(self, module):
        """The unit id of a module, by name."""
        for unit_id, _ in self.documents(MODULE_TYPE):
            if self.name_of(unit_id) == module:
                return unit_id
        return None

    def container_id(self, module, folder_path=None):
        """Where a new document would go: a module, or a folder inside it.

        `folder_path` is as a person says it - `"MyFeature"`, or
        `"MyFeature/Inner"` for one nested in another. Raises naming what it
        found rather than returning `None`, because the two failures a caller
        has to tell apart are "no such module" and "no such folder in it".
        """
        unit_id = self.module_id(module)
        if unit_id is None:
            raise ValueError(
                f"No module named {module!r} in this app. It has: "
                f"{', '.join(sorted(self.module_names))}"
            )
        if not folder_path:
            return unit_id
        for step in str(folder_path).replace("\\", "/").split("/"):
            if not step:
                continue
            found = None
            for child in self.children(unit_id):
                if (self.type_of(child) == FOLDER_TYPE
                        and self.name_of(child) == step):
                    found = child
                    break
            if found is None:
                siblings = [self.name_of(c) for c in self.children(unit_id)
                            if self.type_of(c) == FOLDER_TYPE]
                raise ValueError(
                    f"No folder named {step!r} under {module}"
                    f"{'/' + folder_path if folder_path != step else ''}. "
                    f"Folders there: {', '.join(sorted(siblings)) or '<none>'}"
                )
            unit_id = found
        return unit_id

    def documents(self, unit_type=None):
        """Yield `(unit_id, document)`, optionally filtered by `$Type`."""
        for unit_id, document in self.units.items():
            if unit_type is None or self.type_of(unit_id) == unit_type:
                yield unit_id, document

    # --------------------------------------------------------------- names --

    def _build_name_index(self):
        index = empty_index()
        for unit_id, document in self.units.items():
            if self.type_of(unit_id) == MODULE_TYPE:
                self.module_names.add(self.name_of(unit_id))
                continue
            module = self.module_of(unit_id)
            if module:
                index_names(document, module, index)
        self.names = index

    def resolve(self, value, kind):
        """Does this qualified name point at something that exists?

        `member` (`Module.Entity.Member`) resolves on the **entity**, not on
        the member. Members inherited from `System.$Entity` - `createdDate`,
        `changedDate`, `owner`, `changedBy` - are not listed in the entity's
        `Attributes`, so checking the member gives a false negative on a
        perfectly live reference. Measured: an operation that skipped such
        references left four of them behind on an entity that had been renamed,
        and only a comparison against what Studio Pro produced caught it.
        """
        if kind == "member":
            return value.rsplit(".", 1)[0] in self.names["entity"]
        return value in self.names[kind]

    def resolves_reference(self, key, value):
        """Whether a leaf that *is* a reference points at something live.

        Returns `None` for a key that does not hold a qualified name, which is
        different from `False` - callers that treat the two the same will skip
        every caption in the model.
        """
        kind = REFERENCE_KEYS.get(key)
        if kind is None:
            return None
        return self.resolve(value, kind)
