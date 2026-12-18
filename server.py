from mcp.server.fastmcp import FastMCP

from tools._utils import refuse_unknown_arguments
from tools.close_app import close_app
from tools.create_branch import create_branch
from tools.create_document import create_document
from tools.download_branch import download_branch
from tools.edit_document import edit_document
from tools.edit_domainmodel import edit_domainmodel
from tools.edit_microflow import edit_microflow
from tools.edit_page import edit_page
from tools.list_projects import list_projects
from tools.open_app import open_app
from tools.run_app import run_app
from tools.stop_app import stop_app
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
    Waits for the product name to leave the window title, which takes roughly
    40-60 seconds on a large app; the window appears long before the model is
    in it. Returns status "open" only with a loaded app's title, which reads
    "<AppName> (<branch>, Git)".
    Refuses with "needs_user_decision" and reason "already_open" if any Studio
    Pro already holds that model, without launching anything. That refusal is
    the point: a second launch does not fail, it puts a modal on the user's
    screen saying an app cannot be opened twice, and waits there unseen with no
    exit code. ASK THE USER whether to use the instance that is open or close it
    first - tool_close_app is the way to close it. Do not launch it anyway.
    Also returns "needs_user_decision" with reason "sign_in_required" when
    Studio Pro comes up titled "Mendix Studio Pro - Sign In": the Mendix session
    is not valid, the app was NOT loaded, and no automation can open any app
    until the user signs in on that window. Do not retry and do not launch
    another one - tell the user to sign in, then call this again. Any other IDE
    state that is not an app comes back as reason "not_an_app_window" with the
    title and a "waiting_on" naming it.
    If 'project' is omitted, the configured default is used.
    """
    return open_app(project, timeout)


# --- running the app --------------------------------------------------------
#
# The one pair here that needs Studio Pro **open** rather than closed: it is the
# IDE's own Run menu being invoked. So the order around a write is close, write,
# reopen, run.
#
# The menu is invoked rather than F5 sent, because a keystroke has to go to a
# focused window - which means taking the keyboard from whoever is at the
# machine, and losing that race silently delivers the key somewhere else.
# InvokePattern needs no focus.
#
# Neither tool reads the screen to decide whether it worked. The runtime is a
# separate java process holding the working copy's deployment directory on its
# command line, and it either answers HTTP or it does not.

@mcp.tool()
def tool_run_app(project: str = None, wait: bool = True, timeout: int = None) -> dict:
    """
    Run a project's app locally, through the Studio Pro instance that has it open.
    Invokes Run > Run Locally and then waits on the runtime itself, not on the
    IDE: status "running" comes with the 'url' the app answered on, which is
    what to hand to a browser or an E2E run.
    Needs the app OPEN in Studio Pro - use tool_open_app first if it is not.
    Safe to call twice: a runtime already serving this working copy comes back
    as "already_running" with its url and nothing is clicked. It never starts a
    second one.
    Status "timed_out" is not a failure and nothing was cancelled: a build on a
    large app runs for minutes. The reply says which phase it reached - no
    runtime process yet means the build is still going - and calling again picks
    up where it got to. Raise 'timeout' (seconds, default 420) for a slow build.
    Comes back "refused" with menu_state "unavailable" when Studio Pro is not
    offering Run Locally at all - measured both on a model that is still loading
    and on a build that has already started. Nothing was clicked; give it time
    and call again rather than asking the user anything.
    On "needs_user_decision", STOP AND ASK THE USER. That status means a dialog
    is on their screen, and the reply carries its own text and buttons -
    consistency errors stop a local run exactly this way. Nothing answers it
    here, and there is no force flag, because the wrong answer is not undoable.
    With wait=false it returns as soon as the menu item is invoked.
    If 'project' is omitted, the configured default is used.
    """
    return run_app(project, wait, timeout)


@mcp.tool()
def tool_stop_app(project: str = None) -> dict:
    """
    Stop a project's local run, through the same Run menu that started it.
    Use it before running again so the new run picks up a change, and before
    starting a different working copy: two local runs want the same port.
    Goes through the IDE rather than killing the runtime process, even though
    this server can identify it. Studio Pro keeps its own notion of a running
    app - the console, the Run menu, the debugger - and a killed process leaves
    that notion behind, so the next run is asked of an IDE that disagrees with
    the machine.
    Returns "stopped" once the runtime process is gone, "not_running" if there
    was nothing to stop, or "stopping" if it is still up after 60 seconds -
    in which case nothing was killed and it is a question for the user.
    If 'project' is omitted, the configured default is used.
    """
    return stop_app(project)


# --- version control --------------------------------------------------------
#
# Writing to the Team Server and to the disk, not to the model, which is why
# this sits with the IDE tools rather than with the editing ones.
#
# What decides that plain git may do this at all is narrow and worth keeping in
# view: Studio Pro attaches a note to each commit under
# `refs/notes/mx_metadata`, and that note is where the IDE's change list for a
# revision and the build service's deployment package both come from. A commit
# made outside the IDE has no note, shows nothing in history and does not
# build. **A checkout writes no commit**, so none of that applies to it, and
# the route with exit codes beats the route made of English control names.
# Neither does **creating a branch line**: it writes a ref pointing at a commit
# that is already on the server and already carries its note.
# `commit` and `pull` do write one and stay behind the IDE.

@mcp.tool()
def tool_create_branch(name: str, from_branch: str = None,
                       at_commit: str = None, source_project: str = None,
                       dry_run: bool = True,
                       expect_state: dict = None) -> dict:
    """
    Create a branch line on the Team Server, off another branch line.
    Creates the branch and NOTHING ELSE: no working copy is put on disk and
    nothing is registered. Call tool_download_branch afterwards to check it
    out - a single call that writes to a server and then clones a repository
    has no honest way to report half of it failing.
    'from_branch' is REQUIRED and has no default. It once fell back to the
    branch the server announces as its default - the one Studio Pro names as
    the main line - and that was wrong: the announced default is a label, and
    on 2026-12-09 it named a branch 1036 commits behind the line being
    developed, so the branch line was created off a seven-week-old commit and
    the call reported success. The main line is still reported back, to name.
    'at_commit' branches from an older revision instead of that branch's head;
    it is refused unless this checkout can place that commit in that branch's
    history, because a branch line starting from a commit nobody could place is
    one carrying history that is not the line it names.
    DRY RUN BY DEFAULT, same two-step as the editing tools: the first call
    creates nothing and returns the commit, the main line, the warnings and
    'state'; pass that back as 'expect_state' with dry_run=false to perform it.
    The dry run is a REHEARSAL, not a prediction - it asks the server whether
    it would accept this exact push, against the server's real list of
    branches. It stops before sending, so a server-side hook refusing branch
    creation would only surface on the apply.
    PUSHING ONTO A NAME THAT EXISTS DOES NOT FAIL - it moves that branch and
    exits zero. So the name is checked against the server, and the push itself
    carries a lease asserting the ref does not exist, which makes the server
    refuse a name taken in between. There is deliberately no flag that turns
    that off.
    The base commit is checked for its refs/notes/mx_metadata note, which is
    what Studio Pro reads for a revision's change list and the build service
    reads to package it. A missing note is reported as a warning, not a
    refusal: the commit is already the head of a branch and this does not make
    it worse, but the new branch line starts there. Reading it fetches that
    note ref into the source checkout, without force, and the reply says so.
    'source_project' is any working copy of the app, used for its 'origin' and
    as the directory git runs in. Its HEAD and branch are checked afterwards to
    show it was not disturbed.
    Does NOT need Studio Pro closed: it writes a ref on a server and nothing on
    this disk. It does need the remote reachable.
    If 'source_project' is omitted, the configured default is used.
    """
    return create_branch(name, from_branch, at_commit, source_project,
                         dry_run, expect_state)


@mcp.tool()
def tool_download_branch(branch: str, to: str, source_project: str = None,
                         register: bool = True, register_as: str = None,
                         dry_run: bool = True,
                         expect_state: dict = None) -> dict:
    """
    Put a branch of the Team Server on disk as a new Mendix working copy.
    'to' is the destination folder and is required: Studio Pro resolves a
    branch to a folder by name and that convention already exists on your
    disk, so this never invents one. The folder must not exist yet.
    'source_project' is an existing working copy of the SAME app, and it is
    only where the bytes come from - cloning its object store off the local
    disk took 1.7 seconds against minutes for the same history over a VPN.
    The server is still the authority for which commit the branch is on.
    DRY RUN BY DEFAULT, same two-step as the editing tools: the first call
    writes nothing and returns the commit, the main line, the warnings and
    'state'; pass that back as 'expect_state' with dry_run=false to perform
    it. It refuses if the branch moved in the meantime, because the commit
    reported is then not the commit that would be checked out.
    Afterwards every check that decides whether the checkout is usable is run
    and reported: a clean 'git status' (a fresh checkout that is dirty is a
    line-ending rewrite, not an edit), HEAD on the right commit, the .mpr and
    mprcontents/ present, the Mendix local config replicated, and
    origin/HEAD pointing at the branch the SERVER announces - Studio Pro reads
    that to label the main line, and getting it wrong makes the Branch Line
    Manager present the branch this was cloned from as the trunk. A failed
    check fails the call; none of them are downgraded to a warning.
    With register=true (the default) the new working copy is added to
    projects.json so the other tools can address it, under a key derived from
    the folder name; 'register_as' overrides the key. It never overwrites an
    existing entry and never changes which project is the default.
    Does NOT need Studio Pro closed: it reads one checkout's .git and writes
    to a different folder, so what the IDE holds in memory is not involved.
    It does need the remote reachable.
    If 'source_project' is omitted, the configured default is used.
    """
    return download_branch(branch, to, source_project, register, register_as,
                           dry_run, expect_state)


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
    applied in order to the one document. Four ops are built today:
      {"op": "add_attribute", "entity": "MyEntity", "name": "MyAttribute",
       "type": "String"|"Integer"|"Boolean"|"DateTime",
       "length": 200, "default": "", "documentation": ""}
      {"op": "move_association_end", "association": "MyEntity_MyOther",
       "new_parent": "MyThirdEntity", "rights_from": "MyEntity_Sibling"}
      {"op": "add_access_rule", "entity": "MyEntity",
       "roles": ["MyModule.MyRole"], "members_from": {"role": "MyModule.Other"},
       "xpath": "[Owner = '[%CurrentUser%]']", "allow_create": false,
       "allow_delete": true, "rights": "ReadWrite"|"ReadOnly"|"None",
       "default_rights": "ReadWrite", "documentation": ""}
      {"op": "edit_access_rule", "entity": "MyEntity",
       "where": {"role": "MyModule.MyRole"}, "roles": [...], "xpath": "...",
       "allow_create": false, "allow_delete": false,
       "default_rights": "ReadOnly", "documentation": ""}
    AN ACCESS RULE HAS NO NAME, so edit_access_rule and the 'members_from' of
    add_access_rule say which one with a selector - {"role": "..."},
    {"roles": [...]} for the exact set, {"index": 0}, {"xpath": "..."} - which
    is REFUSED when it matches none or several, listing every rule of that
    entity. One role commonly sits in several rules of one entity (measured:
    172 entities of a real app have one in three), so a bare role is often
    ambiguous and the refusal says so.
    add_access_rule COPIES THE MEMBER LIST from the sibling rule named by
    'members_from', rights included unless 'rights' overrides all of them. It
    does not compute it: a rule carries one entry per member of the entity AND
    of every ancestor, and an ancestor is usually in another module, which is
    another unit this call cannot read. Measured over two real apps, in 1,140
    of 1,140 entities that have any rules, every rule lists exactly the same
    members - so a sibling rule is a complete list that is already in this
    document. An entity with NO rule has no sibling to copy and is refused.
    edit_access_rule never touches members: narrowing a rule is a change to
    its roles, its XPath and its rights. Omitted fields are left alone, which
    is why "xpath": "" means remove the constraint rather than "not given".
    Both refuse a role this app does not declare, naming the module's own.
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
def tool_edit_microflow(module: str, microflow: str, operations: list,
                        project: str = None, dry_run: bool = True,
                        expect_state: dict = None, kind: str = None) -> dict:
    """
    Apply a list of modelling operations to one microflow OR NANOFLOW.
    Scoped to the one flow named here, which is one unit, so one call is
    one write and there is no half-applied state.
    A NANOFLOW IS REACHED BY THIS SAME TOOL: it is the same document under
    another $Type, with the same keys, the same actions and the same return
    type, so 'microflow' names either and 'kind' ("microflow"/"nanoflow") is
    needed only where one module holds both under one name - which no module
    of either real app measured does. The reply says which it found, under
    'kind'. The difference that matters is invisible and handled for you:
    every action carries an ErrorHandlingType decided by the kind of flow,
    Rollback in a microflow and Abort in a nanoflow, and a real app has
    17,098 of the first with no Abort and 1,567 of the second with no
    Rollback. Steps spliced in take the host's.
    A NODE OF A MICROFLOW HAS NO NAME, so every op says which node it means
    with a 'where' selector - what kind of step it is plus what tells it apart:
      {"step": "retrieve", "variable": "MyList"}   {"step": "split",
      "caption": "Found?"}   {"step": "call", "microflow": "My.SUB_Thing"}
      {"step": "end"}   {"id": "<uuid>"}
    It is resolved against the document and REFUSED when it matches none or
    several, listing every node with its id so the next call can name one.
    'after' is a SELECTOR INSIDE A SELECTOR - "the node reached from this
    other node" - and it is how a node with nothing of its own gets named:
      {"step": "merge", "after": {"step": "split", "caption": "Found?"}}
    A MERGE CARRIES FOUR KEYS and none of them is a name, so every merge in a
    flow looks the same to every other key. Measured: 13,033 nodes of one app
    are not told apart by what they are, and 'after' separates 9,903 of them -
    on merges, 1,108 of 1,128. It also answers two commits of one variable,
    which differ by what precedes them and by nothing else.
    Do not pass the step number the mapper's tool_read_microflow prints: that
    numbering is produced by a different walk in a different repository, and
    the two drifting apart does not fail - it edits a different node and
    reports success.
    Nine ops are built today:
      {"op": "set_expression", "where": {...}, "expression": "$X != empty"}
        - a split's condition, or a variable's initial value
      {"op": "set_xpath", "where": {...}, "xpath": "[Code = $Code]"}
        - the constraint on a DATABASE retrieve; empty removes it. A retrieve
          over an association has no XPath and is refused, naming that.
      {"op": "set_return", "where": {"step": "end"}, "value": "$Result"}
      {"op": "set_allowed_roles", "roles": ["MyModule.MyRole"],
       "mode": "replace"|"add"|"remove"}
        - which module roles may run this flow. A role this app does not
          declare is REFUSED, naming the module's own: a role that does not
          exist is not an mx check error and not a runtime error - the flow
          simply never runs for anybody, which is the failure this op is for.
          An empty list is not "everybody"; it is nobody from a page.
      {"op": "set_return_type", "type": "Boolean"|"Void"|"String"|"Integer"|
       "DateTime"|"Decimal"|"Object"|"List"|"Enumeration", "of": "My.Entity"}
        - the SIGNATURE, which is not what set_return changes. Turning a void
          sub-flow into one its caller can branch on takes both: set_return on
          every end event first, then this. A non-void type over an end event
          that answers with nothing is REFUSED, listing those ends with their
          ids - measured, 1,140 of 1,140 non-void flows in a real app carry a
          value on every end. The answer names the callers this app can see,
          which this does NOT edit; run tool_validate_model after writing.
      {"op": "set_result_variable", "where": {"step": "call", "microflow":
       "My.SUB_Thing"}, "variable": "Attached"}
        - capture what a call ALREADY IN THE FLOW returns. The other half of
          set_return_type: making a void sub-flow answer true/false only helps
          if the caller reads the answer, and the caller already has its call
          node - inserting a second call would run the thing twice. Empty
          'variable' removes the capture. Four call types, THREE spellings,
          handled for you: microflow and Java calls hold it in
          ResultVariableName, nanoflow and JavaScript calls in
          OutputVariableName. Both that key and UseReturnVariable are written,
          because in a real app they disagree in both directions - 747 calls
          carry the flag with no name and 166 a name with no flag.
          A callee that declares it returns NOTHING is REFUSED, naming it:
          measured, 37 and 31 microflow calls of two apps capture from a void
          callee and mx check reports neither. Give the callee a return type
          first, in its own call. A JavaScript action is exempt and that is
          measured too - 249 of its 251 void-callee calls do capture, because
          the IDE writes a placeholder name whatever the action returns.
      {"op": "remove_change_member", "where": {"step": "change", "variable":
       "Thing"}, "member": "MyModule.MyEntity.Code"}
        - stop a change or a create ASSIGNING ONE MEMBER, leaving the step and
          every other assignment alone. The only op here that removes an
          object, and the one measurement that allows it is that NOTHING
          POINTS AT AN ITEM'S $ID: swept every leaf of two real apps, zero
          hits. No sequence flow moves, so the graph check still proves the
          flow whole, and the item removed comes back WHOLE in the answer -
          which is the objection that keeps delete_step unbuilt, answered.
          'member' is the attribute or association, bare or qualified: both
          are stored qualified always (4,628 and 1,665 in one app, no bare
          name either time) while the mapper prints them bare, so a bare name
          matches on its last segment. Not one item of either app fills both
          Attribute and Association, and not one fills neither, so naming the
          member has a single answer. REFUSED on none and on several, listing
          what the step assigns: one member really does appear twice in 12 of
          3,062 changes.
          ⚠️ This is NOT an item whose Type is "Remove". Type says what the
          assignment does to a list-valued association at runtime - Set 6,178,
          Add 61, Remove 54 - and this takes the assignment itself out of the
          model, whatever its Type says.
          Removing the LAST member is reported, not refused: 44 and 51 empty
          changes across two apps, so it is a shape the IDE writes. Read the
          note - with Commit=Yes an empty change is a commit and nothing else.
      {"op": "merge_branches", "ends": [{...}, {...}]}
        - put a MERGE where branches arrive at something that is not one. ONLY
          AN ExclusiveMerge ACCEPTS MORE THAN ONE FLOW ARRIVING: measured over
          two real apps, 1,354 and 1,330 merges take two or more and the only
          other node in either is one ContinueEvent. Anything else is CE0709,
          which mx check reports AFTER the unit is written - the graph check
          here now reports it before. 'ends' names two or more nodes whose one
          way out already goes to THE SAME node; flows going to different
          places are refused, because then there is no single step for the
          merge to carry on to. Nothing is rebuilt: one pointer per branch
          moves, and the destination keeps its identity.
          To put a step after the new merge, add an insert_steps op to the
          SAME call and anchor it {"step": "merge", "after": {...}}.
      {"op": "move_step", "what": {...}, "after": {...}, "branch": "true"}
        - take one step out of the chain and put it back after another. Three
          sequence flows change where they point: NOTHING is created, nothing
          is deleted, every $ID in the unit survives. That is why this exists
          and delete_step does not - rebuilding a step means re-authoring its
          action, this server authors 13 kinds and a real app's flows hold 29.
          The step must sit on a plain stretch of flow, one flow in and one
          out; a split, a merge, a start, an end and an activity carrying an
          error handler are refused, naming the two counts.
          ORDER IS NOT CHECKED and cannot honestly be: moving a step above the
          one producing a variable it reads is caught by mx check, not here.
      {"op": "insert_steps", "after": {...}, "branch": "true", "body": [...]}
    A 'body' is steps nested the way the flow is drawn, so a branch carries
    its own steps and cannot be an orphan:
      [{"step": "retrieve", "entity": "My.Thing", "variable": "Thing",
        "single": true, "xpath": "[Code = $Code]"},
       {"step": "split", "caption": "Found?", "expression": "$Thing != empty",
        "true": [{"step": "end", "value": "$Thing"}],
        "false": [{"step": "error"}]}]
    Steps built: retrieve, create, change, commit, delete, call, call_java,
    call_javascript, count, variable, change_variable, split, end, error.
      {"step": "call_javascript", "javascript_action": "NanoflowCommons.
        RefreshObject", "arguments": {"ObjectToRefresh": "$MyObject"},
       "variable": "Variable"}   - NANOFLOW ONLY, and that is measured: all
        394 JavaScript calls of a real app are in nanoflows and none in a
        microflow. A JavaScript action runs in the browser.
      {"step": "change_variable", "variable": "Valido", "value": "false"}
        - a variable that ALREADY EXISTS. 'variable' creates one, and using
          it to update one writes a second variable of the same name in the
          same flow, which is a consistency error.
    'cases' maps enumeration values to branches where a boolean split uses
    'true'/'false'. A loop is NOT built - its body's geometry is relative to
    the loop frame and has not been measured.
    A BODY WHOSE BRANCHES BOTH CARRY ON gets a merge built for it, and the
    answer says so. It used to join every open exit straight onto what
    followed the anchor, which is CE0709 - a unit that loads, draws right and
    is refused by mx check after the write. A body with ONE open exit is
    spliced exactly as before, with no merge.
    insert_steps NEVER REBUILDS THE ANCHOR. It redirects the flow leaving it
    and joins the body's exits to where that flow used to arrive, so every $ID
    in the unit stays put and everything pointing at them stays attached.
    Nodes to the right of the anchor are pushed right to make room; a layout
    is cosmetic. 'branch' is required only when the anchor goes more than one
    way, and getting it wrong lists the branches there are.
    Every result is checked as a GRAPH before anything is written: one start,
    every node reachable, every flow pointer naming a node of this microflow,
    every split covering what it can answer, and no node but a merge taking
    more than one flow arriving. That matters more here than anywhere else in
    this server - a microflow with an unreachable tail passes mx check and
    stops halfway at runtime, and two flows arriving at anything that is not a
    merge is CE0709, which mx check only reports once the unit is written.
    DRY RUN BY DEFAULT, same two-step as tool_edit_domainmodel: the first call
    writes nothing and returns 'changes' - which names each node the selectors
    resolved to, the half worth reading - plus 'state'. To apply, call again
    with dry_run=false and that 'state' passed back as 'expect_state'.
    Close Studio Pro first (tool_close_app).
    If 'project' is omitted, the configured default is used.
    """
    return edit_microflow(module, microflow, operations, project, dry_run,
                          expect_state, kind)


@mcp.tool()
def tool_edit_document(module: str, document: str, operations: list,
                       project: str = None, dry_run: bool = True,
                       expect_state: dict = None) -> dict:
    """
    Edit a CONSTANT, an ENUMERATION, a JSON STRUCTURE or a PUBLISHED REST
    SERVICE's authentication - what a call can say in full, with no node to
    point at. So no op here takes a 'where' selector, unlike
    tool_edit_microflow.
    THE KIND IS READ OFF THE DOCUMENT, never passed in: you name a module and
    a document, and what it is decides which ops are legal. An op belonging to
    another kind is refused with the list of the ones that apply here. The
    reply says which it found, under 'kind'.
    A MICROFLOW OR A DOMAIN MODEL IS REFUSED BY NAME, pointing at
    tool_edit_microflow / tool_edit_domainmodel. Those are graphs of unnamed
    nodes and need a selector vocabulary that has nothing to do with this one.
    A CONSTANT takes:
      {"op": "set_value", "value": "Arial"|50|true}
        - DefaultValue. It is a STRING on disk for EVERY type - a Boolean
          holds 'True', an Integer holds '50', measured on all 95 constants of
          two real apps - so a real boolean or int is converted for you and a
          spelling Mendix does not read ('yes', '12.5' in an Integer) is
          REFUSED. Neither is an mx check error; a bad one reads as false.
      {"op": "set_type", "type": "String"|"Boolean"|"Integer", "value": ...}
        - the value is re-checked against the new type and the change is
          refused if it does not fit, naming the value in the way. DateTime
          and Decimal constants exist in Mendix and have NOT been read back
          from a unit Studio Pro wrote, so this server does not build one.
      {"op": "set_exposed_to_client", "exposed": true}
        - NOT a formatting flag: an exposed constant is sent to every browser
          that loads the app, signed in or not.
    An ENUMERATION takes:
      {"op": "add_value", "name": "Approved", "caption": "Approved",
       "after": "UnderReview", "languages": ["pt_BR"], "image": ""}
      {"op": "set_caption", "value": "Approved", "caption": "Granted"}
        - the SAFE edit: a caption is what people read and nothing outside
          this document points at one. 'caption' is one string, or an object
          keyed by language code: {"pt_BR": "Granted", "en_US": "Approved"}.
      {"op": "rename_value", "value": "Approved", "name": "Granted"}
      {"op": "remove_value", "value": "Approved"}
    A CAPTION IS NOT A STRING: it is a Texts$Text holding one translation per
    language, and which languages depends on the enumeration - measured sets
    in two real apps include pt_BR alone, en_US alone, and the two together.
    A new value copies the set its siblings carry (uniform in 317 of 320
    enumerations); where the siblings disagree this REFUSES and lists the
    sets rather than picking one. 'languages' overrides either way.
    THE NAME OF A VALUE IS WHAT THE DATABASE STORES, so rename_value and
    remove_value first look for what points at it. A qualified reference
    (My.Enum.Value, 556 of them in one real app) is PROOF and REFUSES the op,
    naming the documents. A bare one - a split's case, a widget's condition -
    carries no enumeration name, so it cannot be told from a coincidence: it
    is counted and reported as a WARNING for you to check. And nothing in
    this server reads a database: rows already holding the old string are not
    changed by either op and will match no value of the enumeration.
    A JSON STRUCTURE takes:
      {"op": "set_schema", "schema": {...}, "as_array": false}
      {"op": "set_sample", "sample": {...a payload to read the shape off}}
    'schema' is the same description tool_create_document takes.
    RESHAPING IS REFUSED WHEN IT WOULD ORPHAN A MAPPING over this structure:
    a mapping whose JsonPath is no longer a path of the structure is NOT an
    error Mendix reports - it is a leaf that silently carries nothing, so the
    payload loses a field and the model stays green. Measured: all 99
    mappings of two real apps agree path for path with their structure.
    Only paths that resolve TODAY count, so a model already carrying drift is
    not your problem to answer for.
    A PUBLISHED REST SERVICE takes one op, and only its own keys:
      {"op": "set_authentication", "types": ["Microflow", "Basic"],
       "microflow": "ACT_HandleAuthorization"}
        - 'types' is any of Microflow, Basic, Session; [] publishes a service
          that authenticates nobody, which is a decision rather than a typo.
          'microflow' is the one the runtime calls on EVERY request, or '' to
          drop it. Passing one key leaves the other as it is.
        - 🔴 THE TWO ARE ONE DECISION AND ARE CHECKED TOGETHER. 'Microflow'
          listed with none named is a service whose custom authentication
          cannot run; a microflow named without 'Microflow' listed is one the
          runtime never calls. Neither is an mx check error - they are two
          keys that happen to disagree - so both are refused. Measured over
          the eight published services of a real app: no counter-example in
          either direction. A name that resolves to nothing is refused too.
        - THE RESOURCES ARE NOT REACHABLE FROM HERE. They are a graph, with
          nodes that would need a selector; the service's own keys are not.
          That line is the whole reason this tool takes a REST service at all.
    Any of them also takes {"op": "set_documentation", "documentation":
    "..."} ; '' clears it.
    NOTHING IS REBUILT. Every op assigns into the keys the document already
    has, because 45 objects of one real app carry their keys in an order
    today's Studio Pro does not write and a rebuild would normalise those
    silently - every byte of the unit changing under a one-word edit, in a
    format where git diff says 'Bin 16361 -> 16307 bytes' and stops.
    DRY RUN BY DEFAULT, same two-step as the other editing tools: the first
    call writes nothing and returns 'changes' - read the lines starting with
    WARNING, they are the half nothing downstream reports - plus 'state'. To
    apply, call again with dry_run=false and that 'state' as 'expect_state'.
    Close Studio Pro first (tool_close_app).
    If 'project' is omitted, the configured default is used.
    """
    return edit_document(module, document, operations, project, dry_run,
                         expect_state)


@mcp.tool()
def tool_edit_page(module: str, page: str, operations: list,
                   project: str = None, dry_run: bool = True,
                   expect_state: dict = None) -> dict:
    """
    Edit one FORM: a page, a snippet, a layout, a page template or a building
    block - the documents whose contents are a tree of widgets.
    A WIDGET HAS A NAME, unlike a microflow's nodes, so the selector is
    usually just that: {"name": "comboAxis"}. Studio Pro keeps it unique
    within the form and the client publishes it as the CSS class
    'mx-name-<name>'; measured on a real app, all 2,685 custom widgets carry
    one. Also {"id": "<uuid>"}, {"widget": "DataView"}, {"class": "breadcrumb"}
    - the 'widget' word is the $Type minus its prefix, not a friendly table.
    They compose, and a selector matching NONE or SEVERAL is refused with
    every widget listed, because the first of several is a target chosen by
    list order and list order is what no reviewer sees.
    Ops:
      {"op": "repoint_action", "where": {...}, "from": "My.OCH_Old",
       "to": "My.OCH_New"}
        - make an event on that widget call something else.
        - 🔴 THE EVENT IS NAMED BY THE CALL ALREADY THERE, not by "onChange",
          and that is measured rather than a shortcut. A pluggable widget's
          event lives in a CustomWidgets$WidgetProperty whose MEANING is in
          the widget's definition, outside the model; 'TypePointer' does not
          answer it either (58,538 properties, 58,538 distinct pointers, so it
          identifies the occurrence and not the kind); and "the property with
          an action" names nothing, because an unset event still holds one -
          58,263 Forms$NoAction against 275 real calls, 21 to 71 on a single
          widget. What IS unique is the call: of the 123 widgets calling a
          nanoflow, 123 had exactly one property calling any given target.
        - So this refuses when nothing on the widget calls 'from', LISTING
          what it does call. That refusal is the feature: it fires when the
          model is not what you believed, instead of repointing whatever now
          sits where you thought the event was.
        - The action's KIND is kept. A nanoflow call and a microflow call are
          different $Types with different keys; turning one into the other is
          building a node, not repointing one.
        - 'to' resolving to nothing is refused: an event holds a qualified
          name as a plain string, so a typo is a widget that calls nothing and
          A SCREEN THAT STILL RENDERS. mx check does not report it.
      {"op": "set_visibility", "where": {...}, "roles": [...], "expression": ""}
        - roles and expression are ALTERNATIVES IN ONE OBJECT: Mendix keeps
          both side by side and reads whichever is filled, so switching from
          by-role to by-expression writes both. roles=[] with no expression
          makes the widget always visible.
      {"op": "set_snippet_call", "where": {...}, "snippet": "My.SNIP_Thing"}
        - 🔑 the field is FormCall.Form, not snippetCall.snippet: the second
          is the mapper's reading of the first, and writing it adds a key
          Mendix never reads while leaving the call pointed where it was.
    A MICROFLOW, A DOMAIN MODEL OR A CONSTANT IS REFUSED BY NAME, pointing at
    the tool that takes it.
    NOTHING IS REBUILT: every op assigns into the node that came off disk, so
    the action keeps its $ID and its key order. A rebuilt node is a new node
    in the model and every byte of the unit changing under a one-word edit.
    DRY RUN BY DEFAULT, same two-step as the other editing tools: the first
    call writes nothing and returns 'changes' naming the widget each selector
    resolved to, plus 'state'. To apply, call again with dry_run=false and
    that 'state' as 'expect_state'. Close Studio Pro first (tool_close_app).
    ⚠️ A REPOINTED EVENT IS NOT SOMETHING mx check CAN JUDGE - it resolves
    either way - so delta 0 is not evidence here. The oracle is the screen.
    If 'project' is omitted, the configured default is used.
    """
    return edit_page(module, page, operations, project, dry_run, expect_state)


@mcp.tool()
def tool_create_document(module: str, documents: list,
                         project: str = None, dry_run: bool = True,
                         expect_state: dict = None) -> dict:
    """
    Create documents in a module: folders, JSON structures, mappings, a
    published REST service, a constant, a microflow. 'documents' is a list of
    objects, each with a 'kind', created in the order given - so a folder
    earlier in the list is a container for what comes after it.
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
      {"kind": "constant", "name": "CONST_Token", "type": "String",
       "value": "..."}
        - 'value' is required and '' is a legal one, so it is read and not
          merely truthy-checked. ⚠️ "exposed_to_client": true sends it to
          EVERY browser that loads the app, signed in or not; it is off
          otherwise, and an environment overrides the value at deployment.
      {"kind": "microflow", "name": "ACT_MyThing_Check", "returns": {...},
       "parameters": [{"name": "Thing", "entity": "MyModule.MyEntity"}],
       "roles": ["MyModule.MyRole"], "body": [...]}
        - the body is tool_edit_microflow's step vocabulary, so one builder
          serves splicing and creating. A type - 'returns', a parameter, a
          'variable' step - is written one way for all three:
          {"type": "String"} | {"entity": "My.Entity"} | {"list": "My.Entity"}.
          🔑 What a created microflow has that a spliced body cannot is
          BRANCHING: a "split" whose "true" and "false" each end in their own
          {"step": "end", "value": "..."}. Splicing has to rejoin the flow it
          cut into, and there is only one place to rejoin; nothing is being
          cut into here.
          🔴 A branch left open is REFUSED when the microflow returns
          something - an end added for you would have to invent a return
          value. A void one is closed with a single end instead.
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
    An enumeration is not created here yet: its values carry a caption per
    language, which is a second vocabulary this tool does not speak.
    tool_edit_document adds, renames and removes the values of one that
    exists.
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
