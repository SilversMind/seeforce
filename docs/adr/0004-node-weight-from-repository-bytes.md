# 4. Node weight comes from the repository's blob sizes, not from committed line counts

Date: 2026-12-17

## Status

Accepted.

## Context

A node's size on the map is its weight: `loc` on each element, normalised per view into `data.size`
and rendered as a scale factor between 1 and 2.4. The count is produced by the scanner, the only
component that reads source files, and is written into `.seeforce/workspace.json`, which is committed.

That last fact is the problem. `loc` moves whenever any file gains or loses a line, so a one-line
change rewrites counts at three levels — component, container, system. Every open pull request
carries a rescan of the same lines, and every merge into `main` therefore puts every other pull
request into conflict. On 2026-12-16 a single merge invalidated seven open pull requests at once;
resolving them was mechanical each time, and the cycle repeated with the next merge.

The conflict is not an accident of tooling. It is what happens when a derived, high-churn value is
stored in a reviewed artifact.

## Decisions

### The backend derives weight from GitHub's tree listing, and `loc` leaves `workspace.json`

For a project linked to a repository, `GET /repos/{repo}/git/trees/{sha}?recursive=1` returns every
blob with its size in bytes in a single call. Weight is attributed from those bytes with the rule
already in `attribute_lines` — a file's weight goes to the components annotated nearest to it, else
to the nearest container — and the same exclusions the scanner applies: the extension set, the
excluded folders, and the repository's own `.seeforce/.c4ignore`.

Bytes are not lines, and that is acceptable because `data.size` is relative: it is normalised by
square root between the smallest and largest node of the view, so only the order of magnitude
survives into the rendering. Measured on this repository at `main`, over 47 components:

- mean difference in `data.size`: 0.046, about 13px on a 200px node
- worst case: 0.144, about 40px, on Delta Presenter
- ranking largely preserved: 12 components of 47 move by more than two ranks, none by more than eight

The drift tracks byte density, which runs from 30 to 69 bytes per line across the repository.
Components with long docstrings gain a little, terse ones lose a little. Nothing in the map's reading
depends on that difference.

Rejected: keeping `loc` in `workspace.json` and quantising it — rounding to the nearest hundred
absorbs today's churn, but a component crossing a boundary conflicts again. It moves the threshold
without removing it.

Rejected: moving `loc` to a gitignored `.seeforce/loc.json` *as the only source*. A linked project is
never uploaded — the backend reads `workspace.json` out of the repository — so that file would never
arrive for the projects that matter most, and a committed one only moves the conflict to another file.
It is, however, the right carrier for uploads, which is the decision below.

Rejected: a workflow that rescans and commits `workspace.json` on `main` after each merge. It
unblocks the cycle, but grants a bot write access to the default branch, which GitHub cannot scope to
a single path. A merge queue does not help either: it rebases and re-runs CI, it does not resolve a
content conflict.

### An uploaded bundle carries its weights in `.seeforce/loc.json`, untracked

An upload has no tree for the backend to read, but it does have a scan: `seeforce bundle` packs
`.seeforce/` from the working tree, right after `seeforce scan` wrote it. A `loc.json` that git
ignores is therefore present exactly when it is needed, and absent exactly where it would have been
stale — it never enters a commit, so it can never conflict.

It joins `MEMBERS` in the bundle command and `BUNDLE` in the backend's reader as an optional member,
alongside `features.json`. An older bundle without it still imports; those projects render by text,
as `nodeBox` already does when `data.size` is absent.

Weight therefore has two sources, chosen by how the project arrived: the repository's tree for a
linked project, the bundle's own `loc.json` for an upload. The alternative — one source for both —
would mean either committing weights, which is the problem this ADR exists to remove, or dropping
sizing for every upload.

### `workspace.json` stays committed, and stays byte-identical

`seeforce delta` reads the base revision's `workspace.json` out of git, so the artifact remains
tracked and the CI gate that proves a rescan is a no-op remains in force. Removing `loc` from it
makes that gate quiet in practice instead of making it weaker: what remains in the file changes only
when an annotation changes.

## Consequences

Weight becomes a property of the repository as the backend sees it, not of the last scan someone
committed, and it refreshes on sync without anyone rescanning.

The cost is a second place where weight is attributed. The attribution rule is shared with the
scanner, but its input is not: bytes from a tree listing on one side, non-blank lines from files on
the other. A change to the rule has to land in both, and the two scales differ by the repository's
byte density, so a linked project and an upload of the same repository will not size identically.

Two limits are known and unaddressed here. A repository over roughly 100k entries returns a truncated
tree and needs a directory-by-directory walk. And a repository the requester cannot read gives no
tree, so weight disappears for exactly the projects whose access has lapsed — the same failure mode
the delta view already has, and worth surfacing the same way.
