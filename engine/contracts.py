"""The published contract: JSON structures, and the mappings over them.

Split from the things that *run* - microflows, REST services - along the line
Mendix itself draws. A structure says what the JSON looks like; a mapping says
which entity and which attribute each piece of it binds to. Together they are
what a caller outside the app sees, which is why nothing here invents a name:
every exposed name is derived from the key it is built from, by one rule.

**A structure and the mappings over it have to agree leaf for leaf.** Same
`Path`, same `ExposedName`, same primitive. A mapping whose `JsonPath` is one
character off its structure is not an error Mendix reports - it is a mapping
that exports nothing through that leaf. That is why `schema_structure` and the
two mapping builders all walk the same `Obj` tree instead of being written
separately: one description, three documents, no drift.

Everything here is a builder. Nothing writes.
"""

import copy
import json
from collections import OrderedDict

from engine.documents import objects
from engine.shapes import DATA_TYPE, M_MAPPING, doc, lst, t_unknown

# What Studio Pro names the object sitting inside a root-level array, measured
# on a structure and the two mappings over it that the IDE wrote.
ROOT_ITEM_NAME = "JsonObject"

# How a Python value's type shows up in a structure built from a sample.
PRIMITIVE = {str: "String", bool: "Boolean", int: "Integer", float: "Decimal",
             type(None): "Unknown"}


# --------------------------------------------------------------------------
# A schema that describes the JSON and its binding to the model at once
# --------------------------------------------------------------------------

class Attr:
    """One JSON value bound to one entity attribute."""

    def __init__(self, attribute, primitive, sample):
        self.attribute = attribute
        self.primitive = primitive
        self.sample = sample


class Obj:
    """One JSON object bound to one entity.

    `association` is how this object is reached from its parent; the root has
    none. `fields` maps the JSON key to an `Attr`, an `Obj` or a `ListOf`, and
    its order is the order the keys appear in - which is the order the
    structure and both mappings will carry.
    """

    def __init__(self, entity, fields, association=None):
        self.entity = entity
        self.fields = fields
        self.association = association


class ListOf:
    """A JSON array of objects, reached through the child's association."""

    def __init__(self, item, item_name=None):
        self.item = item
        self.item_name = item_name


# The primitives a mapping can carry, which is narrower than the ones a
# structure can hold: a mapping binds its leaf to a value type, and only these
# four have one that has been read back from a unit Studio Pro wrote. A
# sample payload with a float in it produces a structure saying `Decimal`,
# and a mapping over that leaf has nothing to bind it to - see `_map_value`.
SAMPLE_FOR = {"String": "text", "Integer": 0, "Boolean": False,
              "DateTime": "2026-01-01T00:00:00"}


def schema_from_json(node, path="schema"):
    """An `Obj` tree from the plain-JSON form a caller can write and read.

        {"entity": "MyModule.MyEntity",
         "fields": {
           "name":  {"attribute": "Name", "type": "String"},
           "lines": {"list": {"entity": "MyModule.MyLine",
                              "association": "MyModule.MyLine_MyEntity",
                              "fields": {...}}}}}

    An attribute may be named short - `"Name"` - and is qualified against the
    entity it sits under, because repeating the entity on every leaf is how a
    mapping ends up binding one field to another entity's attribute without
    anybody noticing. Give it a qualified name and it is taken as written.

    `sample` is what Studio Pro shows in the editor and what the mapping
    stores as `OriginalValue`; it is derived from the type when not given,
    because a plausible value carries no information and asking for one on
    every leaf is noise.
    """
    if not isinstance(node, dict):
        raise ValueError(f"{path} should be an object, and is a "
                         f"{type(node).__name__}")
    entity = node.get("entity")
    if not entity:
        raise ValueError(f"{path} needs an 'entity' - the entity this JSON "
                         f"object binds to, as MyModule.MyEntity")
    fields = node.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise ValueError(f"{path} needs 'fields', an object of JSON key to "
                         f"what it binds to")

    built = {}
    for key, field in fields.items():
        where = f"{path}.fields.{key}"
        if not isinstance(field, dict):
            raise ValueError(f"{where} should be an object")
        if "list" in field:
            built[key] = ListOf(schema_from_json(field["list"],
                                                 f"{where}.list"),
                                item_name=field.get("item_name"))
        elif "fields" in field or "entity" in field:
            built[key] = schema_from_json(field, where)
        elif "attribute" in field:
            primitive = field.get("type", "String")
            if primitive not in SAMPLE_FOR:
                raise ValueError(
                    f"{where} has type {primitive!r}; the primitives a "
                    f"contract carries are {', '.join(sorted(SAMPLE_FOR))}")
            attribute = field["attribute"]
            if "." not in attribute:
                attribute = f"{entity}.{attribute}"
            built[key] = Attr(attribute, primitive,
                              field.get("sample", SAMPLE_FOR[primitive]))
        else:
            raise ValueError(
                f"{where} says nothing about what it binds to: give it an "
                f"'attribute' for a value, 'fields' for a nested object, or "
                f"'list' for an array")
    return Obj(entity, built, association=node.get("association"))


def _sample(node):
    if isinstance(node, Attr):
        return node.sample
    if isinstance(node, ListOf):
        return [_sample(node.item)]
    return OrderedDict((key, _sample(value))
                       for key, value in node.fields.items())


def _expose(name):
    """The published name for a JSON key: the key, first letter upper-cased.

    Studio Pro's own rule, and it stays here rather than being an argument
    because an exposed name that drifts from the key it describes is a
    contract nobody can read against the payload.
    """
    return name[:1].upper() + name[1:] if name else name


def _item_name(key, node):
    return node.item_name or f"{_expose(key)}Item"


# --------------------------------------------------------------------------
# JSON structures
# --------------------------------------------------------------------------

def _element(path, element_type, primitive, exposed, children,
             min_occurs, max_occurs, original):
    return doc(
        "JsonStructures$JsonElement",
        Children=lst(M_MAPPING, children),
        ElementType=element_type,
        ErrorMessage="",
        ExposedItemName="",
        ExposedName=exposed,
        FractionDigits=-1,
        IsDefaultType=False,
        MaxLength=0 if primitive == "String" else -1,
        MaxOccurs=max_occurs,
        MinOccurs=min_occurs,
        Nillable=True,
        OriginalValue=original,
        Path=path,
        PrimitiveType=primitive,
        TotalDigits=-1,
        WarningMessage="",
    )


def _struct_node(value, path, exposed, min_occurs, max_occurs, primitives):
    if isinstance(value, dict):
        children = [
            _struct_node(child, f"{path}|{key}", _expose(key), 0, 1, primitives)
            for key, child in value.items()
        ]
        return _element(path, "Object", "Unknown", exposed, children,
                        min_occurs, max_occurs, "")
    if isinstance(value, list):
        inner = _struct_node(value[0], f"{path}|(Object)",
                             f"{exposed}Item", 0, -1, primitives)
        return _element(path, "Array", "Unknown", exposed, [inner],
                        min_occurs, 1, "")
    primitive = primitives.get(path) or PRIMITIVE[type(value)]
    return _element(path, "Value", primitive, exposed, [], min_occurs,
                    max_occurs, json.dumps(value, ensure_ascii=False))


def json_structure(name, sample, primitives=None, _id=None):
    """A `JsonStructures$JsonStructure` built from a sample payload.

    `primitives` overrides the type inferred from the sample, keyed by the
    element's `Path`. The one case that needs it is a date: it arrives as a
    string and Studio Pro only tells it from one by sniffing the format, so a
    structure built from a sample calls it a String unless told otherwise.
    """
    root_path = "(Object)" if isinstance(sample, dict) else "(Array)"
    root = _struct_node(sample, root_path, "Root", 1, 1, primitives or {})
    return doc(
        "JsonStructures$JsonStructure",
        _id=_id,
        Documentation="",
        Elements=lst(M_MAPPING, [root]),
        Excluded=False,
        ExportLevel="Hidden",
        JsonSnippet=json.dumps(sample, indent=2, ensure_ascii=False),
        Name=name,
    )


def _struct_from_schema(node, path, exposed, min_occurs, max_occurs):
    """The `JsonElement` tree for a schema, walked the way a mapping is."""
    children = []
    for key, child in node.fields.items():
        child_path = f"{path}|{key}"
        if isinstance(child, Attr):
            children.append(_element(
                child_path, "Value", child.primitive, _expose(key), [], 0, 1,
                json.dumps(child.sample, ensure_ascii=False)))
        elif isinstance(child, ListOf):
            inner = _struct_from_schema(
                child.item, f"{child_path}|(Object)",
                _item_name(key, child), 0, -1)
            children.append(_element(child_path, "Array", "Unknown",
                                     _expose(key), [inner], 0, 1, ""))
        else:
            children.append(_struct_from_schema(child, child_path,
                                                _expose(key), 0, 1))
    return _element(path, "Object", "Unknown", exposed, children,
                    min_occurs, max_occurs, "")


def schema_structure(name, schema, as_array=False, _id=None):
    """The `JsonStructures$JsonStructure` for an `Obj` schema.

    The sample payload Studio Pro shows in the editor is generated from the
    same tree, so the snippet and the elements cannot disagree.
    """
    if as_array:
        inner = _struct_from_schema(schema, "(Array)|(Object)",
                                    ROOT_ITEM_NAME, 0, -1)
        root = _element("(Array)", "Array", "Unknown", "Root", [inner], 1, 1, "")
        sample = [_sample(schema)]
    else:
        root = _struct_from_schema(schema, "(Object)", "Root", 1, 1)
        sample = _sample(schema)
    return doc(
        "JsonStructures$JsonStructure",
        _id=_id,
        Documentation="",
        Elements=lst(M_MAPPING, [root]),
        Excluded=False,
        ExportLevel="Hidden",
        JsonSnippet=json.dumps(sample, indent=2, ensure_ascii=False),
        Name=name,
    )


# --------------------------------------------------------------------------
# Reading one back, and rewriting one in place
#
# The builders above make a document. These three are for a structure that is
# already on disk and is about to change shape, which is a different problem:
# the thing at risk is not this document but the mappings declared over it.
# --------------------------------------------------------------------------

def bindings(schema, found=None):
    """`(kind, qualified name)` for everything a schema claims to bind to.

    Lives here rather than in the tool that first needed it because two tools
    need it now - one creating a contract and one reshaping a structure that
    already has mappings over it - and a second copy of this walk is a second
    thing to forget to extend when the schema grows a key.
    """
    found = [] if found is None else found
    entity = schema.get("entity")
    if entity:
        found.append(("entity", entity))
    for field in (schema.get("fields") or {}).values():
        if not isinstance(field, dict):
            continue
        if "list" in field and isinstance(field["list"], dict):
            bindings(field["list"], found)
        elif "fields" in field or "entity" in field:
            bindings(field, found)
        elif "attribute" in field:
            attribute = field["attribute"]
            if "." not in attribute:
                attribute = f"{entity}.{attribute}"
            found.append(("member", attribute))
        if field.get("association"):
            found.append(("association", field["association"]))
    if schema.get("association"):
        found.append(("association", schema["association"]))
    return found


def element_paths(document):
    """Every `Path` a `JsonStructure` offers, root and children alike."""
    found = set()

    def walk(elements):
        for element in objects(elements):
            found.add(element.get("Path"))
            walk(element.get("Children") or [])

    walk(document.get("Elements") or [])
    return found


def mapping_paths(document):
    """Every `JsonPath` an export or import mapping reads from a structure.

    The same tree one level over: a mapping's elements carry `JsonPath` where
    a structure's carry `Path`, and the two are meant to be the same strings.
    Measured over 99 mappings of two real apps - every path of every mapping
    is a path its structure has, with no exception - which is what makes
    "this path is about to stop existing" a thing worth refusing on rather
    than a shape the model is already full of.
    """
    found = set()

    def walk(elements):
        for element in objects(elements):
            found.add(element.get("JsonPath"))
            walk(element.get("Children") or [])

    walk(document.get("Elements") or [])
    return {path for path in found if path}


def replace_elements(document, built):
    """Put a freshly built structure's shape into a copy of the one on disk.

    Only `Elements` and `JsonSnippet` move across. `Name`, `Documentation`,
    `Excluded` and `ExportLevel` are the document's own and are not part of
    what a schema describes; the root `$ID` is the unit's identity and
    swapping it would be a different unit under the same file name.

    **By assigning those two keys, rather than by returning the built
    document.** 33 structures of one real app carry their keys in an order
    today's Studio Pro does not write - `Name` first - and handing back the
    freshly built one would silently reorder them, which changes every byte
    of the unit for a reason nobody asked for and cannot be reviewed in a
    binary diff.
    """
    document = copy.deepcopy(document)
    before = element_paths(document)
    document["Elements"] = built["Elements"]
    document["JsonSnippet"] = built["JsonSnippet"]
    after = element_paths(document)
    gone = sorted(path for path in before - after if path)
    added = sorted(path for path in after - before if path)
    changes = [f"the structure now has {len(after)} element(s), was "
               f"{len(before)}"]
    if gone:
        changes.append(f"paths no longer in the structure: "
                       f"{', '.join(gone[:8])}"
                       f"{', ...' if len(gone) > 8 else ''}")
    if added:
        changes.append(f"paths new to the structure: {', '.join(added[:8])}"
                       f"{', ...' if len(added) > 8 else ''}")
    return document, changes


# --------------------------------------------------------------------------
# Export and import mappings
# --------------------------------------------------------------------------

def _map_value(kind, path, exposed, attribute, primitive, sample, is_key):
    """A `ValueMappingElement`: one JSON leaf bound to one attribute.

    It carries neither `Children` nor `Association`, measured on an import and
    an export mapping over the same structure, both written by Studio Pro.

    The primitive has to be one with a value type behind it. A structure built
    from a sample can infer `Decimal` from a float, and a mapping over that
    leaf has nothing to bind it to - which would be a `KeyError` from inside
    the encoder rather than a sentence about the payload.
    """
    if primitive not in DATA_TYPE:
        raise ValueError(
            f"A mapping leaf cannot be {primitive!r}: there is no measured "
            f"value type for it. The ones a mapping carries are "
            f"{', '.join(sorted(DATA_TYPE))}. If this came from a sample "
            f"payload, the number in it was read as a {primitive}."
        )
    return doc(
        f"{kind}Mappings$ValueMappingElement",
        Attribute=attribute,
        Converter="",
        Documentation="",
        ElementType="Value",
        ExposedName=exposed,
        FractionDigits=-1,
        IsContent=False,
        IsKey=is_key,
        IsXmlAttribute=False,
        JsonPath=path,
        MaxLength=0 if primitive == "String" else -1,
        MaxOccurs=1,
        MinOccurs=0,
        Nillable=True,
        OriginalValue=json.dumps(sample, ensure_ascii=False),
        TotalDigits=-1,
        Type=DATA_TYPE[primitive](),
        XmlPath="",
        XmlPrimitiveType=primitive,
    )


def _map_element(kind, element_type, path, exposed, entity, association,
                 handling, backup, min_occurs, max_occurs, children):
    return doc(
        f"{kind}Mappings$ObjectMappingElement",
        Association=association,
        Children=lst(M_MAPPING, children),
        CustomHandlerCall=None,
        Documentation="",
        ElementType=element_type,
        Entity=entity,
        ExposedName=exposed,
        IsDefaultType=False,
        JsonPath=path,
        MaxOccurs=max_occurs,
        MinOccurs=min_occurs,
        Nillable=True,
        ObjectHandling=handling,
        ObjectHandlingBackup=backup,
        ObjectHandlingBackupAllowOverride=False,
        XmlPath="",
    )


def _map_object(kind, node, path, exposed, min_occurs, max_occurs,
                handling, backup, keys):
    """One object element and everything under it.

    🔑 **The two kinds disagree about arrays, and the rule is measured rather
    than reasoned.** An **export** mapping gives every JSON array an element of
    its own - the array's path, no entity, no association, `ObjectHandling`
    `Find` - with the mapped object below it at `...|(Object)`. An **import**
    mapping gives it none; its object sits straight at the array's own
    `...|(Object)`. Measured on four mappings Studio Pro wrote in one app, two
    of each kind.

    ⚠️ A mapping over an **XML** schema looks like a counter-example and is
    not: XML has no array level to represent, so there is nothing for the extra
    element to stand for. Reading the JSON rule off one of those is what
    produced `CE5015` - *"there is no child mapping matching schema element
    '(Object)'"* - on 2026-11-29.
    """
    children = []
    for key, child in node.fields.items():
        child_path = f"{path}|{key}"
        if isinstance(child, Attr):
            children.append(_map_value(kind, child_path, _expose(key),
                                       child.attribute, child.primitive,
                                       child.sample, key in keys))
        elif isinstance(child, ListOf):
            item = _map_object(
                kind, child.item, f"{child_path}|(Object)",
                _item_name(key, child), 0, -1,
                "Find" if kind == "Export" else "Create", backup, keys)
            children.append(item if kind == "Import" else _map_element(
                kind, "Array", child_path, _expose(key), "", "",
                "Find", "Error", 0, 1, [item]))
        else:
            children.append(_map_object(
                kind, child, child_path, _expose(key), 0, 1,
                "Find" if kind == "Export" else "Create", backup, keys))

    return _map_element(kind, "Object", path, exposed, node.entity,
                        node.association or "", handling, backup,
                        min_occurs, max_occurs, children)


def _map_root(kind, schema, as_array, handling, backup, keys):
    """The root element of a mapping.

    The same disagreement as above, at the top: over a list payload an export
    mapping wraps its root object in an `Array` element and an import mapping
    over the *same* structure does not - its root is the object itself, at
    `(Array)|(Object)`. Both were written by Studio Pro, in one module, over
    one entity.
    """
    path = "(Array)|(Object)" if as_array else "(Object)"
    root = _map_object(kind, schema, path,
                       ROOT_ITEM_NAME if as_array else "Root",
                       0 if as_array else 1, -1 if as_array else 1,
                       handling, backup, keys)
    if not as_array or kind == "Import":
        return root
    return _map_element(kind, "Array", "(Array)", "Root", "", "",
                        "Find", "Error", 1, 1, [root])


def export_mapping(name, structure_qname, schema, as_array=False, _id=None):
    """An `ExportMappings$ExportMapping` over `schema`.

    The root object is handled as `Parameter` - the microflow hands the object
    in - and everything below it as `Find`, which is what Studio Pro writes for
    an object reached through an association.
    """
    root = _map_root("Export", schema, as_array, "Parameter", "Error", ())
    return doc(
        "ExportMappings$ExportMapping",
        _id=_id,
        Documentation="",
        Elements=lst(M_MAPPING, [root]),
        Excluded=False,
        ExportLevel="Hidden",
        IsHeaderParameter=False,
        JsonStructure=structure_qname,
        MappingSourceReference=None,
        MessageDefinition="",
        Name=name,
        NullValueOption="LeaveOutElement",
        OperationName="",
        ParameterName="",
        PublicName="",
        ServiceName="",
        WsdlFile="",
        XmlSchema="",
        XsdRootElementName="",
    )


def import_mapping(name, structure_qname, schema, keys=(), as_array=False,
                   _id=None):
    """An `ImportMappings$ImportMapping` over `schema`.

    `keys` are the JSON keys that identify an existing object, and naming any
    makes the root `Find` with `Create` as its fallback - which turns a POST
    into an **upsert**: posting the same key twice updates one row instead of
    making a second. That is a behaviour change, not a detail, so `keys` is
    explicit and empty by default.

    🔑 An enumeration needs no `Converter` here: an import mapping matches the
    enumeration value by name on its own.
    """
    root = _map_root("Import", schema, as_array,
                     "Find" if keys else "Create", "Create", keys)
    return doc(
        "ImportMappings$ImportMapping",
        _id=_id,
        Documentation="",
        Elements=lst(M_MAPPING, [root]),
        Excluded=False,
        ExportLevel="Hidden",
        JsonStructure=structure_qname,
        MappingSourceReference=None,
        MessageDefinition="",
        Name=name,
        OperationName="",
        ParameterType=t_unknown(),
        PublicName="",
        ServiceName="",
        UseSubtransactionsForMicroflows=False,
        WsdlFile="",
        XmlSchema="",
        XsdRootElementName="",
    )
