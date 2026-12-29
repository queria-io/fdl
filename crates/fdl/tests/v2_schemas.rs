use jsonschema::{Resource, Validator};
use serde_json::{Value, json};

const DATASET: &str = include_str!("../schemas/v2/dataset.json");
const SCHEMA: &str = include_str!("../schemas/v2/schema.json");
const TABLE: &str = include_str!("../schemas/v2/table.json");
const CATALOG: &str = include_str!("../schemas/v2/catalog.json");
const MANIFEST: &str = include_str!("../schemas/v2/manifest.json");
const LOCK: &str = include_str!("../schemas/v2/lock.json");

fn compile(raw: &str) -> Validator {
    let target: Value = serde_json::from_str(raw).expect("valid JSON");
    let mut options = jsonschema::options()
        .should_validate_formats(true)
        .with_format("bcp47", |tag: &str| {
            language_tags::LanguageTag::parse(tag).is_ok_and(|parsed| parsed.validate().is_ok())
        });
    for bundled in [DATASET, SCHEMA, TABLE, CATALOG, MANIFEST, LOCK] {
        let doc: Value = serde_json::from_str(bundled).expect("valid bundled JSON");
        if doc["$id"] != target["$id"] {
            let id = doc["$id"].as_str().expect("$id").to_owned();
            options = options.with_resource(id, Resource::from_contents(doc).expect("resource"));
        }
    }
    options.build(&target).expect("schema compiles")
}

#[test]
fn all_v2_schemas_compile_and_validate_examples() {
    let dataset = compile(DATASET);
    let schema = compile(SCHEMA);
    let table = compile(TABLE);
    let catalog = compile(CATALOG);
    let manifest = compile(MANIFEST);
    let lock = compile(LOCK);

    // 1. Source dataset.json: valid with dependencies and custom namespace; rejects unknown fdl:* and plain typos.
    let valid_dataset = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "language": "en",
        "title": { "en": "Shop", "ja": "店舗" },
        "keywords": ["retail"],
        "licenses": ["CC-BY-4.0"],
        "fdl:dependencies": {
            "places": { "url": "https://data.example.org/places/", "version": "^2.0.0" }
        },
        "fdl:definitions": {
            "acme": { "url": "https://data.example.org/acme/", "version": "^1.0.0" }
        },
        "myorg:owner": "data-team"
    });
    assert!(
        dataset.is_valid(&valid_dataset),
        "{:?}",
        dataset.iter_errors(&valid_dataset).collect::<Vec<_>>()
    );

    let typo_fdl = json!({ "name": "shop", "fdl:typo": true });
    assert!(!dataset.is_valid(&typo_fdl));

    let typo_plain = json!({ "name": "shop", "unknown_field": 1 });
    assert!(!dataset.is_valid(&typo_plain));

    // 2. Source schema.json and table.json.
    let valid_schema = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/schema.json",
        "schema": "main",
        "title": "Store records",
        "myorg:tier": "gold"
    });
    assert!(schema.is_valid(&valid_schema));
    assert!(!schema.is_valid(&json!({ "schema": "main", "fdl:hidden": true })));

    let valid_table = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/table.json",
        "table": "main.sales",
        "title": "Sales",
        "primary_key": ["id"],
        "unique_keys": [["store_id", "sale_number"]],
        "foreign_keys": [{ "fields": ["store_id"], "reference": { "resource": "main.stores", "fields": ["id"] } }],
        "columns": [{ "name": "amount", "description": "Total price", "myorg:pii": false }]
    });
    assert!(
        table.is_valid(&valid_table),
        "{:?}",
        table.iter_errors(&valid_table).collect::<Vec<_>>()
    );
    // Unqualified table name must be rejected.
    assert!(!table.is_valid(&json!({ "table": "sales" })));

    // 3. Published catalog.json (version list): allows forward-compatible properties & legacy commits/ path.
    let sha = "a".repeat(64);
    let valid_catalog = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "fdl:futureArchive": "archive/2026.json",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "mediatype": "application/json",
                "path": "commits/019b57a1-0000-7000-8000-000000000001.json",
                "hash": format!("sha256:{sha}"),
                "created": "2026-12-25T01:19:50Z",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:published": "2026-12-25T01:20:00Z"
            },
            {
                "name": "2.0.0",
                "profile": "data-package",
                "format": "json",
                "mediatype": "application/json",
                "path": "datapackage-019b57a2-0000-7000-8000-000000000002.json",
                "hash": format!("sha256:{sha}"),
                "created": "2026-12-26T01:19:50Z",
                "fdl:version": "2.0.0",
                "fdl:commit": "019b57a2-0000-7000-8000-000000000002",
                "fdl:catalog": "catalog/019b57a2-0000-7000-8000-000000000002/",
                "fdl:published": "2026-12-26T01:20:00Z"
            }
        ]
    });
    assert!(
        catalog.is_valid(&valid_catalog),
        "{:?}",
        catalog.iter_errors(&valid_catalog).collect::<Vec<_>>()
    );
    assert!(!catalog.is_valid(&json!({
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": []
    })));

    // 4. Published manifest.json: DP 2.0 compliant, table with path, table without path (deletes), and document.
    let valid_manifest = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/manifest.json",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "title": "Shop",
        "description": "Orders and sales",
        "keywords": ["retail"],
        "languages": ["en", "ja"],
        "created": "2026-12-26T01:19:50Z",
        "licenses": [{ "name": "CC-BY-4.0", "path": "https://creativecommons.org/licenses/by/4.0/", "fdl:commercialUse": true }],
        "fdl:translations": { "ja": { "title": "店舗", "keywords": ["小売"] } },
        "fdl:commit": "019b57a2-0000-7000-8000-000000000002",
        "fdl:futureField": "ignored-by-v2.0",
        "resources": [
            {
                "name": "main.sales",
                "type": "table",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "path": ["tables/main/sales/abc.parquet"],
                "title": "Sales",
                "fdl:keywords": ["revenue"],
                "schema": {
                    "fields": [
                        { "name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long" },
                        { "name": "sold_at", "type": "date", "fdl:id": 2, "fdl:type": "date" }
                    ],
                    "primaryKey": ["id"]
                },
                "fdl:files": [
                    {
                        "path": "tables/main/sales/abc.parquet",
                        "bytes": 1024,
                        "rows": 10,
                        "hash": format!("sha256:{sha}"),
                        "lower": { "1": "1", "2": "2026-01-01" },
                        "upper": { "1": "10", "2": "2026-12-26" },
                        "nulls": { "1": 0, "2": 0 }
                    }
                ]
            },
            {
                "name": "main.audited",
                "type": "table",
                "format": "parquet",
                "schema": { "fields": [{ "name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long" }] },
                "fdl:files": [
                    {
                        "path": "tables/main/audited/1.parquet",
                        "bytes": 2048,
                        "rows": 20,
                        "deletes": { "path": "tables/main/audited/del.parquet", "bytes": 128, "rows": 2 }
                    }
                ]
            },
            {
                "name": "README.md",
                "path": format!("assets/{sha}"),
                "bytes": 42,
                "hash": format!("sha256:{sha}"),
                "mediatype": "text/markdown",
                "fdl:about": [""],
                "fdl:role": "guide"
            }
        ]
    });
    assert!(
        manifest.is_valid(&valid_manifest),
        "{:?}",
        manifest.iter_errors(&valid_manifest).collect::<Vec<_>>()
    );

    // Unqualified table name in manifest must fail.
    let mut bad_manifest = valid_manifest.clone();
    bad_manifest["resources"][0]["name"] = json!("sales");
    assert!(!manifest.is_valid(&bad_manifest));

    // 5. Lockfile lock.json: catalog optional, definitions require entities.
    let valid_lock = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
        "lockfileVersion": 1,
        "dependencies": {
            "places": {
                "url": "https://data.example.org/places/",
                "requested": "^2.0.0",
                "id": "0199a000-0000-7000-8000-000000000001",
                "version": "2.1.3",
                "commit": "019b57a1-0000-7000-8000-000000000001",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
                "hash": format!("sha256:{sha}"),
                "catalog": "https://data.example.org/places/rest/019b57a1-0000-7000-8000-000000000001"
            },
            "dp_only": {
                "url": "https://data.example.org/dp/",
                "requested": "^1.0.0",
                "id": "0199a000-0000-7000-8000-000000000002",
                "version": "1.0.0",
                "commit": "019b57a1-0000-7000-8000-000000000002",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000002.json",
                "hash": format!("sha256:{sha}")
            }
        },
        "definitions": {
            "acme": {
                "url": "https://data.example.org/acme/",
                "requested": "^1.0.0",
                "id": "0198a000-0000-7000-8000-000000000001",
                "version": "1.0.0",
                "commit": "019a0000-0000-7000-8000-000000000001",
                "path": "datapackage-019a0000-0000-7000-8000-000000000001.json",
                "hash": format!("sha256:{sha}"),
                "entities": ["acme.customer"]
            }
        }
    });
    assert!(
        lock.is_valid(&valid_lock),
        "{:?}",
        lock.iter_errors(&valid_lock).collect::<Vec<_>>()
    );
    assert!(!lock.is_valid(&json!({ "lockfileVersion": 2 })));
}
