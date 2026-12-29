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

fn sample_manifest() -> Value {
    let sha = "a".repeat(64);
    json!({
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
    })
}

#[test]
fn all_v2_schemas_compile_and_validate_examples() {
    let dataset = compile(DATASET);
    let schema = compile(SCHEMA);
    let table = compile(TABLE);
    let catalog = compile(CATALOG);
    let manifest = compile(MANIFEST);
    let lock = compile(LOCK);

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
    assert!(!dataset.is_valid(&json!({ "name": "shop", "fdl:typo": true })));
    assert!(!dataset.is_valid(&json!({ "name": "shop", "unknown_field": 1 })));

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
    assert!(!table.is_valid(&json!({ "table": "sales" })));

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

    let valid_manifest = sample_manifest();
    assert!(
        manifest.is_valid(&valid_manifest),
        "{:?}",
        manifest.iter_errors(&valid_manifest).collect::<Vec<_>>()
    );
    let mut bad_manifest = valid_manifest;
    bad_manifest["resources"][0]["name"] = json!("sales");
    assert!(!manifest.is_valid(&bad_manifest));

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

#[test]
fn source_schemas_accept_legacy_aliases_and_reject_duplicates() {
    let dataset = compile(DATASET);
    let schema = compile(SCHEMA);
    let table = compile(TABLE);
    let id = "019a3c4e-7b2a-7000-8000-000000000001";

    // dataset.json: canonical id/keywords and legacy fdl:id/topics are accepted individually.
    assert!(dataset.is_valid(&json!({
        "name": "shop",
        "id": id,
        "keywords": ["retail"]
    })));
    assert!(dataset.is_valid(&json!({
        "name": "shop",
        "fdl:id": id,
        "topics": ["retail"]
    })));
    // dataset.json: specifying both id and fdl:id is rejected.
    assert!(!dataset.is_valid(&json!({
        "name": "shop",
        "id": id,
        "fdl:id": id
    })));
    // dataset.json: specifying both keywords and topics is rejected.
    assert!(!dataset.is_valid(&json!({
        "name": "shop",
        "keywords": ["retail"],
        "topics": ["retail"]
    })));

    // schema.json: canonical keywords and legacy topics accepted, combined rejected.
    assert!(schema.is_valid(&json!({ "schema": "main", "keywords": ["sales"] })));
    assert!(schema.is_valid(&json!({ "schema": "main", "topics": ["sales"] })));
    assert!(!schema.is_valid(&json!({
        "schema": "main",
        "keywords": ["sales"],
        "topics": ["sales"]
    })));

    // table.json: canonical keywords and legacy topics accepted on table and column, duplicates rejected.
    assert!(table.is_valid(&json!({
        "table": "main.sales",
        "keywords": ["sales"],
        "columns": [{ "name": "amount", "keywords": ["money"] }]
    })));
    assert!(table.is_valid(&json!({
        "table": "main.sales",
        "topics": ["sales"],
        "columns": [{ "name": "amount", "topics": ["money"] }]
    })));
    assert!(!table.is_valid(&json!({
        "table": "main.sales",
        "keywords": ["sales"],
        "topics": ["sales"]
    })));
    assert!(!table.is_valid(&json!({
        "table": "main.sales",
        "columns": [{ "name": "amount", "keywords": ["money"], "topics": ["money"] }]
    })));
}

#[test]
fn manifest_allows_unknown_properties_inside_nested_objects() {
    // Compile manifest.json standalone (without loading source schemas) to ensure it is self-contained.
    let doc: Value = serde_json::from_str(MANIFEST).expect("valid JSON");
    let manifest = jsonschema::options()
        .should_validate_formats(true)
        .with_format("bcp47", |tag: &str| {
            language_tags::LanguageTag::parse(tag).is_ok_and(|parsed| parsed.validate().is_ok())
        })
        .build(&doc)
        .expect("manifest schema is self-contained");

    let mut m = sample_manifest();
    m["fdl:futureRoot"] = json!("ok");
    m["fdl:temporalCoverage"] = json!({
        "start": "2020-04",
        "end": null,
        "fdl:calendar": "gregorian"
    });
    m["fdl:annotations"] = json!({
        "viewer": { "theme": "compact", "extra": 1 }
    });
    m["resources"][0]["fdl:temporalCoverage"] = json!({
        "start": "2024",
        "fdl:precision": "year"
    });
    m["resources"][0]["fdl:relations"] = json!([
        {
            "subject": "id",
            "property": "parentOrganization",
            "object": "id",
            "fdl:confidence": 0.99
        }
    ]);
    m["resources"][0]["fdl:metrics"] = json!([
        {
            "name": "total_sales",
            "agg": "sum",
            "expr": "amount",
            "fdl:unit": "JPY"
        }
    ]);
    assert!(
        manifest.is_valid(&m),
        "{:?}",
        manifest.iter_errors(&m).collect::<Vec<_>>()
    );

    // Forbidden source-only keys and malformed nested objects are still rejected.
    let mut bad_root = sample_manifest();
    bad_root["fdl:dbt"] = json!({ "manifest": "target/manifest.json" });
    assert!(!manifest.is_valid(&bad_root));

    let mut bad_relation = sample_manifest();
    bad_relation["resources"][0]["fdl:relations"] = json!([
        { "subject": "id", "property": "parentOrganization" }
    ]);
    assert!(!manifest.is_valid(&bad_relation));
}

#[test]
fn catalog_accepts_legacy_withdrawn_entries_without_hash_created_or_published() {
    let catalog = compile(CATALOG);

    let with_withdrawn = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "commits/019b57a1-0000-7000-8000-000000000001.json",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:withdrawn": "Removed mistakenly published personal data"
            }
        ]
    });
    assert!(
        catalog.is_valid(&with_withdrawn),
        "{:?}",
        catalog.iter_errors(&with_withdrawn).collect::<Vec<_>>()
    );

    // Non-withdrawn entry without hash/created/fdl:published must still fail.
    let missing_required = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001"
            }
        ]
    });
    assert!(!catalog.is_valid(&missing_required));

    // Empty withdrawal reason must fail.
    let empty_withdrawn = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "commits/019b57a1-0000-7000-8000-000000000001.json",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:withdrawn": ""
            }
        ]
    });
    assert!(!catalog.is_valid(&empty_withdrawn));
}

#[test]
fn catalog_accepts_expired_entries_without_hash_and_requires_timestamps() {
    let catalog = compile(CATALOG);
    let sha = "d".repeat(64);

    // FDL 2.0 expired entry: manifest deleted, so hash and fdl:catalog are absent.
    let expired_without_hash = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
                "created": "2026-12-25T01:19:50Z",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:published": "2026-12-25T01:20:00Z",
                "fdl:expired": "2026-12-29T04:00:00Z"
            }
        ]
    });
    assert!(
        catalog.is_valid(&expired_without_hash),
        "{:?}",
        catalog
            .iter_errors(&expired_without_hash)
            .collect::<Vec<_>>()
    );

    // Legacy expired entry that still retains hash also passes.
    let mut expired_with_hash = expired_without_hash.clone();
    expired_with_hash["resources"][0]["hash"] = json!(format!("sha256:{sha}"));
    assert!(catalog.is_valid(&expired_with_hash));

    // Expired entry without created or fdl:published must still fail.
    let mut expired_missing_created = expired_without_hash.clone();
    expired_missing_created["resources"][0]
        .as_object_mut()
        .unwrap()
        .remove("created");
    assert!(!catalog.is_valid(&expired_missing_created));

    let mut expired_missing_published = expired_without_hash.clone();
    expired_missing_published["resources"][0]
        .as_object_mut()
        .unwrap()
        .remove("fdl:published");
    assert!(!catalog.is_valid(&expired_missing_published));

    // Active entry (neither expired nor withdrawn) without hash must fail.
    let mut active_missing_hash = expired_without_hash;
    active_missing_hash["resources"][0]
        .as_object_mut()
        .unwrap()
        .remove("fdl:expired");
    assert!(!catalog.is_valid(&active_missing_hash));
}

#[test]
fn manifest_dependencies_and_definitions_use_version_and_commit_keys() {
    let manifest = compile(MANIFEST);
    let sha = "b".repeat(64);

    let mut valid = sample_manifest();
    valid["fdl:dependencies"] = json!([
        {
            "name": "places",
            "url": "https://data.example.org/places/",
            "id": "0199a000-0000-7000-8000-000000000001",
            "version": "2.1.3",
            "commit": "019b57a1-0000-7000-8000-000000000001",
            "hash": format!("sha256:{sha}")
        }
    ]);
    valid["fdl:definitions"] = json!([
        {
            "name": "acme",
            "url": "https://data.example.org/acme/",
            "id": "0198a000-0000-7000-8000-000000000001",
            "version": "1.0.0",
            "commit": "019a0000-0000-7000-8000-000000000001",
            "hash": format!("sha256:{sha}"),
            "entities": ["acme.customer"]
        }
    ]);
    assert!(
        manifest.is_valid(&valid),
        "{:?}",
        manifest.iter_errors(&valid).collect::<Vec<_>>()
    );

    // Legacy fdl:version / fdl:commit without version / commit must fail.
    let mut legacy_dep = sample_manifest();
    legacy_dep["fdl:dependencies"] = json!([
        {
            "name": "places",
            "url": "https://data.example.org/places/",
            "id": "0199a000-0000-7000-8000-000000000001",
            "fdl:version": "2.1.3",
            "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
            "hash": format!("sha256:{sha}")
        }
    ]);
    assert!(!manifest.is_valid(&legacy_dep));

    let mut legacy_def = sample_manifest();
    legacy_def["fdl:definitions"] = json!([
        {
            "name": "acme",
            "url": "https://data.example.org/acme/",
            "id": "0198a000-0000-7000-8000-000000000001",
            "fdl:version": "1.0.0",
            "fdl:commit": "019a0000-0000-7000-8000-000000000001",
            "hash": format!("sha256:{sha}"),
            "entities": ["acme.customer"]
        }
    ]);
    assert!(!manifest.is_valid(&legacy_def));
}

#[test]
fn dependency_names_reject_reserved_env_suffixes() {
    let dataset = compile(DATASET);
    let lock = compile(LOCK);
    let sha = "c".repeat(64);
    let dep = json!({ "url": "https://data.example.org/x/", "version": "^1.0.0" });
    let locked_dep = json!({
        "url": "https://data.example.org/x/",
        "requested": "^1.0.0",
        "id": "0199a000-0000-7000-8000-000000000001",
        "version": "1.0.0",
        "commit": "019b57a1-0000-7000-8000-000000000001",
        "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
        "hash": format!("sha256:{sha}")
    });
    let locked_def = json!({
        "url": "https://data.example.org/x/",
        "requested": "^1.0.0",
        "id": "0198a000-0000-7000-8000-000000000001",
        "version": "1.0.0",
        "commit": "019a0000-0000-7000-8000-000000000001",
        "path": "datapackage-019a0000-0000-7000-8000-000000000001.json",
        "hash": format!("sha256:{sha}"),
        "entities": ["x.id"]
    });

    // Safe names (including non-colliding words and prefixes) pass in both dataset.json and lock.json.
    for ok_name in [
        "places",
        "version",
        "x_versions",
        "manifest_v2",
        "token_store",
    ] {
        assert!(
            dataset.is_valid(&json!({
                "name": "shop",
                "fdl:dependencies": { ok_name: dep },
                "fdl:definitions": { ok_name: dep }
            })),
            "dataset should accept dependency name {ok_name}"
        );
        assert!(
            lock.is_valid(&json!({
                "lockfileVersion": 1,
                "dependencies": { ok_name: locked_dep },
                "definitions": { ok_name: locked_def }
            })),
            "lock should accept dependency name {ok_name}"
        );
    }

    // Reserved suffixes colliding with FDL_DEP_<NAME>_{VERSION,MANIFEST,TOKEN} are rejected.
    for bad_name in [
        "x_version",
        "x_manifest",
        "x_token",
        "_version",
        "_manifest",
        "_token",
    ] {
        assert!(
            !dataset.is_valid(&json!({
                "name": "shop",
                "fdl:dependencies": { bad_name: dep }
            })),
            "dataset fdl:dependencies should reject {bad_name}"
        );
        assert!(
            !dataset.is_valid(&json!({
                "name": "shop",
                "fdl:definitions": { bad_name: dep }
            })),
            "dataset fdl:definitions should reject {bad_name}"
        );
        assert!(
            !lock.is_valid(&json!({
                "lockfileVersion": 1,
                "dependencies": { bad_name: locked_dep }
            })),
            "lock dependencies should reject {bad_name}"
        );
        assert!(
            !lock.is_valid(&json!({
                "lockfileVersion": 1,
                "definitions": { bad_name: locked_def }
            })),
            "lock definitions should reject {bad_name}"
        );
    }
}
