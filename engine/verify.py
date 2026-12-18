"""Checking what a batch would write, before it writes any of it.

Three questions, none of which Mendix answers cheaply after the fact:

1. does every document round-trip through the encoder, and does any two
   objects inside one claim a single identity - `storage`'s own guards, run
   early rather than at the moment of writing;
2. does every qualified name the batch mentions resolve against the model **as
   it will be** - the one on disk plus what this batch adds;
3. does every microflow hang together - one start, every node reachable, every
   pointer in `Flows` naming a node that exists.

The second is the one that pays for the module. A name that resolves to
nothing is `CE1613`, which `mx check` does find - but finding it afterwards
means unpicking everything already written, and finding it here costs a
second. The expensive case is worse and quieter: a name that resolves to the
*wrong* thing produces no error at all.

This is also the shape `BACKLOG.md` asks for in general - *run every guard
over the whole plan in a dry loop, and open the writing loop only if all of
them pass*. A tool scoped to one document gets atomicity for free and still
wants this, because a document that is internally consistent can still name
something that is not there.

Nothing here writes, and nothing here reads disk: it takes a loaded `Model`
and documents that are already in hand.
"""

from collections import defaultdict

from engine import microflows
from engine import model as model_module
from engine import storage
from engine.documents import objects
from engine.microflows import SEQUENCE_FLOW

# Keys whose value is a qualified name, and what kind of thing it has to name.
#
# ⚠️ This is **not** `model.REFERENCE_KEYS`, and the two are deliberately
# different. That one decides whether a reference is dead, for a rename that
# wants to leave dead ones alone, so a key missing from it is a reference a
# rename rewrites blindly. This one decides whether a reference is *wrong*, so
# a key missing from it is a check not performed. Widening that one changes
# what a rename does to a model; widening this one only ever adds a refusal.
REFERENCE_KINDS = {
    "Entity": "entity",
    "DestinationEntity": "entity",
    "Attribute": "member",
    "Association": "association",
    "AssociationId": "association",
    "Microflow": "microflow",
    "Parameter": "parameter",
    "JavaAction": "document",
    # Measured before adding it, because widening this list can only add
    # refusals and a false one is worse than the check is worth: across two
    # real apps, all 777 `JavaScriptAction` references and every `Parameter`
    # under one of them resolve against the index. A JavaScript action is a
    # unit with a name, so it is in `document`, and its parameters are in
    # `parameter` already - `model.PARAMETERS_IN_LIST` lists its type.
    "JavaScriptAction": "document",
    "JsonStructure": "document",
    "ImportMapping": "document",
    "ExportMapping": "document",
    "Enumeration": "document",
}

# A qualified name whose first part is one of these is not checked: the module
# is part of the runtime or ships from the marketplace, and its contents are
# not rows in this app's `Unit` table, so the index cannot see them and every
# reference into one would be reported as resolving to nothing.
UNINDEXED_MODULES = {"System"}


class Write:
    """One document a batch would put on disk.

    `module` is the module it lives in, which the check needs and the document
    does not carry - containment is in the `.mpr`. `before` is the document as
    it is today, for an edit, and `None` for something being created.

    That `before` is what keeps the check from refusing a reasonable edit for
    somebody else's mistake: a real app carries references that no longer
    resolve - in documents excluded from the build, where Studio Pro does not
    propagate renames, and in copies kept as backups - and touching one of
    those documents for an unrelated reason should not be the moment that
    gets discovered. Measured on an app that passes `mx check`: 327 of them
    across 6,003 units.
    """

    def __init__(self, module, document, before=None):
        self.module = module
        self.document = document
        self.before = before

    def __repr__(self):
        return f"<Write {self.module}.{label_of(self.document)}>"


def label_of(document):
    """How a document is named in a problem line."""
    name = document.get("Name")
    if name:
        return name
    kind = document.get("$Type", "?")
    return kind.split("$")[-1]


# --------------------------------------------------------------------------
# The model as it will be
# --------------------------------------------------------------------------

def future_names(model, writes):
    """The name index of the model with `writes` applied.

    Both a new document and an edited one belong here - an edit adds names
    too, and a microflow that calls the one created beside it in the same
    batch resolves only because this union exists.

    ⚠️ It is a union and never a difference: a name the batch *removes* stays
    in the index. So this answers "does everything this batch mentions exist"
    and not "does everything the model mentions still exist". The second is a
    rename's question, and a rename is not a batch of independent documents.
    """
    index = model_module.empty_index()
    for kind, known in model.names.items():
        index[kind] = set(known)
    for write in writes:
        model_module.index_names(write.document, write.module, index)
    return index


def resolves(index, value, kind):
    """Whether a qualified name points at something in `index`.

    `member` - `Module.Entity.Member` - resolves on the **entity**. The
    members every entity inherits are not listed in its `Attributes`, so
    checking the member itself gives a false negative on a live reference.
    Same reading as `model.Model.resolve`, against an index that includes what
    the batch adds.
    """
    if kind == "member":
        return value.rsplit(".", 1)[0] in index["entity"]
    return value in index[kind]


# Keys whose value is a **list of** qualified names rather than one. They need
# their own line because the strings sit in the list and not under a key, so
# the walk below never sees a key to look up - a role named by a microflow or
# by an access rule was invisible to this check until it was written down
# here. `AllowedRoles` is the project-level list, the same shape.
REFERENCE_LIST_KINDS = {
    "AllowedModuleRoles": "role",
}


def references(document, path=""):
    """Every `(kind, value, where)` in a document that is a qualified name."""
    found = []
    if isinstance(document, dict):
        for key, value in document.items():
            if key in REFERENCE_KINDS and isinstance(value, str) and value:
                found.append((REFERENCE_KINDS[key], value, f"{path}.{key}"))
            if key in REFERENCE_LIST_KINDS and isinstance(value, list):
                for position, item in enumerate(value):
                    if isinstance(item, str) and item:
                        found.append((REFERENCE_LIST_KINDS[key], item,
                                      f"{path}.{key}[{position}]"))
            found.extend(references(value, f"{path}.{key}"))
    elif isinstance(document, list):
        for position, value in enumerate(document):
            found.extend(references(value, f"{path}[{position}]"))
    return found


def broken_references(index, document, known_modules=()):
    """`{(kind, value): reason}` for every reference that does not resolve."""
    broken = {}
    for kind, value, where in references(document):
        head = value.split(".")[0]
        if head in UNINDEXED_MODULES:
            continue
        if known_modules and head not in known_modules:
            broken[(kind, value)] = (
                f"names module {head!r}, which this app does not have "
                f"(at {where})")
        elif not resolves(index, value, kind):
            broken[(kind, value)] = f"resolves to nothing (at {where})"
    return broken


def check_names(index, document, known_modules=(), before=None,
                before_index=None):
    """Problems with the qualified names one document mentions.

    A reference that was already broken in `before` is left out: it is not
    this write's doing, and refusing an edit over it would make an unrelated
    change the moment somebody else's archaeology surfaces. It is left out by
    `(kind, value)` and not by position, so moving a broken reference around
    stays quiet while *adding* one does not.
    """
    broken = broken_references(index, document, known_modules)
    if before is not None:
        inherited = broken_references(before_index if before_index is not None
                                      else index, before, known_modules)
        broken = {key: why for key, why in broken.items()
                  if key not in inherited}
    return [f"{label_of(document)}: {kind} {value!r} {why}"
            for (kind, value), why in broken.items()]


# --------------------------------------------------------------------------
# One microflow, on its own
# --------------------------------------------------------------------------

# Nodes that sit in a microflow's `ObjectCollection` and are **not** on the
# sequence flow at all. A parameter is drawn at the edge of the canvas; an
# annotation is a comment, joined by an `AnnotationFlow` and never by a
# sequence flow. Measured over a real app: 3,444 parameters and 774
# annotations, and treating them as flow nodes reported 1,529 problems in
# microflows that are perfectly sound.
OFF_THE_FLOW = ("Microflows$MicroflowParameter", "Microflows$Annotation")

# Nodes the flow ends at, which need something pointing at them and nothing
# leaving them. `Continue` and `Break` are the two that are easy to forget:
# they end a pass of a loop rather than the microflow, so they look like
# ordinary activities and are terminal all the same. Measured: 118 continues
# and 21 breaks in one app.
TERMINAL = ("Microflows$EndEvent", "Microflows$ErrorEvent",
            "Microflows$ContinueEvent", "Microflows$BreakEvent")

BOOLEAN_CASES = {"true", "false"}

# 🔴🔴 **Only a merge accepts more than one sequence flow arriving.** Measured
# over two real working copies of one app, every node of every flow, 27,794
# and 27,331 sequence flows: 1,354 and 1,330 `ExclusiveMerge` take two or more,
# and the only other node in either app that does is **one** `ContinueEvent`.
# No activity, no split, no end event, not once.
#
# This is the check that was missing, and the cost of missing it is on record.
# A body spliced in with two open exits joined both of them straight onto the
# node that followed the anchor; the graph was sound - every node reachable,
# every pointer naming a node of the flow - so `check_microflow` passed it,
# and `mx check` then refused the unit with **`CE0709` "Flow is not accepted
# by origin or destination"**. The write had already happened.
#
# ⚠️ The theory that was believed at the time was that the two flows collided
# on one `DestinationConnectionIndex`. The measurement does not support it:
# 7 and 8 real merges take two flows at the *same* index in apps that pass
# `mx check`. The index is not what the destination refuses. **The node type
# is.** Two paths that come back together need a merge to come back together
# *at*, and nothing else will stand in for one.
JOINS = ("Microflows$ExclusiveMerge", "Microflows$ContinueEvent",
         "Microflows$BreakEvent")


def _collect(document):
    """`(nodes, bodies)` - every node of a microflow, and each loop's body.

    `bodies` is a list of sets of node ids, one per looped activity, so the
    entry of each loop can be worked out from the flows rather than guessed
    from a position. Guessing it as "the first node in the list" is wrong as
    soon as somebody puts an annotation at the top of the loop body.
    """
    nodes, bodies = {}, []

    def walk(items, body):
        for node in objects(items):
            nodes[node["$ID"]] = node
            if body is not None:
                body.add(node["$ID"])
            if node.get("$Type") == "Microflows$LoopedActivity":
                inner = set()
                bodies.append(inner)
                walk(node["ObjectCollection"]["Objects"], inner)

    walk(document["ObjectCollection"]["Objects"], None)
    return nodes, bodies


def check_microflow(document):
    """Whether a microflow's graph hangs together.

    🔴 `Flows` holds annotation connectors as well as sequence flows, so
    everything here filters on `$Type`. Counting without that filter reads a
    comment as a route, which turns a sound microflow into a reported problem
    and - worse, in a caller that asserts a single way out of an activity - a
    crash on the first microflow somebody documented.
    """
    nodes, bodies = _collect(document)
    name = label_of(document)
    problems = []

    starts = [n for n in nodes.values()
              if n.get("$Type") == "Microflows$StartEvent"]
    if len(starts) != 1:
        problems.append(f"{name}: {len(starts)} start event(s), expected 1")

    outgoing, incoming = defaultdict(list), defaultdict(list)
    for flow in objects(document.get("Flows", [])):
        if flow.get("$Type") != SEQUENCE_FLOW:
            continue
        for key, table in (("OriginPointer", outgoing),
                           ("DestinationPointer", incoming)):
            if flow.get(key) not in nodes:
                problems.append(f"{name}: a flow's {key} names no node of "
                                f"this microflow")
            table[flow.get(key)].append(flow)

    # A loop body is entered by the loop itself, so exactly one of its nodes
    # legitimately has nothing pointing at it - and which one is a fact about
    # the flows, not about list order.
    entries = set()
    in_a_loop = set().union(*bodies) if bodies else set()
    for body in bodies:
        orphans = [i for i in body
                   if not incoming[i]
                   and nodes[i].get("$Type") not in OFF_THE_FLOW]
        entries.update(orphans)
        if len(orphans) > 1:
            problems.append(
                f"{name}: a loop body has {len(orphans)} nodes nothing points "
                f"at, and a loop enters at one"
            )

    for node_id, node in nodes.items():
        kind = node.get("$Type", "")
        short = kind.split("$")[-1]
        if kind in OFF_THE_FLOW:
            continue
        if (kind != "Microflows$StartEvent" and not incoming[node_id]
                and node_id not in entries):
            problems.append(f"{name}: {short} is unreachable")
        # Before the terminal skip below, not after it: an end event is
        # terminal **and** is one of the two nodes the real CE0709 landed on.
        if len(incoming[node_id]) > 1 and kind not in JOINS:
            problems.append(
                f"{name}: {len(incoming[node_id])} flows arrive at one "
                f"{short}, and only a merge accepts more than one - that is "
                f"CE0709, which mx check reports once the unit is written"
            )
        if kind in TERMINAL:
            continue
        # ⚠️ Inside a loop body, running out of flow is how a pass *ends* -
        # the node falls back to the loop. A body with a split in it ends in
        # as many places as the split has branches, so there is no count to
        # check either, and this check simply does not apply there. Measured:
        # applying it inside loops reported 466 sound microflows as broken.
        if not outgoing[node_id] and node_id not in in_a_loop:
            problems.append(f"{name}: {short} goes nowhere")
        if kind == "Microflows$ExclusiveSplit":
            problems.extend(_check_split(name, node, outgoing[node_id]))
    return problems


def _check_split(name, node, branches):
    """Whether a split's branches cover what it can answer.

    ⚠️ **A split is not always a yes/no.** Its condition is an expression, and
    an expression that returns an enumeration branches on the enumeration's
    values - so the branches of a sound split are `{true, false}` or a set of
    names this cannot know. Measured: of 2,716 exclusive splits in one app,
    2,702 carry an expression condition and 14 a rule, and several dozen of
    the expression ones branch on something that is not a boolean.

    So the boolean rule is applied only where the split says it is a boolean,
    by naming one of the two. What is checked everywhere is the part that is
    wrong regardless: an unlabelled branch, two branches with one label, and a
    split that only goes one way.
    """
    caption = node.get("Caption")
    problems = []
    cases = []
    for flow in branches:
        values = [case.get("Value") for case in objects(flow.get("CaseValues", []))]
        if not values:
            problems.append(f"{name}: split {caption!r} has a branch with no "
                            f"case on it")
        cases.extend(values)

    if len(cases) != len(set(cases)):
        problems.append(f"{name}: split {caption!r} has two branches "
                        f"answering to one case")
    distinct = set(cases)
    if distinct & BOOLEAN_CASES and distinct != BOOLEAN_CASES:
        problems.append(
            f"{name}: split {caption!r} branches on {sorted(distinct)}, and a "
            f"yes/no condition has to go both ways"
        )
    elif len(distinct) < 2:
        problems.append(f"{name}: split {caption!r} only goes one way")
    return problems


# --------------------------------------------------------------------------
# The whole batch
# --------------------------------------------------------------------------

def check(model, writes):
    """Every problem with a batch of `Write`s, before any of it is written.

    Returns a list of lines, empty when there is nothing to report. It raises
    nothing: the caller decides whether a problem is a refusal, and a caller
    that reports them and stops **is** the dry run.
    """
    problems = []

    for write in writes:
        name = label_of(write.document)
        try:
            if storage.decode(storage.encode(write.document)) != write.document:
                problems.append(
                    f"{name}: does not survive a round-trip through the "
                    f"encoder, so what reaches disk is not what was built"
                )
            storage.assert_unique_identities(write.document)
        except Exception as error:                  # noqa: BLE001 - reported
            problems.append(f"{name}: {error}")

    index = future_names(model, writes)
    for write in writes:
        problems.extend(check_names(index, write.document, model.module_names,
                                    write.before, model.names))

    # A nanoflow is the same graph under another `$Type`, and leaving it out
    # here meant the one check that nothing downstream repeats - every node
    # reachable, every pointer naming a node of this flow - simply did not run
    # on 370 documents of a real app. `mx check` reports nothing about an
    # unreachable tail; this is the only thing that does.
    for write in writes:
        if write.document.get("$Type") in microflows.FLOW_TYPES:
            problems.extend(check_microflow(write.document))

    return problems
