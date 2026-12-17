---
title: Designing a static database
description: Build a portable table from a CSV, serve the files, and reproduce a query after an update.
---

This proposal describes the next FDL. The [current CLI](/reference/cli) and [storage specification](/spec) describe the released implementation. The proposed commands below are not available as a workflow in that implementation.

## What freezes?

A **static database** is a set of files prepared for readers to query. Each release binds the exact tables, descriptions, dependencies and optional indexes that belong together. Readers choose their queries after publication. A client can read a local directory or fetch files over HTTPS. A server-side API can serve the same release.

A static host only has to serve files. Selective reads need range support or suitably small objects. A full aggregation can still transfer an entire column. The design targets read-heavy applications that tolerate an interval between updates. It does not provide transactional writes from live clients.

## Author a table

A publisher starts with `places.csv` in the parent directory.

```csv
postal_code,town
0012345,East
0012345,West
```

Proposed workflow:

```bash
fdl init places
cd places
fdl add ../places.csv --table main.places --type postal_code=string
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
fdl preview
```

| Step | Observable behavior |
| --- | --- |
| Initialize | Create a local project without contacting a registry. Do not overwrite an existing project. |
| Add | Record the input, logical name and column types. Show inferred types for review. Explicit types win. |
| Build | Validate the input, run trusted transformations and write a complete candidate to `dist/`. Leave the last successful output usable after a failure. |
| Query and preview | Open the local result read-only. Show both towns, the column types and source information. Keep preview local by default. |

The author owns the recipe, SQL, tests and development dependencies. The distribution contains reader-facing data and metadata. Never ship credentials, working databases or executable build scripts by default. Opening a package must not run the author's build.

## Read the files today

Run this example with Python and the `duckdb` package installed. It uses a trusted, self-created descriptor and a tiny file. The code illustrates a portable output, not a general-purpose loader for external input.

```python
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

with TemporaryDirectory() as tmp:
    root = Path(tmp) / "dist"
    root.mkdir()
    table = root / "places.parquet"
    source = Path(tmp) / "places.csv"
    source.write_text("postal_code,town\n0012345,East\n0012345,West\n", encoding="utf-8")
    with duckdb.connect() as writer:
        writer.read_csv(str(source), dtype={"postal_code": "VARCHAR"}).write_parquet(str(table))

    resource = {
        "name": "main.places", "type": "table", "format": "parquet",
        "path": table.name,
        "hash": "sha256:" + hashlib.sha256(table.read_bytes()).hexdigest(),
    }
    descriptor = {"name": "places", "version": "1.0.0", "resources": [resource]}
    (root / "datapackage.json").write_text(json.dumps(descriptor), encoding="utf-8")

    moved = root.rename(Path(tmp) / "copy")
    manifest = json.loads((moved / "datapackage.json").read_bytes())
    entry, = manifest["resources"]
    path = moved / entry["path"]
    assert entry["hash"] == "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    with duckdb.connect() as reader:
        rows = reader.execute(
            "SELECT town FROM read_parquet(?) WHERE postal_code = ? ORDER BY town",
            [str(path), "0012345"],
        ).fetchall()
        assert rows == [("East",), ("West",)]
        print(rows)
```

Expected output: `[('East',), ('West',)]`. The descriptor uses [Data Package](https://datapackage.org/standard/data-package/) fields. Treating `main.places` as two SQL identifiers is an FDL convention. The example reads the path directly. A client that binds the package as `places` would expose `places.main.places`.

## Share and update

1. **Build locally.** A CSV uses a standard importer. SQL or dbt can produce the same logical table. An existing table may be referenced in place if its complete snapshot is immutable, accessible and retained. When those guarantees are missing, materialize a portable copy or explain why the build cannot proceed.
2. **Distribute explicitly.** Copy only the release files to a chosen location. Uploading does not grant public access. Readers can use the descriptor URL directly. Registering a name is a separate optional action.
3. **Pin a release.** A consumer records the descriptor digest and exact dependencies. Protect each referenced object as well. A digest of the descriptor alone cannot detect a file replaced under the same URL. Report the difference between whole-file verification and checking a selected range.
4. **Correct a row.** Change `East` to `East Park` and build a new release. Reuse unchanged immutable objects. Build affected indexes against the new data. Verify the complete release before moving any discovery pointer with a conditional write. On conflict, stop and re-read the pointer.
5. **Reproduce or roll back.** A pinned consumer still sees `East`. Only an explicit update selects `East Park`. Roll back by selecting a retained release. Cleanup must protect retained files. A local lock cannot force an external host to keep them. Report unavailable or withdrawn data instead of silently selecting the latest release.

## What to implement first

| Milestone | Evidence required |
| --- | --- |
| Portable table | Generate the two files from the CSV. Read them outside the authoring directory with independent Python and JavaScript readers. Keep leading zeros, nulls, duplicate rows and column order. Detect corruption. |
| Reproducible update | Test two releases, two tables and a derived package. Interrupt an update. Verify consistent versions, explicit dependency updates, retention and rollback. |
| Static search | Run a browser search against a static host with the application API offline. Compare results to SQL. Record requests, bytes and latency for cold and warm reads. |

The design starts from these outcomes. It does not require compatibility with the existing CLI, catalog layout or metadata database. The project configuration format, command names, catalog adapters and index formats remain open. Neither the first milestone nor the example requires an account or a particular catalog service.
