# Tracing a feature

You are writing the ordered path of **one** feature in `.seeforce/features.json`: the steps a reader
follows to see how that intention actually travels through the system. You write the file; nothing
here writes it for you. When you are done, run `seeforce features` — it exits 2 on a bad path and
names the offending step by its number.

## What a path is

```json
"paths": [
  {
    "trigger": "A developer pastes a repository URL and submits the import form.",
    "steps": [ ... ]
  }
]
```

`trigger` is the actor's action, in prose. The actor is not a step: the path starts at the component
that receives the request.

The number a reader sees — 1, 2, 3 — is a step's **position in the list**. Never write an `order`
key; there is no such field, and a step carrying one fails the load.

## The two kinds of step

**A hop** travels one relationship the model already declares:

```json
{
  "kind": "hop",
  "from": "Project Workspace (Frontend)",
  "to": "GitHub Import (Backend)",
  "carries": "the repository URL and the branch to read",
  "description": "Posts the import request for one repository and branch.",
  "source_locations": ["backend/apps/graph/views/import_github.py:31"]
}
```

**An action** is work inside one component:

```json
{
  "kind": "action",
  "at": "Project Workspace (Frontend)",
  "description": "Resolves the pasted URL into the owner and repository to import.",
  "source_locations": ["frontend/src/pages/ImportPage.tsx:64"]
}
```

## The rules

1. **One hop per declared relationship, and never one the model does not declare.** The tool hands
   you the relationships between this feature's components. If the hop you need is not among them,
   stop and add the `uses:` annotation to the code first. Inventing the edge here is the one thing
   that makes the map lie.
2. **A hop moves information; a component acts.** A hop's fields say what is sent and what comes
   back — never what either end *does* with it. Any verb of doing (parse, write, mint, render,
   compute, decide) names work, and work belongs to an `action` at the component that performs it.
   Write a hop's `description` from the caller, as the ask that crosses; put the result in
   `comes_back`. The test: name the subject of your verb. If that subject is a component rather
   than the message, you are writing an action and have put it on the wire.
3. **A hop to a datastore carries the row, never the decision.** "Mints the user's API token" on an
   edge to Database credits the database with the minting. The mint is an action at the component
   that mints; the hop carries the row it reads or writes.
4. **Trace the happy path.** Steps are the nominal course. A refusal, a 404, a state that does not
   match is at most a closing clause on `comes_back` — never a step of its own, and never the
   opening of a description.
5. **An action only for work the hops cannot imply.** A component that simply passes a request on
   needs no action of its own, and an action that reads as "receives the request" is noise. But
   work the receiving component decides, computes or writes is never implied by a hop: folding it
   into that hop's description is the failure rule 2 exists to catch.
6. **Never two actions in a row at the same component.** Two consecutive actions in one component
   mean you are describing the inside of that component — that belongs on the view below it.
7. **Every step reads on its own.** A description never says "then", "as above", or names another
   step, path or feature. A reader who lands on step 4 must understand it without reading 1 to 3.
8. **Every step names its code.** `source_locations` is required and non-empty: `path/to/file.py:42`.
9. **Never touch a feature that already has a path.** A reviewed path is attested by a commit. If
   one exists and looks wrong, say so to the user; do not rewrite it.
10. **Never set `reviewed_at`.** A human attests a path, not you.
11. **Name components, never describe them.** A description writes `the API Client`, never "the
   client that talks to the backend". If you find yourself writing "the X that Y", X has a C4 name —
   use it. A reader should never have to guess which box a sentence means.
12. **`components` is the set of the path's endpoints.** Once a path exists, the feature's
   `components` list is exactly the components its steps touch, nothing more and nothing less. A
   name in one and not the other is not a style difference: it is a step you forgot, or a component
   the feature never uses.

## Where a path ends

A path ends where the feature's `intent` says it ends. Write the intent out as one sentence, then
read your last step: does it deliver that? "Bring a repo's architecture into the app" is delivered
when the project is written, not when the credential to read the repo has been minted.

Two tells that you stopped early:

- **The last `comes_back` hands back a token, a handle, a session or an id.** That is the means,
  never the outcome. Something downstream was going to use it, and that something is a step.
- **A component in this feature declares `uses:` on an external the path never reaches.** An import
  from GitHub that never hops to GitHub describes the preparation and calls it the thing. Either
  trace the hop or be able to say why this path does not take it.

So walk the relationships, do not read one function from top to bottom. At each component, ask which
of its declared relationships *this* feature exercises, and follow it. Reading a single entry-point
function end to end makes a path feel finished at the bottom of that function; the walk makes the
gaps visible, because an untaken relationship is still sitting there.

## Replies: `comes_back`, not a step

A reply is **not** a step by default. When a hop asks for something and gets it, the answer goes on
the forward hop as `comes_back`:

```json
{
  "kind": "hop",
  "from": "GitHub Import (Backend)",
  "to": "GitHub App Token Manager (Backend)",
  "carries": "the installation id for the repository's owner",
  "comes_back": "a short-lived installation token",
  "description": "Asks for a credential that can read this repository.",
  "source_locations": ["backend/apps/graph/github_app.py:88"]
}
```

A token requested in step 3 and consumed by step 4 is `comes_back` on step 3. Numbering the reply
would double every request-response pair and say nothing the reader did not already know.

A reply earns its own ordinal — a `reversed` hop — in exactly two cases:

- it reaches a **different** component than the one that asked for it; or
- a later step acts on it **after other steps have intervened**, so the reader cannot pair it with
  the request by position.

A `reversed` hop re-traverses a relationship the model declares in the other direction:

```json
{
  "kind": "hop",
  "from": "GitHub API",
  "to": "Webhook Receiver (Backend)",
  "reversed": true,
  "carries": "the completed-build notification",
  "description": "Notifies the receiver once the checks on the commit finish.",
  "source_locations": ["backend/apps/graph/webhooks.py:52"]
}
```

`reversed: true` means the declared relationship runs `to → from`, and the path travels it
backwards. It adds no relationship, and the map draws no second line for it.

## Before you write

Read the code the path claims. A path assembled from names alone is a guess, and the whole point of
the layer is that it is not one.

Then read the finished path once as a stranger would, against the intent alone. Every check the
tooling runs asks whether what you wrote is true; none of them asks whether what you left out
matters. That one is yours.
