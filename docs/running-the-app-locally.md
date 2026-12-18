# Running the app locally

Measured on Studio Pro 10.24.13, MPRv2, Git-backed app, Windows 11, 2026-12-11.

`controlling-studio-pro.md` is about the process and `driving-studio-pro.md` is
about operating its menus. This note is about one operation in particular —
`Run > Run Locally` — and it is the only one here whose result is not on the
screen at all.

## What a local run actually is

Studio Pro is not the thing that runs the app. It builds a deployment directory
and starts a separate JVM, and that JVM is the Mendix runtime. The proof is in
the working copy, written by the IDE's own run:

```
<working copy>\deployment\log\m2ee_log.txt

[rtlauncher:container$] INFO Container start took 2398. Ready to accept
admin requests.
```

`rtlauncher` is `runtime\launcher\runtimelauncher.jar`, shipped beside
`modeler\` in every Studio Pro install. Started by hand on 2026-12-11 it
publishes its own contract, one missing piece at a time:

```
(no arguments)        Missing environment variable: MX_INSTALL_PATH
                      Missing program argument: deployment directory
+ both                The environment variable M2EE_ADMIN_PASS is not defined
+ M2EE_ADMIN_PASS     container up, listening on the admin port
```

Measured: with those three it boots and waits. It does **not** start the app —
that is a separate instruction over the admin port — so booting the container
touches no database.

Two consequences for this server. The runtime is identifiable from outside the
IDE, which is where the verdict comes from. And the IDE is a client of it,
which is why `Stop` goes through the menu rather than through killing a process
— see the last section.

## Why the menu and not F5

They are the same command. `F5` has to be delivered to a focused window, which
means bringing Studio Pro to the front and taking the keyboard from whoever is
at the machine — and if that race is lost the key lands in another window with
no error to notice. `InvokePattern` on the menu item needs no focus, and every
sequence here was driven while another window had it.

## The Run menu, as measured

```
File  Edit  View  App  Run  Version Control  Language  Help

Run >  Run Locally            Stop                 Configuration
       Default Log Level      Publish              Run on Cloud Foundry (deprecated)
       Edit Cloud Foundry Settings (deprecated)    Debug
       Responsive Web         Tablet Web           Phone Web
       View on Your Device
```

No `AutomationId` on any of them, as everywhere else in this IDE, so every
selector is an English control name and `check_language` guards them. Unlike
the version control menu, none of these names ends in `.` — there are no
ellipses to prefix-match around.

## Two menu items carry the state

`IsEnabled` on `Run Locally` and `Stop` is the whole state machine, and all
three readings were measured on real instances:

| Run Locally | Stop | means |
|---|---|---|
| on | off | a loaded app, not running |
| off | on | running — confirmed against a live runtime serving at that moment |
| off | off | the command is not on offer |

The third row is the one worth being careful about. It is **not** "no app
loaded", even though an IDE still titled `Mendix Studio Pro` reads that way.
The same pair came back from an instance with an app loaded and a build already
under way: `Run Locally` goes disabled when the build starts, and `Stop` only
lights up once the runtime exists. Two different situations, one reading — so
what gets reported is what is actually known, that the IDE is not offering the
command.

`Stop` is read before `Run Locally` for the same reason. The one state that
would be expensive to get wrong is a running app, so the rule falls towards
*do not click Run* rather than towards starting a second runtime on a port that
is already held.

## The verdict is a process and a socket, not the screen

The runtime is a `java.exe` or `javaw.exe` carrying the working copy's
deployment directory on its command line:

```
javaw.exe "-DMX_LOG_LEVEL=INFO" ... -Dmendix.live-preview=enabled
  -jar "...\runtime\launcher\runtimelauncher.jar"
  "C:\path\to\MyApp-Dsv\deployment"
```

Matching on that path rather than on a port is what makes several checkouts
distinguishable — a port is a guess about which app answered, the path is the
app. It also has a trap worth a test: checkouts whose names are prefixes of
each other (`MyApp-Dsv` and `MyApp-Dsv - Copia`). Normalising to the
`...\deployment` suffix keeps them apart; a substring match on the folder name
alone would report the copy's runtime as this one's.

Timings, start to serving, on a large app with a warm deployment directory:

```
 0-20 s   no runtime process         the build
30-50 s   process up, nothing serving  the runtime booting
   ~60 s  serving                    measured 62.7 s and 63.9 s on two runs
   ~10 s  Stop to process gone
```

## Both ports answer 200

A local run leaves two ports open, and the assumption worth checking was which
one is the app:

```
8081  200  text/html;charset=utf-8          the app
8091  200  application/json;charset=utf-8   {"result":-2,"message":"Use content
                                             type 'application/json' for
                                             requests to this application."}
```

That second one is the m2ee admin port, and it does **not** refuse an
unauthenticated GET — it answers one. So a rule written on the status code
calls either one the app, and a rule written on the port number is a guess
about a default. **The content type is the discriminator.**

The port is not a constant either: two working copies measured the same day
served on 8080 and on 8081, each with its admin port ten above it. That +10
held on both and is recorded as an observation, not used as a rule. What the
build itself declares is authoritative and cheap to read:

```
<working copy>\deployment\model\config.json
  Configuration.ApplicationRootUrl = http://localhost:8081/
```

It agreed with the probe on every run measured. Nothing else is read out of
that file and nothing else should be: it also carries the database password in
clear text.

## Two windows that are not questions

The rule elsewhere in this server is that a dialog nobody here opened is handed
back unanswered. Applying it naively to a run reports a progress bar as a
question. Both of these were found by running the thing for real, not by
reading the tree:

**The run's own progress window**, up within 4 seconds of the invoke:

```
title    Run Project
text     Checking for errors...
buttons  [Cancel]
```

`FURNITURE_TITLES` in `studio_pro_ui` does not cover it — that list is the
version control furniture. Reported as a question, it stops the caller from
ever waiting for the app that is on its way up.

**An empty window after `Stop`**: owned, and carrying no title, no text and no
buttons at all — gone or not yet built by the time it was read. Reported as a
question, it produced a `needs_user_decision` whose text was blank, while the
stop had in fact worked.

So the test is not "is it the progress window", it is **can a person answer
it**: a window with no text and no buttons is nobody's question, whatever its
title. The run's progress window is excluded by title *and* by having nothing
but `Cancel` — a `Cancel` alone excludes nothing, because a progress window
having one is exactly why buttons cannot be the test on their own.

**Not measured:** the same `Run Project` window is where consistency errors are
reported, and that version offers something to answer. Its shape has not been
seen, so anything beyond a lone `Cancel` falls through to being treated as a
question — the direction that cannot lose work.

## Why `Stop` goes through the IDE

The runtime process is identifiable, and killing it would be one line. It is
still the wrong move. Studio Pro keeps its own notion of a running app — the
console, the state of these two menu items, the debugger — and that notion is
not derived from the process. Kill the JVM and the IDE is left disagreeing with
the machine, which the next `Run Locally` is then asked of.
