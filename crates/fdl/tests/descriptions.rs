//! Commit descriptions from three sources and read the published metadata tables.
use duckdb::Connection;
use serde_json::{Value, json};
use std::fs;
use std::path::Path;
use std::process::{Command, Output};

fn run(dir: &Path, args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_fdl"))
        .env("FDL_AUTHOR_NAME", "Tester")
        .arg("-C")
        .arg(dir)
        .args(args)
        .output()
        .unwrap()
}

fn fdl(dir: &Path, args: &[&str]) -> String {
    let out = run(dir, args);
    assert!(
        out.status.success(),
        "fdl {args:?}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap().trim().to_owned()
}

fn project(tmp: &Path) -> std::path::PathBuf {
    let root = tmp.join("shop");
    let csv = tmp.join("sales.csv");
    fs::write(&csv, "id,amount\n1,10\n2,20\n").unwrap();
    fdl(&root, &["init"]);
    fdl(&root, &["add", csv.to_str().unwrap()]);
    root
}

fn read_json(path: &Path) -> Value {
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

#[test]
fn commit_and_query_descriptions() -> anyhow::Result<()> {
    let tmp = tempfile::tempdir()?;
    let root = project(tmp.path());
    let site = tmp.path().canonicalize()?.join("site");
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["language"] = json!("en");
    doc["fdl:undescribed"] = json!("hidden");
    doc["title"] = json!({"en":"Shop","ja":"店舗"});
    doc["fdl:publish"] = json!({"local":{"url":format!("file://{}/",site.display()),"store":site}});
    doc["fdl:dbt"] = json!({"manifest":"target/manifest.json"});
    fs::write(&source, serde_json::to_vec(&doc)?)?;
    fs::create_dir_all(root.join("target"))?;
    fs::write(root.join("target/ignored.fdl.yml"), "invalid")?;
    let dbt = json!({"nodes":{"model.shop.orders":{
        "name":"orders", "resource_type":"model", "schema":"main", "alias":"sales",
        "original_file_path":"models/orders.sql",
        "config":{"enabled":true,"materialized":"table"},
        "description":"One row per sale",
        "constraints":[{"type":"primary_key","columns":["id"]}],
        "columns":{"amount":{"name":"amount","description":"Total price"}}
    }}});
    fs::write(root.join("target/manifest.json"), serde_json::to_vec(&dbt)?)?;
    fs::create_dir(root.join("docs"))?;
    fs::write(
        root.join("docs/overview.fdl.yml"),
        "schema: main\ntitle: Store records\n",
    )?;
    fs::write(
        root.join("docs/guide.fdl.md"),
        "---\ntable: main.sales\ntitle: Sales\ncolumns:\n  - name: amount\n    title: Price\n---\n# Reading the totals\n",
    )?;

    fdl(&root, &["check"]);
    let preview = fdl(&root, &["preview"]);
    assert!(
        preview.contains("sales") && preview.contains("Sales"),
        "{preview}"
    );
    assert!(!root.join(".fdl").exists());
    assert!(!root.join("tables/_meta").exists());

    let commit = fdl(&root, &["commit", "-m", "Update"]);
    assert_eq!(fdl(&root, &["commit", "-m", "Update"]), "nothing to commit");
    fdl(&root, &["push"]);
    let manifest = read_json(&site.join(format!("commits/{commit}.json")));
    assert_eq!(manifest["title"], doc["title"]);
    assert!(manifest.get("fdl:dbt").is_none());
    assert!(manifest.get("fdl:undescribed").is_none());
    let resources = manifest["resources"].as_array().unwrap();
    let sales = resources.iter().find(|r| r["name"] == "sales").unwrap();
    assert_eq!(sales["title"], json!({"en":"Sales"}));
    assert_eq!(sales["description"], json!({"en":"One row per sale"}));
    let amount = &sales["schema"]["fields"][1];
    assert_eq!(amount["title"], json!({"en":"Price"}));
    assert_eq!(amount["description"], json!({"en":"Total price"}));

    let db = Connection::open_in_memory()?;
    if db.execute_batch("LOAD iceberg").is_err() {
        db.execute_batch("INSTALL iceberg; LOAD iceberg")?;
    }
    let catalog = site.join("catalog").join(&commit);
    let metadata = |name: &str| {
        catalog
            .join(format!("_meta.{name}/metadata/v1.metadata.json"))
            .display()
            .to_string()
    };
    let count = |name: &str, condition: &str| {
        db.query_row(
            &format!("SELECT count(*) FROM iceberg_scan(?) WHERE {condition}"),
            [metadata(name)],
            |row| row.get::<_, i64>(0),
        )
    };
    let mut seen = 0;
    for r in resources {
        if let Some(name) = r["name"].as_str().unwrap().strip_prefix("_meta.") {
            assert!(r.get("path").is_none());
            assert_eq!(
                count(name, "true")?,
                r["fdl:files"][0]["rows"].as_i64().unwrap(),
                "{name}"
            );
            seen += 1;
        }
    }
    assert_eq!(seen, 16);
    assert_eq!(count("files", "true")?, 0);
    assert_eq!(
        count(
            "descriptions",
            "schema_name='' AND language='ja' AND title='店舗'"
        )?,
        1
    );
    assert_eq!(
        count(
            "descriptions",
            "schema_name='main' AND table_name='' AND title='Store records'"
        )?,
        1
    );
    assert_eq!(
        count(
            "descriptions",
            "table_name='sales' AND column_name='' AND title='Sales' AND description='One row per sale'"
        )?,
        1
    );
    assert_eq!(
        count(
            "descriptions",
            "table_name='sales' AND column_name='amount' AND title='Price' AND description='Total price'"
        )?,
        1
    );
    assert_eq!(
        count(
            "columns",
            "table_name='sales' AND column_name='id' AND key_position=0"
        )?,
        1
    );
    Ok(())
}

#[test]
fn errors_from_multiple_files_prevent_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    fs::write(
        root.join("one.fdl.yml"),
        "table: main.sales\ntitle: First\n",
    )
    .unwrap();
    fs::write(
        root.join("two.fdl.yml"),
        "table: main.sales\ntitle: Second\n",
    )
    .unwrap();
    fs::write(
        root.join("three.fdl.yml"),
        "table: main.unknown\ntitle: Missing\n",
    )
    .unwrap();
    for command in ["check", "commit"] {
        let out = run(&root, &[command]);
        assert_eq!(out.status.code(), Some(1));
        let err = String::from_utf8_lossy(&out.stderr);
        for name in ["one.fdl.yml", "two.fdl.yml", "three.fdl.yml"] {
            assert!(err.contains(name), "{err}");
        }
        assert!(!root.join(".fdl").exists());
        assert!(!root.join("tables/_meta").exists());
    }
}
