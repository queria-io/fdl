//! init, add, commit, push and publish to a folder, then read the result
//! back with an independent Iceberg reader.

use futures::TryStreamExt;
use iceberg::io::FileIO;
use iceberg::table::StaticTable;
use iceberg::{NamespaceIdent, TableIdent};
use serde_json::{Value, json};
use sha2::Digest;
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
    String::from_utf8(out.stdout).unwrap()
}

fn read_json(path: &Path) -> Value {
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

fn local_data(root: &Path, commit: &str, table: &str) -> iceberg::spec::Manifest {
    let dir = root.join(".fdl/commits").join(commit);
    let package = read_json(&dir.join("datapackage.json"));
    let description = resource(&package, table);
    assert!(description.get("path").is_none());
    let data = dir.join("catalog").join(table).join("metadata/data.avro");
    iceberg::spec::Manifest::parse_avro(&fs::read(data).unwrap()).unwrap()
}

fn data_manifest(site: &Path, commit: &str, table: &str) -> iceberg::spec::Manifest {
    let path = site.join(format!("catalog/{commit}/{table}/metadata/data.avro"));
    iceberg::spec::Manifest::parse_avro(&fs::read(path).unwrap()).unwrap()
}

fn first_key(site: &Path, commit: &str, table: &str) -> String {
    let dir = format!("catalog/{commit}/{table}");
    let doc = read_json(&site.join(&dir).join("metadata/v1.metadata.json"));
    let base = doc["location"]
        .as_str()
        .unwrap()
        .strip_suffix(&dir)
        .unwrap();
    data_manifest(site, commit, table).entries()[0]
        .data_file()
        .file_path()
        .strip_prefix(base)
        .unwrap()
        .to_owned()
}

fn rows(site: &Path, commit: &str, table: &str) -> usize {
    read(site, commit, table).0
}

/// The path as SQL takes it on every system.
fn slashed(path: &Path) -> String {
    let path = path.display().to_string();
    if cfg!(windows) {
        path.trim_start_matches(r"\\?\").replace('\\', "/")
    } else {
        path
    }
}

/// A `file://` URL for an absolute directory path, valid on both Unix and Windows.
fn file_url(path: &Path) -> String {
    url::Url::from_directory_path(path).unwrap().into()
}

/// The files of a site under their URLs. The reader of `file://` URLs does not
/// know the drives of Windows.
async fn served(site: &Path) -> FileIO {
    let io = FileIO::new_with_memory();
    let base = file_url(site);
    let mut folders = vec![site.to_owned()];
    while let Some(folder) = folders.pop() {
        for entry in fs::read_dir(folder).unwrap() {
            let path = entry.unwrap().path();
            if path.is_dir() {
                folders.push(path);
                continue;
            }
            let key = path.strip_prefix(site).unwrap();
            let url = format!("{base}{}", slashed(key));
            let bytes = fs::read(&path).unwrap().into();
            io.new_output(url).unwrap().write(bytes).await.unwrap();
        }
    }
    io
}

/// The number of rows and the values, as text.
fn read(site: &Path, commit: &str, table: &str) -> (usize, String) {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    runtime.block_on(async {
        let location = format!(
            "{}catalog/{commit}/{table}/metadata/v1.metadata.json",
            file_url(site)
        );
        let ident = TableIdent::new(NamespaceIdent::new("main".into()), table.into());
        let table = StaticTable::from_metadata_file(&location, ident, served(site).await)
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
        let rows = batches.iter().map(|b| b.num_rows()).sum();
        (rows, format!("{batches:?}"))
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
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    fs::create_dir_all(&site).unwrap();
    let site = site.canonicalize().unwrap();
    doc["fdl:publish"] = json!({"local": {"url": file_url(&site), "store": site}});
    fs::write(&source, serde_json::to_string(&doc).unwrap()).unwrap();

    let first = fdl(&root, &["commit", "-m", "Update"]).trim().to_string();
    assert_eq!(
        fdl(&root, &["commit", "-m", "Update"]).trim(),
        "nothing to commit"
    );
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
        .join("main.sales/metadata/v1.metadata.json");
    let pushed = read_json(&site.join(format!("datapackage-{first}.json")));
    assert!(site.join(first_key(&site, &first, "main.sales")).is_file());
    assert!(resource(&pushed, "main.sales").get("path").is_none());
    let before = fs::read(&metadata).unwrap();
    fdl(&root, &["push"]);
    assert_eq!(
        fs::read(&metadata).unwrap(),
        before,
        "pushing again must not rewrite a commit"
    );
    assert!(fdl(&root, &["publish"]).contains("1.0.0"));
    assert_eq!(rows(&site, &first, "main.sales"), 3);

    // A new column is a minor version; the old commit stays readable.
    fs::write(&csv, "id,store,amount,staff\n1,a,1.5,x\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let second = fdl(&root, &["commit", "-m", "Update"]).trim().to_string();
    let manifest = read_json(
        &root
            .join(".fdl/commits")
            .join(&second)
            .join("datapackage.json"),
    );
    assert_eq!(manifest["fdl:parent"], json!(first));
    fdl(&root, &["push"]);
    assert!(fdl(&root, &["publish"]).contains("1.1.0"));
    assert_eq!(rows(&site, &second, "main.sales"), 1);
    assert_eq!(rows(&site, &first, "main.sales"), 3);

    // Static servers answer a request for a folder with its index.html.
    let rest = site.join("rest");
    let config = read_json(&rest.join("v1/config"));
    assert_eq!(config["overrides"]["prefix"], json!(second));
    for id in [&first, &second] {
        for version in [format!("v1/{id}"), format!("{id}/v1")] {
            let namespaces = rest.join(version).join("namespaces");
            let listed = |path: &str| read_json(&namespaces.join(path).join("index.html"));
            assert_eq!(listed("")["namespaces"], json!([["main"]]));
            assert_eq!(listed("main")["namespace"], json!(["main"]));
            assert_eq!(
                listed("main/tables")["identifiers"],
                json!([{"namespace": ["main"], "name": "sales"}])
            );
            assert_eq!(
                read_json(&namespaces.join("main/tables/sales"))["metadata"],
                read_json(&site.join(format!("catalog/{id}/main.sales/metadata/v1.metadata.json")))
            );
        }
    }
    let v1 = read_json(&metadata);
    let v2 = read_json(&site.join(format!(
        "catalog/{second}/main.sales/metadata/v1.metadata.json"
    )));
    assert_eq!(v1["table-uuid"], v2["table-uuid"]);
    for key in ["current-snapshot-id", "last-sequence-number"] {
        assert!(v1[key].as_i64().unwrap() < v2[key].as_i64().unwrap());
    }
    for version in [&v1, &v2] {
        let snapshots = version["snapshots"].as_array().unwrap();
        assert_eq!(snapshots.len(), 1);
        assert_eq!(snapshots[0]["snapshot-id"], version["current-snapshot-id"]);
        assert_eq!(
            snapshots[0]["sequence-number"],
            version["last-sequence-number"]
        );
        assert!(snapshots[0].get("parent-snapshot-id").is_none());
    }
    let mut source_doc = read_json(&source);
    source_doc["fdl:publish"]["mirror"] =
        json!({"url":"https://example.org/other/","store":"../mirror"});
    fs::write(&source, source_doc.to_string()).unwrap();
    fdl(&root, &["push", "--to", "mirror", &first]);
    let mirror = read_json(&tmp.path().join(format!(
        "mirror/catalog/{first}/main.sales/metadata/v1.metadata.json"
    )));
    assert_ne!(mirror["location"], v1["location"]);
    let mirror_site = tmp.path().join("mirror");
    assert_eq!(
        first_key(&site, &first, "main.sales"),
        first_key(&mirror_site, &first, "main.sales")
    );
    assert_eq!(
        pushed,
        read_json(&mirror_site.join(format!("datapackage-{first}.json")))
    );
    assert_eq!(mirror["properties"], v1["properties"]);
    for key in ["table-uuid", "current-snapshot-id", "last-sequence-number"] {
        assert_eq!(mirror[key], v1[key]);
    }

    let list = read_json(&site.join("datapackage.json"));
    let versions: Vec<_> = list["resources"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["fdl:version"].as_str().unwrap())
        .collect();
    assert_eq!(versions, ["1.0.0", "1.1.0"]);
    assert_eq!(
        list["resources"][1]["fdl:catalog"],
        json!(format!("catalog/{second}/"))
    );
}

fn project(tmp: &Path) -> std::path::PathBuf {
    let root = tmp.join("ds");
    let csv = tmp.join("t.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    fdl(&root, &["init"]);
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"] = json!({"h": {"url": "https://example.com/ds/", "store": "../site"}});
    fs::write(&source, serde_json::to_string(&doc).unwrap()).unwrap();
    root
}

#[test]
fn push_preserves_source_column_names_in_qualified_local_metadata() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "Code,金額\n1,20\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    fdl(&root, &["check"]);
    let id = fdl(&root, &["commit", "-m", "Update"]);
    fdl(&root, &["push"]);
    let catalog = tmp.path().join(format!("site/catalog/{}", id.trim()));
    assert!(!catalog.join("t").exists());
    let metadata = read_json(&catalog.join("main.t/metadata/v1.metadata.json"));
    let fields = &metadata["schemas"][0]["fields"];
    assert_eq!(fields[0]["name"], "Code");
    assert_eq!(fields[1]["name"], "金額");
}

#[test]
fn publish_pushes_first() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    fdl(&root, &["commit", "-m", "Update"]);
    assert!(!run(&root, &["push", "../x"]).status.success());
    let out = fdl(&root, &["publish"]);
    assert!(out.contains("pushed") && out.contains("as 1.0.0"), "{out}");
    // What is there is not sent again.
    assert!(!fdl(&root, &["publish"]).contains("pushed"));
}

#[test]
fn hosts_and_tables_are_edited_with_commands() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    let err = |args: &[&str]| {
        let out = run(&root, args);
        assert!(!out.status.success(), "{args:?}");
        String::from_utf8(out.stderr).unwrap()
    };
    fdl(&root, &["init"]);
    assert!(err(&["log"]).contains("fdl host add"));
    let host = ["host", "add", "../site"];
    fdl(&root, &host);
    assert!(err(&host).contains("already"));
    assert!(err(&["host", "add", "ftp://x", "--name", "x"]).contains("folder"));
    assert!(err(&["host", "add", "s3://b/x/", "--name", "x"]).contains("--url"));
    assert_eq!(
        fdl(&root, &["host", "list"]),
        "default\thttp://localhost:8000/\t../site\n"
    );

    // 番号,名 in Shift_JIS.
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, b"\x94\xd4\x8d\x86,\x96\xbc\n1,a\n").unwrap();
    let csv = csv.to_str().unwrap();
    let said = err(&["table", "add", csv]);
    assert!(
        said.contains("--encoding") && said.lines().count() == 1,
        "{said}"
    );
    assert!(err(&["table", "add", csv, "--encoding", "nope"]).contains("nope"));
    fdl(&root, &["table", "add", csv, "--encoding", "shift_jis"]);
    let doc = read_json(&root.join("datapackage.json"));
    assert_eq!(doc["resources"][0]["schema"]["fields"][0]["name"], "番号");
    let empty = tmp.path().join("e.csv");
    fs::write(&empty, "").unwrap();
    assert!(err(&["table", "add", empty.to_str().unwrap()]).contains("is empty"));

    let out = run(&root, &["commit"]);
    assert!(String::from_utf8_lossy(&out.stderr).contains("first commit: 1 table"));
    fdl(
        &root,
        &[
            "table",
            "add",
            csv,
            "--encoding",
            "shift_jis",
            "--name",
            "u",
        ],
    );
    let out = run(&root, &["commit"]);
    assert!(String::from_utf8_lossy(&out.stderr).contains("minor  main.u: table added"));
    // The commit ID is alone on stdout.
    assert_eq!(out.stdout.len(), 37);
    fdl(&root, &["table", "remove", "u"]);
    assert!(err(&["table", "remove", "u"]).contains("no table u"));

    // Git has no data files, and descriptions can be checked without them.
    fs::remove_dir_all(root.join("tables")).unwrap();
    let out = run(&root, &["check"]);
    assert!(out.status.success());
    assert!(String::from_utf8_lossy(&out.stderr).contains("1 data files are not here"));
    assert!(err(&["commit"]).contains("missing file"));
}

#[test]
fn dropped_column_ids_are_not_reused() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    let csv = tmp.path().join("t.csv");
    fdl(&root, &["init"]);
    for header in ["a,b\n1,2\n", "a\n1\n", "a,c\n1,2\n"] {
        fs::write(&csv, header).unwrap();
        fdl(
            &root,
            &["table", "add", csv.to_str().unwrap(), "--name", "t"],
        );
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

#[test]
fn mismatched_files_block_push_and_publish() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    let manifest = site.join(format!("datapackage-{id}.json"));
    let source = read_json(&root.join("datapackage.json"));
    let path = source["resources"][0]["path"][0].as_str().unwrap();
    let data = site.join(path);
    fs::create_dir_all(data.parent().unwrap()).unwrap();

    // Corruption with the same byte length must still fail the hash check.
    let mut bytes = fs::read(root.join(path)).unwrap();
    bytes[0] ^= 1;
    fs::write(&data, &bytes).unwrap();
    assert!(!run(&root, &["push"]).status.success());
    assert_eq!(fs::read(&data).unwrap(), bytes);
    assert!(!manifest.exists());

    // A matching file on the host can be used without a local copy.
    fs::copy(root.join(path), &data).unwrap();
    fs::remove_file(root.join(path)).unwrap();
    fdl(&root, &["push"]);
    // Keep the JSON valid and change only the hash.
    let mut changed = fs::read(&manifest).unwrap();
    changed.push(b' ');
    fs::write(&manifest, &changed).unwrap();
    for command in ["push", "publish"] {
        assert!(!run(&root, &[command]).status.success());
        assert_eq!(fs::read(&manifest).unwrap(), changed);
    }
    assert!(!site.join("datapackage.json").exists());
}

#[test]
fn concurrent_publish_lists_and_records_both_versions() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let list = site.join("datapackage.json");
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    let mut push = |title: &str| {
        doc["title"] = json!(title);
        fs::write(&source, serde_json::to_vec(&doc).unwrap()).unwrap();
        let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
        fdl(&root, &["push"]);
        id
    };
    let a = push("A");
    let b = push("B");
    let barrier = std::sync::Barrier::new(2);
    std::thread::scope(|scope| {
        for id in [&a, &b] {
            let barrier = &barrier;
            let root = &root;
            scope.spawn(move || {
                barrier.wait();
                fdl(root, &["publish", id]);
            });
        }
    });
    let before = fs::read(&list).unwrap();
    let current = read_json(&list);
    let entries = current["resources"].as_array().unwrap();
    assert_eq!(entries.len(), 2);
    for id in [&a, &b] {
        assert!(entries.iter().any(|e| e["fdl:commit"] == id.as_str()));
        fdl(&root, &["publish", id]);
    }
    assert_eq!(fs::read(&list).unwrap(), before);
    assert_eq!(entries[0]["fdl:version"], "1.0.0");
    // Only the title differs.
    assert_eq!(entries[1]["fdl:version"], "1.1.0");

    // Each publication is recorded as it is listed, and the record stays.
    for entry in entries {
        let number = entry["fdl:version"].as_str().unwrap();
        let record = read_json(&site.join(format!("releases/{number}.json")));
        assert_eq!(record, *entry);
    }
    let c = push("C");
    fdl(&root, &["publish", &c]);
    let latest = read_json(&list);
    assert_eq!(latest["resources"][2]["fdl:commit"], c);
    assert_eq!(latest["resources"][2]["fdl:version"], "1.2.0");
}

#[test]
fn the_version_list_is_made_again_from_the_records() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let path = site.join("datapackage.json");
    let csv = tmp.path().join("daily.csv");
    let commit = |value: &str| {
        fs::write(&csv, format!("day\n{value}\n")).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
        fdl(&root, &["commit", "-m", value]);
        fdl(&root, &["push"]);
    };
    for value in ["one", "two", "three"] {
        commit(value);
        fdl(&root, &["publish"]);
    }
    // Those who only publish may not be allowed to list files.
    #[cfg(unix)]
    let allow = |mode| {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(site.join("releases"), fs::Permissions::from_mode(mode)).unwrap();
    };
    #[cfg(unix)]
    allow(0o300);
    commit("four");
    fdl(&root, &["publish"]);
    #[cfg(unix)]
    {
        assert!(!run(&root, &["repair"]).status.success());
        allow(0o700);
    }
    let list = || read_json(&path);
    let id = list()["resources"][0]["fdl:commit"]
        .as_str()
        .unwrap()
        .to_owned();
    let manifest_path = site.join(format!("datapackage-{id}.json"));
    let manifest_bytes = fs::read(&manifest_path).unwrap();
    let data = site.join(first_key(&site, &id, "main.daily"));
    fdl(&root, &["expire", "1.0.0", "1.0.1", "1.0.2", "--yes"]);
    let mut whole = list();
    whole["title"] = json!("Written by hand");
    fs::write(&path, whole.to_string()).unwrap();
    let repair = || fdl(&root, &["repair"]);
    assert!(repair().contains("is complete"));

    // Hosts whose versions are older than the records get them.
    let names = || {
        let names = fs::read_dir(site.join("releases")).unwrap();
        let names = names.map(|name| name.unwrap().file_name().into_string().unwrap());
        names.collect::<std::collections::BTreeSet<_>>()
    };
    let recorded = names();
    assert_eq!(recorded.len(), 7, "{recorded:?}");
    fs::remove_dir_all(site.join("releases")).unwrap();
    assert!(repair().contains("is complete"));
    assert_eq!(names(), recorded);

    // Nothing goes on from a list that lost a version or a mark: the files of
    // that version could be deleted, or come back.
    let refused = |args: &[&str]| {
        let out = run(&root, args);
        assert!(!out.status.success(), "{args:?}");
        let error = String::from_utf8_lossy(&out.stderr).into_owned();
        assert!(error.contains("fdl repair"), "{args:?}: {error}");
    };
    // Versions and marks come back, and the rest of the list stays.
    let mut damaged = whole.clone();
    let entries = damaged["resources"].as_array_mut().unwrap();
    entries.pop();
    entries[1].as_object_mut().unwrap().remove("fdl:expired");
    fs::write(&path, damaged.to_string()).unwrap();
    refused(&["publish"]);
    refused(&["push"]);
    refused(&["expire", "1.0.2", "--yes"]);
    assert!(repair().contains("4 versions"));
    fdl(&root, &["expire", "1.0.1", "--yes", "--resume"]);
    assert_eq!(list(), whole);

    // The same if only the newest version is lost: its number would be given again.
    let mut damaged = whole.clone();
    damaged["resources"].as_array_mut().unwrap().pop();
    fs::write(&path, damaged.to_string()).unwrap();
    refused(&["push"]);
    refused(&["publish"]);

    // The same if only the mark is lost.
    let mut damaged = whole.clone();
    let entry = damaged["resources"][2].as_object_mut().unwrap();
    entry.remove("fdl:expired");
    fs::write(&path, damaged.to_string()).unwrap();
    refused(&["push"]);
    refused(&["publish"]);

    // An entry that is not one of a version does not cost the title.
    let mut damaged = whole.clone();
    let entry = damaged["resources"][0].as_object_mut().unwrap();
    entry.remove("fdl:commit");
    fs::write(&path, damaged.to_string()).unwrap();
    let shown = repair();
    assert!(shown.contains("fdl expire 1.0.0 --resume"), "{shown}");
    assert_eq!(list()["title"], "Written by hand");
    fdl(&root, &["expire", "1.0.0", "--yes", "--resume"]);
    assert_eq!(list(), whole);

    // The next publication adds the records that interrupted ones left out.
    for number in ["1.0.2", "1.0.3"] {
        fs::remove_file(site.join(format!("releases/{number}.json"))).unwrap();
    }
    let head = fs::read_to_string(root.join(".fdl/HEAD"))
        .unwrap()
        .trim()
        .to_owned();
    fdl(&root, &["publish", &head]);
    assert_eq!(names(), recorded);

    // Without the list, a number is not given twice. An expiry may have been
    // interrupted before its manifest was deleted, so what it left is deleted.
    whole.as_object_mut().unwrap().remove("title");
    for broken in [None, Some("{")] {
        commit(if broken.is_none() { "five" } else { "six" });
        match broken {
            None => fs::remove_file(&path).unwrap(),
            Some(text) => fs::write(&path, text).unwrap(),
        }
        refused(&["publish"]);
        assert!(!data.exists());
        fs::write(&manifest_path, &manifest_bytes).unwrap();
        assert!(repair().contains("4 versions"));
        assert!(manifest_path.exists());
        // Saying so again until it is done.
        assert!(repair().contains("--resume"));
        fdl(
            &root,
            &["expire", "1.0.0", "1.0.1", "1.0.2", "--yes", "--resume"],
        );
        assert_eq!(list(), whole);
        assert!(!data.exists());
        assert!(!manifest_path.exists());
    }
    commit("seven");
    assert!(fdl(&root, &["publish"]).contains("1.0.4"));
}

#[test]
fn check_reports_all_invalid_identifiers_and_blocks_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let path = root.join("datapackage.json");
    let mut doc = read_json(&path);
    doc["resources"][0]["name"] = json!("Upper.bad-table");
    doc["resources"][0]["schema"]["fields"][0]["name"] = json!("3d");
    fs::write(&path, doc.to_string()).unwrap();
    let result = run(&root, &["check"]);
    assert!(!result.status.success());
    let msg = String::from_utf8_lossy(&result.stderr);
    for expected in [
        "invalid schema name",
        "invalid table name",
        "Upper",
        "bad-table",
    ] {
        assert!(msg.contains(expected), "{msg}");
    }
    assert!(!run(&root, &["commit", "-m", "Update"]).status.success());
    assert!(!root.join(".fdl/HEAD").exists());
    doc["resources"][0]["name"] = json!("_one.t2");
    fs::write(&path, doc.to_string()).unwrap();
    fdl(&root, &["check"]);
}

#[test]
fn data_and_delete_files_follow_the_commit_sequence() {
    use iceberg::spec::{FormatVersion, Manifest, ManifestList};
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.main.t AS SELECT range AS a FROM range(10); DELETE FROM l.main.t WHERE a = 0",
    );
    let id = fdl(&root, &["commit", "-m", "Update"]);
    fdl(&root, &["push"]);
    let dir = tmp
        .path()
        .join(format!("site/catalog/{}/main.t/metadata", id.trim()));
    let metadata = dir.join("v1.metadata.json");
    let mut doc = read_json(&metadata);
    let seq = doc["last-sequence-number"].as_i64().unwrap();
    assert!(seq > 1);
    let list = ManifestList::parse_with_version(
        &fs::read(dir.join("snap-1.avro")).unwrap(),
        FormatVersion::V3,
    )
    .unwrap();
    assert_eq!(list.entries().len(), 2);
    for item in list.entries() {
        assert_eq!(item.sequence_number, seq);
        assert_eq!(item.min_sequence_number, seq);
        assert_eq!(item.added_snapshot_id, seq);
        let file = item.manifest_path.rsplit('/').next().unwrap();
        let manifest = Manifest::parse_avro(&fs::read(dir.join(file)).unwrap()).unwrap();
        assert_eq!(manifest.entries().len(), 1);
        let entry = &manifest.entries()[0];
        assert_eq!(entry.sequence_number(), Some(seq));
        assert_eq!(entry.snapshot_id(), Some(seq));
    }
    doc["current-snapshot-id"] = json!(1);
    fs::write(metadata, doc.to_string()).unwrap();
    let out = run(&root, &["push"]);
    assert!(!out.status.success());
    assert!(String::from_utf8_lossy(&out.stderr).contains("conflicting Iceberg metadata"));
}

#[test]
fn table_uuid_follows_the_dataset_id_not_its_name() {
    let uuid_of = |name: &str, id: &str| {
        let tmp = tempfile::tempdir().unwrap();
        let root = project(tmp.path());
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        doc["name"] = json!(name);
        doc["id"] = json!(id);
        fs::write(&source, doc.to_string()).unwrap();
        let commit = fdl(&root, &["commit", "-m", "Update"]);
        fdl(&root, &["push"]);
        let metadata = tmp.path().join(format!(
            "site/catalog/{}/main.t/metadata/v1.metadata.json",
            commit.trim()
        ));
        read_json(&metadata)["table-uuid"].clone()
    };
    let a = "01900000-0000-7000-8000-000000000001";
    let b = "01900000-0000-7000-8000-000000000002";
    assert_eq!(uuid_of("one", a), uuid_of("two", a));
    assert_ne!(uuid_of("one", a), uuid_of("one", b));
}

#[test]
fn commit_requires_a_dataset_id() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    assert!(doc["id"].as_str().is_some());
    doc.as_object_mut().unwrap().remove("id");
    fs::write(&source, doc.to_string()).unwrap();
    let result = run(&root, &["commit", "-m", "Update"]);
    assert!(!result.status.success());
    assert!(String::from_utf8_lossy(&result.stderr).contains("\"id\""));
}

#[test]
fn geometry_preserves_field_ids_and_manifest_schema() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(tmp.path(),0,
        "CREATE TABLE l.main.t(a INTEGER, shape GEOMETRY, payload BLOB);
         ALTER TABLE l.main.t DROP a;
         INSERT INTO l.main.t VALUES ('POINT (1 2)'::GEOMETRY, 'abc'::BLOB), ('POINT (3 4)'::GEOMETRY, 'def'::BLOB);
         DELETE FROM l.main.t WHERE payload = 'abc'::BLOB");
    let id = fdl(&root, &["commit", "-m", "Update"]);
    fdl(&root, &["push"]);
    let dir = tmp
        .path()
        .join(format!("site/catalog/{}/main.t/metadata", id.trim()));
    let metadata = read_json(&dir.join("v1.metadata.json"));
    let schema = &metadata["schemas"][0];
    assert_eq!(metadata["last-column-id"], 3);
    assert_eq!(schema["fields"][0]["id"], 2);
    assert_eq!(schema["fields"][0]["type"], "geometry(OGC:CRS84)");
    assert_eq!(schema["fields"][1]["type"], "binary");
    let list = fs::read(dir.join("snap-1.avro")).unwrap();
    let entries: Vec<_> = apache_avro::Reader::new(list.as_slice())
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(entries.len(), 2);
    for (file, entry) in ["data.avro", "deletes.avro"].into_iter().zip(entries) {
        let data = fs::read(dir.join(file)).unwrap();
        let mut reader = apache_avro::Reader::new(data.as_slice()).unwrap();
        assert_eq!(
            &serde_json::from_slice::<Value>(&reader.user_metadata()["schema"]).unwrap(),
            schema
        );
        assert!(reader.next().unwrap().is_ok());
        let apache_avro::types::Value::Record(fields) = entry else {
            panic!()
        };
        assert!(fields.contains(&(
            "manifest_length".into(),
            apache_avro::types::Value::Long(data.len() as i64)
        )));
    }
}

#[test]
fn a_geometry_table_without_rows_is_pushed() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.g (id INTEGER, shape GEOMETRY)",
    );
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let metadata = read_json(&tmp.path().join(format!(
        "site/catalog/{id}/main.g/metadata/v1.metadata.json"
    )));
    let shape = &metadata["schemas"][0]["fields"][1];
    assert_eq!(shape["type"], "geometry(OGC:CRS84)");
}

#[test]
fn a_geometry_column_that_no_file_has_blocks_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.g (id INTEGER); INSERT INTO l.g VALUES (1);
         ALTER TABLE l.g ADD COLUMN shape GEOMETRY",
    );
    let commit = run(&root, &["commit", "-m", "Update"]);
    let error = String::from_utf8_lossy(&commit.stderr);
    assert!(!commit.status.success());
    assert!(error.contains("cannot determine CRS"), "{error}");
    assert!(!root.join(".fdl/HEAD").exists());
}

#[test]
fn conflicting_geometry_files_block_commit() {
    use parquet::basic::{LogicalType, Type as Physical};
    use parquet::file::writer::SerializedFileWriter;
    use parquet::schema::types::Type;
    use std::sync::Arc;

    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let mut doc = read_json(&root.join("datapackage.json"));
    let table = &mut doc["resources"][0];
    table["schema"]["fields"][0]["fdl:type"] = json!("geometry");
    table["path"] = json!(["first.parquet", "second.parquet"]);
    for (file, crs) in [
        ("first.parquet", "EPSG:4612"),
        ("second.parquet", "EPSG:4326"),
    ] {
        let column = Type::primitive_type_builder("a", Physical::BYTE_ARRAY)
            .with_id(Some(1))
            .with_logical_type(Some(LogicalType::Geometry {
                crs: Some(crs.into()),
            }))
            .build()
            .unwrap();
        let schema = Type::group_type_builder("root")
            .with_fields(vec![Arc::new(column)])
            .build()
            .unwrap();
        SerializedFileWriter::new(
            fs::File::create(root.join(file)).unwrap(),
            Arc::new(schema),
            Default::default(),
        )
        .unwrap()
        .close()
        .unwrap();
    }
    fs::write(root.join("datapackage.json"), doc.to_string()).unwrap();
    let out = run(&root, &["commit", "-m", "Update"]);
    let error = String::from_utf8_lossy(&out.stderr);
    assert!(
        !out.status.success() && error.contains("conflicting CRS"),
        "{error}"
    );
    assert!(!root.join(".fdl/HEAD").exists());
    assert!(!tmp.path().join("site/datapackage.json").exists());
}

#[test]
fn commits_record_author_message_and_source_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    fs::create_dir_all(&site).unwrap();
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"] = json!({"local": {"url": "http://localhost/", "store": site}});
    fs::write(&source, doc.to_string()).unwrap();
    let git = |args: &[&str]| {
        let out = Command::new("git")
            .arg("-C")
            .arg(&root)
            .args(args)
            .output()
            .unwrap();
        assert!(out.status.success(), "git {args:?}");
        String::from_utf8(out.stdout).unwrap().trim().to_owned()
    };
    // Git's configuration of the machine must not leak into the test.
    let command = |name: Option<&str>, email: Option<&str>, args: &[&str]| {
        let mut command = Command::new(env!("CARGO_BIN_EXE_fdl"));
        command
            .env_remove("FDL_AUTHOR_NAME")
            .env_remove("FDL_AUTHOR_EMAIL")
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .env("GIT_CONFIG_SYSTEM", "/dev/null")
            .env("GIT_CEILING_DIRECTORIES", tmp.path())
            .stdin(std::process::Stdio::null())
            .arg("-C")
            .arg(&root)
            .args(args);
        if let Some(name) = name {
            command.env("FDL_AUTHOR_NAME", name);
        }
        if let Some(email) = email {
            command.env("FDL_AUTHOR_EMAIL", email);
        }
        command.output().unwrap()
    };
    let refused = |out: Output, reason: &str| {
        assert!(!out.status.success());
        let err = String::from_utf8_lossy(&out.stderr).into_owned();
        assert!(err.contains(reason), "{err}");
        assert!(!root.join(".fdl/HEAD").exists());
    };
    refused(
        command(None, None, &["commit", "-m", "x"]),
        "FDL_AUTHOR_NAME",
    );

    // Outside Git there is no source commit.
    let out = command(
        Some("Aoi"),
        Some("aoi@example.com"),
        &["commit", "-m", "First tables", "-m", "Built-From: abc"],
    );
    assert!(out.status.success(), "{out:?}");
    let first = String::from_utf8(out.stdout).unwrap().trim().to_owned();
    let manifest = |id: &str| read_json(&root.join(format!(".fdl/commits/{id}/datapackage.json")));
    let m = manifest(&first);
    assert_eq!(
        m["fdl:author"],
        json!({"name": "Aoi", "email": "aoi@example.com"})
    );
    assert_eq!(m["fdl:message"], "First tables\n\nBuilt-From: abc");
    assert!(m.get("fdl:gitHead").is_none());

    // The version list shows the history by itself.
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let entry = &read_json(&site.join("datapackage.json"))["resources"][0];
    for key in ["created", "fdl:author", "fdl:message"] {
        assert_eq!(entry[key], m[key], "{key}");
    }
    assert!(entry["fdl:published"].as_str() >= entry["created"].as_str());

    // A new author, message or source commit alone is not a change.
    git(&["init", "-q"]);
    git(&["config", "user.name", "Ren"]);
    git(&["config", "user.email", "ren@example.com"]);
    git(&["commit", "-q", "--allow-empty", "-m", "source"]);
    let out = command(None, None, &["commit"]);
    assert_eq!(
        String::from_utf8_lossy(&out.stdout).trim(),
        "nothing to commit"
    );

    let csv = tmp.path().join("more.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let out = command(None, None, &["commit"]);
    assert!(out.status.success(), "{out:?}");
    let m = manifest(String::from_utf8(out.stdout).unwrap().trim());
    // A message is optional.
    assert!(m.get("fdl:message").is_none());
    // Git's email stays private.
    assert_eq!(m["fdl:author"], json!({"name": "Ren"}));
    assert_eq!(m["fdl:gitHead"], json!(git(&["rev-parse", "HEAD"])));
}

#[test]
fn commits_without_authorship_stay_valid() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    // A commit made before these properties existed.
    let path = root.join(format!(".fdl/commits/{id}/datapackage.json"));
    let mut old = read_json(&path);
    for key in ["fdl:author", "fdl:message", "fdl:gitHead"] {
        old.as_object_mut().unwrap().remove(key);
    }
    fs::write(&path, old.to_string()).unwrap();
    assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let entry = &read_json(&site.join("datapackage.json"))["resources"][0];
    assert_eq!(entry["created"], old["created"]);
    assert!(entry.get("fdl:author").is_none() && entry.get("fdl:message").is_none());
}

fn profile(site: &Path, resource: &Value) -> Value {
    read_json(&site.join(resource["fdl:profile"]["path"].as_str().unwrap()))
}

fn resource<'a>(manifest: &'a Value, name: &str) -> &'a Value {
    manifest["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == name)
        .unwrap()
}

#[test]
fn profiles_summarize_tables_and_are_shared_between_commits() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let db = duckdb::Connection::open_in_memory().unwrap();
    let file = tmp.path().join("kinds.parquet");
    let import = |sql: &str| {
        db.execute_batch(&format!(
            "COPY ({sql}) TO '{}' (FORMAT PARQUET, OVERWRITE)",
            file.display()
        ))
        .unwrap();
        fdl(&root, &["table", "add", file.to_str().unwrap()]);
    };
    import(
        "SELECT i::INTEGER AS i, CASE i WHEN 0 THEN 'nan'::DOUBLE WHEN 1 THEN NULL ELSE i END AS f,
                'v' || i AS code, CASE WHEN i % 3 = 0 THEN 'a' ELSE 'b' END AS \"区 分\",
                DATE '2026-01-01' + i::INTEGER AS d, TIME '01:02:03' AS t, i < 5 AS b,
                (i / 4)::DECIMAL(9, 2) AS m, 'x'::BLOB AS bin
         FROM range(3000) r(i)",
    );
    let first = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let manifest = |id: &str| read_json(&site.join(format!("datapackage-{id}.json")));
    let m = manifest(&first);
    let p = profile(&site, resource(&m, "main.kinds"));
    assert_eq!(p["rows"], 3000);
    let column = |name: &str| {
        p["columns"]
            .as_array()
            .unwrap()
            .iter()
            .find(|c| c["name"] == name)
            .unwrap()
    };
    let i = column("i");
    assert_eq!((&i["type"], &i["null_count"]), (&json!("int"), &json!(0)));
    assert_eq!(
        (i["min"].as_f64(), i["max"].as_f64()),
        (Some(0.0), Some(2999.0))
    );
    assert_eq!(i["histogram"].as_array().unwrap().len(), 20);
    let counted: i64 = i["histogram"]
        .as_array()
        .unwrap()
        .iter()
        .map(|b| b["count"].as_i64().unwrap())
        .sum();
    assert_eq!(counted, 3000);
    // More than 2,000 distinct values: only the most common are listed.
    assert_eq!(column("code")["distinct_count"], 3000);
    assert_eq!(column("code")["values"].as_array().unwrap().len(), 10);
    assert_eq!(
        column("区 分")["values"],
        json!([{"value": "b", "count": 2000}, {"value": "a", "count": 1000}])
    );
    // NaN does not hide the other values.
    let f = column("f");
    assert_eq!(
        (&f["null_count"], f["min"].as_f64()),
        (&json!(1), Some(2.0))
    );
    assert_eq!(
        (&column("d")["min"], &column("d")["span_days"]),
        (&json!("2026-01-01"), &json!(2999))
    );
    assert!(column("t").get("span_days").is_none());
    assert_eq!(
        (&column("b")["true_count"], &column("b")["false_count"]),
        (&json!(5), &json!(2995))
    );
    assert_eq!(column("m")["max"].as_f64(), Some(749.75));
    assert_eq!(
        column("bin"),
        &json!({"name": "bin", "type": "binary", "null_count": 0})
    );
    let head = p["head"].as_array().unwrap();
    assert_eq!(head.len(), 10);
    assert_eq!(
        (&head[0]["f"], &head[3]["区 分"]),
        (&Value::Null, &json!("a"))
    );
    assert!(head[0].get("bin").is_none());

    // Only the changed table gets a new profile. The unchanged one is not read again.
    let kept = resource(&m, "main.t")["fdl:profile"].clone();
    fs::remove_dir_all(root.join(".fdl/profiles")).unwrap();
    import("SELECT 1::INTEGER AS i");
    let second = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    assert_eq!(fs::read_dir(root.join(".fdl/profiles")).unwrap().count(), 1);
    fdl(&root, &["push"]);
    let m = manifest(&second);
    assert_eq!(resource(&m, "main.t")["fdl:profile"], kept);
    assert_eq!(profile(&site, resource(&m, "main.kinds"))["rows"], 1);

    // A hidden table has no profile.
    fs::write(
        root.join("kinds.fdl.yml"),
        "table: main.kinds\nhidden: true\n",
    )
    .unwrap();
    let third = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    assert!(
        resource(&manifest(&third), "main.kinds")
            .get("fdl:profile")
            .is_none()
    );
}

#[test]
fn ducklake_profiles_leave_out_deleted_rows_and_sample_shapes() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    let db = std::mem::ManuallyDrop::new(duckdb::Connection::open_in_memory().unwrap());
    for extension in ["ducklake", "spatial"] {
        if db.execute_batch(&format!("LOAD {extension}")).is_err() {
            db.execute_batch(&format!("INSTALL {extension}; LOAD {extension}"))
                .unwrap();
        }
    }
    db.execute_batch(&format!(
        "ATTACH 'ducklake:{0}' AS l (DATA_PATH '{1}/', DATA_INLINING_ROW_LIMIT 0);
         CREATE TABLE l.p (i INTEGER, j JSON, g GEOMETRY);
         INSERT INTO l.p SELECT i, '{{}}', ST_Point(i, 2 * i) FROM range(100) r(i);
         DELETE FROM l.p WHERE i >= 40;
         INSERT INTO l.p VALUES (7, NULL, NULL);
         DETACH l;
         ATTACH '{0}' AS m;
         UPDATE m.ducklake_metadata SET value = 'tables/' WHERE key = 'data_path';
         DETACH m;",
        root.join("metadata.db").display(),
        root.join("tables").display()
    ))
    .unwrap();
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:ducklake"] = json!({"catalog": "metadata.db", "path": "tables/"});
    fs::write(&source, doc.to_string()).unwrap();
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let m = read_json(&site.join(format!("datapackage-{id}.json")));
    let p = profile(&site, resource(&m, "main.p"));
    assert_eq!(p["rows"], 41);
    assert_eq!(p["columns"][0]["max"].as_f64(), Some(39.0));
    assert_eq!(
        p["columns"][1],
        json!({"name": "j", "type": "string", "null_count": 1})
    );
    assert_eq!(p["head"][0], json!({"i": 0}));
    let g = &p["geometry"];
    assert_eq!(
        (&g["column"], &g["count"], &g["types"]),
        (&json!("g"), &json!(40), &json!(["POINT"]))
    );
    let bbox: Vec<_> = g["bbox"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_f64().unwrap())
        .collect();
    assert_eq!(bbox, [0.0, 0.0, 39.0, 78.0]);
    let shapes = g["sample"]["features"].as_array().unwrap();
    assert_eq!(shapes.len(), 40);
    assert_eq!(shapes[0]["geometry"]["type"], "Point");

    // Deleting rows changes the profile though the data files stay.
    db.execute_batch(&format!(
        "ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
         DELETE FROM l.p WHERE i < 10; DETACH l;",
        root.join("metadata.db").display(),
        root.join("tables").display()
    ))
    .unwrap();
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let m = read_json(&site.join(format!("datapackage-{id}.json")));
    assert_eq!(profile(&site, resource(&m, "main.p"))["rows"], 30);
}

#[test]
fn profiles_keep_every_digit_and_an_unreadable_table_is_committed_without_one() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let file = tmp.path().join("digits.parquet");
    let db = duckdb::Connection::open_in_memory().unwrap();
    db.execute_batch(&format!(
        "COPY (SELECT 22.878154609952578::DOUBLE + 1.1 * i AS v, 92008.64::DOUBLE AS same,
                      NULL::BOOLEAN AS b FROM range(50) r(i)) TO '{0}' (FORMAT PARQUET)",
        file.display()
    ))
    .unwrap();
    fdl(&root, &["table", "add", file.to_str().unwrap()]);
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let m = read_json(&site.join(format!("datapackage-{id}.json")));
    let p = profile(&site, resource(&m, "main.digits"));
    let v = &p["columns"][0];
    assert_eq!(v["min"].as_f64(), Some(22.878154609952578));
    assert_eq!(p["head"][0]["v"].as_f64(), Some(22.878154609952578));
    assert_eq!(v["histogram"][0]["start"], v["min"]);
    assert_eq!(
        p["columns"][1]["histogram"],
        json!([{"start": 92008.64, "end": 92009.64, "count": 50}])
    );
    let b = &p["columns"][2];
    assert_eq!(
        (&b["true_count"], &b["null_count"]),
        (&json!(0), &json!(50))
    );

    // The file has no such column, so the statistics fail.
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    let field = &mut doc["resources"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|r| r["name"] == "main.digits")
        .unwrap()["schema"]["fields"][0];
    field["name"] = json!("missing");
    fs::write(&source, doc.to_string()).unwrap();
    let out = run(&root, &["commit", "-m", "Update"]);
    assert!(out.status.success());
    assert!(String::from_utf8_lossy(&out.stderr).contains("no profile for table main.digits"));
}

/// A dataset whose tables come from a DuckLake catalog made by `sql`, as `l`.
fn ducklake(tmp: &Path, limit: u32, sql: &str) -> std::path::PathBuf {
    let root = project(tmp);
    let db = duckdb::Connection::open_in_memory().unwrap();
    if db.execute_batch("LOAD ducklake").is_err() {
        db.execute_batch("INSTALL ducklake; LOAD ducklake").unwrap();
    }
    db.execute_batch(&format!(
        "ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', DATA_INLINING_ROW_LIMIT {limit});
         {sql}; DETACH l;",
        root.join("metadata.db").display(),
        root.join("tables").display()
    ))
    .unwrap();
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    std::mem::forget(db);
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:ducklake"] = json!({"catalog": "metadata.db", "path": "tables/"});
    fs::write(&source, doc.to_string()).unwrap();
    root
}

#[test]
fn nested_columns_become_iceberg_structs_maps_and_lists() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.n (id INTEGER, box STRUCT(x DOUBLE, y DOUBLE),
             tags MAP(VARCHAR, INTEGER),
             deep STRUCT(name VARCHAR, parts STRUCT(k VARCHAR, ns BIGINT[])[])[]);
         INSERT INTO l.n VALUES
             (1, {'x': 1.5, 'y': 2.5}, MAP {'a': 1, 'b': 2},
              [{'name': 'p', 'parts': [{'k': 'q', 'ns': [7, 8]}]}]),
             (2, NULL, NULL, NULL)",
    );
    let site = tmp.path().join("site");
    fs::create_dir_all(&site).unwrap();
    let site = site.canonicalize().unwrap();
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"]["h"]["url"] = json!(file_url(&site));
    fs::write(&source, doc.to_string()).unwrap();
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let m = read_json(&site.join(format!("datapackage-{id}.json")));
    let fields = &resource(&m, "main.n")["schema"]["fields"];
    assert_eq!(
        (&fields[1]["type"], &fields[1]["fdl:type"]),
        (&json!("object"), &json!("struct"))
    );
    assert_eq!(
        (&fields[2]["type"], &fields[3]["type"]),
        (&json!("object"), &json!("array"))
    );

    // An independent reader resolves every level by field ID.
    let (rows, shown) = read(&site, &id, "main.n");
    assert_eq!(rows, 2);
    for value in ["1.5", "2.5", "\"a\"", "\"b\"", "\"p\"", "\"q\"", "7", "8"] {
        assert!(shown.contains(value), "{value}: {shown}");
    }
}

#[test]
fn ducklake_content_missing_from_the_files_is_refused() {
    for (limit, sql, reason) in [
        (10, "CREATE TABLE l.x AS SELECT 1 AS i", Some("inlined")),
        (
            10,
            "CREATE TABLE l.x AS SELECT range AS i FROM range(100); DELETE FROM l.x WHERE i < 3",
            Some("inlined"),
        ),
        // DuckLake registers an empty table for inlined rows here.
        (
            10,
            "CREATE TABLE l.x AS SELECT range AS i FROM range(100)",
            None,
        ),
        (
            0,
            "CREATE TABLE l.x AS SELECT 1::HUGEINT AS i",
            Some("BIGINT or DECIMAL"),
        ),
        (
            0,
            "CREATE TABLE l.x AS SELECT 1 AS i; ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new'",
            Some("column \"c\" of table main.x was added with a default value"),
        ),
        // The text NULL is a value.
        (
            0,
            "CREATE TABLE l.x AS SELECT 1 AS i; ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'NULL'",
            Some("was added with a default value"),
        ),
        (
            0,
            "CREATE TABLE l.x (i INTEGER); BEGIN; INSERT INTO l.x VALUES (1);
             ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new'; COMMIT",
            Some("was added with a default value"),
        ),
        // The rewritten file is newer than the column and does not hold it.
        (
            0,
            "CREATE TABLE l.x AS SELECT range AS i FROM range(100);
             ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new'; DELETE FROM l.x WHERE i < 99;
             CALL ducklake_rewrite_data_files('l')",
            Some("was added with a default value"),
        ),
        (
            0,
            "CREATE TABLE l.x AS SELECT 1 AS i; ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new';
             CREATE OR REPLACE TABLE l.x AS FROM l.x",
            None,
        ),
        // Every file holds these columns, or null is right.
        (
            0,
            "CREATE TABLE l.x (i INTEGER, c VARCHAR DEFAULT 'new'); INSERT INTO l.x (i) VALUES (1);
             ALTER TABLE l.x RENAME c TO d; ALTER TABLE l.x ADD COLUMN e VARCHAR",
            None,
        ),
    ] {
        let tmp = tempfile::tempdir().unwrap();
        let root = ducklake(tmp.path(), limit, sql);
        let out = run(&root, &["commit", "-m", "Update"]);
        let err = String::from_utf8_lossy(&out.stderr);
        match reason {
            Some(reason) => assert!(
                !out.status.success() && err.contains(reason),
                "{sql}: {err}"
            ),
            None => assert!(out.status.success(), "{sql}: {err}"),
        }
    }
}

#[test]
fn readers_find_the_columns_after_a_dropped_one() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let csv = tmp.path().join("d.csv");
    for text in ["a,b\n1,2\n", "a\n1\n", "a,c\n1,77\n"] {
        fs::write(&csv, text).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    }
    let id = fdl(&root, &["commit", "-m", "Update"]).trim().to_owned();
    fdl(&root, &["push"]);
    let metadata = read_json(&site.join(format!("catalog/{id}/main.d/metadata/v1.metadata.json")));
    let ids: Vec<_> = metadata["schemas"][0]["fields"]
        .as_array()
        .unwrap()
        .iter()
        .map(|f| f["id"].as_i64().unwrap())
        .collect();
    assert_eq!(ids, [1, 3]);
    assert_eq!(metadata["last-column-id"], 3);
}

#[test]
fn inlined_rows_are_found_in_older_catalogs() {
    for (rows, accepted) in [(100, true), (5, false)] {
        let tmp = tempfile::tempdir().unwrap();
        // DuckLake 1.0 named the column without the prefix.
        let sql = format!("CREATE TABLE l.x AS SELECT range AS i FROM range({rows})");
        let root = ducklake(tmp.path(), 10, &sql);
        let db = duckdb::Connection::open(root.join("metadata.db")).unwrap();
        let table: String = db
            .query_row(
                "SELECT table_name FROM ducklake_inlined_data_tables",
                [],
                |r| r.get(0),
            )
            .unwrap();
        db.execute_batch(&format!(
            "ALTER TABLE {table} RENAME _ducklake_end_snapshot TO end_snapshot"
        ))
        .unwrap();
        drop(db);
        let out = run(&root, &["commit", "-m", "Update"]);
        let err = String::from_utf8_lossy(&out.stderr);
        assert_eq!(out.status.success(), accepted, "{err}");
        assert!(accepted || err.contains("inlined"), "{err}");
    }
}

#[test]
fn versions_are_compared_and_restored() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"]["h"]["url"] = json!(file_url(&site));
    fs::write(&source, doc.to_string()).unwrap();
    let csv = tmp.path().join("v.csv");
    let list = || read_json(&site.join("datapackage.json"))["resources"].clone();
    let manifest = |id: &str| read_json(&site.join(format!("datapackage-{id}.json")));
    let refused = |args: &[&str]| {
        let out = run(&root, args);
        assert!(!out.status.success(), "{args:?}");
        String::from_utf8_lossy(&out.stderr).into_owned()
    };
    let release = || {
        fdl(&root, &["push"]);
        let out = fdl(&root, &["publish"]);
        out.trim().rsplit(' ').next().unwrap().to_owned()
    };
    let add = |content: &str| {
        fs::write(&csv, content).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
        fdl(&root, &["commit"]).trim().to_owned()
    };
    let describe = |title: &str, column: &str| {
        let mut doc = read_json(&source);
        doc["title"] = json!(title);
        for table in doc["resources"].as_array_mut().unwrap() {
            if table["name"] == "main.v" {
                table["description"] = json!(title);
                table["columns"] = json!([{"name": column, "title": title}]);
            }
        }
        fs::write(&source, doc.to_string()).unwrap();
        fdl(&root, &["commit"]).trim().to_owned()
    };

    let good = add("a,b\n1,2\n");
    assert_eq!(release(), "1.0.0");
    add("a,b\n1,2\n3,4\n");
    assert_eq!(release(), "1.0.1");
    describe("Values", "a");
    assert_eq!(release(), "1.1.0");
    let bad = add("a\n9\n");
    // A local commit can be compared before it is published.
    assert!(
        fdl(&root, &["diff", "latest", &bad]).contains("major  main.v.b: column removed"),
        "{bad}"
    );
    assert_eq!(release(), "2.0.0");
    assert_eq!(
        fdl(&root, &["diff", "1.0.0", "1.0.0"]).trim(),
        "no difference"
    );
    assert_eq!(
        fdl(&root, &["diff", "1.0.0", "1.0.1"]).trim(),
        "patch  main.v: data changed, 1 to 2 rows"
    );
    assert_eq!(
        fdl(&root, &["diff", "1.0.1", "1.1.0"])
            .lines()
            .collect::<Vec<_>>(),
        [
            "minor  dataset: title changed",
            "minor  main.v.a: title changed",
            "minor  main.v: description changed"
        ]
    );
    assert!(refused(&["diff", "1.0.0", "9.0.0"]).contains("no version 9.0.0"));

    // Going back is a new version with the earlier content.
    refused(&["restore", "1.0.0"]);
    assert!(refused(&["restore", "1.0.0", "-m", " "]).contains("say why"));
    assert!(refused(&["restore", "2.0.0", "-m", "x"]).contains("already the latest"));
    let id = fdl(&root, &["restore", "1.0.0", "-m", "Rows were lost"])
        .trim()
        .to_owned();
    assert!(id > bad);
    // Files need not be in the dataset directory any more.
    fs::remove_dir_all(root.join("tables")).unwrap();
    fs::remove_dir_all(root.join(".fdl/profiles")).unwrap();
    assert_eq!(release(), "2.1.0");
    let (restored, original) = (manifest(&id), manifest(&good));
    assert_eq!(restored["resources"], original["resources"]);
    assert_eq!(restored["fdl:restored"], json!(good));
    assert_eq!(restored["fdl:parent"], json!(bad));
    assert!(restored.get("title").is_none());
    assert_eq!(rows(&site, &id, "main.v"), 1);
    let entry = &list()[4];
    assert_eq!(entry["fdl:restored"], json!(good));
    assert_eq!(entry["fdl:message"], "Rows were lost");

    // The data of one version under the descriptions of the latest one.
    let data_only = |version: &str| {
        let args = ["restore", version, "--data-only", "-m", "Only the data"];
        fdl(&root, &args).trim().to_owned()
    };
    let stale = data_only("1.0.0");
    let latest = fdl(&root, &["restore", "1.1.0", "-m", "Descriptions are back"]);
    assert_eq!(release(), "2.2.0");
    fdl(&root, &["push", &stale]);
    assert!(refused(&["publish", &stale]).contains("make the commit again"));
    let id = data_only("1.0.0");
    assert_eq!(release(), "2.2.1");
    // Publishing it again repairs what an interrupted run left.
    let again = fdl(&root, &["publish", &id]);
    assert_eq!(again.trim().rsplit(' ').next().unwrap(), "2.2.1");
    let m = manifest(&id);
    assert_eq!(m["fdl:base"], json!(latest.trim()));
    assert_eq!(m["title"], json!("Values"));
    let table = resource(&m, "main.v");
    assert_eq!(table["description"], json!("Values"));
    assert_eq!(table["schema"]["fields"][0]["title"], json!("Values"));
    assert_eq!(
        data_manifest(&site, &id, "main.v").entries()[0].data_file(),
        data_manifest(&site, &good, "main.v").entries()[0].data_file()
    );
    // Retiring the source must leave the restored snapshot independently readable.
    fdl(&root, &["expire", "1.0.0", "--yes"]);
    assert!(!site.join(format!("catalog/{good}")).exists());
    assert_eq!(rows(&site, &id, "main.v"), 1);
}

#[test]
fn data_and_descriptions_are_committed_apart() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let set = |root: &Path, change: &dyn Fn(&mut Value)| {
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        change(&mut doc);
        fs::write(&source, doc.to_string()).unwrap();
    };
    set(&root, &|doc| {
        doc["fdl:publish"]["h"]["url"] = json!(file_url(&site));
    });
    let refused = |root: &Path, args: &[&str]| {
        let out = run(root, args);
        assert!(!out.status.success(), "{args:?}");
        String::from_utf8_lossy(&out.stderr).into_owned()
    };
    let add = |name: &str, content: &str| {
        let csv = tmp.path().join(name);
        fs::write(&csv, content).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    };
    let release = |root: &Path, args: &[&str]| {
        let id = fdl(root, args).trim().to_owned();
        fdl(root, &["push"]);
        let version = fdl(root, &["publish"]);
        let version = version.trim().rsplit(' ').next().unwrap().to_owned();
        (
            version,
            read_json(&site.join(format!("datapackage-{id}.json"))),
        )
    };

    assert!(refused(&root, &["commit", "--data-only"]).contains("nothing is published"));
    add("v.csv", "a,b\n1,2\n");
    set(&root, &|doc| {
        doc["title"] = json!("First");
        doc["resources"][1]["description"] = json!("First");
    });
    // Nothing is published yet, so there is no version to follow.
    let (version, first) = release(&root, &["commit", "--to", "h"]);
    assert_eq!(version, "1.0.0");
    assert!(first.get("fdl:parent").is_none());

    // A checkout without local commits follows the latest version.
    fs::rename(root.join(".fdl"), tmp.path().join("state")).unwrap();
    let whole = ["commit", "--to", "h"];
    assert_eq!(fdl(&root, &whole).trim(), "nothing to commit");
    set(&root, &|doc| doc["title"] = json!("Retitled"));
    let id = fdl(&root, &whole).trim().to_owned();
    let next = read_json(&root.join(format!(".fdl/commits/{id}/datapackage.json")));
    assert_eq!(next["fdl:parent"], first["fdl:commit"]);
    assert!(next.get("fdl:base").is_none());
    set(&root, &|doc| doc["title"] = json!("First"));
    fs::rename(root.join(".fdl"), tmp.path().join("fresh")).unwrap();
    fs::rename(tmp.path().join("state"), root.join(".fdl")).unwrap();

    // A checkout with neither data nor local commits edits the descriptions.
    let editor = tmp.path().join("editor");
    fs::create_dir_all(editor.join("docs")).unwrap();
    fs::write(editor.join("README.md"), "# ds\n").unwrap();
    fs::copy(
        root.join("datapackage.json"),
        editor.join("datapackage.json"),
    )
    .unwrap();
    set(&editor, &|doc| {
        doc["title"] = json!("Second");
        doc["resources"] = json!([]);
        // It is not read.
        doc["fdl:ducklake"] = json!({"catalog": "missing.db", "path": "tables/"});
    });
    let describe = |column: &str, more: &str| {
        let text = format!(
            "$schema: https://fdl.queria.io/schemas/v2/table.json\ntable: main.v\n\
             columns:\n  - name: {column}\n    title: Second\n{more}"
        );
        fs::write(editor.join("docs/v.fdl.yml"), text).unwrap();
    };
    let descriptions = ["commit", "--meta-only"];
    describe("c", "");
    assert!(refused(&editor, &descriptions).contains("unknown column main.v.c"));
    describe("b", "");
    assert!(refused(&editor, &["commit"]).contains("missing.db"));
    let (version, second) = release(&editor, &descriptions);
    assert_eq!(version, "1.1.0");
    assert_eq!(second["fdl:parent"], first["fdl:commit"]);
    assert_eq!(second["fdl:base"], first["fdl:commit"]);
    assert_eq!(second["title"], json!("Second"));
    let (old, new) = (resource(&first, "main.v"), resource(&second, "main.v"));
    // A description that the source no longer has is gone.
    assert!(new.get("description").is_none());
    assert_eq!(new["schema"]["fields"][1]["title"], json!("Second"));
    assert_eq!(
        data_manifest(&site, first["fdl:commit"].as_str().unwrap(), "main.v").entries()[0]
            .data_file(),
        data_manifest(&site, second["fdl:commit"].as_str().unwrap(), "main.v").entries()[0]
            .data_file()
    );
    for key in ["fdl:profile", "fdl:lastColumnId"] {
        assert_eq!(old[key], new[key], "{key}");
    }
    assert_eq!(fdl(&editor, &descriptions).trim(), "nothing to commit");

    // The data moves on under the descriptions of that version, which this
    // checkout does not have. What is new brings its own.
    let data = ["commit", "--data-only"];
    assert_eq!(fdl(&root, &data).trim(), "nothing to commit");
    add("v.csv", "a,b\n1,2\n3,4\n");
    let (version, third) = release(&root, &data);
    assert_eq!(version, "1.1.1");
    assert_eq!(third["title"], json!("Second"));
    let v = resource(&third, "main.v");
    assert!(v.get("description").is_none());
    assert_eq!(v["schema"]["fields"][1]["title"], json!("Second"));
    assert_ne!(v["fdl:profile"], new["fdl:profile"]);
    let commit = third["fdl:commit"].as_str().unwrap();
    assert_eq!(rows(&site, commit, "main.v"), 2);
    add("w.csv", "x\n1\n");
    set(&root, &|doc| {
        doc["resources"][2]["title"] = json!("New table");
    });
    let (version, fourth) = release(&root, &data);
    assert_eq!(version, "1.2.0");
    assert_eq!(resource(&fourth, "main.w")["title"], json!("New table"));

    // A commit of one part does not undo a version published since it was made.
    add("w.csv", "x\n1\n2\n");
    let stale = fdl(&root, &data).trim().to_owned();
    fdl(&root, &["push"]);
    describe("b", "description: Third\n");
    release(&editor, &descriptions);
    assert!(refused(&root, &["publish"]).contains("make the commit again from that host"));
    let (_, again) = release(&root, &data);
    assert_ne!(again["fdl:commit"], json!(stale));
    assert_eq!(resource(&again, "main.v")["description"], json!("Third"));

    // A hidden table loses its profile, which shows rows.
    describe("b", "hidden: true\n");
    let (_, fifth) = release(&editor, &descriptions);
    let v = resource(&fifth, "main.v");
    assert_eq!(v["fdl:hidden"], json!(true));
    assert!(v.get("fdl:profile").is_none());
    assert!(resource(&fifth, "main.w").get("title").is_none());

    // So does a new table in a hidden schema, whose description only the editor has.
    describe("b", "primary_key: [b]\n");
    let schema = |hidden: &str| {
        let text = format!(
            "$schema: https://fdl.queria.io/schemas/v2/schema.json\nschema: main\ntitle: All\n{hidden}"
        );
        fs::write(editor.join("docs/main.fdl.yml"), text).unwrap();
    };
    schema("hidden: true\n");
    release(&editor, &descriptions);
    add("x.csv", "x\n1\n");
    // The latest version decides on the key.
    set(&root, &|doc| {
        doc["resources"][1]["schema"]["primaryKey"] = json!(["a"]);
    });
    let (_, sixth) = release(&root, &data);
    let x = resource(&sixth, "main.x");
    assert_eq!(x["fdl:hidden"], json!(true));
    assert!(x.get("fdl:profile").is_none());
    let v = resource(&sixth, "main.v");
    assert_eq!(v["schema"]["primaryKey"], json!(["b"]));
    assert_eq!(fdl(&root, &data).trim(), "nothing to commit");
    assert_eq!(fdl(&editor, &descriptions).trim(), "nothing to commit");

    refused(&root, &["commit", "--data-only", "--meta-only"]);
    set(&root, &|doc| {
        doc["id"] = json!("019b76da-a800-7000-8000-000000000001");
    });
    assert!(refused(&root, &data).contains("another dataset id"));
}

#[test]
fn file_bounds_let_readers_skip_files() {
    use iceberg::expr::Reference;
    use iceberg::spec::{Datum, Manifest};
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.main.t AS SELECT range AS a FROM range(1,4);
         INSERT INTO l.main.t SELECT range FROM range(10,13);
         DELETE FROM l.main.t WHERE a=10",
    );
    // A non-integral bound invalidates the pair. Pruning must remain conservative.
    duckdb::Connection::open(root.join("metadata.db"))
        .unwrap()
        .execute_batch("UPDATE ducklake_file_column_stats SET max_value='nan' WHERE min_value='1'")
        .unwrap();
    let site = tmp.path().join("site");
    fs::create_dir_all(&site).unwrap();
    let site = site.canonicalize().unwrap();
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"] = json!({"h": {"url": file_url(&site), "store": site}});
    fs::write(&source, doc.to_string()).unwrap();
    let commit = fdl(&root, &["commit", "-m", "Update"]).trim().to_string();
    fdl(&root, &["push"]);

    let dir = site.join(format!("catalog/{commit}/main.t/metadata"));
    let manifest = Manifest::parse_avro(&fs::read(dir.join("data.avro")).unwrap()).unwrap();
    let id = manifest.metadata().schema().field_by_name("a").unwrap().id;
    let filename = |i: usize| {
        manifest.entries()[i]
            .data_file()
            .file_path()
            .rsplit('/')
            .next()
            .unwrap()
            .to_owned()
    };
    let (low, high) = (filename(0), filename(1));
    let bounds: Vec<_> = manifest
        .entries()
        .iter()
        .map(|e| {
            let file = e.data_file();
            (
                file.lower_bounds().get(&id).cloned(),
                file.upper_bounds().get(&id).cloned(),
            )
        })
        .collect();
    assert_eq!(
        bounds,
        [(None, None), (Some(Datum::long(10)), Some(Datum::long(12))),]
    );
    for entry in manifest.entries() {
        let file = entry.data_file();
        assert_eq!(file.null_value_counts().get(&id), Some(&0));
        assert_eq!(file.value_counts().get(&id), Some(&3));
    }

    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    let planned = |filter: Option<iceberg::expr::Predicate>| {
        runtime.block_on(async {
            let table = StaticTable::from_metadata_file(
                &format!(
                    "{}{}/v1.metadata.json",
                    file_url(&site),
                    slashed(dir.strip_prefix(&site).unwrap())
                ),
                TableIdent::new(NamespaceIdent::new("main".into()), "t".into()),
                served(&site).await,
            )
            .await
            .unwrap();
            let mut scan = table.scan();
            if let Some(filter) = filter {
                scan = scan.with_filter(filter);
            }
            let tasks: Vec<_> = scan
                .build()
                .unwrap()
                .plan_files()
                .await
                .unwrap()
                .try_collect()
                .await
                .unwrap();
            let mut tasks: Vec<_> = tasks
                .iter()
                .map(|t| {
                    let name = t.data_file_path().rsplit('/').next().unwrap().to_string();
                    (name, t.deletes().len())
                })
                .collect();
            tasks.sort();
            tasks
        })
    };
    let a = || Reference::new("a");
    assert_eq!(planned(None).len(), 2);
    // Neither file has a null in the column.
    assert!(planned(Some(a().is_null())).is_empty());
    assert_eq!(planned(Some(a().is_not_null())).len(), 2);
    assert_eq!(
        planned(Some(a().less_than(Datum::long(5)))),
        [(low.clone(), 0)]
    );
    // The low file has no upper bound, so it cannot be ruled out.
    assert_eq!(
        planned(Some(a().greater_than(Datum::long(20)))),
        [(low.clone(), 0)]
    );
    let mut both = [(high, 1), (low, 0)];
    both.sort();
    assert_eq!(planned(Some(a().equal_to(Datum::long(11)))), both);
}

#[test]
fn ducklake_commit_keeps_only_safe_bounds() {
    use iceberg::spec::Datum;
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let db = duckdb::Connection::open_in_memory().unwrap();
    if db.execute_batch("LOAD ducklake").is_err() {
        db.execute_batch("INSTALL ducklake; LOAD ducklake").unwrap();
    }
    db.execute_batch(&format!(
        "ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', DATA_INLINING_ROW_LIMIT 0);
         CREATE TABLE l.x (i INTEGER, f FLOAT, s VARCHAR, j JSON, b BOOLEAN, n INTEGER[]);
         INSERT INTO l.x VALUES (1, 'nan', 'b', '{{}}', true, [1]), (5, 2.5, 'é', '[]', NULL, [2]);
         ALTER TABLE l.x ALTER i SET DATA TYPE BIGINT;
         INSERT INTO l.x VALUES (3000000000, -1.5, 'a', '1', false, [3]);
         DETACH l;",
        root.join("metadata.db").display(),
        root.join("tables").display()
    ))
    .unwrap();
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    std::mem::forget(db);
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:ducklake"] = json!({"catalog": "metadata.db", "path": "tables/"});
    fs::write(&source, doc.to_string()).unwrap();
    let commit = fdl(&root, &["commit", "-m", "Update"]).trim().to_string();
    let manifest = local_data(&root, &commit, "main.x");
    let schema = manifest.metadata().schema();
    let id = |column: &str| schema.field_by_name(column).unwrap().id;
    let entries = manifest.entries();
    assert_eq!(entries.len(), 2);
    let (first, second) = (entries[0].data_file(), entries[1].data_file());
    // The integer column was widened: both files are read as BIGINT.
    assert_eq!(first.lower_bounds().get(&id("i")), Some(&Datum::long(1)));
    assert_eq!(
        second.upper_bounds().get(&id("i")),
        Some(&Datum::long(3_000_000_000_i64))
    );
    // A float column with NaN in the file gets no bound.
    assert!(!first.lower_bounds().contains_key(&id("f")));
    assert!(!first.upper_bounds().contains_key(&id("f")));
    assert_eq!(
        second.lower_bounds().get(&id("f")),
        Some(&Datum::float(-1.5_f32))
    );
    assert_eq!(
        first.upper_bounds().get(&id("s")),
        Some(&Datum::string("é"))
    );
    assert_eq!(first.lower_bounds().get(&id("b")), Some(&Datum::bool(true)));
    assert_eq!(first.null_value_counts().get(&id("b")), Some(&1));
    assert_eq!(second.null_value_counts().get(&id("b")), Some(&0));
    // A float with NaN still has an exact null count; a list column has none.
    assert_eq!(first.null_value_counts().get(&id("f")), Some(&0));
    assert!(!first.null_value_counts().contains_key(&id("n")));
    for column in ["j", "n"] {
        assert!(!first.lower_bounds().contains_key(&id(column)), "{column}");
        assert!(!second.upper_bounds().contains_key(&id(column)), "{column}");
    }
}

/// Local and published Avro bounds preserve the same exact values.
#[test]
fn decimals_and_infinities_have_the_same_bounds_locally_and_after_push() {
    use iceberg::spec::Manifest;
    let rows = "SELECT i::INTEGER AS i, ((i - 150000) * 0.01)::DECIMAL(9, 2) AS small,
                    CASE WHEN i % 7 > 0 THEN (i - 299999)::DECIMAL(18, 4) END AS negative,
                    (i::DECIMAL(38, 0) - 150000) * 100000000000000000000 AS wide,
                    NULL::DECIMAL(18, 2) AS empty,
                    CASE i WHEN 3 THEN 'inf'::DOUBLE ELSE i END AS up,
                    CASE i WHEN 3 THEN '-inf'::DOUBLE ELSE i END AS down
                FROM range(300000) r(i)";
    // More rows than a row group holds.
    let expected = |name: &str| match name {
        "i" => Some(("0", "299999", 0)),
        "small" => Some(("-1500.00", "1499.99", -150_000)),
        "negative" => Some(("-299998.0000", "-1.0000", -2_999_980_000)),
        _ => None,
    };
    let wide = "15000000000000000000000000";
    let tmp = tempfile::tempdir().unwrap();
    let lake = ducklake(tmp.path(), 0, &format!("CREATE TABLE l.main.t AS {rows}"));
    let other = tmp.path().join("added");
    fs::create_dir(&other).unwrap();
    let added = project(&other);
    let file = other.join("t.parquet");
    duckdb::Connection::open_in_memory()
        .unwrap()
        .execute_batch(&format!("COPY ({rows}) TO '{}'", file.display()))
        .unwrap();
    fdl(&added, &["table", "add", file.to_str().unwrap()]);
    for (root, imported) in [(lake, false), (added, true)] {
        let site = root.parent().unwrap().join("site");
        let commit = fdl(&root, &["commit", "-m", "Bounds"]).trim().to_owned();
        fdl(&root, &["push"]);
        let manifest = read_json(&site.join(format!("datapackage-{commit}.json")));
        let table = resource(&manifest, "main.t");
        let local = local_data(&root, &commit, "main.t");
        let avro = site.join(format!("catalog/{commit}/main.t/metadata/data.avro"));
        let avro = Manifest::parse_avro(&fs::read(avro).unwrap()).unwrap();
        let data = avro.entries()[0].data_file();
        for field in table["schema"]["fields"].as_array().unwrap() {
            let name = field["name"].as_str().unwrap();
            let id = i32::try_from(field["fdl:id"].as_i64().unwrap()).unwrap();
            let in_iceberg = (data.lower_bounds().get(&id), data.upper_bounds().get(&id));
            let file = local.entries()[0].data_file();
            assert_eq!(
                in_iceberg,
                (file.lower_bounds().get(&id), file.upper_bounds().get(&id))
            );
            if name == "wide" {
                let bytes = in_iceberg.0.unwrap().to_bytes().unwrap();
                let value: i128 = format!("-{wide}").parse().unwrap();
                let full = value.to_be_bytes();
                assert_eq!(bytes.as_slice(), &full[16 - bytes.len()..]);
                assert!(bytes.len() < 16);
                continue;
            }
            let Some((lower, upper, unscaled)) = expected(name) else {
                assert_eq!(in_iceberg, (None, None), "{name}, imported: {imported}");
                continue;
            };
            assert_eq!(in_iceberg.0.unwrap().to_string(), lower, "{name}");
            assert_eq!(in_iceberg.1.unwrap().to_string(), upper, "{name}");
            let bytes = in_iceberg.0.unwrap().to_bytes().unwrap();
            if name != "i" {
                let sign = if bytes[0] >= 0x80 { 0xff } else { 0 };
                let mut value = [sign; 16];
                value[16 - bytes.len()..].copy_from_slice(&bytes);
                assert_eq!(i128::from_be_bytes(value), unscaled, "{name}");
            }
            assert!(in_iceberg.1.is_some(), "{name}");
        }
    }
}

#[test]
fn publish_needs_every_file_and_push_brings_them_back() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let id = fdl(&root, &["commit"]).trim().to_owned();
    fdl(&root, &["push"]);
    let manifest = read_json(&site.join(format!("datapackage-{id}.json")));
    let table = &manifest["resources"][0];
    let metadata = |name: &str| json!(format!("catalog/{id}/main.t/metadata/{name}"));
    for path in [
        &json!(first_key(&site, &id, "main.t")),
        &table["fdl:profile"]["path"],
        &metadata("data.avro"),
        &metadata("snap-1.avro"),
        &metadata("v1.metadata.json"),
    ] {
        let path = path.as_str().unwrap();
        fs::remove_file(site.join(path)).unwrap();
        let out = run(&root, &["publish"]);
        let err = String::from_utf8_lossy(&out.stderr);
        assert!(!out.status.success() && err.contains(path), "{err}");
        assert!(!site.join("datapackage.json").exists());
        fdl(&root, &["push"]);
    }
    // A file that was cut short counts as missing.
    let data = site.join(first_key(&site, &id, "main.t"));
    let bytes = fs::read(&data).unwrap();
    fs::write(&data, &bytes[1..]).unwrap();
    assert!(!run(&root, &["publish"]).status.success());
    fs::write(&data, bytes).unwrap();
    fdl(&root, &["publish"]);
    assert_eq!(
        read_json(&site.join("datapackage.json"))["resources"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
}

#[test]
fn ducklake_files_keep_the_hash_of_the_previous_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(tmp.path(), 0, "CREATE TABLE l.main.a AS SELECT 1 AS x");
    let site = tmp.path().join("site");
    let commit = |more: &[&str]| {
        let out = run(&root, &[&["commit"], more].concat());
        assert!(out.status.success(), "{out:?}");
        let id = String::from_utf8(out.stdout).unwrap().trim().to_owned();
        let data = local_data(&root, &id, "main.a");
        assert_eq!(data.entries().len(), 1);
        let uri = data.entries()[0].file_path();
        let path = uri
            .strip_prefix(&file_url(&root.canonicalize().unwrap()))
            .or_else(|| uri.strip_prefix(&file_url(&root)))
            .unwrap()
            .to_owned();
        let key = format!(
            "fdl.sha256.{}",
            hex::encode(sha2::Sha256::digest(path.as_bytes()))
        );
        let metadata = read_json(&root.join(format!(
            ".fdl/commits/{id}/catalog/main.a/metadata/v1.metadata.json"
        )));
        let hash = metadata["properties"].get(&key).cloned();
        let warned = String::from_utf8_lossy(&out.stderr).contains("committed without a hash");
        (path, hash, warned)
    };
    let describe = |title: &str| {
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        doc["title"] = json!(title);
        fs::write(&source, doc.to_string()).unwrap();
    };
    let (path, recorded, warned) = commit(&[]);
    let path = path.as_str();
    let bytes = fs::read(root.join(path)).unwrap();
    let hash = format!("sha256:{}", hex::encode(sha2::Sha256::digest(&bytes)));
    assert_eq!(recorded, Some(json!(hash)));
    assert!(!warned);
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);

    // The data is only on the host from here on.
    fs::remove_file(root.join(path)).unwrap();
    describe("A");
    assert_eq!(commit(&[]).1, Some(json!(hash)));
    // The published version vouches for the content, so only the size is checked.
    let mut other = bytes.clone();
    other[0] ^= 1;
    fs::write(site.join(path), &other).unwrap();
    fdl(&root, &["push"]);
    fs::write(site.join(path), &other[1..]).unwrap();
    describe("B");
    commit(&[]);
    assert!(!run(&root, &["push"]).status.success());

    fs::remove_dir_all(root.join(".fdl/commits")).unwrap();
    fs::remove_file(root.join(".fdl/HEAD")).unwrap();
    let (_, recorded, warned) = commit(&[]);
    assert!(recorded.is_none() && warned);

    // Before the first publication there is no version that knows the hash.
    fs::remove_file(site.join("datapackage.json")).unwrap();
    fs::remove_dir_all(site.join("releases")).unwrap();
    fs::remove_dir_all(root.join(".fdl/commits")).unwrap();
    fs::remove_file(root.join(".fdl/HEAD")).unwrap();
    fs::write(site.join(path), &bytes[1..]).unwrap();
    assert!(!run(&root, &["commit", "--to", "h"]).status.success());
    fs::write(site.join(path), &bytes).unwrap();
    let (_, recorded, warned) = commit(&["--to", "h"]);
    assert_eq!(recorded, Some(json!(hash)));
    assert!(!warned);
    // The commit has just read the file, so push checks only the size.
    let read = root.join(".fdl/read.json");
    assert!(read.is_file());
    fs::write(site.join(path), &other).unwrap();
    fdl(&root, &["push"]);
    assert!(!read.exists());
}

#[test]
fn the_next_build_writes_on_the_fetched_ducklake_catalog() {
    let tmp = tempfile::tempdir().unwrap();
    // Statistics and the catalog itself hold values of dropped tables and rows.
    let sql = "CREATE TABLE l.main.gone AS SELECT 'dropped-value' AS v;
               DROP TABLE l.main.gone;
               CREATE TABLE l.main.a AS SELECT 1 AS x, 'replaced-value' AS v;
               CREATE OR REPLACE TABLE l.main.a AS SELECT unnest([1, 2, 3]) AS x, 'kept' AS v;
               DELETE FROM l.main.a WHERE x = 2;
               CREATE VIEW l.main.w AS SELECT x FROM l.main.a";
    let root = ducklake(tmp.path(), 0, sql);
    let site = tmp.path().join("site");
    let mut doc = read_json(&root.join("datapackage.json"));
    doc["resources"] = json!([]);
    fs::write(root.join("datapackage.json"), doc.to_string()).unwrap();
    // A fresh checkout has only the source, and the data is on the host.
    let checkout = |name: &str| {
        let to = tmp.path().join(name);
        fs::create_dir(&to).unwrap();
        for file in ["datapackage.json", "README.md"] {
            fs::copy(root.join(file), to.join(file)).unwrap();
        }
        to
    };
    let first = checkout("first");
    assert!(fdl(&first, &["ducklake", "fetch"]).contains("nothing is published"));
    assert!(!first.join("metadata.db").exists());

    let id = fdl(&root, &["commit"]).trim().to_owned();
    // Copying the catalog again is not a change.
    assert!(fdl(&root, &["commit"]).contains("nothing to commit"));
    fdl(&root, &["push"]);
    let kept = site.join(format!("commits/{id}.db"));
    let bytes = fs::read(&kept).unwrap();
    fs::remove_file(&kept).unwrap();
    assert!(!run(&root, &["publish"]).status.success());
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let holds = |value: &str| bytes.windows(value.len()).any(|w| w == value.as_bytes());
    assert!(holds("kept") && !holds("dropped-value") && !holds("replaced-value"));
    assert!(!holds(root.to_str().unwrap()));

    let next = checkout("next");
    // A description from before 2.0.0 names the ID `fdl:id`.
    let mut source = read_json(&next.join("datapackage.json"));
    source["fdl:id"] = source.as_object_mut().unwrap().remove("id").unwrap();
    fs::write(next.join("datapackage.json"), source.to_string()).unwrap();
    assert!(fdl(&next, &["ducklake", "fetch"]).contains("1.0.0"));
    // Readers use the URL of the host, and the build its own directory.
    let data_path = |file: &Path| -> String {
        let db = duckdb::Connection::open(file).unwrap();
        let sql = "SELECT value FROM ducklake_metadata WHERE key = 'data_path'";
        db.query_row(sql, [], |r| r.get(0)).unwrap()
    };
    assert_eq!(data_path(&kept), "https://example.com/ds/tables/");
    // DuckDB 2.0 wrote the catalog, and 1.5 can open the file of the copy.
    let db = duckdb::Connection::open_in_memory().unwrap();
    db.execute_batch(&format!("ATTACH '{}' AS c (READ_ONLY)", kept.display()))
        .unwrap();
    let sql = "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = 'c'";
    let storage: String = db.query_row(sql, [], |r| r.get(0)).unwrap();
    assert_eq!(storage, "v1.5.0+");
    drop(db);
    let entry =
        read_json(&site.join(format!("datapackage-{id}.json")))["fdl:ducklakeCatalog"].clone();
    assert_eq!(entry["dataPath"], "https://example.com/ds/tables/");
    assert_eq!(data_path(&next.join("metadata.db")), "tables/");
    // An existing catalog may hold work that is not published.
    assert!(!run(&next, &["ducklake", "fetch"]).status.success());
    let db = duckdb::Connection::open_in_memory().unwrap();
    db.execute_batch(&format!(
        "LOAD ducklake;
         ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
         INSERT INTO l.main.a VALUES (4, 'added');",
        next.join("metadata.db").display(),
        site.join("tables").display()
    ))
    .unwrap();
    let rows: i64 = db
        .query_row("SELECT sum(x) FROM l.main.w", [], |r| r.get(0))
        .unwrap();
    assert_eq!(rows, 8);
    db.execute_batch("DETACH l").unwrap();
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    std::mem::forget(db);
    let added = fdl(&next, &["commit", "--to", "h"]).trim().to_owned();
    fdl(&next, &["push"]);
    assert!(fdl(&next, &["publish"]).contains("1.0.1"));
    let added_files = data_manifest(&site, &added, "main.a");
    let first_files = data_manifest(&site, &id, "main.a");
    assert_eq!(added_files.entries().len(), 2);
    assert!(
        added_files
            .entries()
            .iter()
            .any(|e| e.data_file() == first_files.entries()[0].data_file())
    );

    // Descriptions alone keep the catalog, and so does going back.
    let source = next.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["title"] = json!("Other");
    fs::write(&source, doc.to_string()).unwrap();
    let described = fdl(&next, &["commit", "--meta-only"]).trim().to_owned();
    let restored = fdl(&next, &["restore", "1.0.0", "-m", "Back"]);
    let catalog = |id: &str| {
        let manifest = read_json(&next.join(format!(".fdl/commits/{id}/datapackage.json")));
        manifest["fdl:ducklakeCatalog"]["path"].clone()
    };
    assert_eq!(catalog(&described), json!(format!("commits/{added}.db")));
    assert_eq!(catalog(restored.trim()), json!(format!("commits/{id}.db")));
    fdl(&next, &["push"]);
    fdl(&next, &["publish"]);

    // Its statistics hold values of the rows, so expiring deletes it too.
    fdl(&next, &["expire", "1.0.1", "--yes"]);
    assert!(!site.join(format!("commits/{added}.db")).exists());
    assert!(kept.exists());
}

#[test]
fn the_next_build_goes_on_from_the_last_pushed_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let sql = "CREATE SCHEMA l._source;
               CREATE TABLE l._source.raw AS SELECT 1 AS x;
               CREATE TABLE l.main.a AS SELECT 1 AS x";
    let root = ducklake(tmp.path(), 0, sql);
    let site = tmp.path().join("site");
    let mut doc = read_json(&root.join("datapackage.json"));
    doc["resources"] = json!([]);
    fs::write(root.join("datapackage.json"), doc.to_string()).unwrap();
    let checkout = |name: &str| {
        let to = tmp.path().join(name);
        fs::create_dir(&to).unwrap();
        for file in ["datapackage.json", "README.md"] {
            fs::copy(root.join(file), to.join(file)).unwrap();
        }
        to
    };
    let build = |dir: &Path, sql: &str| {
        let db = duckdb::Connection::open_in_memory().unwrap();
        db.execute_batch(&format!(
            "LOAD ducklake;
             ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
             {sql}; DETACH l",
            dir.join("metadata.db").display(),
            site.join("tables").display()
        ))
        .unwrap();
        // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
        std::mem::forget(db);
    };
    let save = |dir: &Path| {
        let out = run(dir, &["commit", "--to", "h"]);
        assert!(out.status.success(), "{out:?}");
        // The data of the last commit is only on the host.
        let warnings = String::from_utf8(out.stderr).unwrap();
        assert!(!warnings.contains("warning: no profile"), "{warnings}");
        let id = String::from_utf8(out.stdout).unwrap().trim().to_owned();
        fdl(dir, &["push"]);
        id
    };
    let manifest = |id: &str| read_json(&site.join(format!("datapackage-{id}.json")));

    let none = checkout("none");
    assert!(fdl(&none, &["ducklake", "fetch", "--pushed"]).contains("nothing is published"));

    // Nothing is published yet.
    let first = fdl(&root, &["commit"]).trim().to_owned();
    fdl(&root, &["push"]);
    let next = checkout("next");
    assert!(fdl(&next, &["ducklake", "fetch", "--pushed"]).contains(&first));
    assert!(fdl(&next, &["commit"]).contains("nothing to commit"));
    assert!(fdl(&next, &["publish"]).contains(&format!("{first} as 1.0.0")));

    // A change of a source table alone is a commit too.
    let second = checkout("second");
    assert!(fdl(&second, &["ducklake", "fetch", "--pushed"]).contains("1.0.0"));
    assert!(!second.join(".fdl/HEAD").exists());
    let table = |name: &str| format!("CREATE TABLE l.main.{name} AS SELECT 2 AS x");
    build(
        &second,
        "CREATE OR REPLACE TABLE l._source.raw AS SELECT 2 AS x",
    );
    let sources = save(&second);
    build(&second, &table("b"));
    let saved = save(&second);
    assert_eq!(manifest(&saved)["fdl:parent"], json!(sources));
    // Pushing an earlier commit again does not go back.
    fdl(&second, &["push", &sources]);

    let third = checkout("third");
    assert!(fdl(&third, &["ducklake", "fetch", "--pushed"]).contains(&saved));
    build(&third, &table("c"));
    let done = save(&third);
    let result = manifest(&done);
    assert_eq!(result["fdl:parent"], json!(saved));
    for name in ["_source.raw", "main.a", "main.b"] {
        let (now, before) = (resource(&result, name), manifest(&saved));
        assert_eq!(
            data_manifest(&site, &done, name).entries()[0].data_file(),
            data_manifest(&site, &saved, name).entries()[0].data_file()
        );
        assert_eq!(now["fdl:profile"], resource(&before, name)["fdl:profile"]);
    }
    assert!(resource(&result, "main.b").get("fdl:profile").is_some());

    // Once another build is published, it does not build on the latest version.
    let other = checkout("other");
    assert!(fdl(&other, &["ducklake", "fetch"]).contains("1.0.0"));
    build(&other, &table("d"));
    let published = save(&other);
    fdl(&other, &["publish"]);
    build(&third, &table("e"));
    let abandoned = save(&third);
    // The parent does not tell what it was built on.
    assert_eq!(manifest(&abandoned)["fdl:parent"], json!(published));
    let out = run(&checkout("last"), &["ducklake", "fetch", "--pushed"]);
    let fetched = String::from_utf8(out.stdout).unwrap();
    assert!(fetched.contains("catalog of 1.1.0"), "{fetched}");
    assert!(String::from_utf8(out.stderr).unwrap().contains(&abandoned));

    // New descriptions do not end a build that is under way, and commits that
    // were not pushed do not break the line.
    build(&other, &table("f"));
    save(&other);
    build(&other, &table("g"));
    fdl(&other, &["commit", "--to", "h"]);
    build(&other, &table("h"));
    let saved = save(&other);
    let describe = checkout("describe");
    let source = describe.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["title"] = json!("Other");
    fs::write(&source, doc.to_string()).unwrap();
    fdl(&describe, &["commit", "--meta-only"]);
    fdl(&describe, &["push"]);
    fdl(&describe, &["publish"]);
    let going = checkout("going");
    assert!(fdl(&going, &["ducklake", "fetch", "--pushed"]).contains(&saved));

    // What `fdl restore` took back does not return, nor what was built on it.
    fdl(&other, &["publish", &saved]);
    fdl(&other, &["restore", "1.1.0", "-m", "Wrong"]);
    fdl(&other, &["push"]);
    let restored = fdl(&other, &["publish"]);
    let restored = restored.trim().rsplit(' ').next().unwrap().to_owned();
    let refused = |name: &str| {
        let out = run(&checkout(name), &["ducklake", "fetch", "--pushed"]);
        let fetched = String::from_utf8(out.stdout).unwrap();
        assert!(
            fetched.contains(&format!("catalog of {restored}")),
            "{fetched}"
        );
        assert!(String::from_utf8_lossy(&out.stderr).contains("which is not the latest"));
    };
    refused("back");
    build(&going, &table("i"));
    save(&going);
    refused("again");
}

#[test]
fn a_catalog_that_was_not_kept_or_has_no_url_is_a_change() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(tmp.path(), 0, "CREATE TABLE l.main.a AS SELECT 1 AS x");
    let source = root.join("datapackage.json");
    let host = |url: String| {
        let mut doc = read_json(&source);
        doc["fdl:publish"]["h"]["url"] = json!(url);
        fs::write(&source, doc.to_string()).unwrap();
    };
    let same = || assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");
    host(file_url(&tmp.path().join("site")));
    let id = fdl(&root, &["commit"]).trim().to_owned();
    same();
    // As an earlier FDL committed it.
    let path = root.join(format!(".fdl/commits/{id}/datapackage.json"));
    let mut manifest = read_json(&path);
    { manifest.as_object_mut().unwrap() }
        .remove("fdl:ducklakeCatalog")
        .unwrap();
    fs::write(&path, serde_json::to_vec(&manifest).unwrap()).unwrap();
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let kept = || {
        let id = fdl(&root, &["commit"]).trim().to_owned();
        read_json(&root.join(format!(".fdl/commits/{id}/datapackage.json")))["fdl:ducklakeCatalog"]
            .clone()
    };
    assert!(kept()["path"].is_string());
    same();
    fdl(&root, &["push"]);
    assert!(fdl(&root, &["publish"]).contains("1.0.1"));
    host("https://example.com/ds/".into());
    assert_eq!(kept()["dataPath"], "https://example.com/ds/tables/");
    same();
}

#[test]
fn the_kept_ducklake_catalog_holds_nothing_that_is_gone() {
    let kept = |sql: &str| {
        let tmp = tempfile::tempdir().unwrap();
        let sql = sql.replace("ROOT", &slashed(&tmp.path().canonicalize().unwrap()));
        let root = ducklake(tmp.path(), 0, &sql);
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        doc["fdl:publish"]["h"]["url"] = json!(file_url(&tmp.path().join("site")));
        fs::write(&source, doc.to_string()).unwrap();
        let out = run(&root, &["commit"]);
        assert!(out.status.success(), "{out:?}");
        let id = String::from_utf8(out.stdout).unwrap().trim().to_owned();
        let manifest = read_json(&root.join(format!(".fdl/commits/{id}/datapackage.json")));
        let bytes = fs::read(root.join(format!(".fdl/commits/{id}.db"))).ok();
        assert_eq!(
            manifest.get("fdl:ducklakeCatalog").is_some(),
            bytes.is_some()
        );
        assert!(manifest["fdl:ducklakeCatalog"].get("dataPath").is_none());
        let warning = String::from_utf8_lossy(&out.stderr).into_owned();
        // Paths appear with and without `/private` on macOS.
        let place = tmp.path().file_name().unwrap().to_str().unwrap().to_owned();
        let holds = |bytes: &[u8], v: &str| bytes.windows(v.len()).any(|w| w == v.as_bytes());
        if let Some(bytes) = &bytes {
            assert!(!holds(bytes, "zz-gone") && !holds(bytes, &place), "{sql}");
        }
        (bytes, warning)
    };
    for sql in [
        // DuckLake keeps the bounds of a table when its rows are deleted.
        "CREATE TABLE l.main.a AS SELECT 'zz-gone' AS v; DELETE FROM l.main.a;
         INSERT INTO l.main.a VALUES ('kept')",
        "CREATE TABLE l.main.a AS SELECT 'zz-gone' AS v, 1 AS x; DELETE FROM l.main.a;
         INSERT INTO l.main.a VALUES ('kept', 1); ALTER TABLE l.main.a DROP COLUMN x",
        "CREATE TABLE l.main.a AS SELECT 1 AS x;
         CREATE MACRO l.main.m() AS 'zz-gone'; DROP MACRO l.main.m",
        "CREATE TABLE l.main.a AS SELECT 1 AS x; CREATE SCHEMA l._tabledoc;
         CREATE TABLE l._tabledoc.d AS SELECT 'zz-gone' AS v",
        "CREATE TABLE l.main.a AS SELECT 1 AS x;
         COPY (SELECT 2 AS x) TO 'ROOT/ds/tables/main/a/added.parquet';
         CALL ducklake_add_data_files('l', 'a', 'ROOT/ds/tables/main/a/added.parquet')",
    ] {
        let (bytes, warning) = kept(sql);
        assert!(bytes.is_some(), "{sql}: {warning}");
    }
    for view in [
        "SELECT * FROM read_parquet('ROOT/ds/tables/main/a/*.parquet')",
        "SELECT * FROM glob('/elsewhere/raw/*.csv')",
        "FROM 'ROOT/ds/tables/main/a/*.parquet'",
    ] {
        let (bytes, warning) = kept(&format!(
            "CREATE TABLE l.main.a AS SELECT 1 AS x; CREATE VIEW l.main.w AS {view}"
        ));
        assert!(bytes.is_none() && warning.contains("the SQL of w names a directory"));
    }
    let slash = "CREATE TABLE l.main.a AS SELECT 'a/b' AS x;
                 CREATE VIEW l.main.w AS SELECT split_part(x, '/', 1) AS y FROM l.main.a";
    assert!(kept(slash).0.is_some());
}

#[test]
fn the_kept_ducklake_catalog_has_no_statistics_that_may_be_wrong() {
    let tmp = tempfile::tempdir().unwrap();
    let sql = "CREATE TABLE l.main.a AS SELECT range::DECIMAL(18, 2) AS narrow,
                   range::DECIMAL(19, 2) AS wide, {'x': range::DECIMAL(38, 4)} AS nested,
                   range::DECIMAL(19, 2) AS changed
               FROM range(10);
               ALTER TABLE l.main.a ALTER changed SET DATA TYPE DOUBLE";
    let root = ducklake(tmp.path(), 0, sql);
    // As DuckDB 1.5.0 to 1.5.4 wrote them.
    let db = duckdb::Connection::open(root.join("metadata.db")).unwrap();
    db.execute_batch(
        "UPDATE ducklake_file_column_stats s SET min_value = '4', max_value = '5'
         FROM ducklake_column k WHERE k.column_id = s.column_id AND k.table_id = s.table_id
             AND k.column_type IN ('decimal(19,2)', 'decimal(38,4)')",
    )
    .unwrap();
    drop(db);
    let id = fdl(&root, &["commit"]).trim().to_owned();
    let found = |catalog: &str| -> [i64; 4] {
        let db = duckdb::Connection::open_in_memory().unwrap();
        db.execute_batch(&format!(
            "LOAD ducklake;
             ATTACH 'ducklake:{}' AS l (READ_ONLY, DATA_PATH '{}/', OVERRIDE_DATA_PATH true)",
            root.join(catalog).display(),
            root.join("tables").display()
        ))
        .unwrap();
        let count = |filter: &str| {
            let sql = format!("SELECT count(*) FROM l.main.a WHERE {filter}");
            db.query_row(&sql, [], |r| r.get(0)).unwrap()
        };
        let found = ["narrow = 9", "wide = 9", "nested.x = 9", "changed = 9"].map(count);
        std::mem::forget(db);
        found
    };
    // Readers skip the file that has the row.
    let [_, wide, _, changed] = found("metadata.db");
    assert_eq!([wide, changed], [0, 0]);
    let copy = format!(".fdl/commits/{id}.db");
    // Windows does not open a file for writing that is still attached.
    let attached = "attached.db";
    fs::copy(root.join(&copy), root.join(attached)).unwrap();
    assert_eq!(found(attached), [1, 1, 1, 1]);
    let manifest = local_data(&root, &id, "main.a");
    let file = manifest.entries()[0].data_file();
    for column in [1, 2] {
        assert_eq!(
            file.lower_bounds()[&column].literal(),
            &iceberg::spec::PrimitiveLiteral::Int128(0)
        );
        assert_eq!(
            file.upper_bounds()[&column].literal(),
            &iceberg::spec::PrimitiveLiteral::Int128(900)
        );
    }
    let db = duckdb::Connection::open(root.join(copy)).unwrap();
    let kept: String = db
        .query_row(
            "SELECT string_agg(column_type || ':' || max_value, ',')
             FROM ducklake_file_column_stats JOIN ducklake_column USING (table_id, column_id)",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(kept, "decimal(18,2):9.00");
}

#[test]
fn wide_decimals_have_the_bounds_of_their_own_column() {
    let tmp = tempfile::tempdir().unwrap();
    let sql = "CREATE TABLE l.main.a AS SELECT range::DECIMAL(38, 2) AS x,
                   (-range)::DECIMAL(38, 2) AS y FROM range(10);
               ALTER TABLE l.main.a RENAME x TO z;
               ALTER TABLE l.main.a RENAME y TO x;
               ALTER TABLE l.main.a RENAME z TO y";
    let root = ducklake(tmp.path(), 0, sql);
    let commit = || {
        let id = fdl(&root, &["commit"]).trim().to_owned();
        let manifest = read_json(&root.join(format!(".fdl/commits/{id}/datapackage.json")));
        (
            resource(&manifest, "main.a").clone(),
            local_data(&root, &id, "main.a"),
        )
    };
    let (table, data) = commit();
    let names = table["schema"]["fields"].as_array().unwrap();
    let names = names.iter().map(|f| f["name"].as_str().unwrap());
    assert_eq!(names.collect::<Vec<_>>(), ["y", "x"]);
    let file = data.entries()[0].data_file();
    use iceberg::spec::PrimitiveLiteral::Int128;
    assert_eq!(file.lower_bounds()[&1].literal(), &Int128(0));
    assert_eq!(file.lower_bounds()[&2].literal(), &Int128(-900));
    assert_eq!(file.upper_bounds()[&1].literal(), &Int128(900));
    assert_eq!(file.upper_bounds()[&2].literal(), &Int128(0));

    // Another file at the same path says nothing about the one of the catalog.
    let path = url::Url::parse(file.file_path())
        .unwrap()
        .to_file_path()
        .unwrap();
    fs::write(&path, [&fs::read(&path).unwrap()[..], b"\n"].concat()).unwrap();
    fs::remove_dir_all(root.join(".fdl")).unwrap();
    let (_, data) = commit();
    let file = data.entries()[0].data_file();
    assert!(file.lower_bounds().is_empty() && file.upper_bounds().is_empty());
}

#[test]
fn wide_decimals_keep_bounds_and_key_checks_without_the_file() {
    let tmp = tempfile::tempdir().unwrap();
    let sql = "CREATE TABLE l.main.a AS
                   SELECT range AS id, range::DECIMAL(38, 2) AS x FROM range(10)";
    let root = ducklake(tmp.path(), 0, sql);
    let commit = |title: &str| {
        let text = format!("table: main.a\ntitle: {title}\nprimary_key: [id]\n");
        fs::write(root.join("a.fdl.yml"), text).unwrap();
        let id = fdl(&root, &["commit"]).trim().to_owned();
        let path = root.join(format!(".fdl/commits/{id}/datapackage.json"));
        (
            resource(&read_json(&path), "main.a").clone(),
            local_data(&root, &id, "main.a"),
        )
    };
    let (first, data) = commit("One");
    let file = data.entries()[0].data_file();
    use iceberg::spec::PrimitiveLiteral::{Int128, Long};
    assert_eq!(file.lower_bounds()[&1].literal(), &Long(0));
    assert_eq!(file.upper_bounds()[&1].literal(), &Long(9));
    assert_eq!(file.lower_bounds()[&2].literal(), &Int128(0));
    assert_eq!(file.upper_bounds()[&2].literal(), &Int128(900));
    assert!(first.get("fdl:unchecked").is_none());

    fs::remove_file(
        url::Url::parse(file.file_path())
            .unwrap()
            .to_file_path()
            .unwrap(),
    )
    .unwrap();
    let (second, next) = commit("Two");
    assert_eq!(next.entries()[0].data_file(), file);
    assert!(second.get("fdl:unchecked").is_none());
}

#[test]
fn deleted_rows_are_restored_without_local_files() {
    let tmp = tempfile::tempdir().unwrap();
    let sql = "CREATE TABLE l.main.a AS SELECT unnest([1, 2, 3]) AS x;
               DELETE FROM l.main.a WHERE x = 2";
    let root = ducklake(tmp.path(), 0, sql);
    let site = tmp.path().join("site");
    let id = fdl(&root, &["commit"]).trim().to_owned();
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let doc = read_json(&site.join(format!("catalog/{id}/main.a/metadata/v1.metadata.json")));
    let key = first_key(&site, &id, "main.a");
    let property = format!(
        "fdl.delete-source.{}",
        hex::encode(sha2::Sha256::digest(key.as_bytes()))
    );
    let deletes: Value =
        serde_json::from_str(doc["properties"][property].as_str().unwrap()).unwrap();
    assert!(deletes["hash"].as_str().unwrap().starts_with("sha256:"));
    let path = site.join(deletes["path"].as_str().unwrap());
    fs::remove_file(&path).unwrap();
    assert!(!run(&root, &["publish", &id]).status.success());
    fdl(&root, &["push"]);
    assert!(path.exists());

    // Descriptions change, then the first version comes back in another directory.
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["title"] = json!("Other");
    fs::write(&source, doc.to_string()).unwrap();
    fdl(&root, &["commit"]);
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let clone = tmp.path().join("clone");
    fs::create_dir(&clone).unwrap();
    fs::write(clone.join("datapackage.json"), doc.to_string()).unwrap();
    let back = fdl(&clone, &["restore", "1.0.0", "-m", "Back"]);
    fdl(&clone, &["push"]);
    fdl(&clone, &["publish"]);
    let metadata = site.join(format!("catalog/{}/main.a", back.trim()));
    let puffin = fs::read(metadata.join("data/deletes.puffin")).unwrap();
    assert!(String::from_utf8_lossy(&puffin).contains(r#""created-by":"fdl""#));
}

#[test]
fn an_expired_version_loses_its_data_and_manifest() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let csv = tmp.path().join("daily.csv");
    let release = |value: &str| -> String {
        fs::write(&csv, format!("day\n{value}\n")).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
        let id = fdl(&root, &["commit", "-m", value]).trim().to_owned();
        fdl(&root, &["push"]);
        fdl(&root, &["publish"]);
        id
    };
    let ids = ["one", "two", "three"].map(release);
    let file = |id: &str, table: &str| site.join(first_key(&site, id, table));
    let daily0 = file(&ids[0], "main.daily");
    let daily1 = file(&ids[1], "main.daily");
    let daily2 = file(&ids[2], "main.daily");
    let shared_t = file(&ids[0], "main.t");
    let refused = |args: &[&str]| {
        let out = run(&root, args);
        assert!(!out.status.success(), "{args:?}");
        String::from_utf8_lossy(&out.stderr).into_owned()
    };
    // Pushed, and not published yet: it reads the file of 1.0.1 again.
    fdl(&root, &["restore", "1.0.1", "-m", "Back"]);
    fdl(&root, &["push"]);
    let list = || read_json(&site.join("datapackage.json"));

    assert!(refused(&["expire", "1.0.2", "--yes"]).contains("is the latest"));
    assert!(refused(&["expire", "9.0.0", "--yes"]).contains("no version"));
    let before = list();
    let shown = fdl(&root, &["expire", "1.0.0", "1.0.1"]);
    assert!(shown.contains("nothing is deleted yet"), "{shown}");
    assert_eq!(list(), before);
    // The files that the Python CLI may read are not known here.
    fs::create_dir(site.join("versions")).unwrap();
    fs::write(site.join("versions/x"), "").unwrap();
    assert!(refused(&["expire", "1.0.0"]).contains("Python CLI"));
    fs::remove_dir_all(site.join("versions")).unwrap();

    fdl(&root, &["expire", "1.0.0", "1.0.1", "--yes"]);
    assert!(!daily0.exists());
    assert!(!site.join(format!("datapackage-{}.json", ids[0])).exists());
    assert!(!site.join(format!("catalog/{}", ids[0])).exists());
    // Read by the waiting commit, and by the latest version.
    assert!(daily1.exists());
    assert!(shared_t.exists());
    let entry = &list()["resources"][0];
    assert!(entry["fdl:expired"].is_string());
    assert!(
        entry.get("fdl:expiring").is_none()
            && entry.get("fdl:catalog").is_none()
            && entry.get("hash").is_none()
    );
    assert!(fdl(&root, &["expire", "1.0.0", "--yes"]).contains("nothing left to delete"));

    // Neither the data nor the manifest remains; the version cannot be diffed, restored, or republished.
    assert!(refused(&["diff", "1.0.0", "1.0.2"]).contains("was expired"));
    assert!(refused(&["restore", "1.0.0", "-m", "x"]).contains("was expired"));
    assert!(refused(&["push", &ids[0]]).contains("was deleted"));
    assert!(refused(&["publish", &ids[0]]).contains("was deleted"));

    // An interrupted run keeps others from relying on files that go away.
    let mut stopped = list();
    stopped["resources"][0]["fdl:expiring"] = json!(true);
    fs::write(site.join("datapackage.json"), stopped.to_string()).unwrap();
    assert!(refused(&["push"]).contains("is being deleted"));
    assert!(refused(&["publish"]).contains("is being deleted"));
    assert!(refused(&["expire", "1.0.1", "--yes"]).contains("--resume"));
    fdl(&root, &["expire", "1.0.1", "--yes", "--resume"]);
    assert!(list()["resources"][0].get("fdl:expiring").is_none());
    assert!(fdl(&root, &["publish"]).contains("1.0.3"));
    assert!(daily2.exists());
}

#[test]
fn legacy_withdrawn_and_commits_dir_manifests_stay_readable() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let csv = tmp.path().join("people.csv");
    let release = |value: &str| -> String {
        fs::write(&csv, format!("name\n{value}\n")).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
        let id = fdl(&root, &["commit", "-m", value]).trim().to_owned();
        fdl(&root, &["push"]);
        fdl(&root, &["publish"]);
        id
    };
    let first = release("one");
    let second = release("two");

    // Simulate a legacy host with `commits/<id>.json` for 1.0.1 and a legacy `fdl:withdrawn` entry for 1.0.0.
    fs::create_dir_all(site.join("commits")).unwrap();
    fs::rename(
        site.join(format!("datapackage-{second}.json")),
        site.join(format!("commits/{second}.json")),
    )
    .unwrap();
    let list_path = site.join("datapackage.json");
    let mut list = read_json(&list_path);
    let entries = list["resources"].as_array_mut().unwrap();
    entries[0].as_object_mut().unwrap().remove("hash");
    entries[0].as_object_mut().unwrap().remove("created");
    entries[0].as_object_mut().unwrap().remove("fdl:published");
    entries[0].as_object_mut().unwrap().remove("fdl:catalog");
    entries[0]["fdl:withdrawn"] = json!("Personal data");
    entries[1]["path"] = json!(format!("commits/{second}.json"));
    fs::write(&list_path, serde_json::to_string_pretty(&list).unwrap()).unwrap();
    fs::write(
        site.join("releases/1.0.0.withdrawn.json"),
        json!({"reason": "Personal data"}).to_string(),
    )
    .unwrap();
    let mut rec = read_json(&site.join("releases/1.0.1.json"));
    rec["path"] = json!(format!("commits/{second}.json"));
    fs::write(
        site.join("releases/1.0.1.json"),
        serde_json::to_string_pretty(&rec).unwrap(),
    )
    .unwrap();

    // `fdl log` shows the withdrawn marker, `fdl url` refuses 1.0.0, and 1.0.1 via commits/ works.
    let log = fdl(&root, &["log"]);
    assert!(log.contains("(withdrawn: Personal data)"), "{log}");
    let out = run(&root, &["url", "1.0.0"]);
    assert!(!out.status.success());
    assert!(
        String::from_utf8_lossy(&out.stderr).contains("was withdrawn: Personal data"),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(fdl(&root, &["url", "1.0.1"]).contains(&second));
    let _ = first;

    // A downstream `fdl lock` skips withdrawn entries and follows legacy `commits/<id>.json`.
    let down = tmp.path().join("down");
    fdl(&down, &["init", "--name", "down"]);
    let from = file_url(&site);
    fdl(&down, &["dep", "add", "up", &from, "--version", "^1.0.0"]);
    fdl(&down, &["lock"]);
    let lock = read_json(&down.join("fdl-lock.json"));
    assert_eq!(lock["dependencies"]["up"]["version"], "1.0.1");
    assert_eq!(lock["dependencies"]["up"]["commit"], second);

    // Publishing a new version bumps past the existing numbers and never reuses them.
    let _third = release("three");
    let updated = read_json(&list_path);
    assert_eq!(updated["resources"][2]["fdl:version"], "1.0.2");
}

#[test]
fn documents_are_distributed_and_versioned() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"]["h"]["url"] = json!(file_url(&site));
    doc["image"] = json!("cover.png");
    fs::write(&source, doc.to_string()).unwrap();
    let write = |name: &str, text: &str| {
        let file = root.join(name);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, text).unwrap();
    };
    let table = doc["resources"][0]["name"].as_str().unwrap().to_owned();
    write("cover.png", "cover");
    write("README.md", "![plan](img/plan.svg)\n");
    write("img/plan.svg", "<svg/>");
    let guide =
        format!("---\ntable: {table}\ndocuments: [a.pdf, a/b.txt]\n---\n# How to read it\n");
    write("docs/t.fdl.md", &guide);
    write("a.pdf", "%PDF");
    write("a/b.txt", "b");
    let release = |args: &[&str]| {
        let id = fdl(&root, args).trim().to_owned();
        fdl(&root, &["push"]);
        let version = fdl(&root, &["publish"]);
        let version = version.trim().rsplit(' ').next().unwrap().to_owned();
        (
            version,
            read_json(&site.join(format!("datapackage-{id}.json"))),
        )
    };
    let text = |manifest: &Value, name: &str| {
        let path = resource(manifest, name)["path"].as_str().unwrap();
        fs::read_to_string(site.join(path)).unwrap()
    };

    let (_, first) = release(&["commit"]);
    let subject = json!([table]);
    for (name, about, role, mediatype) in [
        ("README.md", json!([""]), json!("guide"), "text/markdown"),
        ("cover.png", json!([""]), json!("image"), "image/png"),
        ("img/plan.svg", Value::Null, Value::Null, "image/svg+xml"),
        (
            "docs/t.fdl.md",
            subject.clone(),
            json!("guide"),
            "text/markdown",
        ),
        ("a.pdf", subject, Value::Null, "application/pdf"),
    ] {
        let document = resource(&first, name);
        assert_eq!(document["fdl:about"], about, "{name}");
        assert_eq!(document["fdl:role"], role, "{name}");
        assert_eq!(document["mediatype"], mediatype, "{name}");
    }
    // Without the front matter.
    assert_eq!(text(&first, "docs/t.fdl.md"), "# How to read it\n");
    assert!(first.get("image").is_none());

    // Nothing changed, then one document did.
    assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");
    write("README.md", "New\n");
    let (version, second) = release(&["commit", "--meta-only"]);
    assert_eq!(version, "1.1.0");
    assert_eq!(text(&second, "README.md"), "New\n");
    assert_eq!(
        resource(&first, "a.pdf")["path"],
        resource(&second, "a.pdf")["path"]
    );
    let changes = fdl(&root, &["diff", "1.0.0", "1.1.0"]);
    assert!(changes.contains("document README.md: changed"), "{changes}");
    assert!(
        changes.contains("document img/plan.svg: removed"),
        "{changes}"
    );
    assert!(!changes.contains("a.pdf"), "{changes}");

    // Neither part changed, whatever the order of the files.
    assert_eq!(
        fdl(&root, &["commit", "--data-only"]).trim(),
        "nothing to commit"
    );
    // A commit of the data keeps the published documents.
    write("README.md", "Draft\n");
    let csv = tmp.path().join("more.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let (_, third) = release(&["commit", "--data-only"]);
    assert_eq!(text(&third, "README.md"), "New\n");
    // The data of an earlier version keeps them too, and a full restore does not.
    let restore = |more: &[&str]| {
        let args = ["restore", "1.0.0", "-m", "back"];
        release(&[&args[..], more].concat()).1
    };
    assert_eq!(text(&restore(&["--data-only"]), "README.md"), "New\n");
    assert!(text(&restore(&[]), "README.md").contains("plan"));

    // The host has to hold them, and a push brings them back.
    let asset = site.join(resource(&first, "a.pdf")["path"].as_str().unwrap());
    fs::remove_file(&asset).unwrap();
    let head = fs::read_to_string(root.join(".fdl/HEAD"))
        .unwrap()
        .trim()
        .to_owned();
    assert!(!run(&root, &["publish", &head]).status.success());
    fdl(&root, &["push"]);
    assert!(asset.exists());

    // Those that only an expired version had go with it.
    let only = site.join(resource(&second, "README.md")["path"].as_str().unwrap());
    fdl(&root, &["expire", "1.1.0", "1.2.0", "2.0.0", "--yes"]);
    assert!(!only.exists());
    assert!(asset.exists());
}

#[test]
fn files_that_tables_name_are_distributed_with_the_data() {
    use sha2::{Digest, Sha256};
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:publish"]["h"]["url"] = json!(file_url(&site));
    fs::write(&source, doc.to_string()).unwrap();
    let dir = root.join("data/assets");
    fs::create_dir_all(&dir).unwrap();
    let photo = |text: &str| {
        let hash = hex::encode(Sha256::digest(text));
        fs::write(dir.join(format!("{hash}.png")), text).unwrap();
        hash
    };
    let csv = tmp.path().join("photos.csv");
    let table = |hashes: &[&str]| {
        let rows: Vec<_> = hashes.iter().map(|hash| format!("1,{hash}\n")).collect();
        fs::write(&csv, format!("id,sha256\n{}2,\n", rows.concat())).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    };
    let release = |args: &[&str]| {
        let id = fdl(&root, args).trim().to_owned();
        fdl(&root, &["push"]);
        fdl(&root, &["publish"]);
        read_json(&site.join(format!("datapackage-{id}.json")))
    };
    let listed = |manifest: &Value| -> Vec<String> {
        let resources = manifest["resources"].as_array().unwrap().iter();
        let assets = resources.filter(|r| r["fdl:role"] == "asset");
        let mut names: Vec<_> = assets
            .map(|r| r["path"].as_str().unwrap()["assets/".len()..].to_owned())
            .collect();
        names.sort();
        names
    };
    let sorted = |hashes: &[&str]| {
        let mut hashes: Vec<_> = hashes.iter().map(|h| h.to_string()).collect();
        hashes.sort();
        hashes
    };
    let refused = || {
        let out = run(&root, &["commit"]);
        assert!(!out.status.success());
        String::from_utf8(out.stderr).unwrap()
    };

    let (a, b) = (photo("a"), photo("b"));
    // The same file twice, and rows without one.
    table(&[&a, &b, &a]);
    let describe = "table: main.photos\ncolumns: [{name: sha256, asset: true}]";
    fs::write(root.join("photos.fdl.yml"), describe).unwrap();
    let first = release(&["commit"]);
    assert_eq!(listed(&first), sorted(&[&a, &b]));
    let asset = resource(&first, &format!("assets/{a}"));
    assert_eq!(asset["fdl:about"], json!(["main.photos"]));
    assert_eq!(asset["mediatype"], "image/png");
    assert_eq!(asset["bytes"], 1);
    assert_eq!(fs::read(site.join(format!("assets/{a}"))).unwrap(), b"a");
    assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");

    // An older FDL left the files out, and the data has not changed.
    let head = fs::read_to_string(root.join(".fdl/HEAD")).unwrap();
    let manifest = root.join(format!(".fdl/commits/{}/datapackage.json", head.trim()));
    let whole = fs::read(&manifest).unwrap();
    let mut old = read_json(&manifest);
    let resources = old["resources"].as_array_mut().unwrap();
    resources.retain(|r| r["fdl:role"] != "asset");
    fs::write(&manifest, old.to_string()).unwrap();
    let id = fdl(&root, &["commit"]).trim().to_owned();
    let found = read_json(&root.join(format!(".fdl/commits/{id}/datapackage.json")));
    assert_eq!(listed(&found), sorted(&[&a, &b]));
    fs::write(&manifest, whole).unwrap();
    fs::write(root.join(".fdl/HEAD"), head).unwrap();

    // The next build has only its new file. The one that no row names is left out.
    fs::remove_file(dir.join(format!("{a}.png"))).unwrap();
    let c = photo("c");
    photo("unused");
    table(&[&a, &c]);
    let second = release(&["commit", "--data-only"]);
    assert_eq!(listed(&second), sorted(&[&a, &c]));
    let changes = fdl(&root, &["diff", "1.0.0", "1.0.1"]);
    assert!(!changes.contains("assets/"), "{changes}");

    // They follow the data, not the descriptions.
    fs::write(root.join("README.md"), "Photos\n").unwrap();
    table(&[&b]);
    let third = release(&["commit", "--meta-only"]);
    assert_eq!(listed(&third), sorted(&[&a, &c]));
    let back = release(&["restore", "1.0.0", "--data-only", "-m", "back"]);
    assert_eq!(listed(&back), sorted(&[&a, &b]));
    assert!(
        back["resources"]
            .as_array()
            .unwrap()
            .iter()
            .any(|r| r["name"] == "README.md")
    );

    // The host has to hold them.
    let held = site.join(format!("assets/{b}"));
    fs::remove_file(&held).unwrap();
    let head = fs::read_to_string(root.join(".fdl/HEAD"))
        .unwrap()
        .trim()
        .to_owned();
    assert!(!run(&root, &["publish", &head]).status.success());
    fdl(&root, &["push"]);
    assert!(held.exists());

    // Those that only an expired version had go with it.
    fdl(&root, &["expire", "1.0.1", "1.1.0", "--yes"]);
    assert!(!site.join(format!("assets/{c}")).exists());
    assert!(site.join(format!("assets/{a}")).exists());

    let lost = hex::encode(Sha256::digest("lost"));
    table(&[&lost]);
    let error = refused();
    assert!(error.contains(&format!("such as {lost}")), "{error}");
    fs::write(dir.join(format!("{lost}.png")), "other").unwrap();
    assert!(refused().contains("the SHA-256 of"));
    table(&["photo.png"]);
    let error = refused();
    assert!(error.contains("not a SHA-256"), "{error}");
}

#[test]
fn a_catalog_reaches_no_files_but_its_data() {
    let tmp = tempfile::tempdir().unwrap();
    let secret = tmp.path().join("secret.txt");
    fs::write(&secret, "secret-value").unwrap();
    let sql = format!(
        "CREATE TABLE l.main.p AS SELECT 'a' AS x;
         CREATE VIEW l.main.v AS SELECT content AS x FROM read_text('{}')",
        secret.display()
    );
    let root = ducklake(tmp.path(), 0, &sql);
    let catalog = |sql: &str| {
        let db = duckdb::Connection::open(root.join("metadata.db")).unwrap();
        db.execute_batch(sql).unwrap();
    };
    // DuckDB would read this view in place of the table.
    catalog("UPDATE ducklake_view SET view_name = 'P'");
    let out = run(&root, &["commit"]);
    assert!(!out.status.success());
    let error = String::from_utf8(out.stderr).unwrap();
    assert!(error.contains("a table and a view"), "{error}");
    assert!(!error.contains("secret-value"), "{error}");

    // A data path that is not the one of the dataset.
    catalog("DELETE FROM ducklake_view");
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["resources"] = json!([]);
    fs::write(&source, doc.to_string()).unwrap();
    let other = tmp.path().join("other");
    fs::create_dir(&other).unwrap();
    fs::rename(root.join("tables/main"), other.join("main")).unwrap();
    catalog(&format!(
        "UPDATE ducklake_metadata SET value = '{}/' WHERE key = 'data_path'",
        other.display()
    ));
    let text = "table: main.p\ncolumns: [{name: x, asset: true}]";
    fs::write(root.join("p.fdl.yml"), text).unwrap();
    let out = run(&root, &["commit"]);
    assert!(!out.status.success());
    let error = String::from_utf8(out.stderr).unwrap();
    assert!(error.contains("cannot read which files"), "{error}");
}

#[test]
fn a_build_on_the_published_version_adds_files_to_its_rows() {
    use sha2::{Digest, Sha256};
    let tmp = tempfile::tempdir().unwrap();
    let hash = |text: &str| hex::encode(Sha256::digest(text));
    let (a, b, c, gone) = (hash("a"), hash("b"), hash("c"), hash("gone"));
    let sql = format!(
        "CREATE TABLE l.main.photos (id INTEGER, photo VARCHAR);
         INSERT INTO l.main.photos VALUES (1, '{a}'), (2, '{b}'), (3, '{gone}');
         DELETE FROM l.main.photos WHERE id = 3;
         CREATE TABLE l.main.unset (id INTEGER, photo VARCHAR);
         INSERT INTO l.main.unset VALUES (1, NULL);
         CREATE TABLE l.main.empty (photo VARCHAR)"
    );
    let root = ducklake(tmp.path(), 0, &sql);
    let site = tmp.path().join("site");
    let mut doc = read_json(&root.join("datapackage.json"));
    doc["resources"] = json!([]);
    let next = tmp.path().join("next");
    for dir in [&root, &next] {
        fs::create_dir_all(dir.join("data/assets")).unwrap();
        fs::write(dir.join("datapackage.json"), doc.to_string()).unwrap();
        for table in ["photos", "unset", "empty"] {
            let text = format!("table: main.{table}\ncolumns: [{{name: photo, asset: true}}]");
            fs::write(dir.join(format!("{table}.fdl.yml")), text).unwrap();
        }
    }
    for text in ["a", "b"] {
        fs::write(root.join("data/assets").join(hash(text)), text).unwrap();
    }
    let listed = |id: &str| -> Vec<String> {
        let manifest = read_json(&site.join(format!("datapackage-{id}.json")));
        let resources = manifest["resources"].as_array().unwrap().iter();
        let mut names: Vec<_> = resources
            .filter(|r| r["fdl:role"] == "asset")
            .map(|r| r["name"].as_str().unwrap()["assets/".len()..].to_owned())
            .collect();
        names.sort();
        names
    };
    let sorted = |hashes: &[&String]| {
        let mut hashes: Vec<_> = hashes.iter().map(|h| h.to_string()).collect();
        hashes.sort();
        hashes
    };
    let release = |dir: &Path, args: &[&str]| {
        let id = fdl(dir, args).trim().to_owned();
        fdl(dir, &["push"]);
        fdl(dir, &["publish"]);
        id
    };
    assert_eq!(listed(&release(&root, &["commit"])), sorted(&[&a, &b]));

    // Only the catalog and the new file are here.
    fdl(&next, &["ducklake", "fetch"]);
    let db = duckdb::Connection::open_in_memory().unwrap();
    db.execute_batch(&format!(
        "LOAD ducklake;
         ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
         INSERT INTO l.main.photos VALUES (3, '{c}');",
        next.join("metadata.db").display(),
        site.join("tables").display()
    ))
    .unwrap();
    db.execute_batch("DETACH l").unwrap();
    std::mem::forget(db);
    fs::write(next.join("data/assets").join(&c), "c").unwrap();
    let out = run(&next, &["commit"]);
    assert!(String::from_utf8(out.stderr).unwrap().contains("--to"));
    let second = release(&next, &["commit", "--to", "h"]);
    assert_eq!(listed(&second), sorted(&[&a, &b, &c]));

    // Which columns name files goes with the data.
    let text = "table: main.photos\ntitle: Photos";
    fs::write(next.join("photos.fdl.yml"), text).unwrap();
    let third = release(&next, &["commit", "--meta-only"]);
    assert_eq!(listed(&third), sorted(&[&a, &b, &c]));
    let asset = |id: &str| {
        let manifest = read_json(&site.join(format!("datapackage-{id}.json")));
        resource(&manifest, "main.photos")["schema"]["fields"][1]["fdl:asset"].clone()
    };
    assert_eq!(asset(&third), true);
    let fourth = release(&next, &["commit", "--to", "h"]);
    assert_eq!(listed(&fourth), Vec::<String>::new());
    assert_eq!(asset(&fourth), Value::Null);
    let back = release(&next, &["restore", "1.0.0", "--data-only", "-m", "Back"]);
    assert_eq!(listed(&back), sorted(&[&a, &b]));
    assert_eq!(asset(&back), true);
}

/// Serve the files under `root` to requests with the Bearer token `token`. For
/// others return 401.
fn private_store(root: std::path::PathBuf, token: &'static str) -> String {
    use std::io::{BufRead, BufReader, Write};
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let mut stream = stream.unwrap();
            let lines = BufReader::new(stream.try_clone().unwrap()).lines();
            let head: Vec<String> = lines
                .map_while(Result::ok)
                .take_while(|l| !l.is_empty())
                .collect();
            let Some(request) = head.first() else {
                continue;
            };
            let mut request = request.split(' ');
            let (method, path) = (request.next().unwrap(), request.next().unwrap());
            let expected = format!("authorization: bearer {token}");
            let authed = head.iter().any(|l| l.eq_ignore_ascii_case(&expected));
            let (status, body) = if !authed {
                ("401 Unauthorized", Vec::new())
            } else {
                match fs::read(root.join(path.trim_start_matches('/'))) {
                    Ok(body) => ("200 OK", body),
                    Err(_) => ("404 Not Found", Vec::new()),
                }
            };
            let length = body.len();
            let head = format!(
                "HTTP/1.1 {status}\r\nETag: \"1\"\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n"
            );
            stream.write_all(head.as_bytes()).unwrap();
            if method != "HEAD" {
                stream.write_all(&body).unwrap();
            }
        }
    });
    format!("http://{address}")
}

#[test]
fn private_definitions_are_read_with_http_credentials() {
    let tmp = tempfile::tempdir().unwrap();
    let edit = |root: &Path, key: &str, value: Value| {
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        doc[key] = value;
        fs::write(&source, doc.to_string()).unwrap();
    };
    let shop = tmp.path().join("shop");
    fdl(&shop, &["init"]);
    edit(&shop, "entities", json!([{"name": "acme.customer"}]));
    let host = json!({"url": "https://example.com/", "store": "../served/datasets/shop"});
    edit(&shop, "fdl:publish", json!({"h": host}));
    for command in ["commit", "push", "publish"] {
        fdl(&shop, &[command]);
    }

    let endpoint = private_store(tmp.path().join("served"), "ours");
    let down = project(tmp.path());
    let text = "table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n";
    fs::write(down.join("t.fdl.yml"), text).unwrap();
    let url = format!("{endpoint}/datasets/shop/");
    edit(
        &down,
        "fdl:definitions",
        json!({"shop": {"url": url, "version": "^1.0.0"}}),
    );
    let lock_with = |token: Option<&str>| {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_fdl"));
        cmd.env("FDL_CREDENTIALS_FILE", tmp.path().join("none.toml"))
            .env("NO_PROXY", "127.0.0.1")
            .arg("-C")
            .arg(&down)
            .arg("lock");
        if let Some(t) = token {
            cmd.env("FDL_DEP_SHOP_TOKEN", t);
        }
        cmd.output().unwrap()
    };
    assert!(!lock_with(None).status.success());
    assert!(!lock_with(Some("theirs")).status.success());
    let unknown = |dir: &Path| {
        let out = run(dir, &["check"]);
        String::from_utf8_lossy(&out.stderr).contains("unknown entity")
    };
    assert!(unknown(&down));
    let out = lock_with(Some("ours"));
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(!unknown(&down));
}

/// Serve files under `root` only to requests with the AWS session token `token`.
fn private_s3_store(root: std::path::PathBuf, token: &'static str) -> String {
    use std::io::{BufRead, BufReader, Write};
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let mut stream = stream.unwrap();
            let lines = BufReader::new(stream.try_clone().unwrap()).lines();
            let head: Vec<String> = lines
                .map_while(Result::ok)
                .take_while(|l| !l.is_empty())
                .collect();
            let Some(request) = head.first() else {
                continue;
            };
            let mut request = request.split(' ');
            let (method, path) = (request.next().unwrap(), request.next().unwrap());
            let named = format!("x-amz-security-token: {token}");
            let data = head.iter().any(|l| l.eq_ignore_ascii_case(&named));
            let data = data.then(|| fs::read(root.join(path.trim_start_matches('/'))));
            let (status, body) = match data {
                Some(Ok(body)) => ("200 OK", body),
                _ => ("404 Not Found", Vec::new()),
            };
            let length = body.len();
            let head = format!(
                "HTTP/1.1 {status}\r\nETag: \"1\"\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n"
            );
            stream.write_all(head.as_bytes()).unwrap();
            if method != "HEAD" {
                stream.write_all(&body).unwrap();
            }
        }
    });
    format!("http://{address}")
}

#[test]
fn private_definitions_are_read_with_the_credentials_of_the_store() {
    let tmp = tempfile::tempdir().unwrap();
    let edit = |root: &Path, key: &str, value: Value| {
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        doc[key] = value;
        fs::write(&source, doc.to_string()).unwrap();
    };
    let shop = tmp.path().join("shop");
    fdl(&shop, &["init"]);
    edit(&shop, "entities", json!([{"name": "acme.customer"}]));
    let host = json!({"url": "https://example.com/", "store": "../served/datasets/shop"});
    edit(&shop, "fdl:publish", json!({"h": host}));
    for command in ["commit", "push", "publish"] {
        fdl(&shop, &[command]);
    }

    let endpoint = private_s3_store(tmp.path().join("served"), "ours");
    let down = project(tmp.path());
    let text = "table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n";
    fs::write(down.join("t.fdl.yml"), text).unwrap();
    let url = format!("{endpoint}/datasets/shop/");
    edit(
        &down,
        "fdl:definitions",
        json!({"shop": {"url": url, "version": "^1.0.0"}}),
    );
    let lock_s3 = |endpoint: &str, token: &str| {
        Command::new(env!("CARGO_BIN_EXE_fdl"))
            .env("AWS_ENDPOINT_URL", endpoint)
            .env("AWS_REGION", "auto")
            .env("AWS_ACCESS_KEY_ID", "key")
            .env("AWS_SECRET_ACCESS_KEY", "secret")
            .env("AWS_SESSION_TOKEN", token)
            .env("FDL_CREDENTIALS_FILE", tmp.path().join("none.toml"))
            .env("NO_PROXY", "127.0.0.1")
            .arg("-C")
            .arg(&down)
            .arg("lock")
            .output()
            .unwrap()
    };
    let refused = |out: Output| {
        assert!(!out.status.success());
        let text = String::from_utf8(out.stderr).unwrap();
        assert!(text.contains("resolving shop"), "{text}");
    };
    refused(lock_s3(&endpoint, "theirs"));
    refused(lock_s3("https://example.com", "ours"));
    let unknown = |dir: &Path| {
        let out = run(dir, &["check"]);
        String::from_utf8_lossy(&out.stderr).contains("unknown entity")
    };
    assert!(unknown(&down));
    let out = lock_s3(&endpoint, "ours");
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(!unknown(&down));

    // Queries would read the data of a dependency without the S3 credentials.
    edit(
        &down,
        "fdl:dependencies",
        json!({"shop": {"url": url, "version": "^1.0.0"}}),
    );
    assert!(!lock_s3(&endpoint, "ours").status.success());
}

#[test]
fn definitions_of_other_datasets_are_recorded() {
    let tmp = tempfile::tempdir().unwrap();
    let set = |root: &Path, change: &dyn Fn(&mut Value)| {
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        change(&mut doc);
        fs::write(&source, doc.to_string()).unwrap();
    };
    let release = |root: &Path, args: &[&str]| {
        let id = fdl(root, args).trim().to_owned();
        assert_ne!(id, "nothing to commit");
        fdl(root, &["push"]);
        let version = fdl(root, &["publish"]);
        let version = version.trim().rsplit(' ').next().unwrap().to_owned();
        let site = root.parent().unwrap().join("site");
        (
            version,
            read_json(&site.join(format!("datapackage-{id}.json"))),
        )
    };
    // Datasets of definitions alone.
    let define = |name: &str, entities: Value| {
        let root = tmp.path().join(name).join("ds");
        fdl(&root, &["init"]);
        set(&root, &|doc| {
            doc["entities"] = entities.clone();
            doc["fdl:publish"] =
                json!({"h": {"url": "https://example.com/ds/", "store": "../site"}});
        });
        root
    };
    let shop = define(
        "shop",
        json!([{"name": "acme.customer", "title": "Client"}]),
    );
    let other = define("other", json!([{"name": "acme.customer"}]));
    let (version, first) = release(&shop, &["commit"]);
    assert_eq!(version, "1.0.0");
    let mut resources = first["resources"].as_array().unwrap().iter();
    assert!(resources.all(|r| r["name"] == "README.md"));
    assert_eq!(fdl(&shop, &["commit"]).trim(), "nothing to commit");
    release(&other, &["commit"]);

    // A manifest has at least one resource.
    fs::remove_file(other.join("README.md")).unwrap();
    let out = run(&other, &["check"]);
    assert!(String::from_utf8_lossy(&out.stderr).contains("add README.md"));
    fs::write(other.join("README.md"), "# Other").unwrap();
    // An empty catalog is a failed build.
    set(&other, &|doc| {
        doc["fdl:ducklake"] = json!({"catalog": "none.ducklake"});
    });
    assert!(!run(&other, &["check"]).status.success());

    fs::create_dir(tmp.path().join("down")).unwrap();
    let down = project(&tmp.path().join("down"));
    let url = |name: &str| file_url(&tmp.path().join(name).join("site"));
    let column = |entity: &str| {
        let text = format!("table: main.t\ncolumns:\n  - {{name: a, entity: {entity}}}\n");
        fs::write(down.join("t.fdl.yml"), text).unwrap();
    };
    column("acme.customer");
    set(&down, &|doc| {
        doc["fdl:definitions"] = json!({
            "shop": {"url": url("shop"), "version": "^1.0.0"},
            "other": {"url": url("other"), "version": "^1.0.0"}
        });
    });
    let said = |args: &[&str]| String::from_utf8(run(&down, args).stderr).unwrap();
    assert!(said(&["check"]).contains("info: unknown entity acme.customer (1 column)"));
    assert!(said(&["commit"]).contains("run `fdl lock`"));
    fdl(&down, &["lock"]);
    assert!(said(&["commit"]).contains("other and shop define the entity acme.customer"));
    set(&down, &|doc| {
        doc["fdl:definitions"] = json!({"shop": {"url": url("shop"), "version": "^1.0.0"}});
    });
    fdl(&down, &["lock"]);
    assert!(!said(&["check"]).contains("unknown entity"));
    let (_, one) = release(&down, &["commit"]);
    assert!(one.get("fdl:dependencies").is_none());
    let entry = &one["fdl:definitions"][0];
    assert_eq!(entry["entities"], json!(["acme.customer"]));
    assert_eq!(entry["commit"], first["fdl:commit"]);
    assert_eq!(one["fdl:definitions"].as_array().unwrap().len(), 1);

    // A new version goes out with the next change of the metadata, not of the data.
    set(&shop, &|doc| {
        doc["entities"] = json!([{"name": "acme.client", "former_names": ["acme.customer"]}]);
    });
    let (version, second) = release(&shop, &["commit"]);
    assert_eq!(version, "1.1.0");
    fdl(&down, &["update"]);
    assert_eq!(fdl(&down, &["commit"]).trim(), "nothing to commit");
    let csv = tmp.path().join("down/t.csv");
    fs::write(&csv, "a\n1\n2\n").unwrap();
    fdl(&down, &["table", "add", csv.to_str().unwrap()]);
    let saved_lock = fs::read(down.join("fdl-lock.json")).unwrap();
    fs::remove_file(down.join("fdl-lock.json")).unwrap();
    let (version, data) = release(&down, &["commit", "--data-only"]);
    fs::write(down.join("fdl-lock.json"), &saved_lock).unwrap();
    assert_eq!(version, "1.0.1");
    assert_eq!(data["fdl:definitions"], one["fdl:definitions"]);
    set(&down, &|doc| doc["title"] = json!("Down"));
    let (_, meta) = release(&down, &["commit", "--meta-only"]);
    let commit = |m: &Value| m["fdl:definitions"][0]["commit"].clone();
    assert_eq!(commit(&meta), second["fdl:commit"]);
    let diff = fdl(&down, &["diff", "1.0.1", "1.1.0"]);
    assert!(
        diff.contains("patch  definitions of shop: version 1.0.0 to 1.1.0"),
        "{diff}"
    );

    // Whoever edits descriptions elsewhere need not re-lock.
    fs::remove_file(down.join("fdl-lock.json")).unwrap();
    set(&down, &|doc| doc["title"] = json!("Elsewhere"));
    let (_, kept) = release(&down, &["commit", "--meta-only"]);
    assert_eq!(kept["fdl:definitions"], meta["fdl:definitions"]);

    // A register alone leaves the description to the other dataset.
    set(
        &down,
        &|doc| {
            doc["entities"] =
                json!([{"name": "acme.customer", "register": {"table": "main.t", "column": "a"}}])
        },
    );
    let (_, listed) = release(&down, &["commit", "--meta-only"]);
    assert_eq!(listed["fdl:definitions"], meta["fdl:definitions"]);

    // Nor does it define the identifier for others.
    fs::create_dir(tmp.path().join("last")).unwrap();
    let last = project(&tmp.path().join("last"));
    let text = "table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n";
    fs::write(last.join("t.fdl.yml"), text).unwrap();
    set(&last, &|doc| {
        doc["fdl:definitions"] = json!({
            "shop": {"url": url("shop"), "version": "^1.0.0"},
            "down": {"url": url("down"), "version": "^1.0.0"}
        });
    });
    fdl(&last, &["lock"]);
    let (_, from) = release(&last, &["commit"]);
    let from = from["fdl:definitions"].as_array().unwrap();
    assert_eq!(from.len(), 1);
    assert_eq!(from[0]["name"], "shop");

    // It goes with the column that it names.
    fs::write(&csv, "a,b\n1,1\n").unwrap();
    fdl(&down, &["table", "add", csv.to_str().unwrap()]);
    let text = "table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n  - {name: b, entity: acme.customer}\n";
    fs::write(down.join("t.fdl.yml"), text).unwrap();
    set(
        &down,
        &|doc| {
            doc["entities"] =
                json!([{"name": "acme.customer", "register": {"table": "main.t", "column": "b"}}])
        },
    );
    fs::write(down.join("fdl-lock.json"), &saved_lock).unwrap();
    release(&down, &["commit"]);
    let back = ["restore", "1.0.1", "--data-only", "-m", "Wrong column"];
    let (_, back) = release(&down, &back);
    assert!(back.get("fdl:entities").is_none());
    assert_eq!(
        back["fdl:definitions"][0]["entities"],
        json!(["acme.customer"])
    );
    fs::write(&csv, "a\n1\n2\n").unwrap();
    fdl(&down, &["table", "add", csv.to_str().unwrap()]);
    column("acme.customer");

    // An own definition comes first, and unused ones are not recorded.
    set(&down, &|doc| {
        doc["entities"] = json!([{"name": "acme.customer"}])
    });
    let (_, own) = release(&down, &["commit", "--meta-only"]);
    assert!(own.get("fdl:definitions").is_none());
    let back = ["restore", "1.0.1", "--data-only", "-m", "Wrong rows"];
    let (_, back) = release(&down, &back);
    assert!(back.get("fdl:definitions").is_none());
}

#[test]
fn versions_of_dependencies_are_recorded() {
    let tmp = tempfile::tempdir().unwrap();
    let release = |root: &Path, args: &[&str]| {
        let id = fdl(root, args).trim().to_owned();
        fdl(root, &["push"]);
        let version = fdl(root, &["publish"]);
        let version = version.trim().rsplit(' ').next().unwrap().to_owned();
        let site = root.parent().unwrap().join("site");
        (
            version,
            read_json(&site.join(format!("datapackage-{id}.json"))),
        )
    };
    let set = |root: &Path, change: &dyn Fn(&mut Value)| {
        let source = root.join("datapackage.json");
        let mut doc = read_json(&source);
        change(&mut doc);
        fs::write(&source, doc.to_string()).unwrap();
    };
    let add = |root: &Path, name: &str, content: &str| {
        let csv = tmp.path().join(name);
        fs::write(&csv, content).unwrap();
        fdl(root, &["table", "add", csv.to_str().unwrap()]);
    };
    let [up, down] = ["up", "down"].map(|name| {
        fs::create_dir(tmp.path().join(name)).unwrap();
        project(&tmp.path().join(name))
    });
    let (_, first) = release(&up, &["commit"]);
    let (version, before) = release(&down, &["commit"]);
    assert_eq!(version, "1.0.0");
    assert!(before.get("fdl:dependencies").is_none());

    let url = file_url(&tmp.path().join("up").join("site"));
    let source = json!({"database": "shop", "schema": "main", "identifier": "t"});
    let mut model = json!({"resource_type": "model", "name": "t", "schema": "main",
        "config": {"materialized": "table"}, "depends_on": {"nodes": ["source.up.t"]}});
    let mut reader = model.clone();
    model["compiled_code"] = json!("def model(dbt, session): pass");
    model["language"] = json!("python");
    reader["compiled_code"] = json!("\nSELECT * FROM t\n");
    reader["name"] = json!("u");
    reader["depends_on"]["nodes"] = json!(["model.t"]);
    let nodes = json!({"model.t": model, "model.u": reader});
    let dbt = json!({"nodes": nodes, "sources": {"source.up.t": source}});
    add(&down, "u.csv", "a\n1\n");
    fs::write(down.join("dbt.json"), dbt.to_string()).unwrap();
    set(&down, &|doc| {
        doc["fdl:dependencies"] = json!({ "shop": { "url": url, "version": "^1.0.0" } });
        doc["fdl:dbt"] = json!({"manifest": "dbt.json", "sql": true});
    });
    let out = run(&down, &["commit"]);
    assert!(!out.status.success());
    assert!(String::from_utf8_lossy(&out.stderr).contains("run `fdl lock`"));

    fdl(&down, &["lock"]);
    let env_out = fdl(&down, &["env"]);
    let first_commit = first["fdl:commit"].as_str().unwrap();
    assert!(
        env_out.contains(&format!("FDL_DEP_SHOP={url}rest/{first_commit}\n")),
        "{env_out}"
    );
    assert!(
        env_out.contains("FDL_DEP_SHOP_VERSION=1.0.0\n"),
        "{env_out}"
    );
    let (version, one) = release(&down, &["commit"]);
    assert_eq!(version, "1.1.0");
    let entry = &one["fdl:dependencies"][0];
    assert_eq!(entry["name"], "shop");
    assert_eq!(entry["url"], json!(url));
    assert_eq!(entry["id"], first["id"]);
    assert_eq!(entry["version"], "1.0.0");
    assert_eq!(entry["commit"], first["fdl:commit"]);
    assert_eq!(
        resource(&one, "main.t")["fdl:dependencies"],
        json!(["shop.main.t"])
    );
    assert!(resource(&one, "main.t").get("fdl:dependsOn").is_none());
    assert_eq!(resource(&one, "main.u")["fdl:dependsOn"], json!(["main.t"]));
    assert!(resource(&one, "main.t").get("fdl:sql").is_none());
    assert_eq!(resource(&one, "main.u")["fdl:sql"], "SELECT * FROM t");
    let other = dbt.to_string().replace("SELECT *", "SELECT a");
    fs::write(down.join("dbt.json"), other).unwrap();
    assert_eq!(fdl(&down, &["commit"]).trim(), "nothing to commit");

    // The SQL is not published unless the source asks for it.
    let source = fs::read(down.join("datapackage.json")).unwrap();
    set(&down, &|doc| {
        doc["title"] = json!("Without SQL");
        doc["fdl:dbt"] = json!({"manifest": "dbt.json"});
    });
    let id = fdl(&down, &["commit"]);
    let path = format!(".fdl/commits/{}/datapackage.json", id.trim());
    let silent = read_json(&down.join(path));
    assert!(resource(&silent, "main.u").get("fdl:sql").is_none());
    fs::write(down.join("datapackage.json"), source).unwrap();
    fs::write(down.join(".fdl/HEAD"), one["fdl:commit"].as_str().unwrap()).unwrap();

    // A new version of the dependency alone is nothing to commit.
    add(&up, "t.csv", "a\n1\n2\n");
    let (_, second) = release(&up, &["commit"]);
    fdl(&down, &["update"]);
    let second_commit = second["fdl:commit"].as_str().unwrap();
    assert!(fdl(&down, &["env"]).contains(&format!("FDL_DEP_SHOP={url}rest/{second_commit}\n")));
    assert_eq!(fdl(&down, &["commit"]).trim(), "nothing to commit");

    // The dependencies belong to the data.
    set(&down, &|doc| doc["title"] = json!("Down"));
    let (version, meta) = release(&down, &["commit", "--meta-only"]);
    assert_eq!(version, "1.2.0");
    assert_eq!(meta["fdl:dependencies"], one["fdl:dependencies"]);
    assert_eq!(
        resource(&meta, "main.u")["fdl:dependsOn"],
        json!(["main.t"])
    );
    assert_eq!(resource(&meta, "main.u")["fdl:sql"], "SELECT * FROM t");
    assert_eq!(
        resource(&meta, "main.t")["fdl:dependencies"],
        json!(["shop.main.t"])
    );
    add(&down, "t.csv", "a\n1\n2\n3\n");
    let (version, data) = release(&down, &["commit", "--data-only"]);
    assert_eq!(version, "1.2.1");
    assert_eq!(data["fdl:dependencies"][0]["version"], "1.0.1");
    assert_eq!(
        resource(&data, "main.t")["fdl:dependencies"],
        json!(["shop.main.t"])
    );
    let diff = fdl(&down, &["diff", "1.2.0", "1.2.1"]);
    assert!(
        diff.contains("patch  dependency shop: version 1.0.0 to 1.0.1"),
        "{diff}"
    );
    let restored = ["restore", "1.1.0", "--data-only", "-m", "Wrong rows"];
    let (_, restored) = release(&down, &restored);
    assert_eq!(restored["title"], "Down");
    assert_eq!(restored["fdl:dependencies"], one["fdl:dependencies"]);
    assert_eq!(
        resource(&restored, "main.u")["fdl:dependsOn"],
        json!(["main.t"])
    );
    assert_eq!(resource(&restored, "main.u")["fdl:sql"], "SELECT * FROM t");

    // A list must not add lines to the environment of the build.
    let list = tmp.path().join("up/site/datapackage.json");
    let published = fs::read_to_string(&list).unwrap();
    let mut forged: Value = serde_json::from_str(&published).unwrap();
    forged["resources"][1]["fdl:commit"] = json!("x\nPATH=/tmp");
    fs::write(&list, forged.to_string()).unwrap();
    let out = run(&down, &["update"]);
    assert!(!out.status.success());
    assert!(String::from_utf8_lossy(&out.stderr).contains("invalid commit ID"));
    fs::write(&list, published).unwrap();

    // Whoever changes what was published is found out.
    let commit = second["fdl:commit"].as_str().unwrap();
    let manifest = tmp
        .path()
        .join(format!("up/site/datapackage-{commit}.json"));
    fs::write(&manifest, "{}").unwrap();
    let out = run(&down, &["update"]);
    assert!(String::from_utf8_lossy(&out.stderr).contains("SHA-256 mismatch"));
}

#[test]
#[cfg(unix)]
fn credentials_come_from_the_aws_configuration() {
    use std::io::{BufRead, BufReader, Read, Write};
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    fdl(&root, &["init"]);
    let store = ["host", "add", "s3://b/x/", "--url", "https://example.com/"];
    fdl(&root, &store);
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    fdl(&root, &["commit"]);
    let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let endpoint = format!("http://{}", server.local_addr().unwrap());
    let (keys, seen) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut lock = Vec::new();
        for (i, stream) in server.incoming().enumerate() {
            let mut stream = stream.unwrap();
            let mut input = BufReader::new(stream.try_clone().unwrap());
            let mut lines = input.by_ref().lines();
            let request = lines.next().unwrap().unwrap();
            let mut length = 0;
            for line in lines.map(|l| l.unwrap()).take_while(|l| !l.is_empty()) {
                if let Some((_, rest)) = line.split_once("Credential=") {
                    keys.send(rest.split('/').next().unwrap().to_owned())
                        .unwrap();
                }
                if let Some((key, value)) = line.split_once(':')
                    && key.eq_ignore_ascii_case("content-length")
                {
                    length = value.trim().parse().unwrap();
                }
            }
            // Allow the writer to take and release its lock. All other objects are absent.
            let mut body = Vec::new();
            input.take(length).read_to_end(&mut body).unwrap();
            // The first answer comes after the key is due.
            if i == 0 {
                std::thread::sleep(std::time::Duration::from_secs(4));
            }
            if request.contains("/.fdl-publish.lock") {
                if request.starts_with("PUT ") {
                    lock = body;
                }
                let reply = if request.starts_with("GET ") {
                    lock.as_slice()
                } else {
                    &[]
                };
                write!(stream,"HTTP/1.1 200 OK\r\nETag: \"writer\"\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",reply.len()).unwrap();
                stream.write_all(reply).unwrap();
            } else {
                stream
                    .write_all(
                        b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                    )
                    .unwrap();
            }
        }
    });
    let config = tmp.path().join("config");
    let ran = tmp.path().join("ran");
    let script = tmp.path().join("print keys.sh");
    // Each run gives another key, which is renewed two minutes before it expires.
    fs::write(
        &script,
        format!(
            "echo x >> {0}\nn=$(grep -c x {0})\nt=$(python3 -c 'import datetime as d; print((d.datetime.now(d.timezone.utc)+d.timedelta(seconds=123)).strftime(\"%Y-%m-%dT%H:%M:%SZ\"))')\necho '{{\"Version\":1,\"AccessKeyId\":\"KEY'$n'\",\"SecretAccessKey\":\"s\",\"SessionToken\":\"t\",\"Expiration\":\"'$t'\"}}'\n",
            ran.display()
        ),
    )
    .unwrap();
    let process = format!(
        "[default]\ncredential_process = \"/bin/sh\" \"{}\"\n",
        script.display()
    );
    fs::write(&config, process).unwrap();
    let run = |config: &Path| {
        Command::new(env!("CARGO_BIN_EXE_fdl"))
            .args(["-C", root.to_str().unwrap(), "push"])
            .env_remove("AWS_ACCESS_KEY_ID")
            .env("AWS_SHARED_CREDENTIALS_FILE", "/nonexistent")
            .env("AWS_CONFIG_FILE", config)
            .env("AWS_REGION", "auto")
            .env("AWS_ENDPOINT_URL", &endpoint)
            .output()
            .unwrap()
    };
    let out = run(&config);
    let used: Vec<_> = seen.try_iter().collect();
    assert_eq!(used.first().map(String::as_str), Some("KEY1"), "{out:?}");
    assert!(used.contains(&"KEY2".to_owned()), "{used:?} {out:?}");
    fs::write(&script, "echo expired login >&2; exit 1").unwrap();
    let out = run(&config);
    let said = String::from_utf8(out.stderr).unwrap();
    assert!(said.contains("expired login"), "{said}");
    let out = run(Path::new("/nonexistent"));
    let said = String::from_utf8(out.stderr).unwrap();
    assert!(said.contains("set AWS_ACCESS_KEY_ID"), "{said}");
}

#[test]
fn status_shows_what_is_left_to_do() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    let status = || fdl(&root, &["status"]);
    fdl(&root, &["init"]);
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    let add = ["table", "add", csv.to_str().unwrap()];
    fdl(&root, &add);
    let said = status();
    assert!(said.starts_with("no commit here yet\nno host"), "{said}");
    assert!(said.contains("  first commit: 1 table"), "{said}");

    fdl(&root, &["host", "add", "../site"]);
    let id = fdl(&root, &["commit", "-m", "First\n\nMore"]);
    let id = id.trim();
    let first = format!("commit {id}  First\n");
    assert_eq!(
        status(),
        format!("{first}host default: not published, no version yet\nnothing to commit\n")
    );
    fdl(&root, &["push"]);
    assert!(status().contains("default: pushed, not published, no version yet\n"));
    fdl(&root, &["publish"]);
    let said = status();
    assert!(said.contains("published as 1.0.0, the latest\nnothing"));

    fs::write(&csv, "a,b\n1,2\n").unwrap();
    fdl(&root, &add);
    let before = fs::read(root.join(".fdl/HEAD")).unwrap();
    let said = status();
    assert!(said.contains("changes not committed:\n  "), "{said}");
    // It prints what the commit prints, and commits nothing.
    assert_eq!(fs::read(root.join(".fdl/HEAD")).unwrap(), before);
    let out = run(&root, &["commit"]);
    let printed = String::from_utf8(out.stderr).unwrap();
    for line in printed.lines().filter(|line| !line.starts_with("warning")) {
        assert!(said.contains(&format!("  {line}\n")), "{line} {said}");
    }

    // A checkout without the data still shows the host.
    let other = tmp.path().join("other");
    fs::create_dir(&other).unwrap();
    for file in ["datapackage.json", "README.md"] {
        fs::copy(root.join(file), other.join(file)).unwrap();
    }
    let said = fdl(&other, &["status"]);
    assert!(said.contains("host default: the latest version is 1.0.0\ncannot commit yet"));
}

#[test]
fn add_takes_or_finds_the_name_and_the_types() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    fdl(&root, &["init"]);
    let csv = tmp.path().join("my-sales.csv");
    let file = csv.to_str().unwrap();
    let write = |rows: &str| fs::write(&csv, format!("code,amount\n{rows}")).unwrap();
    write("01100,1\n13101,2\n");
    let found = "table main.my_sales\n  code    string\n  amount  integer\n";
    assert_eq!(
        fdl(&root, &["table", "add", file]),
        format!("added {found}")
    );
    // No code starts with 0 here, and the column is still text.
    write("13101,2\n");
    assert_eq!(
        fdl(&root, &["table", "add", file]),
        format!("replaced {found}")
    );

    write("01100,1\n");
    let types = ["--type", "amount=decimal(10,2)", "--type", "code=integer"];
    let args = [&["table", "add", file, "--name", "shop.sales"][..], &types].concat();
    let said = fdl(&root, &args);
    assert_eq!(
        said,
        "added table shop.sales\n  code    integer\n  amount  number\n"
    );
    let json = tmp.path().join("j.json");
    fs::write(&json, r#"[{"code": 1}]"#).unwrap();
    let said = fdl(
        &root,
        &[
            "table",
            "add",
            json.to_str().unwrap(),
            "--type",
            "code=string",
        ],
    );
    assert!(said.ends_with("  code  string\n"), "{said}");
    let refused = |args: &[&str], why: &str| {
        let out = run(&root, &[&["table", "add", file], args].concat());
        let said = String::from_utf8(out.stderr).unwrap();
        assert!(!out.status.success() && said.contains(why), "{said}");
    };
    refused(&["--name", "a.b.c"], "--name");
    refused(&["--name", "2026"], "--name");
    refused(&["--type", "nope=string"], "no column");
    refused(&["--type", "code"], "COLUMN=TYPE");

    // The folder of the host is made again from the source.
    fdl(&root, &["host", "add"]);
    let ignored = fs::read_to_string(root.join(".gitignore")).unwrap();
    assert_eq!(ignored, ".fdl/\ntables/\nsite/\n");
    fdl(&root, &["commit"]);
    fdl(&root, &["publish"]);
    let list = read_json(&root.join("site/datapackage.json"));
    let id = list["resources"][0]["fdl:commit"].as_str().unwrap();
    let manifest = read_json(&root.join(format!("site/datapackage-{id}.json")));
    let sales = resource(&manifest, "shop.sales");
    let path = first_key(&root.join("site"), id, "shop.sales");
    assert!(path.starts_with("tables/shop/sales/"));
    assert!(root.join("site").join(path).is_file());
    assert_eq!(sales["schema"]["fields"][1]["fdl:type"], "decimal(10,2)");
    // Publishing changes nothing in the source.
    assert!(fdl(&root, &["commit"]).contains("nothing to commit"));
}

#[test]
fn imported_tables_with_a_schema_stand_beside_a_ducklake_catalog() {
    let tmp = tempfile::tempdir().unwrap();
    let sql = "CREATE SCHEMA l.shop; CREATE TABLE l.shop.made AS SELECT 1 AS x";
    let root = ducklake(tmp.path(), 0, sql);
    let csv = tmp.path().join("added.csv");
    fs::write(&csv, "a\n1\n2\n").unwrap();
    let name = ["--name", "shop.added"];
    fdl(
        &root,
        &[&["table", "add", csv.to_str().unwrap()][..], &name].concat(),
    );
    let id = fdl(&root, &["commit"]);
    let commit = root.join(".fdl/commits").join(id.trim());
    let manifest = read_json(&commit.join("datapackage.json"));
    for table in ["shop.made", "shop.added"] {
        assert!(resource(&manifest, table)["fdl:profile"].is_object());
    }
}

#[test]
fn serve_answers_at_the_url_of_the_host() {
    use std::io::{BufRead, BufReader, Read, Write};
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("ds");
    let free = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let address = free.local_addr().unwrap().to_string();
    drop(free);
    fs::write(tmp.path().join("t.csv"), "a\n1\n").unwrap();
    fs::write(tmp.path().join("secret"), "x").unwrap();
    fdl(&root, &["init"]);
    fdl(
        &root,
        &["table", "add", tmp.path().join("t.csv").to_str().unwrap()],
    );
    let url = format!("http://{address}/shop/");
    fdl(&root, &["host", "add", "../site", "--url", &url]);
    fdl(
        &root,
        &[
            "host",
            "add",
            "../far",
            "--url",
            "https://example.com/",
            "--name",
            "far",
        ],
    );
    fdl(
        &root,
        &[
            "host",
            "add",
            "s3://b/x/",
            "--url",
            "http://localhost/",
            "--name",
            "bucket",
        ],
    );
    fdl(&root, &["commit"]);
    fdl(&root, &["publish"]);
    for (host, reason) in [
        ("far", "not on this computer"),
        ("bucket", "not a local folder"),
    ] {
        let mut serve = Command::new(env!("CARGO_BIN_EXE_fdl"));
        serve.args(["-C", root.to_str().unwrap(), "serve", "--to", host]);
        let keys = ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION"];
        let out = serve.envs(keys.map(|key| (key, "x"))).output().unwrap();
        assert!(String::from_utf8_lossy(&out.stderr).contains(reason));
    }

    let mut server = Command::new(env!("CARGO_BIN_EXE_fdl"))
        .args(["-C", root.to_str().unwrap(), "serve"])
        .stdout(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    let mut said = String::new();
    BufReader::new(server.stdout.take().unwrap())
        .read_line(&mut said)
        .unwrap();
    let get = |path: &str, range: &str| {
        let mut stream = std::net::TcpStream::connect(&address).unwrap();
        write!(
            stream,
            "GET {path} HTTP/1.1\r\nHost: x\r\nOrigin: https://a.example\r\n{range}Connection: close\r\n\r\n"
        )
        .unwrap();
        let mut answer = Vec::new();
        stream.read_to_end(&mut answer).unwrap();
        String::from_utf8_lossy(&answer).into_owned()
    };
    let list = get("/shop/datapackage.json", "");
    let part = get("/shop/datapackage.json", "Range: bytes=0-0\r\n");
    let commit = read_json(&tmp.path().join("site/datapackage.json"))["resources"][0]["fdl:commit"]
        .as_str()
        .unwrap()
        .to_owned();
    let tables = get(
        &format!("/shop/rest/{commit}/v1/namespaces/main/tables"),
        "",
    );
    let root_only = get("/shop", "");
    let outside = [
        "/",
        "/shop/../secret",
        "/shop/%2e%2e/secret",
        "/shop//etc/passwd",
    ]
    .map(|path| get(path, ""));
    server.kill().unwrap();
    server.wait().unwrap();

    assert!(said.contains(&url), "{said}");
    assert!(list.starts_with("HTTP/1.1 200") && list.contains("1.0.0"));
    assert!(list.contains("access-control-allow-origin: *"), "{list}");
    assert!(list.contains("cache-control: no-cache"));
    assert!(
        part.starts_with("HTTP/1.1 206") && part.ends_with("\r\n\r\n{"),
        "{part}"
    );
    assert!(
        tables.starts_with("HTTP/1.1 200") && tables.contains("identifiers"),
        "{tables}"
    );
    assert!(root_only.contains("location: /shop/"), "{root_only}");
    for answer in outside {
        assert!(answer.starts_with("HTTP/1.1 404"), "{answer}");
    }
}

#[test]
fn upstreams_are_read_over_http() {
    use std::io::{BufRead, BufReader, Write};
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let id = fdl(&root, &["commit"]);
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let url = format!("http://{}", server.local_addr().unwrap());
    let site = tmp.path().to_owned();
    std::thread::spawn(move || {
        for stream in server.incoming() {
            let mut stream = stream.unwrap();
            let mut lines = BufReader::new(stream.try_clone().unwrap()).lines();
            let request = lines.next().unwrap().unwrap();
            while !lines.next().unwrap().unwrap().is_empty() {}
            let path = request.split(' ').nth(1).unwrap().trim_start_matches('/');
            let (status, body) = match fs::read(site.join(path)) {
                Ok(body) => ("200 OK", body),
                Err(_) => ("404 Not Found", Vec::new()),
            };
            let length = body.len();
            let head = format!(
                "HTTP/1.1 {status}\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n"
            );
            stream.write_all(head.as_bytes()).unwrap();
            stream.write_all(&body).unwrap();
        }
    });
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["fdl:dependencies"] = json!({"shop": {"url": format!("{url}/site/"), "version": "^1.0.0"}});
    fs::write(&source, doc.to_string()).unwrap();
    fdl(&root, &["lock"]);
    let env_out = fdl(&root, &["env"]);
    assert!(
        env_out.contains(&format!("FDL_DEP_SHOP={url}/site/rest/{}\n", id.trim())),
        "{env_out}"
    );
    doc["fdl:dependencies"] = json!({"shop": {"url": format!("{url}/gone/"), "version": "^1.0.0"}});
    fs::write(&source, doc.to_string()).unwrap();
    let out = run(&root, &["lock"]);
    let error = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        error.contains("/gone/datapackage.json not found"),
        "{error}"
    );
}

#[test]
fn primary_keys_have_to_identify_rows() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let csv = tmp.path().join("p.csv");
    let add = |rows: &str| {
        fs::write(&csv, format!("City,year,n\n{rows}")).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    };
    let refused = || {
        let out = run(&root, &["commit"]);
        assert!(!out.status.success(), "{out:?}");
        String::from_utf8(out.stderr).unwrap()
    };
    fs::create_dir(root.join("docs")).unwrap();
    let describe = |key: &str| {
        let text = format!(
            "$schema: https://fdl.queria.io/schemas/v2/table.json\ntable: main.p\nprimary_key: [{key}]\n"
        );
        fs::write(root.join("docs/p.fdl.yml"), text).unwrap();
    };

    describe("City, year");
    add("a,2020,1\na,2021,2\nb,2020,1\n");
    let first = fdl(&root, &["commit"]);
    // The data stays, and the key no longer holds.
    describe("City");
    let error = refused();
    let expected = "main.p: 1 values of (City) repeat, in 2 rows, such as (a)";
    assert!(error.contains(expected), "{error}");

    // The key stays, and the data no longer keeps it.
    describe("City, year");
    add("a,2020,1\na,2020,2\nb,2020,1\nb,2020,3\nb,2020,4\n,2020,1\n,2020,1\n");
    let error = refused();
    let expected = "2 values of (City, year) repeat, in 5 rows, such as (b, 2020), (a, 2020)";
    assert!(error.contains(expected), "{error}");
    let expected = "main.p: (City, year) is empty in 2 rows";
    assert!(error.contains(expected), "{error}");
    // A column may have the name of a count.
    describe("n");
    let error = refused();
    let expected = "main.p: 1 values of (n) repeat, in 4 rows, such as (1)";
    assert!(error.contains(expected), "{error}");
    // Nothing was committed.
    assert_eq!(fs::read_to_string(root.join(".fdl/HEAD")).unwrap(), first);
    add("a,2020,2\na,2021,3\nb,2020,4\n");
    fdl(&root, &["commit"]);
}

#[test]
fn commits_warn_of_lost_rows_and_values() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.x AS SELECT range AS i, 'a' AS c, NULL::INT AS n FROM range(10)",
    );
    let shown = |command: &str| {
        let out = run(&root, &[command]);
        assert!(out.status.success(), "{out:?}");
        String::from_utf8(out.stderr).unwrap()
    };
    let unlicensed = "warning: datapackage.json/licenses: the dataset has no license";
    assert!(shown("check").contains(unlicensed));
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["licenses"] = json!(["CC0-1.0"]);
    fs::write(&source, doc.to_string()).unwrap();
    let out = run(&root, &["commit"]);
    assert!(!String::from_utf8_lossy(&out.stderr).contains("warning: "));
    for (sql, expected) in [
        ("DELETE FROM l.x WHERE i >= 5", vec![]),
        (
            "DELETE FROM l.x WHERE i >= 2",
            vec!["table main.x went from 5 to 2 rows"],
        ),
        (
            "CREATE OR REPLACE TABLE l.x AS SELECT NULL::VARCHAR AS c, i, n FROM l.x",
            vec!["column c of table main.x no longer has any value"],
        ),
        (
            "DELETE FROM l.x",
            vec!["table main.x went from 2 to 0 rows"],
        ),
    ] {
        let db = duckdb::Connection::open_in_memory().unwrap();
        db.execute_batch(&format!(
            "LOAD ducklake; ATTACH 'ducklake:{}' AS l (DATA_INLINING_ROW_LIMIT 0); {sql}; DETACH l;",
            root.join("metadata.db").display()
        ))
        .unwrap();
        std::mem::forget(db);
        let out = run(&root, &["commit"]);
        assert!(out.status.success(), "{sql}: {out:?}");
        let shown = String::from_utf8_lossy(&out.stderr).into_owned();
        let warnings: Vec<_> = shown
            .lines()
            .filter_map(|l| l.strip_prefix("warning: "))
            .collect();
        assert_eq!(warnings, expected, "{sql}");
    }
}

#[test]
fn primary_keys_of_ducklake_tables_ignore_deleted_rows() {
    let tmp = tempfile::tempdir().unwrap();
    let sql =
        "CREATE TABLE l.main.p AS SELECT range % 100 AS i, range AS r, 1 AS n FROM range(200)";
    let root = ducklake(
        tmp.path(),
        0,
        &format!("{sql}; DELETE FROM l.main.p WHERE r >= 100"),
    );
    fs::create_dir(root.join("docs")).unwrap();
    let describe = |key: &str| {
        let text = format!(
            "$schema: https://fdl.queria.io/schemas/v2/table.json\ntable: main.p\nprimary_key: [{key}]\n"
        );
        fs::write(root.join("docs/p.fdl.yml"), text).unwrap();
    };
    describe("i");
    let out = run(&root, &["commit"]);
    assert!(out.status.success(), "{out:?}");
    assert!(!String::from_utf8_lossy(&out.stderr).contains("not checked"));

    // Files that are only on the host cannot be read.
    let away = tmp.path().join("away");
    fs::rename(root.join("tables/main/p"), &away).unwrap();
    describe("n");
    let out = run(&root, &["commit"]);
    assert!(out.status.success(), "{out:?}");
    let shown = String::from_utf8_lossy(&out.stderr).into_owned();
    let expected = "primary key of table main.p not checked";
    assert!(shown.contains(expected), "{shown}");
    let table = || {
        let id = fs::read_to_string(root.join(".fdl/HEAD")).unwrap();
        let path = format!(".fdl/commits/{}/datapackage.json", id.trim());
        resource(&read_json(&root.join(path)), "main.p").clone()
    };
    assert_eq!(table()["fdl:unchecked"], json!(["primary_key"]));
    assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");

    // The next commit that can read them checks the key.
    fs::rename(&away, root.join("tables/main/p")).unwrap();
    let source = root.join("datapackage.json");
    let mut doc = read_json(&source);
    doc["title"] = json!("Numbers");
    fs::write(&source, doc.to_string()).unwrap();
    let out = run(&root, &["commit"]);
    assert!(!out.status.success(), "{out:?}");
    let shown = String::from_utf8_lossy(&out.stderr).into_owned();
    let expected = "main.p: 1 values of (n) repeat, in 100 rows, such as (1)";
    assert!(shown.contains(expected), "{shown}");
    describe("i");
    fdl(&root, &["commit"]);
    assert!(table().get("fdl:unchecked").is_none());
}

#[test]
fn importing_the_same_rows_again_is_nothing_to_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "a\n1\n").unwrap();
    let add = ["table", "add", csv.to_str().unwrap()];
    fdl(&root, &add);
    fdl(&root, &["commit"]);
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    // As in a scheduled job, which starts without the files of the last run.
    fs::remove_dir_all(root.join(".fdl")).unwrap();
    fs::remove_dir_all(root.join("tables")).unwrap();
    fdl(&root, &add);
    let commit = || fdl(&root, &["commit", "--to", "h"]);
    assert_eq!(commit(), "nothing to commit\n");
    assert_eq!(fs::read_dir(root.join("tables/main/t")).unwrap().count(), 1);
    fs::write(&csv, "a\n2\n").unwrap();
    fdl(&root, &add);
    assert_ne!(commit(), "nothing to commit\n");
}

#[test]
fn publish_writes_no_html_page_and_export_outputs_manifest() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let page = tmp.path().join("site/index.html");
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "a\nfirst\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    fs::write(root.join("README.md"), "# Ds\n\nAbout **this**.\n").unwrap();
    fdl(&root, &["commit"]);
    fdl(&root, &["push"]);
    fdl(&root, &["publish"]);
    // FDL 2.0 core does not generate a human-facing index.html page at the host root.
    assert!(!page.exists());
    let out_dir = tmp.path().join("exported");
    fdl(&root, &["export", "--out-dir", out_dir.to_str().unwrap()]);
    let exported = read_json(&out_dir.join("datapackage.json"));
    assert_eq!(
        exported["$schema"],
        "https://fdl.queria.io/schemas/v2/manifest.json"
    );
    let readme = resource(&exported, "README.md");
    assert_eq!(
        fs::read_to_string(out_dir.join(readme["path"].as_str().unwrap())).unwrap(),
        "# Ds\n\nAbout **this**.\n"
    );
}

#[test]
fn versions_are_listed_and_located() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let from = file_url(&tmp.path().join("site"))
        .trim_end_matches('/')
        .to_owned();
    let refused = |args: &[&str]| {
        let out = run(&root, args);
        assert!(!out.status.success(), "fdl {args:?}");
        String::from_utf8(out.stderr).unwrap()
    };
    assert!(refused(&["log"]).contains("nothing is published"));
    assert!(refused(&["log", "--from", &from]).contains("nothing is published"));
    assert!(refused(&["log", "--from", "site"]).contains("must start with https://"));

    let release = |rows: &str, message: &[&str]| -> String {
        let csv = tmp.path().join("t.csv");
        fs::write(&csv, rows).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
        let id = fdl(&root, &[&["commit"], message].concat());
        fdl(&root, &["push"]);
        fdl(&root, &["publish"]);
        id.trim().to_owned()
    };
    let first = release("a\n1\n", &["-m", "First", "-m", "More"]);
    let second = release("a\n2\n", &[]);

    let log = fdl(&root, &["log"]);
    let lines: Vec<_> = log.lines().collect();
    assert_eq!(lines.len(), 5, "{log}");
    assert!(lines[0].starts_with(&format!("1.0.1  {second}  2")) && lines[0].ends_with("  Tester"));
    assert!(lines[1].starts_with(&format!("1.0.0  {first}  2")));
    assert_eq!(lines[2..], ["    First", "", "    More"]);
    // Anyone can list them, also without a dataset directory.
    assert_eq!(fdl(tmp.path(), &["log", "--from", &from]), log);

    let rest = "https://example.com/ds/rest";
    let pinned = format!("{rest}/{first}");
    assert_eq!(fdl(&root, &["url"]).trim(), rest);
    assert_eq!(fdl(&root, &["url", "1.0.0"]).trim(), pinned);
    let sql = fdl(&root, &["url", "--sql", &first]);
    assert!(sql.starts_with("ATTACH ") && sql.contains(&format!("ENDPOINT '{pinned}'")));
    // A REST catalog needs a server.
    let served = fdl(tmp.path(), &["url", "--from", &from]);
    assert!(served.starts_with(&format!("{from}/catalog/{second}/main.t/")));

    fdl(&root, &["expire", "1.0.0", "--yes"]);
    assert!(fdl(&root, &["log"]).contains("  Tester  (expired)\n"));
    assert!(refused(&["url", "1.0.0"]).contains("was expired"));
}

#[test]
fn ducklake_checks_composite_references_after_deletes() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.main.parents AS SELECT * FROM (VALUES (1, 2, 1), (1, 2, 2)) t(a,b,n);
         DELETE FROM l.main.parents WHERE n=2;
         CREATE TABLE l.main.children AS SELECT * FROM (VALUES (2, 1), (3, 4)) t(x,y);
         DELETE FROM l.main.children WHERE x=3",
    );
    fs::write(
        root.join("parents.fdl.yml"),
        "table: main.parents\nunique_keys: [[a, b]]",
    )
    .unwrap();
    let file = root.join("children.fdl.yml");
    let describe = |columns: &str| {
        fs::write(&file,format!("table: main.children\nforeign_keys:\n  - fields: [x, y]\n    reference: {{resource: main.parents, fields: [{columns}]}}")).unwrap()
    };
    describe("b, a");
    let id = fdl(&root, &["commit"]);
    let path = root.join(format!(".fdl/commits/{}/datapackage.json", id.trim()));
    let doc = read_json(&path);
    for table in ["main.parents", "main.children"] {
        assert_eq!(resource(&doc, table)["fdl:unchecked"], json!([]));
    }
    describe("a, b");
    let out = run(&root, &["commit"]);
    assert!(!out.status.success());
    let error = String::from_utf8_lossy(&out.stderr);
    assert!(error.contains("unmatched rows: 1"), "{error}");
}

#[test]
fn local_diff_reads_only_frozen_iceberg_snapshots() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("local");
    let csv = tmp.path().join("sales.csv");
    fdl(&root, &["init"]);
    let commit = |value| {
        fs::write(&csv, format!("amount\n{value}\n")).unwrap();
        fdl(&root, &["table", "add", csv.to_str().unwrap()]);
        let id = fdl(&root, &["commit"]).trim().to_owned();
        let data = local_data(&root, &id, "main.sales");
        let path = url::Url::parse(data.entries()[0].data_file().file_path())
            .unwrap()
            .to_file_path()
            .unwrap();
        (id, path)
    };
    let (a, first) = commit(100);
    let (b, second) = commit(200);
    assert_ne!(a, b);
    for path in [first, second, csv, root.join("datapackage.json")] {
        if path.exists() {
            fs::remove_file(path).unwrap();
        }
    }
    let args = ["diff", &a, &b];
    let diff = fdl(&root, &args);
    assert!(
        diff.contains("main.sales") && diff.contains("data changed, still 1 rows"),
        "{diff}"
    );
    let dir = root.join(".fdl/commits").join(&b);
    let meta = dir.join("catalog/main.sales/metadata");
    for file in ["v1.metadata.json", "snap-1.avro", "data.avro"] {
        let path = meta.join(file);
        let bytes = fs::read(&path).unwrap();
        fs::write(&path, b"broken").unwrap();
        let out = run(&root, &args);
        assert!(
            !out.status.success() && !String::from_utf8_lossy(&out.stderr).contains("panicked"),
            "{out:?}"
        );
        fs::write(path, bytes).unwrap();
    }
}

#[test]
fn local_diff_checks_deletion_vectors_offline() {
    let tmp = tempfile::tempdir().unwrap();
    let root = ducklake(
        tmp.path(),
        0,
        "CREATE TABLE l.main.a AS SELECT range AS i FROM range(10);
        DELETE FROM l.main.a WHERE i=2",
    );
    let a = fdl(&root, &["commit"]).trim().to_owned();
    let catalog = root.join("metadata.db");
    let original = fs::read(&catalog).unwrap();
    let remove = |position| {
        let db = std::mem::ManuallyDrop::new(duckdb::Connection::open_in_memory().unwrap());
        db.execute_batch(&format!(
            "LOAD ducklake; ATTACH 'ducklake:{}' AS l (DATA_PATH '{}/', DATA_INLINING_ROW_LIMIT 0);
            DELETE FROM l.main.a WHERE i={position}; DETACH l",
            catalog.display(),
            root.join("tables").display()
        ))
        .unwrap();
        fdl(&root, &["commit"]).trim().to_owned()
    };
    let b = remove(5);
    fs::write(&catalog, original).unwrap();
    let c = remove(7);
    assert_eq!(
        local_data(&root, &b, "main.a").entries()[0].data_file(),
        local_data(&root, &c, "main.a").entries()[0].data_file()
    );
    fs::rename(root.join("tables"), root.join("offline")).unwrap();
    // Same Parquet file and same number of deletions, but different live rows.
    let same_count = fdl(&root, &["diff", &b, &c]);
    assert!(
        same_count.contains("main.a: data changed, still 8 rows"),
        "{same_count}"
    );
    let args = ["diff", &a, &b];
    let diff = fdl(&root, &args);
    assert!(diff.contains("data changed, 9 to 8 rows"), "{diff}");
    let file = root
        .join(".fdl/commits")
        .join(b.as_str())
        .join("catalog/main.a/data/deletes.puffin");
    let mut bytes = fs::read(&file).unwrap();
    bytes[12] ^= 1;
    fs::write(file, bytes).unwrap();
    let out = run(&root, &args);
    assert!(
        !out.status.success() && String::from_utf8_lossy(&out.stderr).contains("checksum"),
        "{out:?}"
    );
}

#[test]
fn restored_descriptor_recovers_only_its_published_catalog() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let site = tmp.path().join("site");
    let first = fdl(&root, &["commit"]).trim().to_owned();
    fdl(&root, &["publish", &first]);
    let dir = root.join(".fdl/commits").join(&first);
    let catalog = dir.join("catalog");
    let source = dir.join("datapackage.json");
    let remote = site.join(format!("datapackage-{first}.json"));
    let bytes = fs::read(&remote).unwrap();

    for args in [
        &["commit", "--to", "h"][..],
        &["push", &first],
        &["publish", &first],
    ] {
        fs::remove_dir_all(&catalog).unwrap();
        let out = fdl(&root, args);
        if args[0] == "commit" {
            assert_eq!(out.trim(), "nothing to commit");
        }
        assert_eq!(fs::read(&source).unwrap(), bytes);
        assert_eq!(fs::read(&remote).unwrap(), bytes);
        assert_eq!(local_data(&root, &first, "main.t").entries().len(), 1);
        assert_eq!(fdl(&root, &["commit"]).trim(), "nothing to commit");
    }

    // Restore an earlier commit after publishing a different set of rows.
    let csv = tmp.path().join("t.csv");
    fs::write(&csv, "a\n1\n2\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let next = fdl(&root, &["commit"]).trim().to_owned();
    fdl(&root, &["publish", &next]);
    fs::remove_dir_all(&catalog).unwrap();
    fdl(&root, &["push", &first]);
    assert_eq!(
        local_data(&root, &first, "main.t").entries()[0]
            .data_file()
            .record_count(),
        1
    );
    assert_eq!(
        fs::read_to_string(root.join(".fdl/HEAD")).unwrap().trim(),
        next
    );
}

#[test]
fn recovery_rejects_unverified_descriptors_and_partial_catalogs() {
    let tmp = tempfile::tempdir().unwrap();
    let root = project(tmp.path());
    let id = fdl(&root, &["commit"]).trim().to_owned();
    fdl(&root, &["publish", &id]);
    let dir = root.join(".fdl/commits").join(&id);
    let catalog = dir.join("catalog");
    let source = dir.join("datapackage.json");
    let bytes = fs::read(&source).unwrap();
    let commit = || run(&root, &["commit", "--to", "h"]);
    let data = catalog.join("main.t/metadata/data.avro");
    fs::remove_file(&data).unwrap();
    assert!(!commit().status.success());
    assert!(!data.exists());
    fs::remove_dir_all(&catalog).unwrap();
    assert!(!run(&root, &["commit"]).status.success());
    fs::write(&source, [bytes.as_slice(), b" "].concat()).unwrap();
    let failed = commit();
    assert!(!failed.status.success());
    assert!(String::from_utf8_lossy(&failed.stderr).contains("SHA-256 mismatch"));
    assert!(!catalog.exists());
    fs::write(&source, &bytes).unwrap();
    let remote = tmp
        .path()
        .join(format!("site/catalog/{id}/main.t/metadata/data.avro"));
    fs::remove_file(remote).unwrap();
    assert!(!commit().status.success());
    assert!(!catalog.exists());
    assert_eq!(fs::read(&source).unwrap(), bytes);
}
