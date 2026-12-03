from mcp.server.fastmcp import FastMCP

from tools._utils import refuse_unknown_arguments
from tools.close_app import close_app
from tools.create_document import create_document
from tools.edit_domainmodel import edit_domainmodel
from tools.list_projects import list_projects
from tools.open_app import open_app
from tools.validate_model import validate_model

# Named for what it does to a model, so that the split from mendix-mapper is
# visible in every tool name that reaches the model: mapper reads, shaper
# writes. Anything registered here that only reads belongs in the mapper
# instead - the prefix is the contract.
mcp = FastMCP("Mendix Shaper")


# --- setup -----------------------------------------------------------------

@mcp.tool()
def tool_list_projects() -> dict:
    """
    List the Mendix working copies configured on this machine.
    Shows each project key (used as the 'project' argument of the other tools),
    its display name, whether it is the default, and whether its .mpr and
    mprcontents/ folder are actually there.
    Call this first when you do not know which project to use.
    """
    return list_projects()


# --- the IDE ---------------------------------------------------------------
#
# These two do not touch the model, which is why they can be registered while
# the editing surface is still an open question in BACKLOG.md. They are here
# rather than in the mapper because they mutate something - the IDE's hold on
# a working copy - and because closing Studio Pro is the precondition for every
# write this server makes.
#
# Both can come back with status "needs_user_decision". That is not an error
# and not something to work around: it means a modal is on the user's screen
# whose wrong answer cannot be undone. There is deliberately no force flag to
# find.

@mcp.tool()
def tool_close_app(project: str = None, timeout: int = None) -> dict:
    """
    Close the Studio Pro instance that has a project's model open.
    Call this before writing to a working copy the IDE has open: Studio Pro
    holds the model in memory, so a write underneath it is invisible on screen
    and is overwritten the moment somebody saves there.
    Sends the same close the window's X button sends, so the IDE shuts down its
    own way and asks about anything unsaved. It never terminates the process:
    unsaved work exists only in Studio Pro's memory - on an edited app the
    working copy on disk was measured untouched, git status clean - so killing
    it would throw that work away with nothing on disk to recover from.
    Returns status "closed" (with the seconds it took, about 2 on a healthy
    close), "not_open" if nothing had it open, or "needs_user_decision".
    On "needs_user_decision", STOP AND ASK THE USER. Do not retry, do not try
    another way to close it, and do not suggest killing the process. The reply
    carries the dialog's own text and buttons - typically "Do you want to save
    the changes to <document>?" with Save, Discard and Cancel. Put that
    question to the user and let them answer it in the IDE. Studio Pro asks once
    per edited document, so one answer may be followed by another.
    If 'project' is omitted, the configured default is used.
    """
    return close_app(project, timeout)


@mcp.tool()
def tool_open_app(project: str = None, timeout: int = None) -> dict:
    """
    Open a project's model in Studio Pro and wait until it has really loaded.
    Use it to hand the app back after writing, which is how the user checks the
    result. The IDE is taken from the folder holding the project's configured
    mx.exe, so the model is opened by the same build that validates it - a
    machine can carry several installs of one version number.
    Waits for the window title to stop being the bare product name, which takes
    roughly 40-60 seconds on a large app; the window appears long before the
    model is in it. Returns status "open" with the title and the seconds taken.
    Refuses with "needs_user_decision" and reason "already_open" if any Studio
    Pro already holds that model, without launching anything. That refusal is
    the point: a second launch does not fail, it puts a modal on the user's
    screen saying an app cannot be opened twice, and waits there unseen with no
    exit code. ASK THE USER whether to use the instance that is open or close it
    first - tool_close_app is the way to close it. Do not launch it anyway.
    If 'project' is omitted, the configured default is used.
    """
    return open_app(project, timeout)


# --- verification ----------------------------------------------------------

@mcp.tool()
def tool_validate_model(project: str = None, save_as_baseline: bool = False) -> dict:
    """
    Check that a Mendix model still opens and still passes consistency checks.
    Runs two passes, because they catch different failures: the model loader
    first (a reference pointing at a missing unit crashes it and produces no
    consistency error at all), then 'mx check' for the CE#### errors Studio Pro
    would show.
    Call it after any write to the model, and before one too: an absolute error
    count means nothing without a baseline, because an app can carry hundreds
    of pre-existing errors. Pass save_as_baseline=true on a known-good model to
    record one; later runs then report the delta and name the error codes that
    appeared, which is what attributes a regression to the change that caused
    it.
    Slow - minutes on a large app - and it reads the .mpr from disk, so it sees
    uncommitted changes but not edits still unsaved in Studio Pro. It also
    competes with Studio Pro for the model: ask before running it on an app
    somebody has open.
    If 'project' is omitted, the configured default is used.
    """
    return validate_model(project, save_as_baseline)


# --- writing to the model ---------------------------------------------------
#
# The first tool here that changes a model. It is scoped to one document, and
# that is what makes it atomic: one domain model is one unit, so one call is
# one `write_unit`, and there is no half-applied state to recover from.

@mcp.tool()
def tool_edit_domainmodel(module: str, operations: list,
                          project: str = None, dry_run: bool = True,
                          expect_state: dict = None) -> dict:
    """
    Apply a list of modelling operations to one module's domain model.
    'operations' is a list of objects, each with an 'op' naming what it does,
    applied in order to the one document. Two ops are built today:
      {"op": "add_attribute", "entity": "MyEntity", "name": "MyAttribute",
       "type": "String"|"Integer"|"Boolean"|"DateTime",
       "length": 200, "default": "", "documentation": ""}
      {"op": "move_association_end", "association": "MyEntity_MyOther",
       "new_parent": "MyThirdEntity", "rights_from": "MyEntity_Sibling"}
    add_attribute also writes one MemberAccess into every access rule on that
    entity, with that rule's own default rights, because an attribute without
    them is an app that fails its next consistency check with CE0066. It does
    the same for every entity that INHERITS from it, since an inherited member
    appears in the specialisation's rules too, named after the entity that
    declares it. It REFUSES when one of those heirs is in another module: that
    is a second document, which one call cannot write atomically, and doing
    only this module's half leaves the app broken and this tool reporting
    success. The refusal names the heirs - CE0066 would not, it names only the
    module.
    move_association_end reissues the association's GUID, because that GUID is
    the primary key of its row in the database catalogue and keeping it makes
    the database synchronisation fail on a duplicate key long after mx check
    has passed. Name a sibling association in 'rights_from' to copy its rights
    rule by rule; without it each rule's default is used and the reply says so.
    It refuses an end that would leave the module: that is a CrossAssociation,
    a second document, and outside what one call can write atomically.
    DRY RUN BY DEFAULT. The first call writes nothing and returns 'changes' -
    one readable line per edit, which is the only reviewable diff a binary unit
    has - plus 'state'. To apply, call again with dry_run=false and pass that
    'state' back as 'expect_state'; the write is refused if the unit changed in
    between, which is what Studio Pro saving in the meantime looks like.
    Before any of it, every qualified name the result mentions is resolved
    against the model as it would be, and the write is refused if one of them
    points at nothing - a reference that resolves to nothing is CE1613, and one
    that resolves to the wrong thing is no error at all. A reference that was
    already broken before the edit is not counted against it.
    Close Studio Pro first (tool_close_app): it holds the model in memory and
    overwrites what is written underneath it on the next save.
    If 'project' is omitted, the configured default is used.
    """
    return edit_domainmodel(module, operations, project, dry_run, expect_state)


@mcp.tool()
def tool_create_document(module: str, documents: list,
                         project: str = None, dry_run: bool = True,
                         expect_state: dict = None) -> dict:
    """
    Create documents in a module: folders, JSON structures, mappings, a
    published REST service. 'documents' is a list of objects, each with a
    'kind', created in the order given - so a folder earlier in the list is a
    container for what comes after it.
      {"kind": "folder", "name": "MyFeature"}
      {"kind": "json_structure", "name": "JSON_MyThing", "folder": "MyFeature",
       "schema": {...}}  or  {"sample": {...a payload to read the shape off}}
      {"kind": "export_mapping", "name": "EXM_MyThing",
       "structure": "JSON_MyThing", "schema": {...}}
      {"kind": "import_mapping", "name": "IMM_MyThing",
       "structure": "JSON_MyThing", "schema": {...}, "keys": ["id"]}
      {"kind": "rest_service", "name": "MyService", "path": "myservice",
       "roles": ["MyRole"], "resources": [{"name": "things", "operations":
       [{"method": "GET", "path": "/things", "microflow": "PRS_MyThing_Get",
         "export_mapping": "EXM_MyThing", "summary": "..."}]}]}
    A 'schema' says what the JSON looks like AND what each piece binds to, in
    one description, so a structure and the mappings over it cannot drift
    apart - a mapping whose path is one character off its structure is not an
    error Mendix reports, it is a leaf that silently carries nothing:
      {"entity": "MyModule.MyEntity",
       "fields": {"name": {"attribute": "Name", "type": "String"},
                  "lines": {"list": {"entity": "MyModule.MyLine",
                                     "association": "MyModule.MyLine_MyEntity",
                                     "fields": {...}}}}}
    Naming 'keys' on an import mapping turns a POST into an upsert: posting
    the same key twice updates one row instead of making a second.
    Names written without a dot are taken as this module's.
    DRY RUN BY DEFAULT, same two-step as tool_edit_domainmodel: the first call
    creates nothing and returns the list plus 'state'; pass that back as
    'expect_state' with dry_run=false to apply. It refuses if anything has
    taken one of these names in the meantime.
    UNLIKE the editing tools, this one is NOT atomic: several documents are
    several units and several transactions. Every check runs over the whole
    plan before the first unit is created, and if creating still stops partway
    the reply lists exactly which documents exist. Undo with git.
    A microflow is not created here. It is created and filled in one call -
    an empty microflow is not something anybody asks for - so it arrives with
    the vocabulary that fills it.
    Close Studio Pro first (tool_close_app).
    If 'project' is omitted, the configured default is used.
    """
    return create_document(module, documents, project, dry_run, expect_state)


# --- and then, over all of them ---------------------------------------------
#
# Every tool above now refuses an argument it does not declare, instead of
# dropping it and running on the default. It has to be here, after the last
# registration and outside the __main__ guard, so that importing this module
# gets the same server the client talks to.
HARDENED = refuse_unknown_arguments(mcp)


if __name__ == "__main__":
    mcp.run()
