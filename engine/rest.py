"""Building a published REST service: resources, operations, parameters.

A published service is a thin document. Everything it does is in the
microflows it points at - so this module is small, and the care goes into two
things it is easy to get wrong and expensive to correct later.

**An exposed name is a published contract.** What a caller outside the app
sees is the name in the service, the resource, the path and the mapping's
`ExposedName` - not the model's own names. Renaming the model must not move
them, which is why `ExposedName` and `ExposedAssociationName` are frozen
against a rename, and why checking that a name is published is a check for the
line that publishes it and never a count of the substring: a substring count
reports a published name for an entity that merely mentions it.

**The prefix on a microflow is documented, not invented.** A microflow that
serves a published REST operation is `PRS_`; the prefixes for the other
integration kinds are in Mendix's own naming documentation. Choosing a
plausible one instead - `API_`, say - produces a model that works and a
convention that has to be unpicked later, which is the shape of an afternoon
already spent once.

Everything here is a builder. Nothing writes.
"""

import copy

from engine.shapes import M_OPERATIONS, M_RESOURCES, M_ROLES, doc, lst

SERVICE_TYPE = "Rest$PublishedRestService"

# The ways a published service says who is calling. Measured over the ten
# published REST services of one real app: four publish none at all, and the
# rest carry two each - `["Microflow","Basic"]` twice, `["Basic","Session"]`
# twice, `["Microflow","Session"]` once, `["Basic","Microflow"]` once.
#
# 🔑 That last pair is the same thing as the first in the other order, which
# is how the list is known to be a set and not a precedence: Studio Pro writes
# whichever order the boxes were ticked in, and both of those services work.
AUTHENTICATION_TYPES = ("Microflow", "Basic", "Session")


def rest_parameter(name, microflow_parameter, parameter_type, type_doc):
    """One operation parameter, bound to a parameter of the microflow.

    `parameter_type` is where it arrives from - a path segment, the query
    string, the body. A path parameter binds to the microflow's parameter **by
    name**, so a rename on either side separates them.
    """
    return doc(
        "Rest$RestOperationParameter",
        Description="",
        MicroflowParameter=microflow_parameter,
        Name=name,
        ParameterType=parameter_type,
        Type=type_doc,
    )


def rest_operation(method, path, microflow, parameters=(), summary="",
                   documentation="", import_mapping="", export_mapping="",
                   commit_mode="No", backup="Create"):
    """One operation: a method, a path, and the microflow behind it.

    🔑 A microflow that takes a `System.HttpResponse` parameter can answer
    404 or 204 for real. Without one, every route out of the microflow is a
    200 - including the one that found nothing, which answers 200 with an
    empty body and is indistinguishable from a working empty result.
    """
    return doc(
        "Rest$PublishedRestServiceOperation",
        Commit=commit_mode,
        Deprecated=False,
        Documentation=documentation,
        ExportMapping=export_mapping,
        HttpMethod=method,
        ImportMapping=import_mapping,
        Microflow=microflow,
        ObjectHandlingBackup=backup,
        Parameters=lst(M_RESOURCES, parameters),
        Path=path,
        Summary=summary,
    )


def rest_resource(name, operations, documentation=""):
    """One resource: a group of operations under the service's path."""
    return doc(
        "Rest$PublishedRestServiceResource",
        Documentation=documentation,
        Name=name,
        Operations=lst(M_OPERATIONS, operations),
    )


def rest_service(name, path, service_name, resources, roles,
                 authentication=("Basic", "Session"), version="1.0.0",
                 documentation="", _id=None):
    """A `Rest$PublishedRestService`.

    `roles` are **module** roles - `MyModule.MyRole` - and the two are
    different lists in the model, so a value from the wrong one resolves to
    nothing and nothing reports it.

    ⚠️ This docstring said *user roles* until it was measured, and the
    correction is worth keeping visible because the wrong one is the plausible
    one: a service is something a *user* calls. Measured on one real app -
    every `AllowedRoles` entry of every published service is qualified
    (`Administration.Administrator`, `AuditTrail.MxAdministrator`), while all
    eight of that app's user roles are bare words with no dot in them
    (`Administrator`, `Reviewer`, `Anonymous`). A qualified name in a list
    that wanted bare ones matches nothing.

    Both authentication types are on by default because that is the
    combination that has been exercised: `Basic` for a caller outside the app
    and `Session` for one already signed in. Naming an empty tuple publishes
    the service with no authentication at all, which is a decision rather than
    a default. `set_authentication` is how an existing one is changed.
    """
    return doc(
        "Rest$PublishedRestService",
        _id=_id,
        AllowedRoles=lst(M_ROLES, roles),
        AuthenticationMicroflow="",
        AuthenticationTypes=lst(M_ROLES, authentication),
        CorsConfiguration=None,
        Documentation=documentation,
        Excluded=False,
        ExportLevel="Hidden",
        Name=name,
        Parameters=lst(M_RESOURCES),
        Path=path,
        Resources=lst(M_RESOURCES, resources),
        ServiceName=service_name,
        Version=version,
    )


# --------------------------------------------------------------------------
# Editing one that is already there
#
# Same convention as `engine.constants`: copy first, assign into the keys that
# are already on the document, and never rebuild. A published service carries
# its resources and every operation in them, so rebuilding to change two
# scalars would put the whole contract through a code path that has no reason
# to touch it.
# --------------------------------------------------------------------------

def set_authentication(document, types=None, microflow=None):
    """`AuthenticationTypes` and `AuthenticationMicroflow`, together.

    The two are one decision and are set in one call on purpose. Measured over
    the eight published services of one real app whose two keys were read
    together: the two that list `Microflow` both name a microflow, and the six
    that do not all leave it empty. No counter-example, in either direction.

    🔴 **Each half without the other is a service that answers wrongly and
    reports nothing.** `Microflow` listed with no microflow named is a
    service whose custom authentication cannot run; a microflow named without
    `Microflow` listed is a microflow the runtime never calls, left behind by
    a service that now authenticates some other way. Neither is an `mx check`
    error - they are two keys that happen to disagree - so both are refused
    here.

    Passing only one argument leaves the other as it is, which is what makes
    "also allow Basic" a one-key call; the pairing is then checked against the
    *result*, not against what was passed.
    """
    if document.get("$Type") != SERVICE_TYPE:
        raise ValueError(
            f"Authentication is a published REST service's, and this is a "
            f"{document.get('$Type')!r}."
        )
    document = copy.deepcopy(document)

    if types is not None:
        unknown = [t for t in types if t not in AUTHENTICATION_TYPES]
        if unknown:
            raise ValueError(
                f"No authentication type named {', '.join(map(repr, unknown))}"
                f". Measured in a real app: "
                f"{', '.join(AUTHENTICATION_TYPES)}. An empty list publishes "
                f"the service with no authentication at all, which is a "
                f"decision rather than a typo."
            )
        if len(set(types)) != len(types):
            raise ValueError(
                f"The same authentication type is listed twice: {list(types)}."
            )
        document["AuthenticationTypes"] = lst(M_ROLES, types)

    if microflow is not None:
        document["AuthenticationMicroflow"] = microflow

    # ⚠️ Read with an `isinstance(str)` filter and **not** with
    # `documents.objects`, which keeps only the dicts: every element of this
    # list is a plain string, so that helper answers "no types at all" for a
    # service that has two. The check below would then pass whatever was
    # written. Same reading as `microflows.set_allowed_roles`.
    resulting_types = [t for t in (document.get("AuthenticationTypes") or [])
                       if isinstance(t, str)]
    resulting_microflow = document.get("AuthenticationMicroflow") or ""
    if ("Microflow" in resulting_types) != bool(resulting_microflow):
        raise ValueError(
            f"Authentication types {resulting_types} and microflow "
            f"{resulting_microflow!r} disagree. 'Microflow' in the list means "
            f"the runtime calls that microflow on every request, so the two "
            f"are set together or not at all: name both, or neither."
        )
    return document
