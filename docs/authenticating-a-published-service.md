# Authenticating a published service

Who a published REST or OData service lets in is two keys on the service
document, and they are one decision written twice. This note is what was
measured about them, and the correction of a sentence in this repository that
had been wrong since the service builder was written.

Measured on Mendix 10.24.13, against one real app.

## The two keys

```
AuthenticationTypes     ["Microflow", "Basic"]      marker-1 list of strings
AuthenticationMicroflow "MyModule.ACT_HandleAuthorization"
```

`AuthenticationTypes` holds any of **`Microflow`**, **`Basic`**,
**`Session`**. Eight published services of the app carry: four with an empty
list, two `["Microflow","Basic"]`, two `["Basic","Session"]`, one
`["Microflow","Session"]`, one `["Basic","Microflow"]`.

🔑 **That last pair is the first one in the other order, which is how the list
is known to be a set and not a precedence.** Studio Pro writes whichever order
the boxes were ticked in, and both of those services work. A writer that
sorted the list, or that treated position one as "try this first", would be
inventing a rule the model does not have.

## 🔴 Each key without the other is a service that answers wrongly and says nothing

Of the eight services whose two keys were read together: the **two** that list
`Microflow` both name a microflow, and the **six** that do not all leave it
empty. No counter-example in either direction.

The two failures that gap produces are quiet in different ways:

| what is written | what happens |
|---|---|
| `Microflow` listed, no microflow named | the custom authentication cannot run - the service has a door with nothing behind it |
| a microflow named, `Microflow` not listed | the runtime never calls it. The microflow sits there looking like the thing protecting the service |

**Neither is an `mx check` error.** They are two keys that happen to disagree,
and consistency checking has no opinion about that. The second one is the
worse of the two to inherit: a reader of the model sees an authorization
microflow next to the service and concludes the service is protected by it.

`engine.rest.set_authentication` therefore takes both and checks the *result*,
so that passing only one still cannot leave the pair broken.

## 🔴 The microflow is a qualified name, and nothing resolves it until a request arrives

`AuthenticationMicroflow` is a plain string. A misspelling is not a broken
link that anything reports - it is a service that refuses every caller, found
the first time somebody calls it. `tool_edit_document` resolves the name
against the model before writing it, which is the only moment the check is
cheap.

## ⚠️ `AllowedRoles` holds MODULE roles, and this repository said otherwise

`engine.rest.rest_service` documented `roles` as *user roles* until this was
measured. It is the plausible mistake - a service is something a *user* calls
- and it is wrong.

Measured on the same app: every `AllowedRoles` entry of every published
service is **qualified** - `Administration.Administrator`,
`MyModule.MyRole` - while all eight of that app's **user** roles are bare
words with no dot in them: `Administrator`, `Anonymous`, and six named after
the kinds of person who sign in. A bare name in that list matches nothing,
and nothing says so.

🔑 **How the two lists meet at runtime:** a custom authentication microflow
returns an `Administration.Account`, and the session takes that account's
**user** roles. The service then checks its `AllowedRoles` - module roles -
against what those user roles grant. So a microflow returning an account with
the user role `Administrator` satisfies a service that allows
`MyModule.Administrator`, because the user role grants the module role. The
two lists are never compared directly, which is why a value from the wrong one
fails silently instead of loudly.

## 🔑 One microflow serves a REST service and an OData service at once

Both take the same `AuthenticationMicroflow`, and in the app one microflow is
named by a published REST service and a published OData service at the same
time. What makes that possible is the parameter: a published REST service
accepts an authentication microflow taking `System.HttpRequest`, a
`System.HttpResponse` or a primitive, and **not** a `List<System.HttpHeader>` -
that is `CE0335`, with `CE0336` alongside it demanding the parameter be
declared in the service's own custom-authentication parameter list. OData
accepts the header list as well, so `System.HttpRequest` is the form that
serves both and the header list is the form that serves one.

Navigating the headers from the request costs three steps and is in
`microflows-and-nanoflows.md`, under the shapes it needed.
