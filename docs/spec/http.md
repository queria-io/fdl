---
title: Pushing over HTTP
description: The requests a host answers so that writers can push without keys to its storage.
---

A host can take pushes over HTTP, so a writer needs no keys to its storage. The dataset's root is a URL such as `https://data.example.org/towns/`, and every key in the layout is a path under it.

## Requests

| Request | Does | Answers |
| --- | --- | --- |
| `GET`, `HEAD` `<root>/<key>` | Read an object | 200 with an `ETag`, or 404 |
| `PUT` `<root>/<key>` | Write an object, with `If-None-Match: *` or `If-Match: <ETag>` | 200 or 201 with the new `ETag`; 412 when the condition fails |
| `GET` `<root>/?list&prefix=<p>[&after=<key>]` | List keys under a prefix | `{"keys": [...], "next": <key or null>}`; ask again with `after` while `next` is set |
| `POST` `<root>/?batch` | Ask for upload URLs, optionally (see [below](#uploading-straight-to-storage)) | `{"objects": [...]}` |
| `POST` `<root>/<key>?uploads` | Start an upload in parts, with the same conditions as `PUT` | `{"upload": "<id>"}` |
| `PUT` `<root>/<key>?upload=<id>&part=<n>` | Send part `n` (from 1) | `{"etag": "<part tag>"}` |
| `POST` `<root>/<key>?upload=<id>` | Finish it with `{"parts": [{"part": n, "etag": "…"}]}` in order | As `PUT` |

- Writes carry `Authorization: Bearer <token>`. 401 without a usable token, 403 for one that may not write here
- Parts other than the last are the same size. A writer sends a file in parts when it is larger than one request may be (64 MB by default)
- A host decides which keys it takes. It may refuse writes to `HEAD`, `fdl.json` and anything outside the layout (but must answer `HEAD` requests, which a writer needs for a ref's ETag), and take `versions/` and data files only with `If-None-Match: *`
- A host that moves refs itself after its checks keeps `refs.json` too, and may refuse a writer's write to it with 403. A writer treats that as done
- Moving a ref is where a host checks a push: the version is there, it is a fast-forward, the metadata and `tables.json` match `version.json`, and every data file and delete file `tables.json` names is in the dataset. A host that opens the metadata may also check that `tables.json` lists every data file and delete file the metadata names. It may check the assets the rows hold too, and rules of its own ([When a push is refused](/spec/writing#when-a-push-is-refused)). A refusal is 409 with the reason in the body
- A host may answer a write it takes with `{"warnings": ["…"]}`: what it found without refusing the push (a column it leaves out of its search, say). A writer shows each one to the person pushing
- A host that cannot take a request right now (its storage is busy with the same object, or a rate limit) answers 429, with `Retry-After` in seconds when it knows the wait. A 429 request was not carried out, so a writer waits and sends it again
- There is no `DELETE`. Deleting refs, retention and deleting objects are the host's

## Uploading straight to storage

A host may hand out upload URLs so that files go straight to its storage rather than through it, as Git LFS's batch API does. Only files that are written once (data files, assets and the files of a version) go this way. Refs are always written through the host.

`POST <root>/?batch` with the files a writer is about to upload:

```json
{ "operation": "upload", "objects": [{ "key": "tables/main/towns/a.parquet", "size": 1048576 }] }
```

The answer has one entry per object, in any order:

```json
{
  "objects": [
    {
      "key": "tables/main/towns/a.parquet",
      "size": 1048576,
      "actions": {
        "upload": { "href": "https://storage.example.org/…", "header": { "If-None-Match": "*" }, "expires_in": 3600 }
      }
    },
    { "key": "tables/main/towns/b.parquet", "size": 2048 },
    { "key": "tables/main/towns/c.parquet", "size": 9, "error": { "code": 413, "message": "Too large for one request" } }
  ]
}
```

- `actions.upload`: the writer sends `PUT <href>` with the file as the body, its `Content-Type` and the headers in `header`, and nothing from the dataset's own `Authorization`. 412 there means the object is already there. A writer that is about to use a URL past `expires_in` asks for that object again
- No `actions` and no `error`: the object is already there
- `error` with code 413: the host will not sign this one. The writer uploads it through the host (`PUT`, or in parts)
- Any other `error`: the upload is refused, with the code and the reason
- A writer asks about at most 100 objects at a time
- A host without batches answers 404, 405 or 501, and writers upload through the host
- Uploading does not make a version. Moving a ref is still where the host checks the push

## Writing to it

DuckDB cannot write data files to an HTTP URL, so a working metadata file of such a dataset keeps two places:

- Files already in the dataset stay where they are. Checking out turns their references into absolute URLs under the dataset's `tables/`, so they are read over HTTP
- New files are written to a folder on the writer's machine, the working metadata's data path

Committing turns references under the dataset's `tables/` back into relative ones, and the new files are relative already. Pushing uploads the new files the dataset lacks before the metadata.

A writer with keys to the dataset's storage may instead give the working metadata the storage's own location of `tables/` as its data path. New files are then written into the dataset as they are made, and pushing has none to upload. Moving the ref is still where the host checks them.
