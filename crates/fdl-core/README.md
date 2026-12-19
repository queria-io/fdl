# fdl-core

Rust 1.91 or later. This workspace is independent of the Python CLI.
It implements the versioned release descriptor proposed in [#123](https://github.com/queria-io/fdl/pull/123).

From the repository root, inspect a local release with

```sh
cargo run --locked -p fdl-core --example inspect -- crates/fdl-core/tests/examples/coffee_shop/1.0.0/datapackage.json
```

- `Release::parse(bytes)` checks UTF-8 JSON, duplicate keys, the Data Package profile and FDL release rules. It retains the full document and computes SHA-256 over the original bytes. Callers with a trusted digest must compare it separately.
- `Release::open(path)` also reads the referenced Iceberg metadata within the descriptor directory. It checks the digest, optional byte count, current schema field names, order and primitive types, and resolves the current snapshot ID if present.

Both operations are offline. Dependency pins are checked structurally. Resolving them and verifying the referenced releases requires a separate reader. The local checks cover string, boolean, integer and floating-point columns. They do not validate the entire Iceberg format or open manifests, data files or delete files.

## Test inputs

The descriptors and metadata in `tests/examples` are byte-for-byte samples from #123. They intentionally omit row data and manifests.

The bundled [Data Package 2.0 profile](https://datapackage.org/profiles/2.0/datapackage.json) is from [Frictionless Data](https://github.com/frictionlessdata/datapackage) under the [Unlicense](schema/LICENSE.md). The reader always uses this local copy.
