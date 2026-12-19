use fdl_core::Release;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::fs;

const SOURCE: &str = include_str!("examples/coffee_costs/1.0.0/datapackage.json");
const META: &[u8] =
    include_bytes!("examples/coffee_costs/1.0.0/tables/main/costs/metadata/00001.metadata.json");

fn example() -> Value {
    serde_json::from_str(SOURCE).unwrap()
}
fn parse(doc: &Value) -> anyhow::Result<Release> {
    Release::parse(&serde_json::to_vec(doc)?)
}

#[test]
fn reads_documented_releases_offline() {
    let shop = Release::open("tests/examples/coffee_shop/1.0.0/datapackage.json").unwrap();
    assert_eq!(shop.name, "coffee_shop");
    assert_eq!(shop.resources.len(), 4);
    assert_eq!(shop.resources[3].name, "main.sales");
    assert_eq!(
        shop.hash,
        "sha256:132edecaa71fdbdcbbe10569ca2b22478dbb33620ef236d36d975a789e5a3e07"
    );
    let costs = Release::open("tests/examples/coffee_costs/1.0.0/datapackage.json").unwrap();
    assert_eq!(costs.resources[0].schema.fields[1].name, "unit_cost");
    assert_ne!(costs.hash, parse(&costs.document).unwrap().hash);
}

#[test]
fn preserves_extensions_and_version_spelling() {
    let mut doc = example();
    doc["licenses"] = json!([{"name":"CC0-1.0"}]);
    doc["extra"] = json!({"values":[null,true,-2,1.5]});
    doc["resources"][0].as_object_mut().unwrap().remove("bytes");
    for tag in ["1.0", "1.0.0", "2026-12"] {
        doc["version"] = json!(tag);
        let release = parse(&doc).unwrap();
        assert_eq!(release.document, doc);
        assert_eq!(release.version, tag);
    }
}

#[test]
fn rejects_invalid_encoding_and_duplicate_keys_even_in_extensions() {
    assert!(Release::parse(&[0xff]).is_err());
    for extra in [r#""name":"other""#, r#""extra":[{"x":0,"\u0078":1}]"#] {
        let raw = SOURCE.replacen('{', &format!("{{{extra},"), 1);
        let error = Release::parse(raw.as_bytes()).unwrap_err();
        assert!(format!("{error:#}").contains("duplicate key"));
    }
}

#[test]
fn checks_the_bundled_profile() {
    let mut doc = example();
    doc["title"] = json!(5);
    assert!(
        parse(&doc)
            .unwrap_err()
            .to_string()
            .contains("Data Package validation")
    );
}

#[test]
fn requires_a_release() {
    for key in ["$schema", "name", "version", "resources"] {
        let mut doc = example();
        doc.as_object_mut().unwrap().remove(key);
        assert!(parse(&doc).is_err(), "{key}");
    }
    for (key, value) in [
        ("$schema", json!("https://example.org/schema")),
        ("name", json!("Bad-Name")),
        ("version", json!("@2")),
        ("resources", json!([])),
        ("fdl:scripts", json!({})),
    ] {
        let mut doc = example();
        doc[key] = value;
        assert!(parse(&doc).is_err(), "{key}");
    }
}

#[test]
fn enforces_table_contract() {
    for (key, value) in [
        ("name", json!("costs")),
        ("name", json!("main.a.b")),
        ("name", json!("1.costs")),
        ("type", json!("file")),
        ("format", json!("csv")),
        ("dialect", json!({})),
        ("data", json!([])),
        ("bytes", json!(-1)),
        ("bytes", Value::Null),
        ("hash", json!("sha256:abcd")),
        ("hash", json!(format!("sha256:{}", "A".repeat(64)))),
        ("schema", json!({"fields":[]})),
    ] {
        let mut doc = example();
        doc["resources"][0][key] = value;
        assert!(parse(&doc).is_err(), "{key}");
    }
    let mut doc = example();
    doc["resources"][0]["schema"]["fields"][1]["name"] = json!("product");
    assert!(parse(&doc).is_err());
}

#[test]
fn rejects_duplicate_names_and_equivalent_paths() {
    for (name, path) in [
        ("main.costs", "other.json"),
        (
            "main.other",
            "%74ables/main/costs/metadata/00001.metadata.json",
        ),
    ] {
        let mut doc = example();
        let mut second = doc["resources"][0].clone();
        second["name"] = json!(name);
        second["path"] = json!(path);
        doc["resources"].as_array_mut().unwrap().push(second);
        assert!(parse(&doc).is_err());
    }
}

#[test]
fn rejects_unsafe_paths_before_normalization() {
    for path in [
        "/x",
        "C:/x",
        "https://example.org/x",
        "a//b",
        "a/./b",
        "a/../b",
        "a/",
        "..\\x",
        "%2E%2e/x",
        "a%2Fb",
        "%252e%252e/x",
        "%00",
    ] {
        let mut doc = example();
        doc["resources"][0]["path"] = json!(path);
        assert!(parse(&doc).is_err(), "{path}");
    }
}

#[test]
fn checks_dependency_pins_without_fetching_them() {
    let mut doc = example();
    let pin = json!({"publisher":"p42","name":"other","version":"1.0","descriptor":"https://example.org/versions/1.0/datapackage.json","hash":doc["resources"][0]["hash"]});
    doc["fdl:dependencies"] = json!({"a":pin,"b":pin});
    parse(&doc).unwrap();
    for (key, value) in [
        ("publisher", Value::Null),
        ("hash", json!(format!("sha256:{}", "0".repeat(64)))),
        ("descriptor", json!("http://example.org/x")),
        ("descriptor", json!("https://example.org/latest")),
        ("descriptor", json!("https://example.org/x?token=1")),
    ] {
        let mut bad = doc.clone();
        bad["fdl:dependencies"]["b"][key] = value;
        assert!(parse(&bad).is_err(), "{key}");
    }
}

fn open(mut doc: Value, bytes: &[u8]) -> anyhow::Result<Release> {
    let dir = tempfile::tempdir()?;
    doc["resources"][0]["path"] = json!("meta.json");
    fs::write(dir.path().join("meta.json"), bytes)?;
    let path = dir.path().join("datapackage.json");
    fs::write(&path, serde_json::to_vec(&doc)?)?;
    Release::open(path)
}

#[test]
fn checks_original_metadata_bytes_and_column_order() {
    let mut changed = META.to_vec();
    changed[0] = b' ';
    for (bytes, msg) in [
        (changed.as_slice(), "hash mismatch"),
        (&META[1..], "size mismatch"),
    ] {
        assert!(format!("{:#}", open(example(), bytes).unwrap_err()).contains(msg));
    }
    let mut doc = example();
    doc["resources"][0]["schema"]["fields"]
        .as_array_mut()
        .unwrap()
        .reverse();
    assert!(open(doc, META).is_err());
    let mut doc = example();
    doc["resources"][0]["schema"]["fields"][1]["type"] = json!("string");
    assert!(open(doc, META).is_err());
}

#[test]
fn accepts_empty_tables_but_rejects_dangling_ids() {
    let mut meta: Value = serde_json::from_slice(META).unwrap();
    meta["snapshots"] = json!([]);
    for (snapshot, schema, valid) in [
        (json!(1), 0, false),
        (json!(-1), 0, true),
        (Value::Null, 0, true),
        (Value::Null, 7, false),
    ] {
        meta["current-snapshot-id"] = snapshot;
        meta["current-schema-id"] = json!(schema);
        let bytes = serde_json::to_vec(&meta).unwrap();
        let mut doc = example();
        doc["resources"][0]["bytes"] = json!(bytes.len());
        doc["resources"][0]["hash"] = json!(format!("sha256:{:x}", Sha256::digest(&bytes)));
        assert_eq!(open(doc, &bytes).is_ok(), valid);
    }
}

#[cfg(unix)]
#[test]
fn symlink_cannot_escape_the_release_directory() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().join("release");
    fs::create_dir(&root).unwrap();
    fs::write(dir.path().join("outside"), META).unwrap();
    std::os::unix::fs::symlink("../outside", root.join("link")).unwrap();
    let mut doc = example();
    doc["resources"][0]["path"] = json!("link");
    let path = root.join("datapackage.json");
    fs::write(&path, serde_json::to_vec(&doc).unwrap()).unwrap();
    assert!(Release::open(path).is_err());
}
