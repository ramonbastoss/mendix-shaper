"""The decisions `run_local` makes between the IDE and the socket.

No IDE and no runtime required: what is covered here is the reading, which is
where this can be wrong without anybody noticing. Run it directly:

    python tests/test_run_local.py

Why these four and not the clicking: invoking a menu item either works or
throws, and a throw is visible. Deciding *whether* to invoke, *which* process
is this working copy's runtime, and *which* port is the app are all silent when
wrong - and each one fails towards doing something to the wrong app.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import run_local  # noqa: E402

PASSED = FAILED = 0

DEPLOYMENT = r"D:\Mendix\MyApp-Dsv\deployment"
INSTANCE = {"pid": 4242, "mpr": r"D:\Mendix\MyApp-Dsv\MyApp.mpr",
            "via": "command_line"}


def check(title, got, want):
    global PASSED, FAILED
    if got == want:
        PASSED += 1
        print(f"[PASS] {title}")
    else:
        FAILED += 1
        print(f"[FAIL] {title}")
        print(f"       got  {got!r}")
        print(f"       want {want!r}")


# --- the state of the Run menu ----------------------------------------------
#
# All three rows were measured on 2026-12-11. The one worth pinning hardest is
# `RUNNING`, because it is the reading that decides *not* to click - a
# regression there starts a second runtime on a port that is already held.

check("neither item enabled is the command not being offered",
      run_local.classify(run_enabled=False, stop_enabled=False),
      run_local.UNAVAILABLE)
check("Run Locally enabled with Stop disabled is a loaded, stopped app",
      run_local.classify(run_enabled=True, stop_enabled=False),
      run_local.STOPPED)
check("Stop enabled means running",
      run_local.classify(run_enabled=False, stop_enabled=True),
      run_local.RUNNING)
check("Stop wins when both read enabled, so the fallback is not to start",
      run_local.classify(run_enabled=True, stop_enabled=True),
      run_local.RUNNING)


# --- which java process is this working copy's runtime -----------------------

JAVA = (r'"C:\Program Files\Eclipse Adoptium\jdk-21\bin\java.exe" -jar '
        r'"C:\Program Files\Mendix\10.24.13\runtime\launcher\runtimelauncher.jar" ')

check("the deployment directory on the command line identifies the runtime",
      run_local.owns_deployment(JAVA + f'"{DEPLOYMENT}"', DEPLOYMENT), True)
check("matching ignores case, because the spelling is whatever was passed",
      run_local.owns_deployment(JAVA + f'"{DEPLOYMENT.upper()}"', DEPLOYMENT), True)
check("forward slashes are the same path",
      run_local.owns_deployment(JAVA + '"' + DEPLOYMENT.replace("\\", "/") + '"',
                                DEPLOYMENT), True)
check("a trailing separator does not change the answer",
      run_local.owns_deployment(JAVA + f'"{DEPLOYMENT}\\"', DEPLOYMENT), True)

# The trap this machine actually has: checkouts whose names are prefixes of
# each other. Substring matching on the folder alone would call the copy's
# runtime ours and report somebody else's app as this one's.
SIBLING = r"D:\Mendix\MyApp-Dsv - Copia\deployment"
check("a sibling checkout whose name extends ours is not our runtime",
      run_local.owns_deployment(JAVA + f'"{SIBLING}"', DEPLOYMENT), False)
check("our runtime is not the sibling's either",
      run_local.owns_deployment(JAVA + f'"{DEPLOYMENT}"', SIBLING), False)
check("a java process that is not a runtime at all",
      run_local.owns_deployment(r'"C:\jdk\bin\java.exe" -jar gradle-wrapper.jar',
                                DEPLOYMENT), False)
check("no command line is not a match",
      run_local.owns_deployment("", DEPLOYMENT), False)
check("no deployment directory is not a match either",
      run_local.owns_deployment(JAVA + '"C:\\x\\deployment"', ""), False)


# --- which port is the app, and which is the admin port ----------------------
#
# Both of these were read off a live local run on 2026-12-11, and they are the
# reason the rule is written on the content type. The admin port answers **200**
# to an unauthenticated GET - it does not refuse one - so a rule written on the
# status code calls it the app, and the E2E suite gets handed an admin socket.

APP = {"port": 8080, "url": "http://localhost:8080/", "http_status": 200,
       "content_type": "text/html;charset=utf-8"}
ADMIN = {"port": 8090, "url": "http://localhost:8090/", "http_status": 200,
         "content_type": "application/json;charset=utf-8"}

check("the port serving HTML is the app",
      run_local.pick_serving([APP])["port"], 8080)
check("the admin port answers 200 and is still not the app",
      run_local.pick_serving([ADMIN]), {})
check("the app is picked out from beside the admin port",
      run_local.pick_serving([ADMIN, APP])["port"], 8080)
check("and would be even if the admin port sorted first",
      run_local.pick_serving([{**ADMIN, "port": 8079}, APP])["port"], 8080)
check("a redirect counts, because a login flow is still the app answering",
      run_local.pick_serving([{**APP, "http_status": 302}])["port"], 8080)
check("a 500 from the app is not something to hand to a browser",
      run_local.pick_serving([{**APP, "http_status": 500}]), {})
check("a port that refused the connection is not the app",
      run_local.pick_serving([{"port": 8080, "http_status": None,
                               "content_type": "", "error": "refused"}]),
      {})
check("nothing listening at all",
      run_local.pick_serving([]), {})


# --- one dialog and two dialogs are different shapes -------------------------
#
# ConvertTo-Json renders a one-element collection as a bare object. One dialog
# is the common case, so without this the common case is the one that breaks.

check("a single dialog arrives as an object and becomes a list",
      run_local._as_list({"title": "Errors"}), [{"title": "Errors"}])
check("two arrive as a list and stay one",
      len(run_local._as_list([{"title": "A"}, {"title": "B"}])), 2)
check("nothing on screen is an empty list, not None",
      run_local._as_list(None), [])


# --- the run's own progress window is not a question -------------------------
#
# Read off the first real invoke, 2026-12-11: within 4 s Studio Pro puts up
# 'Run Project' / 'Checking for errors...' with a lone Cancel. Reported as a
# question, it stops the caller from ever waiting for the app that is coming up.

PROGRESS = {"title": "Run Project", "text": "Checking for errors...",
            "buttons": ["Cancel"]}

check("the run's progress window is furniture",
      run_local.is_run_progress(PROGRESS), True)
check("so is the same window before it has any buttons",
      run_local.is_run_progress({"title": "Run Project", "buttons": []}), True)
check("but the same title offering an answer is a question",
      run_local.is_run_progress({"title": "Run Project",
                                 "text": "There are errors in your app.",
                                 "buttons": ["Yes", "No"]}), False)
check("and a Cancel alone does not make any window furniture",
      run_local.is_run_progress({"title": "Commit", "buttons": ["Cancel"]}),
      False)

# The other way a window is not a question, measured on the first real Stop:
# an owned window that came back with nothing in it at all.
check("a window with nothing in it is not a question",
      run_local.is_question({}), False)
check("nor one with a title and nothing to answer",
      run_local.is_question({"title": "Run Project", "text": "", "buttons": []}),
      False)
check("text alone is enough to be a question",
      run_local.is_question({"title": "Oops!", "text": "Something failed."}),
      True)
check("buttons alone are too",
      run_local.is_question({"title": "Save", "buttons": ["Yes", "No"]}), True)


# --- reading the records a sequence emitted ----------------------------------

MENU_RUNNING = {"kind": "run_menu", "run_enabled": False, "stop_enabled": True}
MENU_STOPPED = {"kind": "run_menu", "run_enabled": True, "stop_enabled": False}

check("the menu record becomes a state",
      run_local._state_from([MENU_STOPPED])["state"], run_local.STOPPED)
check("no menu record at all is unknown, carrying why",
      run_local._state_from([{"kind": "stop", "reason": "no_main_window",
                              "detail": "gone"}])["reason"],
      "no_main_window")

invoked = run_local._interpret_invoke(
    [MENU_STOPPED, {"kind": "step", "step": "invoked"},
     {"kind": "after_invoke", "dialogs": []}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("invoked with nothing on screen afterwards is an invoke that went through",
      invoked["status"], "invoked")
check("the deployment directory travels with the answer",
      invoked["deployment"], DEPLOYMENT)

# An instance matched by lock and window title carries no `.mpr` - the title
# holds the branch and never the folder - so the path has to come from the
# caller or the answer reports null for the app it just drove.
titled = run_local._interpret_invoke(
    [MENU_STOPPED, {"kind": "after_invoke", "dialogs": []}],
    {"pid": 4242, "via": "lock_and_title"}, DEPLOYMENT, run_local.RUN_ITEM,
    INSTANCE["mpr"])
check("the .mpr comes from the caller, not from the matched instance",
      titled["mpr_path"], INSTANCE["mpr"])

# The dialog is passed as a bare object on purpose: that is the shape a single
# one actually arrives in, and iterating it as a list of dicts is what used to
# throw instead of reporting the question.
asked = run_local._interpret_invoke(
    [MENU_STOPPED, {"kind": "step", "step": "invoked"},
     {"kind": "after_invoke", "dialogs":
         {"title": "Errors", "text": "There are errors in your app.",
          "buttons": ["Yes", "No"]}}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM, INSTANCE["mpr"])
check("a dialog after invoking is a question, not a failure",
      asked["status"], "needs_user_decision")
check("the dialog's own words are handed over",
      "There are errors in your app." in asked["question"], True)
check("and its buttons, since that is what there is to answer",
      "Yes, No" in asked["question"], True)

running = run_local._interpret_invoke(
    [MENU_RUNNING, {"kind": "stop", "reason": "wrong_state",
                    "detail": "generic", "dialogs": []}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("refusing to start an app that is already up is a refusal, not a question",
      running["status"], "refused")
check("and the reason names the state rather than repeating the generic text",
      "already has this app running" in running["detail"], True)

unavailable = run_local._interpret_invoke(
    [{"kind": "run_menu", "run_enabled": False, "stop_enabled": False},
     {"kind": "stop", "reason": "wrong_state", "detail": "generic",
      "dialogs": []}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("a disabled command names both situations it can be, not just one",
      "still loading" in unavailable["detail"]
      and "build has already started" in unavailable["detail"], True)
check("and an IDE that is merely busy is not reported as a question",
      unavailable["status"], "refused")

progressing = run_local._interpret_invoke(
    [MENU_STOPPED, {"kind": "step", "step": "invoked"},
     {"kind": "after_invoke", "dialogs": PROGRESS}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("the progress window after invoking does not stop the wait",
      progressing["status"], "invoked")
check("and it is still reported, not thrown away",
      progressing["ignored"], [PROGRESS])

empty = run_local._interpret_invoke(
    [MENU_RUNNING, {"kind": "after_invoke", "dialogs": {}}],
    INSTANCE, DEPLOYMENT, run_local.STOP_ITEM)
check("an empty window after Stop is not a question either",
      empty["status"], "invoked")

underway = run_local._interpret_invoke(
    [{"kind": "stop", "reason": "dialog_already_open", "detail": "generic",
      "dialogs": PROGRESS}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("a run already under way is said so, not refused as someone's dialog",
      underway["status"], "run_in_progress")

blocked = run_local._interpret_invoke(
    [{"kind": "stop", "reason": "dialog_already_open", "detail": "generic",
      "dialogs": [PROGRESS, {"title": "Save", "text": "Save changes?",
                             "buttons": ["Yes", "No"]}]}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("a real question beside the progress window still stops everything",
      blocked["status"], "needs_user_decision")

silent = run_local._interpret_invoke(
    [MENU_STOPPED, {"kind": "step", "step": "invoked"}],
    INSTANCE, DEPLOYMENT, run_local.RUN_ITEM)
check("a sequence that never reported back is unknown, not success",
      silent["status"], "unknown")

check("every record is carried through, whatever the verdict",
      len(asked["records"]), 3)


# --- paths -------------------------------------------------------------------

check("the deployment directory is derived from the .mpr, not configured",
      run_local.deployment_dir(r"D:\Mendix\MyApp-Dsv\MyApp.mpr"),
      DEPLOYMENT)


print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
