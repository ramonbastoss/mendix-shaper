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

from engine.shapes import M_OPERATIONS, M_RESOURCES, M_ROLES, doc, lst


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

    `roles` are user roles, not module roles - the two are different lists in
    the model and a value from the wrong one resolves to nothing.

    Both authentication types are on by default because that is the
    combination that has been exercised: `Basic` for a caller outside the app
    and `Session` for one already signed in. Naming an empty tuple publishes
    the service with no authentication at all, which is a decision rather than
    a default.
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
