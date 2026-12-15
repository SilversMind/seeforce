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
  "description": "Rejects a URL that is not a repository before anything is sent.",
  "source_locations": ["frontend/src/pages/ImportPage.tsx:64"]
}
```

## The rules

1. **One hop per declared relationship, and never one the model does not declare.** The tool hands
   you the relationships between this feature's components. If the hop you need is not among them,
   stop and add the `uses:` annotation to the code first. Inventing the edge here is the one thing
   that makes the map lie.
2. **An action only for work the hops cannot imply.** A component that simply passes a request on
   needs no action of its own. An action that reads as "receives the request" is noise.
3. **Never two actions in a row at the same component.** Two consecutive actions in one component
   mean you are describing the inside of that component — that belongs on the view below it.
4. **Every step reads on its own.** A description never says "then", "as above", or names another
   step, path or feature. A reader who lands on step 4 must understand it without reading 1 to 3.
5. **Every step names its code.** `source_locations` is required and non-empty: `path/to/file.py:42`.
6. **Never touch a feature that already has a path.** A reviewed path is attested by a commit. If
   one exists and looks wrong, say so to the user; do not rewrite it.
7. **Never set `reviewed_at`.** A human attests a path, not you.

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
  "description": "Exchanges the installation for a token that can read the repository.",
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
