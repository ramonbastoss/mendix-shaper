"""Starting and stopping the local run, through the IDE that already holds the app.

`Run > Run Locally` is the operation, and by the distinction `studio_pro_ui`
draws it is an initiation: it opens nothing irreversible, and anything it asks
afterwards is left for a person. So this module lives on that side of the line
and inherits its rules - no `force`, no answering a question it did not raise.

**Why the menu rather than the F5 key.** They are the same command, but a
keystroke has to be delivered to a focused window. Studio Pro would have to be
brought to the front, which takes the keyboard away from whoever is using the
machine, and if the foreground race is lost the key lands somewhere else with no
error to notice. `InvokePattern` on the menu item needs no focus at all, and the
three instances measured here were driven while another window had it.

**Why the verdict does not come from the screen.** Clicking is the easy half.
What says the app is actually up is a process and a socket: the runtime is a
separate `java.exe` holding the working copy's `deployment` directory on its
command line, and it serves HTTP when it is ready. Both are readable without
looking at the IDE, which is what keeps this honest - a menu item that was
invoked is not an app that is running.

## Measured on Studio Pro 10.24.13, Windows 11, 2026-12-11

Three instances, read through UI Automation without clicking anything:

    Menu bar     File, Edit, View, App, Run, Version Control, Language, Help
    Run          Run Locally, Stop, Configuration, Default Log Level, Publish,
                 Run on Cloud Foundry (deprecated), Edit Cloud Foundry Settings
                 (deprecated), Debug, Responsive Web, Tablet Web, Phone Web,
                 View on Your Device

No `AutomationId` on any of them, as everywhere else in this IDE, so the
selectors here are English names and `check_language` guards them.

`IsEnabled` on two of those items carries the state this module needs, and all
three readings were measured:

    Run Locally  on,   Stop off     a loaded app, not running
    Run Locally  off,  Stop on      running - confirmed against a live runtime
                                    serving on 8080 at the moment of the read
    Run Locally  off,  Stop off     the command is not on offer

The last row is deliberately **not** called "no app loaded", even though an IDE
whose title is still `Mendix Studio Pro` reads that way. The same pair came back
from an instance with an app loaded and a build already running - `Run Locally`
goes disabled when the build starts and `Stop` only lights up once the runtime
is there. Two very different situations, one reading, so what this module says
about it is what it actually knows: the IDE is not offering the command.

## The app is the port serving HTML, not the lowest port

A local run leaves two ports open and **both answer 200**, which was the one
assumption worth checking:

    8080  text/html          the app
    8090  application/json   {"result":-2,"message":"Use content type ..."}

That second one is the m2ee admin port, and it does not refuse an
unauthenticated GET - it answers one. So the content type is the discriminator,
not the status code and not the port number. 8080 is also only a default:
`deployment/model/config.json` carries the real one as `ApplicationRootUrl`, and
it is read from there as a cross-check. Nothing else from that file is read or
returned - it holds the database password in clear text.

## What this does not do

It does not run `mx check` first. The consistency check on an app this size is
minutes, and Studio Pro runs its own as part of the build anyway - paying for it
twice to pre-empt a dialog is worse than reading the dialog. If errors stop the
run, they come back as the IDE's own question, unanswered.

Nothing here imports MCP, and nothing imports `tools`.
"""

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request

from engine import studio_pro_ui as ui

RUN_MENU = "Run"
RUN_ITEM = "Run Locally"
STOP_ITEM = "Stop"

# States of the pair (Run Locally, Stop). See the table in the module docstring.
# `UNAVAILABLE` covers two situations that are one reading: a model still
# loading, and a build already under way. Naming it after either one would be
# asserting something the menu does not say.
UNAVAILABLE = "unavailable"
STOPPED = "stopped"
RUNNING = "running"

# A build of a large app is minutes, and the runtime boot measured 2.4 s on top
# of it. This ceiling is for the whole of both. It is not a deadline the run has
# to meet - timing out here reports where it got to and leaves it running.
DEFAULT_READY_TIMEOUT = 420

# How long to watch for a dialog after invoking. The IDE puts its errors dialog
# up immediately; the build takes minutes, so waiting longer here would just be
# waiting for the build with the wrong clock.
DIALOG_GRACE_MS = 4000

POLL_SECONDS = 3
PROBE_TIMEOUT = 3
_PS_TIMEOUT = 60

# `Run Locally` puts its own window up immediately, and it is not a question.
# Measured 2026-12-11, within 4 s of the invoke:
#
#     title 'Run Project'   text 'Checking for errors...'   buttons ['Cancel']
#
# `studio_pro_ui.FURNITURE_TITLES` does not cover it - that list is the version
# control furniture - so without this the first real run reports
# "needs_user_decision" over a progress bar and never waits for the app. The
# module's own warning applies and is why the rule is not "it has a Cancel":
# a progress window has one, so the button alone separates nothing. The title
# plus *only* Cancel does.
RUN_PROGRESS_TITLES = ("Run Project",)

# The runtime is launched as one of these holding the deployment directory on
# its command line - the same contract `runtimelauncher.jar` publishes when it
# is started by hand.
_RUNTIME_IMAGES = ("java.exe", "javaw.exe")


# --- reading the state, without clicking -----------------------------------

def classify(run_enabled: bool, stop_enabled: bool) -> str:
    """The app's run state, from the two menu items.

    `Stop` is read first on purpose. The one state that was not measured is a
    running app, so the rule is written to fail towards "do not click Run"
    rather than towards starting a second runtime on a port that is taken.
    """
    if stop_enabled:
        return RUNNING
    if run_enabled:
        return STOPPED
    return UNAVAILABLE


def _as_list(value) -> list:
    """Whatever PowerShell produced, as a list.

    `ConvertTo-Json` renders a one-element collection as a bare object and a
    longer one as an array, so a single dialog arrives as a dict and two arrive
    as a list of dicts. `_records` sidesteps this for the top level by emitting
    one object per line, but a collection nested *inside* a record still goes
    through it - and one dialog is the common case, not the edge.
    """
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, (list, tuple)):
        return [v for v in value if isinstance(v, dict)]
    return []


def is_run_progress(dialog: dict) -> bool:
    """Whether a window is the run's own progress, rather than a question.

    Narrow on purpose. The same window is where the IDE reports consistency
    errors, and that version offers something to answer - so anything beyond a
    lone `Cancel` falls through to being treated as a question, which is the
    direction that cannot lose work.
    """
    title = (dialog.get("title") or "").strip()
    buttons = [b.strip() for b in (dialog.get("buttons") or []) if b.strip()]
    return title in RUN_PROGRESS_TITLES and buttons in ([], ["Cancel"])


def is_question(dialog: dict) -> bool:
    """Whether a window is something a person can actually answer.

    Two ways to fail that, and both were measured rather than imagined. The
    run's own progress window is one (see `is_run_progress`). The other turned
    up on the first real `Stop`: an owned window carrying no title, no text and
    no buttons at all - gone or still being built by the time it was read. A
    window with nothing in it cannot be a question put to anybody, and
    reporting it as one sends a caller to interrupt somebody over blank space.
    """
    if is_run_progress(dialog):
        return False
    text = (dialog.get("text") or "").strip()
    buttons = [b.strip() for b in (dialog.get("buttons") or []) if b.strip()]
    return bool(text or buttons)


def _split_dialogs(dialogs: list[dict]) -> tuple[list[dict], list[dict]]:
    """(ignored, questions) - what cannot be answered, and what can."""
    return ([d for d in dialogs if not is_question(d)],
            [d for d in dialogs if is_question(d)])


def _read_items_body() -> str:
    """PowerShell that expands the Run menu, reads it, and closes it again.

    Collapsing matters: an expanded menu left on screen swallows the next click
    the user makes anywhere in the IDE.
    """
    return f"""
$run = Named $m $CT::MenuItem {ui._ps_string(RUN_MENU)}
if ($null -eq $run) {{ Stop-Here 'menu_not_found' 'The menu bar has no Run menu.' @() }}
[void](Expand-El $run)
$runItem = Named $run $CT::MenuItem {ui._ps_string(RUN_ITEM)} -Prefix
$stopItem = Named $run $CT::MenuItem {ui._ps_string(STOP_ITEM)}
if ($null -eq $runItem -or $null -eq $stopItem) {{
  $p = $run.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern); $p.Collapse()
  Stop-Here 'menu_not_found' 'The Run menu has no Run Locally and Stop pair.' @()
}}
Emit ([pscustomobject]@{{ kind='run_menu'
                         run_enabled=[bool]$runItem.Current.IsEnabled
                         stop_enabled=[bool]$stopItem.Current.IsEnabled }})
"""


def _preamble_body(pid: int) -> str:
    """Main window, and a refusal to drive anything behind an open dialog."""
    return f"""
$FURNITURE = @({','.join(ui._ps_string(t) for t in ui.FURNITURE_TITLES)})
$PROC = {int(pid)}
$main = Get-MainWindow $PROC
if ($null -eq $main) {{ Stop-Here 'no_main_window' 'The IDE has no main window.' @() }}
$known = @(Get-Windows $PROC | ForEach-Object {{ $_.hwnd }})
$pre = Other-Dialogs $PROC $known
if ($pre.Count -gt 0) {{ Stop-Here 'dialog_already_open' 'A dialog was already on screen; nothing was clicked.' $pre }}
$m = El $main.hwnd
"""


def _collapse_and_stop(reason: str, detail: str) -> str:
    return f"""
  $p = $run.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern); $p.Collapse()
  Stop-Here {ui._ps_string(reason)} {ui._ps_string(detail)} (Other-Dialogs $PROC @($main.hwnd))
"""


def _invoke_body(item: str, expect: str) -> str:
    """Invoke one item of the Run menu, having checked the state it needs.

    The state is re-read inside the same script rather than trusted from an
    earlier call: between two PowerShell processes the app can finish starting,
    and clicking `Run Locally` on an app that just came up is how a second
    runtime gets launched at a port that is already taken.
    """
    target = "$runItem" if item == RUN_ITEM else "$stopItem"
    return f"""
$state = if ([bool]$stopItem.Current.IsEnabled) {{ '{RUNNING}' }}
         elseif ([bool]$runItem.Current.IsEnabled) {{ '{STOPPED}' }}
         else {{ '{UNAVAILABLE}' }}
Emit ([pscustomobject]@{{ kind='state'; value=$state }})
if ($state -ne {ui._ps_string(expect)}) {{
{_collapse_and_stop('wrong_state', 'The Run menu is not in the state this needs; nothing was clicked.')}
}}
Invoke-El {target}
Step 'invoked' {ui._ps_string(f'{RUN_MENU} > {item}')}
Start-Sleep -Milliseconds {DIALOG_GRACE_MS}
Emit ([pscustomobject]@{{ kind='after_invoke'; dialogs=(Other-Dialogs $PROC @($main.hwnd)) }})
"""


def menu_state(pid: int, timeout: int = 60) -> dict:
    """Read the Run menu without invoking anything."""
    records = ui._run(_preamble_body(pid) + _read_items_body() + """
$p = $run.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
$p.Collapse()
""", timeout=timeout)
    return _state_from(records)


def _state_from(records: list[dict]) -> dict:
    stop = next((r for r in records if r.get("kind") == "stop"), None)
    menu = next((r for r in records if r.get("kind") == "run_menu"), None)
    if menu is None:
        return {"status": "unknown",
                "reason": (stop or {}).get("reason", "no_menu_record"),
                "detail": (stop or {}).get("detail", ""),
                "dialogs": _as_list((stop or {}).get("dialogs")),
                "records": records}
    return {"status": "read",
            "state": classify(bool(menu["run_enabled"]), bool(menu["stop_enabled"])),
            "run_enabled": bool(menu["run_enabled"]),
            "stop_enabled": bool(menu["stop_enabled"]),
            "records": records}


# --- finding the runtime, which is where the real answer is ----------------

def _powershell_lines(script: str, timeout: int = _PS_TIMEOUT) -> list[dict]:
    """One JSON object per line, the same shape the UI sequences emit.

    `stdin=DEVNULL` and `-NonInteractive` for the reason stated everywhere else
    in this server: under the stdio transport, a child that inherits stdin and
    waits on it hangs the server rather than itself.
    """
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            text=True,
        )
    except subprocess.TimeoutExpired:
        return []
    out = []
    for line in (result.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def deployment_dir(mpr_path: str) -> str:
    """Where the build lands, derived from the `.mpr` rather than configured.

    Studio Pro puts it next to the model in every layout it produces, and a
    second place to configure it is a second thing that can point at a
    different checkout than the one being driven.
    """
    return os.path.join(os.path.dirname(os.path.abspath(mpr_path)), "deployment")


def owns_deployment(command_line: str, deployment: str) -> bool:
    """Whether a process command line is the runtime of this working copy.

    Matching on the deployment path rather than on a port is what makes several
    checkouts distinguishable: ports are a guess about which app answered,
    while the path is the app. Case-insensitive and separator-normalised,
    because the command line carries whatever spelling the launcher was handed.
    """
    if not command_line or not deployment:
        return False
    def norm(text):
        return text.replace("/", "\\").rstrip("\\").lower()
    return norm(deployment) in norm(command_line)


def find_runtime(deployment: str) -> dict:
    """The runtime process serving this working copy, or `{}`.

    Queried by image name and filtered here rather than with a WQL `LIKE`: the
    filter is then a pure function with the matching rule in one place, and it
    is the part that can quietly be wrong.
    """
    names = " -or ".join(f"$_.Name -eq '{n}'" for n in _RUNTIME_IMAGES)
    records = _powershell_lines(f"""
Get-CimInstance Win32_Process | Where-Object {{ {names} }} | ForEach-Object {{
  [pscustomobject]@{{ kind='proc'; procid=$_.ProcessId; cmd=$_.CommandLine }} |
    ConvertTo-Json -Compress
}}
""")
    for record in records:
        if record.get("kind") == "proc" and owns_deployment(record.get("cmd") or "", deployment):
            return {"pid": int(record["procid"]), "command_line": record.get("cmd")}
    return {}


def listening_ports(pid: int) -> list[int]:
    """TCP ports that process is listening on, deduplicated.

    One port appears twice, once for `::1` and once for `127.0.0.1` - measured
    on the launcher started by hand on 2026-12-11.
    """
    records = _powershell_lines(f"""
Get-NetTCPConnection -State Listen -OwningProcess {int(pid)} -ErrorAction SilentlyContinue |
  ForEach-Object {{ [pscustomobject]@{{ kind='port'; port=$_.LocalPort }} | ConvertTo-Json -Compress }}
""")
    ports = {int(r["port"]) for r in records if r.get("kind") == "port"}
    return sorted(ports)


def probe(port: int, timeout: int = PROBE_TIMEOUT) -> dict:
    """GET `/` on a local port and report the status and the content type.

    The content type is not decoration here, it is the whole discrimination -
    see `pick_serving`. An HTTP error is still an answer and is reported as one.
    """
    url = f"http://localhost:{port}/"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return {"port": port, "url": url, "http_status": response.status,
                    "content_type": response.headers.get("Content-Type", "")}
    except urllib.error.HTTPError as e:
        return {"port": port, "url": url, "http_status": e.code,
                "content_type": e.headers.get("Content-Type", "") if e.headers else ""}
    except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
        return {"port": port, "url": url, "http_status": None,
                "content_type": "", "error": str(e)[:200]}


def pick_serving(probes: list[dict]) -> dict:
    """The probe that is serving the app, or `{}`.

    Measured 2026-12-11 against a live local run: **both** ports answer 200.
    8080 returns `text/html` and 8090 returns `application/json` saying
    `{"result":-2,"message":"Use content type 'application/json' ..."}` - the
    m2ee admin port, answering rather than refusing. A rule written on the
    status code would have called either one the app, and a rule written on the
    port number would be a guess about a default that is configurable.

    So: the app is the one that serves HTML. Lowest port breaks a tie, only to
    keep the answer stable between calls.
    """
    serving = [p for p in probes
               if p.get("http_status") is not None
               and 200 <= p["http_status"] < 400
               and "text/html" in (p.get("content_type") or "").lower()]
    return sorted(serving, key=lambda p: p["port"])[0] if serving else {}


def declared_url(deployment: str) -> str:
    """The app URL the build itself wrote, or `""`.

    `ApplicationRootUrl` in `deployment/model/config.json` is what mxbuild put
    there from the configuration Studio Pro is running, so it is the authority
    on the port - the probe is the authority on whether anything is behind it.
    Carried alongside the probed URL rather than instead of it, so a
    disagreement between the two is visible instead of silently resolved.

    Nothing else is read out of that file and nothing else is returned from it:
    it holds the database password in clear text.
    """
    path = os.path.join(deployment, "model", "config.json")
    try:
        with open(path, encoding="utf-8") as f:
            return str(json.load(f).get("Configuration", {})
                       .get("ApplicationRootUrl", "") or "")
    except (OSError, ValueError):
        return ""


def log_tail(deployment: str, lines: int = 25) -> list[str]:
    """The end of the runtime's own log, for when nothing came up.

    `m2ee_log.txt` is where the container writes; it is the file that said
    "Ready to accept admin requests" in the run measured by hand.
    """
    path = os.path.join(deployment, "log", "m2ee_log.txt")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return [line.rstrip() for line in f.readlines()[-lines:]]
    except OSError:
        return []


def observe(deployment: str) -> dict:
    """Whatever is true right now about this working copy's runtime."""
    runtime = find_runtime(deployment)
    if not runtime:
        return {"phase": "no_runtime"}
    ports = listening_ports(runtime["pid"])
    probes = [probe(p) for p in ports]
    serving = pick_serving(probes)
    return {
        "phase": "serving" if serving else "booting",
        "runtime_pid": runtime["pid"],
        "ports": ports,
        "probes": probes,
        "url": serving.get("url"),
        "declared_url": declared_url(deployment),
    }


# --- the two operations -----------------------------------------------------

def _resolve(mpr_path: str, git_branch: str | None) -> tuple[dict, dict]:
    """The instance holding this working copy, with the language guard applied."""
    instance = ui.resolve_instance(mpr_path, git_branch=git_branch)
    if instance["status"] != "found":
        return instance, {"status": "refused",
                          "reason": "instance_" + instance["status"],
                          "instance": instance,
                          "detail": instance.get("detail", "")}
    language = ui.check_language(instance["pid"])
    if language["status"] != "ok":
        return instance, {"status": "refused", "reason": "ui_language",
                          "language": language, "detail": language.get("detail", "")}
    return instance, {}


def start(mpr_path: str, git_branch: str | None = None, wait: bool = True,
          timeout: int = DEFAULT_READY_TIMEOUT,
          ui_timeout: int = ui.DEFAULT_UI_TIMEOUT) -> dict:
    """Run the app locally through the IDE that has it open.

    Idempotent by looking before clicking: a runtime already serving this
    deployment directory is reported as it is. That matters more than it
    sounds - `Run Locally` on an app that is already up does not fail quietly,
    it takes a port that is held and puts an error on someone's screen.

    With `wait`, returns when the app answers HTTP or when `timeout` passes.
    A timeout is not a failure and nothing is cancelled: the reply says which
    phase it reached and the run carries on.
    """
    deployment = deployment_dir(mpr_path)

    already = observe(deployment)
    if already["phase"] != "no_runtime":
        return {**already,
                "status": "already_running",
                "mpr_path": os.path.abspath(mpr_path),
                "deployment": deployment,
                "detail": ("A runtime is already serving this working copy, so "
                           "nothing was clicked. Call stop first if it needs to "
                           "pick up a change.")}

    instance, refusal = _resolve(mpr_path, git_branch)
    if refusal:
        return refusal

    records = ui._run(
        _preamble_body(instance["pid"]) + _read_items_body()
        + _invoke_body(RUN_ITEM, STOPPED),
        timeout=ui_timeout,
    )
    verdict = _interpret_invoke(records, instance, deployment, RUN_ITEM,
                                os.path.abspath(mpr_path))
    # A run already under way is something to wait on, not something to refuse:
    # the app the caller asked for is on its way up either way.
    if verdict["status"] not in ("invoked", "run_in_progress"):
        return verdict

    if not wait:
        return {**verdict, "status": "starting",
                "detail": ("Run Locally was invoked. The build runs for minutes "
                           "on a large app; call again to pick up where it got "
                           "to, or read the console in the IDE.")}
    return {**verdict, **_wait_until_serving(deployment, timeout, instance)}


def stop(mpr_path: str, git_branch: str | None = None,
         ui_timeout: int = ui.DEFAULT_UI_TIMEOUT) -> dict:
    """Stop the local run through the same menu.

    Through the IDE rather than by killing the `java.exe` this module can
    already identify: the runtime is the IDE's child and Studio Pro keeps its
    own notion of a running app - the console, the state of these very menu
    items, the debugger. A killed process leaves that notion behind, and the
    next `Run Locally` is then being asked of an IDE that disagrees with the
    machine.
    """
    deployment = deployment_dir(mpr_path)
    before = observe(deployment)

    instance, refusal = _resolve(mpr_path, git_branch)
    if refusal:
        return refusal

    records = ui._run(
        _preamble_body(instance["pid"]) + _read_items_body()
        + _invoke_body(STOP_ITEM, RUNNING),
        timeout=ui_timeout,
    )
    verdict = _interpret_invoke(records, instance, deployment, STOP_ITEM,
                                os.path.abspath(mpr_path))
    if verdict["status"] != "invoked":
        if verdict["status"] == "run_in_progress":
            return {**verdict, "status": "refused", "reason": "run_in_progress",
                    "detail": ("A run is starting - Studio Pro's own progress "
                               "window is up. Stop is not on offer until the "
                               "runtime is there. Nothing was clicked.")}
        if verdict.get("reason") == "wrong_state" and before["phase"] == "no_runtime":
            return {**verdict, "status": "not_running",
                    "detail": ("Stop is disabled and no runtime holds this "
                               "deployment directory, so there was nothing to "
                               "stop. Nothing was clicked.")}
        return verdict

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if find_runtime(deployment) == {}:
            return {**verdict, "status": "stopped", "was": before}
        time.sleep(POLL_SECONDS)
    return {**verdict, "status": "stopping", "was": before,
            "still_there": find_runtime(deployment),
            "detail": ("Stop was invoked and the runtime process is still up "
                       "after 60s. Nothing was killed.")}


def _interpret_invoke(records: list[dict], instance: dict, deployment: str,
                      item: str, mpr_path: str = None) -> dict:
    """Turn the records of one invoke into an answer, keeping all of them.

    Every record is carried through whatever happens. Where a menu sequence
    stopped is the thing a caller needs when a dialog has been left on
    somebody's screen, and a status alone cannot say it.
    """
    state = _state_from(records)
    stop_record = next((r for r in records if r.get("kind") == "stop"), None)
    after = next((r for r in records if r.get("kind") == "after_invoke"), None)

    base = {
        "pid": instance["pid"],
        # From the caller, not from `instance`: an instance resolved by lock and
        # title has no `.mpr` on its command line to report, and that is exactly
        # the case where a null path in the answer is most confusing.
        "mpr_path": mpr_path,
        "resolved_via": instance.get("via"),
        "deployment": deployment,
        "menu_state": state.get("state"),
        "records": records,
    }

    if stop_record:
        reason = stop_record.get("reason")
        dialogs = _as_list(stop_record.get("dialogs"))
        # Two different things, kept apart: the menu being in the wrong state is
        # this module declining to act and nothing is waiting on screen, while a
        # dialog is a question somebody has to answer. Calling both
        # "needs_user_decision" would send an agent to interrupt a person over
        # an IDE that is merely busy.
        if reason == "wrong_state":
            return {**base, "status": "refused", "reason": reason,
                    "dialogs": dialogs,
                    "detail": _wrong_state_detail(state.get("state"), item)}
        # A run that is already starting looks like "a dialog was already on
        # screen", because its progress window is one. Saying so beats refusing
        # over the IDE's own progress bar.
        ignored, questions = _split_dialogs(dialogs)
        if reason == "dialog_already_open" and ignored and not questions:
            return {**base, "status": "run_in_progress", "reason": reason,
                    "ignored": ignored,
                    "detail": ("Studio Pro already has a run under way - its "
                               "progress window is on screen. Nothing was "
                               "clicked.")}
        return {**base, "status": "needs_user_decision", "reason": reason,
                "dialogs": dialogs, "question": stop_record.get("detail", "")}

    if after is None:
        return {**base, "status": "unknown",
                "detail": (f"The sequence ended without reporting what happened "
                           f"after {item}. Look at the IDE before calling again; "
                           f"it may have a dialog open.")}

    ignored, dialogs = _split_dialogs(_as_list(after.get("dialogs")))
    if dialogs:
        return {**base, "status": "needs_user_decision", "reason": "dialog_after_invoke",
                "dialogs": dialogs, "ignored": ignored,
                "question": (
                    f"{RUN_MENU} > {item} was invoked and Studio Pro put a "
                    f"question up that nothing here answered. It says:\n\n"
                    + "\n\n".join(d.get("text", "") for d in dialogs if d.get("text"))
                    + "\n\nButtons: "
                    + ", ".join(b for d in dialogs for b in d.get("buttons", []))
                    + ("\n\nConsistency errors stop a local run this way. Answer "
                       "it in the IDE, or fix the errors and call again."
                       if item == RUN_ITEM else
                       "\n\nAnswer it in the IDE, then call again."))}

    return {**base, "status": "invoked", "ignored": ignored}


def _wrong_state_detail(state: str | None, item: str) -> str:
    if state == UNAVAILABLE:
        return ("Both Run Locally and Stop are disabled, so Studio Pro is not "
                "offering the command. Measured in two situations: a window "
                "that exists while its model is still loading, and an app whose "
                "build has already started - Run Locally goes disabled then and "
                "Stop only lights up once the runtime is up. Give it time and "
                "call again; the console in the IDE says which of the two it "
                "is. Nothing was clicked.")
    if state == RUNNING and item == RUN_ITEM:
        return ("Stop is enabled, so Studio Pro already has this app running. "
                "Nothing was clicked. Stop it first if it needs to pick up a "
                "change.")
    if state == STOPPED and item == STOP_ITEM:
        return ("Stop is disabled, so Studio Pro does not have this app "
                "running. Nothing was clicked.")
    return (f"The Run menu was in state {state!r}, which is not what "
            f"{item} needs. Nothing was clicked.")


def _wait_until_serving(deployment: str, timeout: int, instance: dict) -> dict:
    """Poll the process and the socket until the app answers, or time out.

    Polling here rather than inside the PowerShell sequence keeps the UI script
    short: a script that sits for minutes holds a handle to a window that can be
    gone by the time it looks again, and it would also be the thing deciding
    what "ready" means. That decision belongs with the socket.
    """
    deadline = time.monotonic() + timeout
    started = time.monotonic()
    last = {"phase": "no_runtime"}
    while time.monotonic() < deadline:
        last = observe(deployment)
        if last["phase"] == "serving":
            return {**last, "status": "running",
                    "seconds": round(time.monotonic() - started, 1)}
        time.sleep(POLL_SECONDS)

    waited = round(time.monotonic() - started, 1)
    phase = last.get("phase")
    return {
        **last,
        "status": "timed_out",
        "seconds": waited,
        "log_tail": log_tail(deployment),
        "detail": (
            f"Run Locally was invoked and the app was not serving after "
            f"{waited}s. Nothing was cancelled - the run is still going. "
            + ("No runtime process holds this deployment directory yet, which "
               "is what a build still running looks like; the console in the "
               "IDE is where its progress is."
               if phase == "no_runtime" else
               "The runtime process is up but no port is answering yet, so it "
               "is still booting.")
            + " Call again to pick up where it got to."),
    }
