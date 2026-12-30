//! Commit descriptions from three sources and read them from the published files.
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
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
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
    doc["fdl:publish"] = json!({
        "local": {
            "url": url::Url::from_directory_path(&site).unwrap().as_str(),
            "store": site
        }
    });
    doc["fdl:dbt"] = json!({"manifest":"target/manifest.json"});
    // Without a description, with only a guide, and visible against the default.
    for name in ["plain", "guided", "shown"] {
        let mut table = doc["resources"][0].clone();
        table["name"] = json!(name);
        if name == "shown" {
            table["hidden"] = json!(false);
        }
        doc["resources"].as_array_mut().unwrap().push(table);
    }
    fs::write(&source, serde_json::to_vec(&doc)?)?;
    fs::write(
        root.join("guided.fdl.md"),
        "---\ntable: main.guided\n---\n# How to read it\n",
    )?;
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

    let checked = fdl(&root, &["check"]);
    assert!(
        checked
            .replace('\\', "/")
            .contains("document docs/guide.fdl.md")
            && checked.contains("sales")
            && checked.contains("Sales")
            && checked.contains("descriptions checked"),
        "{checked}"
    );
    let old_preview = run(&root, &["preview"]);
    assert_eq!(old_preview.status.code(), Some(2));
    assert!(
        String::from_utf8_lossy(&old_preview.stderr).contains("fdl check"),
        "{}",
        String::from_utf8_lossy(&old_preview.stderr)
    );
    assert!(!root.join(".fdl").exists());

    let commit = fdl(&root, &["commit", "-m", "Update"]);
    assert_eq!(fdl(&root, &["commit", "-m", "Update"]), "nothing to commit");
    fdl(&root, &["push"]);
    let manifest = read_json(&site.join(format!("datapackage-{commit}.json")));
    assert_eq!(manifest["title"], json!("Shop"));
    assert_eq!(manifest["languages"], json!(["en", "ja"]));
    assert_eq!(
        manifest["fdl:translations"],
        json!({"ja": {"title": "店舗"}})
    );
    assert!(manifest.get("fdl:dbt").is_none());
    assert!(manifest.get("fdl:undescribed").is_none());
    let resources = manifest["resources"].as_array().unwrap();
    let sales = resources
        .iter()
        .find(|r| r["name"] == "main.sales")
        .unwrap();
    assert_eq!(sales["title"], json!("Sales"));
    assert_eq!(sales["description"], json!("One row per sale"));
    assert!(sales.get("path").is_some());
    assert_eq!(sales["schema"]["primaryKey"], json!(["id"]));
    let amount = &sales["schema"]["fields"][1];
    assert_eq!(amount["title"], json!("Price"));
    assert_eq!(amount["description"], json!("Total price"));

    let tables: Vec<_> = resources
        .iter()
        .filter(|r| r.get("fdl:files").is_some())
        .map(|r| (r["name"].as_str().unwrap(), r.get("fdl:hidden")))
        .collect();
    assert_eq!(
        tables,
        [
            ("main.sales", None),
            ("main.plain", Some(&json!(true))),
            ("main.guided", None),
            ("main.shown", None)
        ]
    );
    let documents: Vec<_> = resources
        .iter()
        .filter(|r| r.get("fdl:files").is_none())
        .map(|r| (r["name"].as_str().unwrap(), &r["fdl:about"]))
        .collect();
    assert_eq!(
        documents,
        [
            ("README.md", &json!([""])),
            ("docs/guide.fdl.md", &json!(["main.sales"])),
            ("guided.fdl.md", &json!(["main.guided"]))
        ]
    );
    assert_eq!(
        manifest["fdl:schemas"],
        json!([{"name":"main","title":"Store records"}])
    );

    // Iceberg readers get the title and description in the dataset's language.
    let table = |name: &str| {
        read_json(&site.join(format!(
            "catalog/{commit}/main.{name}/metadata/v1.metadata.json"
        )))
    };
    let sales = table("sales");
    assert_eq!(sales["properties"]["comment"], "Sales\nOne row per sale");
    let fields = &sales["schemas"][0]["fields"];
    assert!(fields[0].get("doc").is_none());
    assert_eq!(fields[1]["doc"], "Price\nTotal price");
    assert!(table("plain")["properties"].get("comment").is_none());

    // SQL reads the rest from the manifest.
    let db = Connection::open_in_memory()?;
    let title: String = db.query_row(
        "SELECT r.title FROM (SELECT unnest(resources) AS r FROM read_json(?)) WHERE r.name = 'main.sales'",
        [site
            .join(format!("datapackage-{commit}.json"))
            .display()
            .to_string()],
        |row| row.get(0),
    )?;
    assert_eq!(title, "Sales");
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
    }
}

#[test]
fn dbt_keys_from_check_to_commit() -> anyhow::Result<()> {
    let tmp = tempfile::tempdir()?;
    let root = project(tmp.path());
    let source = root.join("datapackage.json");
    let site = tmp.path().canonicalize()?.join("site");
    let mut doc = read_json(&source);
    doc["fdl:publish"] = json!({
        "local": {
            "url": url::Url::from_directory_path(&site).unwrap().as_str(),
            "store": site
        }
    });
    doc["fdl:dbt"] = json!({"manifest":"manifest.json"});
    let mut customer = doc["resources"][0].clone();
    customer["name"] = json!("customers");
    doc["resources"].as_array_mut().unwrap().push(customer);
    let manifest = json!({"nodes":{
        "model.p.users":{"resource_type":"model","name":"users","alias":"customers","schema":"main",
            "config":{"materialized":"table"},"columns":{"id":{"name":"id","constraints":[{"type":"unique"}]}}},
        "model.p.sales":{"resource_type":"model","name":"sales","schema":"main",
            "config":{"materialized":"table"},"depends_on":{"nodes":["model.p.users"]},
            "constraints":[{"type":"foreign_key","columns":["id"],"to":"ref('users')","to_columns":["id"]}]},
        "test.p.amount":{"resource_type":"test","attached_node":"model.p.sales","column_name":"amount",
            "depends_on":{"nodes":["model.p.sales"]},"test_metadata":{"name":"unique","kwargs":{"column_name":"amount"}}}
    }});
    fs::write(root.join("manifest.json"), serde_json::to_vec(&manifest)?)?;
    fs::write(&source, serde_json::to_vec(&doc)?)?;
    let before = fdl(&root, &["check"]);
    assert_eq!(before.matches("candidate\t").count(), 3, "{before}");
    assert!(!before.contains("declared\t"));
    doc["fdl:dbt"]["import_constraints"] = json!(true);
    fs::write(&source, serde_json::to_vec(&doc)?)?;
    let after = fdl(&root, &["check"]);
    assert_eq!(after.matches("candidate\t").count(), 1, "{after}");
    assert_eq!(after.matches("declared\t").count(), 2, "{after}");
    let id = fdl(&root, &["commit", "-m", "Keys"]);
    fdl(&root, &["push"]);
    let m = read_json(&site.join(format!("datapackage-{id}.json")));
    let table = |name: &str| {
        m["resources"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["name"] == name)
            .unwrap()
    };
    assert_eq!(
        table("main.customers")["schema"]["uniqueKeys"],
        json!([["id"]])
    );
    let sales = table("main.sales");
    assert_eq!(
        sales["schema"]["foreignKeys"][0]["reference"],
        json!({"resource":"main.customers","fields":["id"]})
    );
    assert_eq!(sales["fdl:unchecked"], json!([]));
    assert!(sales["schema"].get("uniqueKeys").is_none());
    assert!(sales.get("foreign_keys").is_none());
    Ok(())
}
