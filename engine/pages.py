"""A form's widget tree: naming one widget, and changing what it says.

The sibling of `microflows`, for the other half of a Mendix app. A form here
is a Page, a Snippet, a Layout, a PageTemplate or a BuildingBlock - the unit
types whose contents are a tree of widgets rather than a graph of activities.

**A widget has a name, and that is the whole difference.** Editing a microflow
needed machinery to say which node an operation means, because a node of a
microflow carries no name and the step number the mapper prints is a second
implementation of a numbering that can drift. A widget carries `Name`, Studio
Pro keeps it unique within the form, and the Mendix client publishes it as the
CSS class `mx-name-<name>`. So the selector this module wants already exists in
the model, authored by whoever drew the screen:

    {"name": "container42"}

Everything else here is for the widget that has no useful name, or for naming
one before you know it: `{"widget": "DataView"}`, `{"class": "breadcrumb"}`,
`{"id": "<uuid>"}`. They compose, and `select` refuses on none and on several
rather than taking the first - picking the first of several would make an edit
whose target depends on list order, and list order is the one thing about a
screen that no reviewer sees.

🔑 **The `$Type` in the blob is not the one the mapper prints.** The mapper
normalises the prefix to `Pages$`; the blob says `Forms$`. Worse, the field
names differ too - a snippet call reads `FormCall.Form` in the blob and prints
as `snippetCall.snippet`. Building against what the mapper shows produces a
unit that encodes cleanly and refers to nothing. Every shape below was read
back out of a `.mxunit` Studio Pro wrote; see `docs/editing-a-page.md` for the
captures and the unit each came from.

The selector vocabulary is the `$Type` itself, minus the `Forms$` prefix, and
not a table of friendly words. A hand-made table is a second name for every
widget in the metamodel, and a second name is a thing that drifts from the
first one without failing: it would resolve to a different widget and report
success. The blob's own word costs nothing and cannot drift.
"""

import copy

from engine.documents import objects
from engine.shapes import M_FLOWS, M_WIDGETS, as_str, doc, lst

FORM_TYPES = ("Forms$Page", "Forms$Snippet", "Forms$Layout",
              "Forms$PageTemplate", "Forms$BuildingBlock")

PREFIX = "Forms$"

# Widgets whose `$Type` does not start with `Forms$`. One entry, and it is
# named rather than prefix-matched - see `widget_word`.
OTHER_WIDGET_TYPES = {"CustomWidgets$CustomWidget": "CustomWidget"}

SELECTOR_KEYS = ("name", "id", "widget", "class")

# The client actions that name something, and the key each one names it under.
#
# 🔑 `Forms$`, not `Pages$`. The mapper normalises the prefix and prints
# `Pages$CallNanoflowClientAction` with a lowercase `nanoflow`; the blob holds
# `Forms$CallNanoflowClientAction` with `Nanoflow`. Building against the
# mapper's reading produces a unit that encodes cleanly and refers to nothing.
#
# `Forms$NoAction` is deliberately absent: it is the placeholder an unset event
# holds, measured at 58,263 against 275 real calls in one app, and treating it
# as an action is what makes "the property with an action" name half a widget.
ACTION_TARGETS = {
    "Forms$CallNanoflowClientAction": "Nanoflow",
    "Forms$MicroflowAction": "Microflow",
    "Forms$FormAction": "Form",
}


# --------------------------------------------------------------------------
# Reading the tree
# --------------------------------------------------------------------------

def is_form(document):
    """Whether this unit is one whose contents are a widget tree."""
    return document.get("$Type") in FORM_TYPES


def widget_word(node):
    """The word a selector uses for this node: its `$Type` without `Forms$`.

    `Forms$DataView` answers `DataView`. A node from another vocabulary -
    `DomainModels$EntityRefStep`, `Texts$Translation` - answers `""`, which is
    what keeps `{"widget": ...}` from ever naming one.

    🔴 **`CustomWidgets$CustomWidget` is a widget too, and the prefix rule
    alone misses it.** A pluggable widget is most of a modern Mendix screen -
    2,685 of them in one real app, every combobox and data grid among them -
    and reading only `Forms$` made `select` answer "the form holds: " with an
    empty list on a page full of them.
    ⚠️ It is listed one type at a time rather than by accepting the
    `CustomWidgets$` prefix, because `CustomWidgets$WidgetProperty` sits in a
    list as well: taking the prefix would make every *property* of every
    pluggable widget answer `{"widget": ...}`, which is the same kind of wrong
    the `Forms$` note below describes.
    """
    kind = node.get("$Type", "")
    if kind in OTHER_WIDGET_TYPES:
        return OTHER_WIDGET_TYPES[kind]
    return kind[len(PREFIX):] if kind.startswith(PREFIX) else ""


def name_of(node):
    """The authored name of a widget, or `''`."""
    return node.get("Name") or ""


def class_of(node):
    """The CSS classes on a widget, or `''`.

    They live one level down, on `Appearance`, which is why a plain
    `node.get("Class")` finds nothing on every widget in the model.
    """
    appearance = node.get("Appearance")
    if isinstance(appearance, dict):
        return appearance.get("Class") or ""
    return ""


def widgets(document, node=None, container=None):
    """`[(widget, container)]` for every widget in the tree, depth first.

    `container` is the live list the widget sits in, which is what an
    operation that inserts or replaces needs.

    🔑 **A widget is a `Forms$` object that is an element of a list.** That is
    the discriminator, and it is structural rather than a list of types,
    because the type prefix alone does not separate them: `Forms$Appearance`,
    `Forms$DataViewSource`, `Forms$SnippetCall` and
    `Forms$ConditionalVisibilitySettings` all share it and none of them is a
    widget. What tells them apart is where they hang - a widget sits in
    `Widgets`, `FooterWidgets`, `Rows`, `Columns`; the rest hang off a named
    field of the widget they belong to. Taking the prefix on its own listed
    every appearance and every visibility setting as a candidate, which is
    the kind of wrong that makes a refusal unreadable rather than failing.
    """
    found = []
    node = document if node is None else node
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("$ID", "$Type"):
                continue
            if isinstance(value, list):
                for item in objects(value):
                    if widget_word(item):
                        found.append((item, value))
                    found.extend(widgets(document, item, value))
            elif isinstance(value, dict):
                found.extend(widgets(document, value, None))
    return found


def describe(node):
    """One readable line for a widget, for the refusal that lists them."""
    word = widget_word(node) or node.get("$Type", "?")
    name = name_of(node)
    classes = class_of(node)
    out = word
    if name:
        out += f" #{name}"
    if classes:
        out += f" .{classes.replace(' ', ' .')}"
    return out


def select(document, where):
    """`(widget, container)` for the one widget a selector names.

    Refuses on none and on several, listing what is there either way, for the
    reason the microflow engine gives: the first of several matches is a
    target chosen by list order.
    """
    if not isinstance(where, dict) or not where:
        raise ValueError(
            "A selector is an object naming the widget to edit, such as "
            f"{{'name': 'container42'}}. Keys: {', '.join(SELECTOR_KEYS)}.")
    unknown = sorted(set(where) - set(SELECTOR_KEYS))
    if unknown:
        raise ValueError(
            f"Unknown selector key(s): {', '.join(unknown)}. "
            f"Keys: {', '.join(SELECTOR_KEYS)}.")

    candidates = widgets(document)
    if "id" in where:
        wanted = str(where["id"]).lower()
        candidates = [(n, c) for n, c in candidates
                      if as_str(n["$ID"]).lower() == wanted]
    if "name" in where:
        candidates = [(n, c) for n, c in candidates
                      if name_of(n) == where["name"]]
    if "widget" in where:
        wanted = str(where["widget"]).lower()
        candidates = [(n, c) for n, c in candidates
                      if widget_word(n).lower() == wanted]
    if "class" in where:
        wanted = str(where["class"])
        candidates = [(n, c) for n, c in candidates
                      if wanted in class_of(n).split()
                      or wanted == class_of(n)]

    if len(candidates) == 1:
        return candidates[0]
    listing = "; ".join(
        f"{describe(node)} [{as_str(node['$ID'])}]"
        for node, _ in (candidates or widgets(document)))
    if not candidates:
        raise ValueError(
            f"No widget matches {where!r}. The form holds: {listing}")
    raise ValueError(
        f"{len(candidates)} widgets match {where!r}, and an edit names one. "
        f"Add 'name' or 'id' to tell them apart: {listing}")


# --------------------------------------------------------------------------
# Building
#
# Captured, field for field, from units Studio Pro wrote. A field left out of
# one of these is not a default the loader fills in: it is a key the IDE
# writes and this one does not, and the unit that results differs from an
# authored one in a way no consistency check reports.
# --------------------------------------------------------------------------

def page_variable(page_parameter="", snippet_parameter="", widget="",
                  local_variable=""):
    """Where a data source takes its starting object from.

    The four are mutually exclusive and all four keys are written whichever
    one is used - captured from a real snippet that fills `SnippetParameter`
    and writes the other three empty.
    """
    return doc("Forms$PageVariable",
               LocalVariable=local_variable,
               PageParameter=page_parameter,
               SnippetParameter=snippet_parameter,
               UseAllPages=False,
               Widget=widget)


def entity_ref(steps):
    """A path across associations.

    `steps` is `[(association, destination entity)]`, in order. An empty list
    is not written as an `IndirectEntityRef` with no steps - that is a path
    that goes nowhere - so callers that mean "the context object" pass `None`
    for the whole ref instead.
    """
    if not steps:
        raise ValueError("An entity ref with no steps names no object.")
    return doc("DomainModels$IndirectEntityRef",
               Steps=lst(M_WIDGETS, [
                   doc("DomainModels$EntityRefStep",
                       Association=association,
                       DestinationEntity=destination)
                   for association, destination in steps]))


def appearance(css_class=""):
    return doc("Forms$Appearance",
               Class=css_class,
               DesignProperties=lst(M_FLOWS),
               DynamicClasses="",
               Style="")


def empty_text():
    return doc("Texts$Text", Items=lst(M_FLOWS))


def data_view(source_variable, steps, name, child, css_class=""):
    """A data view reading one object across an association.

    Captured from a real page: a data view reading one object across an
    association and wrapping a snippet call, which is the shape that hands a
    snippet its parameter from the surrounding context.
    """
    return doc("Forms$DataView",
               Appearance=appearance(css_class),
               ConditionalEditabilitySettings=None,
               ConditionalVisibilitySettings=None,
               DataSource=doc("Forms$DataViewSource",
                              EntityRef=entity_ref(steps),
                              ForceFullObjects=False,
                              SourceVariable=source_variable),
               Editability="Always",
               FooterWidgets=lst(M_WIDGETS),
               LabelWidth=0,
               Name=name,
               NoEntityMessage=empty_text(),
               ReadOnlyStyle="Control",
               ShowFooter=True,
               TabIndex=0,
               Widgets=lst(M_WIDGETS, [child]))


# --------------------------------------------------------------------------
# Operations
#
# Each is a pure function from one decoded document to another, paired with
# the readable lines that are the only reviewable diff a binary unit has.
# Not calling `storage.write_unit` is the dry run.
# --------------------------------------------------------------------------

def set_visibility(document, where, roles=None, expression=None):
    """Who sees a widget, or under what condition.

    The two are alternatives in one object, not two objects: Mendix keeps
    `ModuleRoles` and `Expression` side by side in a single
    `ConditionalVisibilitySettings` and reads whichever is filled. So
    switching a widget from by-role to by-expression means writing both -
    the new expression **and** an empty role list - and writing only one
    leaves a widget that is still gated on the roles nobody meant to keep.

    `roles=[]` with `expression=None` clears the condition entirely, which is
    how a widget goes back to always visible.
    """
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    if roles is None and expression is None:
        raise ValueError(
            "set_visibility needs 'roles' or 'expression'. Pass roles=[] to "
            "make the widget always visible.")

    settings = node.get("ConditionalVisibilitySettings")
    before = _visibility_text(settings)

    if roles == [] and not expression:
        node["ConditionalVisibilitySettings"] = None
        return document, [
            f"Visibility of {describe(node)}: {before} -> always visible"]

    if not isinstance(settings, dict):
        settings = doc("Forms$ConditionalVisibilitySettings",
                       Attribute="",
                       Conditions=lst(M_WIDGETS),
                       Expression="",
                       IgnoreSecurity=False,
                       ModuleRoles=lst(M_FLOWS),
                       SourceVariable=None)
        node["ConditionalVisibilitySettings"] = settings

    if expression is not None:
        settings["Expression"] = expression
        settings["ModuleRoles"] = lst(M_FLOWS)
    if roles is not None:
        settings["ModuleRoles"] = lst(M_FLOWS, list(roles))
        if roles:
            settings["Expression"] = ""

    after = _visibility_text(settings)
    return document, [
        f"Visibility of {describe(node)}: {before} -> {after}"]


def _visibility_text(settings):
    """A condition as one short phrase, for a change line."""
    if not isinstance(settings, dict):
        return "always visible"
    roles = objects_or_strings(settings.get("ModuleRoles"))
    expression = settings.get("Expression") or ""
    if roles:
        return f"role in ({', '.join(roles)})"
    if expression:
        return f"expression {expression!r}"
    return "always visible"


def objects_or_strings(items):
    """The elements of a `.mxunit` list that are not its marker."""
    if not isinstance(items, list):
        return []
    return [item for item in items[1:]]


def set_snippet_call(document, where, snippet):
    """Which snippet a snippet call widget calls.

    🔑 The field is `FormCall.Form`, not `snippetCall.snippet`: the second is
    the mapper's reading of the first, and writing it adds a key Mendix never
    looks at while leaving the call pointed where it was.

    A snippet's parameter can be satisfied two ways, and the difference
    decides whether pointing a call at a different snippet is the whole edit
    or half of it. Measured on one page: of four calls, two carry a
    `Forms$SnippetParameterMapping` naming `<Module>.<Snippet>.<Parameter>`
    and binding it to a `Forms$PageVariable`; two carry none and take the
    object from the data view around them.

    🔑 A mapping names a **variable** - a page parameter, a snippet
    parameter, a widget - and never a path. So a parameter that has to be
    reached across an association cannot be passed as an argument at all,
    and the edit needs `wrap_in_dataview` as well. That is not a style
    choice between the two forms: it is the only one available.
    """
    document = copy.deepcopy(document)
    node, _ = select(document, where)
    call = node.get("FormCall")
    if not isinstance(call, dict):
        raise ValueError(
            f"{describe(node)} is not a snippet call: it has no FormCall. "
            "Select a Forms$SnippetCallWidget.")
    before = call.get("Form", "")
    call["Form"] = snippet
    return document, [
        f"Snippet call on {describe(node)}: {before!r} -> {snippet!r}"]


def repoint_action(document, where, call_from, call_to):
    """Make an event on one widget call something else.

    **The address is the call that is already there, and that is a measured
    decision rather than a fallback.** The obvious address would be the event's
    name - "the onChange of this combobox" - and on a pluggable widget there is
    nothing to say it with. Measured across the 2,685 custom widgets of one
    real app:

    - an event lives in a `CustomWidgets$WidgetProperty`, and **which** event a
      property is comes from the widget's own definition, not from the unit;
    - `TypePointer` does not answer it either: 58,538 properties carry 58,538
      distinct ones, so it identifies the occurrence and not the kind;
    - "the property that has an action" names nothing, because an event left
      unset still holds one - 58,263 `Forms$NoAction` against 275 real calls,
      21 to 71 of them on a single widget.

    What *is* unique is the call: of the 123 widgets in that app with a
    property calling a nanoflow, **123 had exactly one property calling any
    given target** - no collisions. So `call_from` is an address, and on the
    reading that matters it is a better one than a name would be: it refuses
    when the model is not what the caller believed, instead of repointing
    whatever now sits where the name used to.

    🔑 **The action's kind is kept, never switched.** A nanoflow call and a
    microflow call are different `$Type`s carrying different keys, and turning
    one into the other is building a node, not repointing one. Ask for that and
    this refuses rather than writing half of it.

    Nested widgets are not searched: the op edits the widget `where` names and
    nothing under it, so a data view and the button inside it stay separate
    targets.
    """
    document = copy.deepcopy(document)
    node, _ = select(document, where)

    found = [(holder, field, value)
             for holder, field, value in _calls_in(node)
             if value == call_from]
    if not found:
        present = sorted({v for _, _, v in _calls_in(node) if v})
        raise ValueError(
            f"{describe(node)} has no action calling {call_from!r}. "
            + (f"It calls: {', '.join(present)}." if present else
               "It calls nothing at all - every action on it is unset.")
            + " The call already there is how this op names an event, because "
              "a pluggable widget's event carries no name in the unit.")
    if len(found) > 1:
        raise ValueError(
            f"{len(found)} actions on {describe(node)} call {call_from!r}, "
            f"and an edit names one. This does not happen in any of the 123 "
            f"measured cases, so the model here is unusual enough to be worth "
            f"looking at before it is edited.")

    holder, field, _ = found[0]
    holder[field] = call_to
    return document, [
        f"{describe(node)}: {field.lower()} call {call_from!r} -> {call_to!r}"]


def _calls_in(node):
    """`(action, field, target)` for every action this widget itself holds.

    Stops at a nested widget: a data view's subtree holds the buttons inside
    it, and an op that named the data view must not reach them.

    🔑 **"Nested widget" is decided structurally - a `Forms$` object that is an
    element of a list - and not by the type prefix**, which is the same
    discriminator `widgets()` uses and for the same reason. The prefix alone
    says yes to `Forms$CallNanoflowClientAction`, so a guard written on it
    skipped the very node this function exists to find, and the op reported
    that a combobox with an onChange "calls nothing at all".
    """
    def walk(value):
        if isinstance(value, dict):
            kind = value.get("$Type")
            if kind in ACTION_TARGETS:
                yield value, ACTION_TARGETS[kind], value.get(
                    ACTION_TARGETS[kind]) or ""
            for key, child in value.items():
                if key not in ("$ID", "$Type"):
                    yield from walk(child)
        elif isinstance(value, list):
            for item in objects(value):
                if isinstance(item, dict) and widget_word(item):
                    continue          # a widget of its own: a separate target
                yield from walk(item)

    yield from walk(node)


def wrap_in_dataview(document, where, association, destination_entity,
                     page_parameter="", snippet_parameter="", name=None):
    """Put a data view over an association around a widget.

    This is what gives a widget - a snippet call, most often - a context
    object it does not have. The widget is moved inside the new data view in
    the position it already occupied, so nothing around it shifts.

    `page_parameter` or `snippet_parameter` names where the *starting* object
    comes from; the association then steps from there to the object the data
    view reads. Exactly one of the two is required, because a data source
    with neither reads from the enclosing context and that is a different
    shape from this one.
    """
    document = copy.deepcopy(document)
    node, container = select(document, where)
    if container is None:
        raise ValueError(
            f"{describe(node)} is not inside a widget list, so there is no "
            "position to wrap it in. Select a widget that sits in Widgets.")
    if bool(page_parameter) == bool(snippet_parameter):
        raise ValueError(
            "wrap_in_dataview needs exactly one of 'page_parameter' or "
            "'snippet_parameter': it is where the starting object comes "
            "from, and a data source with neither is a different shape.")

    source = page_variable(page_parameter=page_parameter,
                           snippet_parameter=snippet_parameter)
    view = data_view(source, [(association, destination_entity)],
                     name or destination_entity.split(".")[-1], node)
    container[container.index(node)] = view
    start = page_parameter or snippet_parameter
    return document, [
        f"Wrapped {describe(node)} in a data view reading "
        f"${start}/{association} -> {destination_entity}"]
