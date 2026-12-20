//! init, add, commit, push and publish to a folder, then read the result
//! back with an independent Iceberg reader.

use futures::TryStreamExt;
use iceberg::io::FileIO;
use iceberg::table::StaticTable;
use iceberg::{NamespaceIdent, TableIdent};
use serde_json::{Value, json};
use std::fs;
use std::path::Path;
use std::process::Command;

fn fdl(dir: &Path, args: &[&str]) -> String {
    let out = Command::new(env!("CARGO_BIN_EXE_fdl"))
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
    String::from_utf8(out.stdout).unwrap()
}

fn read_json(path: &Path) -> Value {
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

fn rows(site: &Path, commit: &str, table: &str) -> usize {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    runtime.block_on(async {
        let location = format!(
            "file://{}/catalog/{commit}/{table}/metadata/v1.metadata.json",
            site.display()
        );
        let ident = TableIdent::new(NamespaceIdent::new("main".into()), table.into());
        let table = StaticTable::from_metadata_file(&location, ident, FileIO::new_with_fs())
            .await
            .unwrap();
        let batches: Vec<_> = table
            .scan()
            .build()
            .unwrap()
            .to_arrow()
            .await
            .unwrap()
            .try_collect()
            .await
            .unwrap();
        batches.iter().map(|b| b.num_rows()).sum()
    })
}

#[test]
fn lifecycle() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("shop");
    let site = tmp
        .path()
        .join("site")
        .canonicalize()
        .unwrap_or(tmp.path().join("site"));
    let csv = tmp.path().join("sales.csv");
    fs::write(&csv, "id,store,amount\n1,a,1.5\n2,b,2.5\n3,a,3.5\n").unwrap();

    fdl(&root, &["init"]);
    fdl(&root, &["add", csv.to_str().unwrap()]);
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    fs::create_dir_all(&site).unwrap();
    let site = site.canonicalize().unwrap();
    doc["fdl:publish"] =
        json!({"local": {"url": format!("file://{}/", site.display()), "dir": site}});
    fs::write(&source, serde_json::to_string(&doc).unwrap()).unwrap();

    let first = fdl(&root, &["commit"]).trim().to_string();
    assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");
    let manifest = read_json(
        &root
            .join(".fdl/commits")
            .join(&first)
            .join("datapackage.json"),
    );
    assert!(
        manifest.get("fdl:publish").is_none(),
        "a commit must not carry host URLs"
    );
    assert!(
        !fs::read_to_string(
            root.join(".fdl/commits")
                .join(&first)
                .join("datapackage.json")
        )
        .unwrap()
        .contains("file://")
    );

    fdl(&root, &["push"]);
    let metadata = site
        .join("catalog")
        .join(&first)
        .join("sales/metadata/v1.metadata.json");
    // The manifest sits at the root, so its relative data paths resolve as Data Package requires.
    let pushed = read_json(&site.join(format!("{first}.datapackage.json")));
    let data = pushed["resources"][0]["fdl:files"][0]["path"]
        .as_str()
        .unwrap();
    assert!(site.join(data).is_file());
    assert!(pushed["resources"][0].get("path").is_none());
    let before = fs::read(&metadata).unwrap();
    fdl(&root, &["push"]);
    assert_eq!(
        fs::read(&metadata).unwrap(),
        before,
        "pushing again must not rewrite a commit"
    );
    assert!(fdl(&root, &["publish"]).contains("1.0.0"));
    assert_eq!(rows(&site, &first, "sales"), 3);

    // A new column is a minor version; the old commit stays readable.
    fs::write(&csv, "id,store,amount,staff\n1,a,1.5,x\n").unwrap();
    fdl(&root, &["add", csv.to_str().unwrap()]);
    let second = fdl(&root, &["commit"]).trim().to_string();
    let manifest = read_json(
        &root
            .join(".fdl/commits")
            .join(&second)
            .join("datapackage.json"),
    );
    assert_eq!(manifest["fdl:parent"], json!(first));
    fdl(&root, &["push"]);
    assert!(fdl(&root, &["publish"]).contains("1.1.0"));
    assert_eq!(rows(&site, &second, "sales"), 1);
    assert_eq!(rows(&site, &first, "sales"), 3);

    let list = read_json(&site.join("datapackage.json"));
    let versions: Vec<_> = list["resources"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| {
            (
                r["fdl:version"].as_str().unwrap().to_string(),
                r.get("fdl:default").is_some(),
            )
        })
        .collect();
    assert_eq!(
        versions,
        [("1.0.0".to_string(), false), ("1.1.0".to_string(), true)]
    );
    assert_eq!(
        list["resources"][1]["fdl:catalog"],
        json!(format!("catalog/{second}/"))
    );
}

#[test]
fn publish_needs_push() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    fdl(&root, &["init"]);
    fdl(&root, &["add", csv.to_str().unwrap()]);
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"] = json!({"h": {"url": "https://example.com/ds/", "dir": "../site"}});
    fs::write(&source, serde_json::to_string(&doc).unwrap()).unwrap();
    fdl(&root, &["commit"]);
    let out = Command::new(env!("CARGO_BIN_EXE_fdl"))
        .arg("-C")
        .arg(&root)
        .arg("publish")
        .output()
        .unwrap();
    assert!(!out.status.success());
    assert!(String::from_utf8_lossy(&out.stderr).contains("fdl push"));
}

#[test]
fn dropped_column_ids_are_not_reused() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    let csv = tmp.path().join("t.csv");
    fdl(&root, &["init"]);
    for header in ["a,b\n1,2\n", "a\n1\n", "a,c\n1,2\n"] {
        fs::write(&csv, header).unwrap();
        fdl(&root, &["add", csv.to_str().unwrap(), "--name", "t"]);
    }
    let doc = read_json(&root.join("datapackage.json"));
    let ids: Vec<_> = doc["resources"][0]["schema"]["fields"]
        .as_array()
        .unwrap()
        .iter()
        .map(|f| {
            (
                f["name"].as_str().unwrap().to_string(),
                f["fdl:id"].as_i64().unwrap(),
            )
        })
        .collect();
    assert_eq!(ids, [("a".to_string(), 1), ("c".to_string(), 3)]);
}
