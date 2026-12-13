---
title: Refs
description: The content of HEAD and refs, the names they may take, and the conditions for creating and moving them.
---

## Content

A ref holds a version ID and a newline, in UTF-8, with no other whitespace. `HEAD` holds `ref: ` and the path of a branch.

```
refs/heads/main      019a3c4e-7b21-7f3a-9c55-2f0d8e1a4b6c\n
HEAD                 ref: refs/heads/main\n
```

| Path | Moves | Use |
| --- | --- | --- |
| `HEAD` | rarely | Names the default branch. A reader that names no ref follows `HEAD` |
| `refs/heads/main` | yes | The default branch of a new dataset |
| `refs/heads/<name>` | yes | Shared work in progress, or the default branch when `HEAD` names it |
| `refs/tags/<name>` | no | A version to pin, for example `2025-final`. May be deleted |

## Names

The name after `refs/heads/` or `refs/tags/` is up to 128 characters. It may be split into levels with `/`, for example `refs/heads/alice/fix-2025`, and each level matches `[a-z0-9][a-z0-9._-]*`. Names are ASCII only, so that a ref's path is the same in every store and URL. A name in another script is kept elsewhere, such as in a host's own database, and mapped to an ASCII name.

## Moving refs

- A ref must be written on condition: created with `If-None-Match: *`, moved with `If-Match: <the ETag read>`. When the condition fails, nothing is written and the writer is told
- The version a ref points at must be fully written, `version.json` included
- A branch moves only forward by default: a version that does not descend from the version the branch holds now is refused. A version descends from another when that one is reached by following `parents`, through every entry. Moving back is allowed only when asked for explicitly
- A tag is created, never moved
- A refused writer checks out again and builds on what is there now, or merges what is there now into its work (see [Merging](/spec/writing#merging))
- A host may keep writers from writing refs and move them itself after its own checks

A store without conditional writes must not be pushed to: the last writer would silently replace someone else's version. It may still be read from.

## The default branch

The default branch is the branch `HEAD` names. It holds the version readers see when they name no ref, and it is the branch a writer builds on when it names none. A new dataset's `HEAD` names `refs/heads/main`.

- `HEAD` is moved by writing it again, on condition: `If-Match: <the ETag read>`
- `HEAD` is moved only to a branch that holds a version
- The branch `HEAD` names is not deleted
- A host may keep writers from writing `HEAD` and move it itself

## Deleting refs

- A ref is deleted by deleting its file. Stores have no conditional delete, so deleting a branch can race a push to it: whoever deletes a branch first stops writers from pushing to it, or the host deletes it itself
- A tag may be deleted. The branch `HEAD` names is not deleted
- Over HTTP a writer cannot delete a ref: there is no `DELETE` ([Pushing over HTTP](/spec/http#requests)). Deleting refs there is the host's
- Whoever deletes a ref rewrites `refs.json` afterwards ([refs.json](#refsjson))

## refs.json

A reader over plain HTTP cannot list the store, so it cannot find branches and tags it does not know by name. `refs.json` at the root lists them, as Git's `info/refs` does for its dumb HTTP protocol.

```json refs.json
{
  "head": "refs/heads/main",
  "refs": {
    "refs/heads/main": "019a3c4e-7b21-7f3a-9c55-2f0d8e1a4b6c",
    "refs/tags/2025-final": "019a2f10-0c4d-7e88-a1b2-55c0d9e3f7aa"
  }
}
```

- Whoever moves, creates or deletes a ref rewrites `refs.json` afterwards, from a fresh read of `HEAD` and every ref. A host that moves refs itself does this; so does a writer that moves its own
- `refs.json` is a list for finding names, not the source of truth. It may lag behind the refs. A reader that needs the current version of a ref reads the ref itself
- It is served like a ref: not cached

## Retried writes

A writer that sends a ref write again after losing the answer to the first one may find the condition refused by its own first attempt. If the ref now holds the version it was moving to, the move succeeded.

A writer that finds the ref already holding the version it is moving the ref to, before its write or after a retried one, writes the ref again, to the same version and on condition of the ETag it read. A host that does its own work when a ref moves (recording the new version, say) may have stopped after moving the ref, and this write lets it finish. A host accepts a write that leaves a ref where it is. If the ref has moved since it was read, the writer leaves it.
