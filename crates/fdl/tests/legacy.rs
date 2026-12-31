//! Continue legacy releases with and without their original Iceberg metadata.
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs, path::Path, process::Command};

fn fdl(dir: &Path, args: &[&str]) -> String {
    let out = Command::new(env!("CARGO_BIN_EXE_fdl"))
        .env("FDL_AUTHOR_NAME", "Tester")
        .arg("-C")
        .arg(dir)
        .args(args)
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "fdl {args:?}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap().trim().to_owned()
}

fn read_json(path: &Path) -> Value {
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

fn copy_tree(from: &Path, to: &Path) {
    fs::create_dir_all(to).unwrap();
    for file in fs::read_dir(from).unwrap() {
        let file = file.unwrap();
        let dest = to.join(file.file_name());
        if file.path().is_dir() {
            copy_tree(&file.path(), &dest);
        } else {
            fs::copy(file.path(), dest).unwrap();
        }
    }
}

#[test]
fn alpha_8() {
    continue_release("alpha.8");
}

#[test]
fn rc_1() {
    continue_release("rc.1");
}

#[test]
fn rc_2() {
    continue_release("rc.2");
}

#[test]
fn push_and_publish_again_with_legacy_catalogs() {
    for version in ["alpha.8", "rc.1", "rc.2"] {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("shop");
        let site = tmp.path().join("site");
        let fixtures = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/legacy");
        copy_tree(&fixtures.join("common"), &site);
        copy_tree(&fixtures.join(version), &site);
        copy_tree(&fixtures.join("published").join(version), &site);
        let index = site.join("datapackage.json");
        let list = read_json(&index);
        let entry = &list["resources"][0];
        let id = entry["fdl:commit"].as_str().unwrap();
        let path = site.join(entry["path"].as_str().unwrap());
        let bytes = fs::read(&path).unwrap();
        let descriptor = read_json(&path);
        let parent = root.join(".fdl/commits").join(id);
        fs::create_dir_all(&parent).unwrap();
        fs::write(parent.join("datapackage.json"), &bytes).unwrap();
        fs::write(root.join(".fdl/HEAD"), format!("{id}\n")).unwrap();
        fs::write(root.join("datapackage.json"), json!({
            "name":"shop", "id":descriptor.get("id").unwrap_or(&descriptor["fdl:id"]),
            "resources":[], "fdl:publish":{"h":{"url":"https://example.com/shop/","store":"../site"}}
        }).to_string()).unwrap();
        fdl(&root, &["push", id, "--to", "h"]);
        assert!(fdl(&root, &["publish", id, "--to", "h"]).contains("as 1.0.0"));
        assert_eq!(read_json(&index), list);
        assert_eq!(fs::read(&path).unwrap(), bytes);
        // A legacy commit must match the published bytes, even for equivalent JSON.
        let mut altered = bytes.clone();
        altered.push(b' ');
        fs::write(&path, &altered).unwrap();
        let out = Command::new(env!("CARGO_BIN_EXE_fdl"))
            .arg("-C")
            .arg(&root)
            .args(["push", id, "--to", "h"])
            .output()
            .unwrap();
        assert!(!out.status.success(), "{version} accepted altered bytes");
        assert!(String::from_utf8_lossy(&out.stderr).contains("differs from the local commit"));
        assert_eq!(fs::read(&path).unwrap(), altered);
        assert_eq!(read_json(&index), list);
        fs::write(&path, &bytes).unwrap();
        if version == "alpha.8" {
            assert!(!site.join(format!("datapackage-{id}.json")).exists());
            assert!(list.get("id").is_none());
            let expire = || {
                Command::new(env!("CARGO_BIN_EXE_fdl"))
                    .arg("-C")
                    .arg(&root)
                    .args(["expire", "1.0.0", "--yes"])
                    .output()
                    .unwrap()
            };
            let out = expire();
            assert!(!out.status.success());
            assert!(String::from_utf8_lossy(&out.stderr).contains("is the latest"));
            // The fallback must reject an altered latest manifest before deleting anything.
            let mut changed = bytes.clone();
            changed.push(b' ');
            fs::write(&path, changed).unwrap();
            let out = expire();
            assert!(!out.status.success());
            assert!(String::from_utf8_lossy(&out.stderr).contains("SHA-256 mismatch"));
            assert_eq!(read_json(&index), list);
        }
    }
}

fn continue_release(version: &str) {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("shop");
    let site = tmp.path().join("site");
    let fixtures = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/legacy");
    copy_tree(&fixtures.join("common"), &site);
    copy_tree(&fixtures.join(version), &site);
    let release = read_json(&site.join("releases/1.0.0.json"));
    let old = release["fdl:commit"].as_str().unwrap();
    let old_path = site.join(release["path"].as_str().unwrap());
    let descriptor = read_json(&old_path);
    let id = descriptor.get("id").unwrap_or(&descriptor["fdl:id"]);
    fs::create_dir_all(&root).unwrap();
    fs::write(root.join("README.md"), "# shop\n").unwrap();
    let source = root.join("datapackage.json");
    let mut doc = json!({
        "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
        "name": "shop", "id": id, "resources": [],
        "fdl:publish": {"h":{"url":"https://example.com/shop/","store":"../site"}},
        "fdl:ducklake": {"catalog":"metadata.db","path":"tables/"}
    });
    fs::write(&source, doc.to_string()).unwrap();

    // No local Parquet. Reuse the saved hashes and bounds from the old host.
    fdl(&root, &["ducklake", "fetch", "--pushed"]);
    assert_eq!(fdl(&root, &["commit", "--to", "h"]), "nothing to commit");

    // A local parent written by the old CLI has no catalog/ directory.
    let parent = root.join(".fdl/commits").join(old);
    fs::create_dir_all(&parent).unwrap();
    fs::copy(&old_path, parent.join("datapackage.json")).unwrap();
    fs::write(root.join(".fdl/HEAD"), format!("{old}\n")).unwrap();
    assert_eq!(fdl(&root, &["commit"]), "nothing to commit");

    doc["title"] = json!("Updated shop");
    fs::write(&source, doc.to_string()).unwrap();
    let next = fdl(&root, &["commit", "--to", "h"]);
    let expected = "minor  dataset: title changed";
    assert_eq!(fdl(&root, &["diff", old, &next]), expected);
    assert!(fdl(&root, &["publish"]).contains("as 1.1.0"));
    assert_eq!(fdl(&root, &["diff", "1.0.0", "1.1.0"]), expected);

    let restored = fdl(&root, &["restore", "1.0.0", "-m", "Back"]);
    assert!(fdl(&root, &["publish"]).contains("as 1.2.0"));
    assert_eq!(fdl(&root, &["diff", "1.0.0", "1.2.0"]), "no difference");
    if version == "alpha.8" {
        // Newer publish commands fill in the ID. Exercise the original index
        // shape with multiple releases, including one we can safely retire.
        let index = site.join("datapackage.json");
        let mut list = read_json(&index);
        list.as_object_mut().unwrap().shift_remove("id");
        fs::write(index, list.to_string()).unwrap();
        fdl(&root, &["expire", "1.0.0"]);
    }
    fdl(&root, &["expire", "1.0.0", "--yes"]);
    assert!(!old_path.exists());
    for table in ["main.plain", "main.trimmed"] {
        let resource = descriptor["resources"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["name"] == table)
            .unwrap();
        let file = &resource["fdl:files"][0];
        for object in std::iter::once(file).chain(file.get("deletes")) {
            let bytes = fs::read(site.join(object["path"].as_str().unwrap())).unwrap();
            assert_eq!(
                object["hash"],
                format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
            );
        }
        let dir = site.join(format!("catalog/{restored}/{table}"));
        assert!(dir.join("metadata/data.avro").is_file());
        assert_eq!(
            dir.join("data/deletes.puffin").is_file(),
            table == "main.trimmed"
        );
    }
    assert_eq!(fdl(&root, &["diff", "1.2.0", "1.1.0"]), expected);
}

#[test]
fn legacy_alpha_manifest_normalizes_cleanly_for_commit_restore_parts_and_export() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("legacy_shop");
    let site = base.join("legacy_site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    // Also cover multilingual metadata and an unqualified table name.
    fdl(&root, &["init", "--name", "legacy_shop"]);
    let site_url = url::Url::from_directory_path(&site).unwrap().to_string();
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &site_url],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id,flag,amount\n1,true,100\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let mut src = read_json(&root.join("datapackage.json"));
    let ds_id = src["id"].as_str().unwrap().to_owned();
    src["language"] = json!("en");
    src["title"] = json!({"en": "Legacy Shop", "ja": "旧ショップ"});
    src["description"] = json!("Sales records");
    src["keywords"] = json!({"en": ["retail"], "ja": ["小売"]});
    src["synonyms"] = json!(["store"]);
    src["licenses"] = json!([{"id": "CC-BY-4.0", "title": "Creative Commons Attribution 4.0 International", "url": "https://creativecommons.org/licenses/by/4.0/", "commercial_use": true, "share_alike": false, "attribution_required": true}]);
    src["sources"] = json!([{"id": "pos", "title": "POS", "url": "https://example.org/pos"}]);
    src["contributors"] = json!([{"id": "alice", "title": "Alice", "url": "https://example.org/alice", "roles": ["author"]}]);
    src["entities"] = json!([{"name": "acme.sale", "title": {"en": "Sale", "ja": "売上"}, "former_names": ["acme.order"], "register": {"table": "main.sales", "column": "id"}}]);
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec_pretty(&src).unwrap(),
    )
    .unwrap();
    fs::write(
        root.join("sales.fdl.yml"),
        "table: main.sales\ntitle:\n  en: Sales\n  ja: 売上\nprimary_key: [id]\nkeywords: [orders]\ncolumns:\n  - name: id\n    entity: acme.sale\n    description: Sale ID\n  - name: flag\n    dimension: categorical\n  - name: amount\n    granularity: year\n",
    )
    .unwrap();

    // Start with a working local host, then substitute the old descriptor.
    let c1 = fdl(&root, &["commit", "-m", "v1"]);
    fdl(&root, &["publish"]);
    let v2_m = read_json(&site.join(format!("datapackage-{c1}.json")));
    let table_v2 = v2_m["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "main.sales")
        .unwrap();
    let readme_v2 = v2_m["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "README.md")
        .unwrap();
    // Construct the old input independently of the current writer's file list.
    // Simulate the old boolean spelling and the omission of nulls and amount bounds.
    let path = src["resources"][0]["path"][0].as_str().unwrap();
    let bytes = fs::read(root.join(path)).unwrap();
    let legacy_file = json!({
        "path": path, "bytes": bytes.len(), "rows": 1,
        "hash": format!("sha256:{}", hex::encode(Sha256::digest(bytes))),
        "lower": {"1":"1", "2":"1"},
        "upper": {"1":"1", "2":"1"}
    });

    let legacy_manifest = json!({
        "$schema": "https://fdl.queria.io/profiles/2/datapackage.json",
        "name": "legacy_shop",
        "fdl:id": ds_id,
        "fdl:commit": c1,
        "created": v2_m["created"],
        "fdl:author": v2_m["fdl:author"],
        "fdl:message": "v1",
        "language": "en",
        "title": {"en": "Legacy Shop", "ja": "旧ショップ"},
        "description": {"en": "Sales records"},
        "topics": {"en": ["retail"], "ja": ["小売"]},
        "synonyms": {"en": ["store"]},
        "licenses": [{"id": "CC-BY-4.0", "title": "Creative Commons Attribution 4.0 International", "url": "https://creativecommons.org/licenses/by/4.0/", "commercial_use": true, "share_alike": false, "attribution_required": true}],
        "sources": [{"id": "pos", "title": "POS", "url": "https://example.org/pos"}],
        "contributors": [{"id": "alice", "title": "Alice", "url": "https://example.org/alice", "roles": ["author"]}],
        "entities": [{"name": "acme.sale", "title": {"en": "Sale", "ja": "売上"}, "former_names": ["acme.order"], "register": {"table": "main.sales", "column": "id"}}],
        "resources": [
            {
                "name": "sales",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "title": {"en": "Sales", "ja": "売上"},
                "topics": {"en": ["orders"]},
                "primary_key": ["id"],
                "fdl:lastColumnId": table_v2["fdl:lastColumnId"],
                "fdl:profile": table_v2["fdl:profile"],
                "fdl:unchecked": [],
                "schema": {
                    "fields": [
                        {"name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long", "entity": "acme.sale", "description": {"en": "Sale ID"}},
                        {"name": "flag", "type": "boolean", "fdl:id": 2, "fdl:type": "boolean", "dimension": "categorical"},
                        {"name": "amount", "type": "integer", "fdl:id": 3, "fdl:type": "long", "granularity": "year"}
                    ]
                },
                "fdl:files": [legacy_file]
            },
            readme_v2
        ]
    });
    fs::create_dir_all(site.join("commits")).unwrap();
    let legacy_bytes = serde_json::to_vec_pretty(&legacy_manifest).unwrap();
    let legacy_hash = format!("sha256:{}", hex::encode(Sha256::digest(&legacy_bytes)));
    fs::remove_file(site.join(format!("datapackage-{c1}.json"))).unwrap();
    fs::write(site.join(format!("commits/{c1}.json")), &legacy_bytes).unwrap();
    let mut cat = read_json(&site.join("datapackage.json"));
    cat["resources"][0]["path"] = json!(format!("commits/{c1}.json"));
    cat["resources"][0]["hash"] = json!(legacy_hash);
    fs::write(
        site.join("datapackage.json"),
        serde_json::to_vec_pretty(&cat).unwrap(),
    )
    .unwrap();
    fs::write(
        site.join("releases/1.0.0.json"),
        serde_json::to_vec_pretty(&cat["resources"][0]).unwrap(),
    )
    .unwrap();
    // Clear local `.fdl` to simulate continuing from the legacy host.
    fs::remove_dir_all(root.join(".fdl")).unwrap();

    // Export normalizes the old descriptor.
    let exported_text = fdl(&base, &["export", "--from", &site_url]);
    let exported: Value = serde_json::from_str(&exported_text).unwrap();
    let schema_doc: Value =
        serde_json::from_str(include_str!("../schemas/v2/manifest.json")).unwrap();
    let validator = jsonschema::options()
        .should_validate_formats(true)
        .with_format("bcp47", |tag: &str| {
            language_tags::LanguageTag::parse(tag).is_ok_and(|p| p.validate().is_ok())
        })
        .build(&schema_doc)
        .unwrap();
    let errs: Vec<String> = validator
        .iter_errors(&exported)
        .map(|e| e.to_string())
        .collect();
    assert!(
        errs.is_empty(),
        "normalized legacy manifest failed v2/manifest.json: {errs:?}"
    );

    assert_eq!(
        fdl(&root, &["commit", "--to", "default"]),
        "nothing to commit"
    );

    // Only the data changed.
    fs::write(&csv, "id,flag,amount\n1,true,100\n2,false,200\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let c2 = fdl(&root, &["commit", "--to", "default", "-m", "add row"]);
    assert_ne!(c2, "nothing to commit");
    let pub2 = fdl(&root, &["publish"]);
    assert!(
        pub2.contains("as 1.0.1"),
        "expected patch 1.0.1, got: {pub2}"
    );

    let r_full = fdl(&root, &["restore", "1.0.0", "-m", "Restore legacy 1.0.0"]);
    assert!(!r_full.is_empty());
    let r_data = fdl(
        &root,
        &[
            "restore",
            "1.0.0",
            "--data-only",
            "-m",
            "Restore legacy data",
        ],
    );
    assert!(!r_data.is_empty());
    // Test partial commits against the old release directly.
    fs::write(
        site.join("datapackage.json"),
        serde_json::to_vec_pretty(&cat).unwrap(),
    )
    .unwrap();
    fs::remove_file(site.join("releases/1.0.1.json")).unwrap();
    let d_only = fdl(
        &root,
        &["commit", "--to", "default", "--data-only", "-m", "data"],
    );
    assert_ne!(d_only, "nothing to commit");
    src["title"] = json!({"en": "Renamed Shop", "ja": "新ショップ"});
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec_pretty(&src).unwrap(),
    )
    .unwrap();
    let m_only = fdl(
        &root,
        &["commit", "--to", "default", "--meta-only", "-m", "meta"],
    );
    assert_ne!(m_only, "nothing to commit");
}

#[test]
fn repackage_uses_only_the_latest_legacy_release() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("shop");
    let site = tmp.path().join("site");
    let fixtures = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/legacy");
    copy_tree(&fixtures.join("common"), &site);
    copy_tree(&fixtures.join("alpha.8"), &site);
    let list = fs::read(site.join("datapackage.json")).unwrap();
    let release = read_json(&site.join("releases/1.0.0.json"));
    let old = release["fdl:commit"].as_str().unwrap();
    let path = site.join(release["path"].as_str().unwrap());
    let original = fs::read(&path).unwrap();
    let descriptor = read_json(&path);
    let source = root.join("datapackage.json");
    fs::create_dir_all(&root).unwrap();
    let mut doc = json!({
        "name": "shop", "id": uuid::Uuid::now_v7().to_string(), "resources": [],
        "title": "Uncommitted", "fdl:publish": {"h":{"url":"https://example.com/shop/","store":"../site"}}
    });
    fs::write(&source, doc.to_string()).unwrap();
    let args = ["repackage", "--to", "h", "-m", "Upgrade descriptor"];
    let failed = |args: &[&str]| {
        let out = Command::new(env!("CARGO_BIN_EXE_fdl"))
            .env("FDL_AUTHOR_NAME", "Tester")
            .arg("-C")
            .arg(&root)
            .args(args)
            .output()
            .unwrap();
        assert!(!out.status.success());
        String::from_utf8(out.stderr).unwrap()
    };
    assert!(failed(&args).contains("another dataset id"));
    assert!(!root.join(".fdl/HEAD").exists());
    doc["id"] = descriptor["fdl:id"].clone();
    fs::write(&source, doc.to_string()).unwrap();
    // An unrelated working file must not shadow the published delete source.
    let deletes = &descriptor["resources"][1]["fdl:files"][0]["deletes"];
    let collision = root.join(deletes["path"].as_str().unwrap());
    fs::create_dir_all(collision.parent().unwrap()).unwrap();
    fs::write(&collision, "not Parquet").unwrap();
    let first = fdl(&root, &args);
    let next = fdl(&root, &args);
    assert_ne!(first, next);
    fs::remove_file(&collision).unwrap();
    assert_eq!(fs::read(site.join("datapackage.json")).unwrap(), list);
    assert!(!site.join(format!("datapackage-{next}.json")).exists());
    assert_eq!(read_json(&source), doc);
    let commit = root.join(".fdl/commits").join(&next);
    let package = read_json(&commit.join("datapackage.json"));
    assert_eq!(package["fdl:base"], old);
    assert_eq!(package["fdl:message"], "Upgrade descriptor");
    assert_eq!(
        package["fdl:ducklakeCatalog"],
        descriptor["fdl:ducklakeCatalog"]
    );
    assert!(package.get("fdl:gitHead").is_none());
    assert!(package.get("title").is_none());
    assert!(
        commit
            .join("catalog/main.trimmed/data/deletes.puffin")
            .is_file()
    );
    assert!(
        commit
            .join("catalog/main.plain/metadata/data.avro")
            .is_file()
    );
    assert_eq!(fdl(&root, &["diff", "1.0.0", &next]), "no difference");
    fdl(&root, &["push", "--to", "h", &next]);
    assert!(fdl(&root, &["publish", "--to", "h", &next]).contains("as 1.0.1"));
    let published = read_json(&site.join(format!("datapackage-{next}.json")));
    let tables: Vec<_> = published["resources"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|r| r["type"] == "table")
        .collect();
    assert_eq!(tables.len(), 2);
    for table in tables {
        assert!(table.get("path").is_none());
        assert!(table.get("fdl:files").is_none());
    }
    fdl(&root, &["push", "--to", "h", &next]);
    assert_eq!(fdl(&root, &["diff", "1.0.0", "1.0.1"]), "no difference");
    assert_eq!(fdl(&root, &args), "nothing to repackage");
    assert_eq!(
        fs::read_to_string(root.join(".fdl/HEAD")).unwrap().trim(),
        next
    );
    assert_eq!(fs::read(path).unwrap(), original);
    fdl(&root, &["push", "--to", "h", &first]);
    assert!(failed(&["publish", "--to", "h", &first]).contains("was not made from version"));
}

#[test]
fn repackage_skips_current_descriptors_with_legacy_inventories() {
    for version in ["rc.1", "rc.2"] {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("shop");
        let site = tmp.path().join("site");
        let fixtures = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/legacy");
        copy_tree(&fixtures.join(version), &site);
        let release = read_json(&site.join("releases/1.0.0.json"));
        let descriptor = read_json(&site.join(release["path"].as_str().unwrap()));
        fs::create_dir_all(&root).unwrap();
        let doc = json!({
            "name": "shop", "id": descriptor["id"], "resources": [],
            "fdl:publish": {"h":{"url":"https://example.com/shop/","store":"../site"}}
        });
        fs::write(root.join("datapackage.json"), doc.to_string()).unwrap();
        assert_eq!(
            fdl(&root, &["repackage", "--to", "h", "-m", "Upgrade"]),
            "nothing to repackage"
        );
        assert!(!root.join(".fdl/HEAD").exists());
    }
}
