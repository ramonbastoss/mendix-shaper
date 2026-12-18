# mendix-shaper

MCP server that edits a Mendix app's model from outside Studio Pro, by writing
the `.mxunit` files directly — no Model SDK, no model server, no working copy.

The write-side counterpart to
[mendix-mapper](https://github.com/ramonbastoss/mendix-mapper), which reads the
same model and never changes it. Two servers rather than one on
purpose: the split between reading and writing has to be visible in the tool
name that reaches the model, not buried in documentation. `mcp__mendix-mapper__`
answers questions; `mcp__mendix-shaper__` changes things.

## Why not the Model SDK

The Mendix Model SDK is the supported way to mutate a model, and where it is
available it is the better tool: it knows the metamodel, so it cannot write a
structurally invalid document.

It is not always available. `createTemporaryWorkingCopy()` talks to a project
service and a model server, and a private Mendix Platform deployment may ship
the repository service without them — or without a token scope that reaches
them. When that happens the SDK is not slow, it is simply off, and every script
built on it stops.

This server depends on none of that. It needs the `.mpr` and the `mprcontents/`
folder sitting on disk, which is what a plain `git clone` already gives you.
What it gives up in exchange is the metamodel: nothing here knows that a
microflow needs a start event, so nothing here stops you from writing one that
does not have it. See **Safety** below for what that costs and how it is
contained.

What partly fills the gap is measurement. [`docs/`](docs/) collects what Studio
Pro actually does to a model and what Mendix notices when a write does not do
the same — starting with the one that is easy to get half right, since creating
an attribute is also an access-rule change. Those notes are what an editing
tool has to encode, because nothing in the format will enforce it.

## How a Mendix model is stored

Two files, and both have to stay in step:

- **`mprcontents/<2>/<2>/<unit-id>.mxunit`** — one **BSON** document per unit
  (a module, a microflow, a page, a domain model). Plain BSON: `bson.decode`
  and `bson.encode` round-trip it byte for byte.
- **`<App>.mpr`** — SQLite with a single table, `Unit`, holding one row per
  unit with its `ContainerID`, its `ContainmentName`, and a `ContentsHash`
  that is `base64(sha256(blob))`.

So writing a unit is three steps: decode, edit the dictionary, encode; write
the blob; update that row's `ContentsHash`. `engine/storage.py` is that, and
nothing more.

The row is also where a unit's *place* lives, since a blob does not record who
holds it — so adding, moving and removing a document are row operations that
leave the bytes alone. See [docs/moving-a-unit.md](docs/moving-a-unit.md).

## How the repository is laid out

An MCP server is a contract between something that improvises and something
that does not. The deterministic half is usually an API somebody else wrote.
Here there is none to call — so it has to be built, and kept separable from
the server that exposes it.

| | |
|---|---|
| `engine/` | does the work. Knows the model, knows nothing about MCP. |
| `tools/` | one module per exposed tool: validate arguments, call the engine, shape the answer. |
| `server.py` | registration, and the docstring each tool is read through. |
| `docs/` | what Studio Pro does, measured — see [`docs/`](docs/). |
| `tests/` | one file per module, run directly (`python tests/test_storage.py`). No runner is a dependency. |

The dependency runs one way, and that is the whole point of the split: the
engine can be exercised directly, over a corpus, against what Studio Pro
actually produced, which is the only way "deterministic" gets to mean anything
here. Behind a stdio transport none of that is reachable.

Inside the engine the same rule repeats, each layer knowing less than the one
above it:

| | |
|---|---|
| `engine/storage.py` | one unit's bytes and one unit's place: decode, encode, hash, containment, the guards. No Mendix semantics. |
| `engine/documents.py` | one decoded unit as a tree: walk it, flatten it, rewrite its string leaves. No disk. |
| `engine/model.py` | every unit at once: containment, which module a document lives in, and whether a qualified name points at anything. |
| `engine/rename.py` | the first operation built on all three. |
| `engine/associations.py` | moving one end of an association, with the storage identity and the access rules that travel with it. |
| `engine/microflows.py` | building a microflow's steps and graph, and editing one that already exists — including how a node with no name is pointed at. |

An operation is a **function from one decoded document to another**, and
`storage` is the only thing that touches disk. That is what makes a dry run
free — it is simply not calling the writer — and it is why `rename.plan()`
returns what it *would* change instead of changing it.

## Safety

The failure modes here are not symmetrical, and the design leans on the
difference.

**Editing a value** — a string, a flag, a number already present in the
document — is cheap to verify and hard to get catastrophically wrong.

**Editing structure** is not. A reference is a GUID, and a GUID pointing at
nothing does not produce a consistency error: it takes the model loader down
with a `KeyNotFoundException` that names the missing key and nothing else — not
the unit it was found in. In a six-thousand-unit app, finding it again is a
sweep.

Four things follow from that:

1. **`ContentsHash` is not an integrity check.** A blob edited without updating
   its hash loads normally; the field exists for conflict detection, not for
   catching a bad write. Nothing here may rely on Mendix noticing a mistake.
2. **Round-trip before write.** Before a unit is modified, it is re-encoded
   from its own untouched decode and compared with the bytes on disk. If they
   differ, the write is refused: an encoder that is not faithful for this unit
   would smear unrelated changes across the document.
3. **Validate after write, in two passes.** `mx check` catches a reference
   broken *by name* (`CE1613`). It does not catch a broken GUID — only loading
   the model does. `tool_validate_model` therefore runs `mx dump-mpr` first, as
   a loader canary, and `mx check` second.
4. **Rollback is git.** The model lives in a git working copy; every write is
   reversible with `git checkout` on `mprcontents/` and the `.mpr`. This server
   does not run that for you, by design — reverting is a destructive action and
   belongs to whoever is watching.

**A tool refuses an argument it does not declare.** FastMCP's default is to
drop one, so a caller that misspells `save_as_baseline` gets a run that saves
no baseline and a reply that reads like success. Every registered tool is
hardened at startup — pydantic raises on the extra key, and the published
schema says `additionalProperties: false` so a client can refuse it before
sending. A call that was meant to be governed by an argument should fail, not
quietly run on the default; that matters most for the tools this server does
not have yet.

**Close Studio Pro before writing.** It holds the `.mpr` open and keeps the
model in memory; saving from it afterwards would overwrite the edit. There is a
best-effort guard — the writer tries to take SQLite's write lock first and
refuses if it cannot — but it is a guard, not a guarantee: an IDE that merely
has a model open takes no lock at all, so the guard never sees the case that
loses work. `tool_close_app` makes that step something a caller can take, and
`tool_open_app` hands the app back afterwards.

Neither of them answers a dialog. When Studio Pro asks whether to save, or
warns that a model is already open, the tool reports what is on screen and
stops — there is no force flag. Both questions have an answer that cannot be
undone, so they go back to the user. See
[`docs/controlling-studio-pro.md`](docs/controlling-studio-pro.md).

**Then run it.** `tool_run_app` and `tool_stop_app` are the one pair here that
needs Studio Pro *open* rather than closed — they invoke its own
`Run > Run Locally` and `Run > Stop` — so the order around a write is close,
write, reopen, run. The menu item is invoked rather than the `F5` key sent: a
keystroke needs a focused window, which means taking the keyboard from whoever
is at the machine, and `InvokePattern` does not.

Neither of them decides anything by looking at the screen. A local run is the
IDE building a deployment directory and handing off to a separate JVM, so what
says the app is up is a process holding that directory and a socket serving
HTML — `tool_run_app` returns the `url` it answered on, which is what an E2E
run needs. Two measurements shape it: both of the ports a run opens answer
`200`, so the content type is what tells the app from the m2ee admin socket;
and two of the windows a run puts up carry nothing anyone can answer, so they
are not reported as questions. See
[`docs/running-the-app-locally.md`](docs/running-the-app-locally.md).

## What it does today

| tool | |
|---|---|
| `tool_list_projects` | the working copies configured on this machine |
| `tool_close_app` | close the Studio Pro instance holding a model, or report the dialog stopping it |
| `tool_open_app` | open a model and wait for it to load, refusing if something already has it open |
| `tool_run_app` | run the app locally through the IDE holding it, and wait on the runtime until it answers |
| `tool_stop_app` | stop that run through the same menu, and wait until the runtime process is gone |
| `tool_create_branch` | create a branch line on the Team Server, off another one's head or an older revision of it |
| `tool_download_branch` | put a branch of the Team Server on disk as a new working copy, and check that it is one |
| `tool_validate_model` | loader canary + consistency check, with the delta against a saved baseline |
| `tool_edit_domainmodel` | ops against one module's domain model: add an attribute, move an association's end, add or narrow an access rule |
| `tool_edit_microflow` | ops against one microflow **or nanoflow**: set an expression, an XPath, a return value, the allowed roles or the return type, splice steps into the graph |
| `tool_edit_document` | ops against one constant, enumeration, JSON structure, or a published REST service's authentication — what a call can say in full, with no node to point at, so no op takes a selector. The kind is read off the document, not passed in |
| `tool_create_document` | folders, JSON structures, mappings, a published REST service, a constant, and a microflow built and filled in one call, from one description |

`tool_create_branch` and `tool_download_branch` are the two tools here that
touch version control, and the line they sit on is narrow on purpose. Studio
Pro attaches a note to each commit under `refs/notes/mx_metadata`, which is
where the IDE's change list and the build service's package both come from — so
a commit made outside the IDE shows nothing in history and does not build. **A
checkout writes no commit**, and neither does a branch ref pointing at a commit
that already carries one, so plain git may do both; the result is a sequence of
commands with exit codes instead of a chain of dialogs selected by English
control names. `commit` and `pull` do write a commit and stay behind the IDE;
see [`docs/creating-a-branch-line.md`](docs/creating-a-branch-line.md),
[`docs/downloading-a-working-copy.md`](docs/downloading-a-working-copy.md) and
[`docs/driving-studio-pro.md`](docs/driving-studio-pro.md).

They are two tools rather than one on purpose. Creating a branch and then
cloning a repository into a folder is one call with two failures to report, and
no honest way to report the second: the branch would exist and the reply would
be about a checkout that does not.

The three editing tools are **scoped to one document type each, and carry a
list of ops** — not one tool per kind of edit, and not one generic writer. The
reasoning is kept at length in `BACKLOG.md`, because the shape of the tools is
the shape of the risk and a tool name does not carry a reason. The short form:
a tool scoped to one document performs exactly one `write_unit`, so it is
all-or-nothing by construction and there is no partial state to design around.

All three are **dry by default**. The first call writes nothing and hands back
one readable line per edit — which is the only reviewable diff a BSON unit has,
since `git diff` says `Bin 16361 -> 16307 bytes` and stops there — plus a
fingerprint of what it read. Applying is calling again with that fingerprint,
which refuses the write if the unit moved in between. Studio Pro saving in the
meantime is the ordinary way that happens.

An op is only added once somebody has **measured what Studio Pro writes for
it**. That is the gate on the whole surface: this server writes behind the IDE
rather than through it, so it can only enumerate what it has read back.

An absolute error count means nothing on its own. `tool_validate_model` stores a
baseline per project so that a run after a write reports *what the write did*
rather than what the app already looked like.

## Setup

```
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
copy projects.example.json projects.json
```

Call `.\venv\Scripts\python.exe` explicitly rather than activating the
environment: the MCP client launches that exact executable, so it is the one
worth proving works.

Fill in `projects.json` with the path to your `.mpr` and to the `mx.exe` of the
matching Studio Pro version, then register the server:

```json
{
  "mcpServers": {
    "mendix-shaper": {
      "command": "C:\\path\\to\\mendix-shaper\\venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\mendix-shaper\\server.py"]
    }
  }
}
```

Requirements: Python 3.10+, Studio Pro installed (for `mx.exe`), Windows.

## Status

Early, but no longer only at the byte level. The storage format and the write
recipe are measured — a byte-for-byte round-trip across 5,999 units of a 200 MB
app, and a write that `mx check` accepts with zero errors.

On top of them there is now one real operation. `engine/rename.py` carried a
single entity rename through an app of ~6,000 units: **439 units, 3,574 string
leaves**, verified three ways — against the same rename done by hand in Studio
Pro (1,283 leaves reproduced, no divergence), against an `mx check` baseline
(0 errors, exit 0), and against every `ContentsHash` in the `.mpr`. What it
taught is in [`docs/renaming-across-the-model.md`](docs/renaming-across-the-model.md).

The tool surface is now three editing tools of the intended seven, and the
op vocabulary inside them is the part that is early — each op held up until
somebody measured the shape it writes. `BACKLOG.md` lists the rest by name, so
asking for one gets an answer rather than "unknown op".

The microflow tool is the one that has grown most, and what it keeps teaching
is that **a microflow is a graph of unnamed things**. Three of its nine ops
exist because of that and not because of the edits they make: a node is named
by a selector rather than by a step number, a selector takes `after` — a
selector inside a selector — because a merge carries four keys and none of
them is a name, and a step is *moved* rather than deleted and rebuilt because
rebuilding means re-authoring an action, and a real app's flows hold 29 kinds
of action against the 13 this server can write.

The other thing it keeps teaching is that a check which passes is not a check
that covered the case. `verify.check_microflow` asked whether a graph hung
together, and a splice that joined two branch ends onto one node hangs together
perfectly — it is `CE0709`, and `mx check` only said so after the write.
Measured afterwards over two working copies: **only an `ExclusiveMerge` takes
more than one flow arriving**, 1,354 and 1,330 of them, against a single
`ContinueEvent` and nothing else in either app. That is now refused before the
write, and `insert_steps` builds the merge instead of producing the error.

## License

[MIT](LICENSE). Fork it, rename it, change it, ship it, sell it — the one condition is that the copyright and permission notice travel with the copy, so keep `LICENSE` in your fork.
