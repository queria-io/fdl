//! Local commits remain usable when the project or its Parquet files move.
use serde_json::{Value, json};
use std::{fs, path::Path, process::Command};

fn fdl(root: &Path, args: &[&str]) -> String {
    let out = Command::new(env!("CARGO_BIN_EXE_fdl"))
        .env("FDL_AUTHOR_NAME", "Tester")
        .arg("-C")
        .arg(root)
        .args(args)
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap().trim().to_owned()
}

fn read(path: &Path) -> Value {
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

fn init(root: &Path) {
    fdl(root, &["init"]);
    let path = root.join("datapackage.json");
    let mut source = read(&path);
    source["fdl:publish"] = json!({"h":{"url":"https://example.com/data/", "store":"../site"}});
    fs::write(path, source.to_string()).unwrap();
}

#[test]
fn moved_project_can_compare_commit_and_push() {
    let tmp = tempfile::tempdir().unwrap();
    let original = tmp.path().join("shop");
    init(&original);
    let csv = tmp.path().join("sales.csv");
    fs::write(&csv, "id\n1\n").unwrap();
    fdl(&original, &["table", "add", csv.to_str().unwrap()]);
    let first = fdl(&original, &["commit"]);
    let moved = tmp.path().join("moved shop");
    fs::rename(&original, &moved).unwrap();
    assert!(fdl(&moved, &["status"]).contains("nothing to commit"));
    assert_eq!(fdl(&moved, &["commit"]), "nothing to commit");
    fdl(&moved, &["push"]);
    fs::write(&csv, "id\n1\n2\n").unwrap();
    fdl(&moved, &["table", "add", csv.to_str().unwrap()]);
    let second = fdl(&moved, &["commit"]);
    assert!(fdl(&moved, &["diff", &first, &second]).contains("1 to 2 rows"));
    fdl(&moved, &["push"]);
}

#[test]
fn unavailable_geometry_file_reuses_previous_crs() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("places");
    init(&root);
    let db = std::mem::ManuallyDrop::new(duckdb::Connection::open_in_memory().unwrap());
    if db.execute_batch("LOAD ducklake").is_err() {
        db.execute_batch("INSTALL ducklake; LOAD ducklake").unwrap();
    }
    db.execute_batch(&format!(
        "ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', DATA_INLINING_ROW_LIMIT 0);
         CREATE TABLE l.main.t AS SELECT 'POINT (1 2)'::GEOMETRY AS shape; DETACH l;",
        root.join("metadata.db").display(),
        root.join("tables").display()
    ))
    .unwrap();
    let path = root.join("datapackage.json");
    let mut source = read(&path);
    source["fdl:ducklake"] = json!({"catalog": "metadata.db", "path": "tables/"});
    fs::write(&path, source.to_string()).unwrap();
    let first = fdl(&root, &["commit"]);
    fdl(&root, &["push"]);
    fs::rename(root.join("tables"), root.join("offline")).unwrap();
    fs::write(root.join("README.md"), "Updated places").unwrap();
    let second = fdl(&root, &["commit"]);
    assert_ne!(first, second);
    let kind = |id: &str| {
        read(&root.join(format!(
            ".fdl/commits/{id}/catalog/main.t/metadata/v1.metadata.json"
        )))["schemas"][0]["fields"][0]["type"]
            .clone()
    };
    assert_eq!(kind(&first), "geometry(OGC:CRS84)");
    assert_eq!(kind(&first), kind(&second));
}
